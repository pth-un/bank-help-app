"""FastAPI app: the JSON API and the static client. Run with a single worker (sessions are in memory)."""
from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .agent import Agent
from .config import Settings, load_settings
from .kb import KB, LANGS
from .llm import LLMClient
from .logs import EventLog
from .state import SessionStore
from .turn import TurnController, TurnIn
from .voice import VoiceError, local_stt_available, local_stt_status, speak, transcribe, tts_provider, warm_up_local_stt


class SessionIn(BaseModel):
    lang: str = "hinglish"


class OutcomeIn(BaseModel):
    session: str | None = None
    worked: Literal["yes", "no", "not_yet"]
    reason: Literal["missing_document", "unclear_form", "bank_said_another_visit", "other", "not_sure"] | None = None
    another_visit: Literal["yes", "no"] | None = None
    walkthrough_useful: Literal["yes", "no", "did_not_use"] | None = None


class VerifyIn(BaseModel):
    term: str
    verified: bool = True


class TtsIn(BaseModel):
    text: str
    lang: str = "hinglish"


def create_app(settings: Settings | None = None, llm: object | None = None) -> FastAPI:
    settings = settings or load_settings()
    kb = KB(settings.kb_dir, settings.db_path)
    kb.sbi_green = settings.sbi_green
    store = SessionStore(settings.session_ttl_seconds)
    log = EventLog(settings.log_path)
    if llm is None and settings.llm_enabled:
        llm = LLMClient(settings.llm_base_url, settings.llm_api_key, settings.llm_model, settings.llm_timeout,
                        settings.llm_temperature, settings.llm_max_tokens, settings.llm_json_mode, settings.llm_extra_body)
    agent = Agent(kb, llm) if llm is not None else None  # type: ignore[arg-type]
    controller = TurnController(kb, store, log, agent)

    warm_up_local_stt(settings)  # background: downloads the speech model on the very first run
    app = FastAPI(title="Bank Saathi", version=__version__)
    app.state.settings, app.state.kb, app.state.store = settings, kb, store
    app.state.controller, app.state.log = controller, log

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__, "mode": "agent" if agent else "basic",
                "stt_local": local_stt_status() if local_stt_available(settings) else "off"}

    @app.get("/api/config")
    def config() -> dict:
        s = kb.strings
        return {
            "version": __version__,
            "mode": "agent" if agent else "basic",
            "langs": list(LANGS),
            "voice": {"stt": "sarvam" if settings.sarvam_enabled else "browser", "tts": tts_provider(settings),
                      "local_stt": local_stt_available(settings) and not settings.sarvam_enabled,
                      **({"speakers": {"hi": settings.sarvam_speaker_hi, "en": settings.sarvam_speaker_en, "pace": settings.sarvam_pace}}
                         if settings.sarvam_enabled else {})},
            "strings": {"ui": s["ui"], "msg": s["msg"], "values": s["values"], "tags": s["tags"]},
            "situations": [{"value": v} for v in kb.slots["entry"]["values"]],
            "forms": [{"id": f.form, "annex": f.extra.get("annex"), "aliases": f.aliases,
                       "title": {lg: f.t("title", lg) for lg in LANGS}} for f in kb.by_kind("form")],
            "sbi_green": settings.sbi_green,
        }

    @app.post("/api/session")
    def new_session(body: SessionIn) -> dict:
        lang = body.lang if body.lang in LANGS else "hinglish"
        return {"session": store.create(lang).id}

    @app.post("/api/turn")
    def turn(body: TurnIn) -> dict:
        try:
            return controller.handle(body)
        except Exception:  # never show a stack trace to a user
            log.write("error", lang=body.lang)
            state = store.get(body.session) or store.create(body.lang)
            lang = body.lang if body.lang in LANGS else "hinglish"
            return {"session": state.id, "lang": lang, "mode": "system", "phase": state.phase, "status": None,
                    "claims": [], "ask": None, "say": kb.s("trouble", lang, "msg"), "footer": kb.s("verified_footer", lang)}

    @app.get("/api/summary")
    def summary(session: str, lang: str | None = None) -> dict:
        state = store.get(session)
        if not state:
            raise HTTPException(404, "session not found")
        if lang in LANGS:
            state.lang = lang  # type: ignore[assignment]
        return controller.summary(state)

    @app.post("/api/outcome")
    def outcome(body: OutcomeIn) -> dict:
        state = store.get(body.session)
        log.write("visit_outcome", sid=state.id if state else None, worked=body.worked, reason=body.reason,
                  another_visit=body.another_visit, walkthrough_useful=body.walkthrough_useful)
        return {"ok": True}

    @app.post("/api/stt")
    def speech_to_text(file: UploadFile = File(...), lang: str = Form("hinglish")) -> JSONResponse:
        try:
            text = transcribe(settings, file.file.read(), file.filename or "speech.webm", file.content_type or "audio/webm", lang)
            return JSONResponse({"text": text})
        except VoiceError as exc:
            return JSONResponse({"error": exc.message}, status_code=exc.status)

    @app.post("/api/tts")
    def text_to_speech(body: TtsIn) -> JSONResponse:
        try:
            audio, mime = speak(settings, body.text, body.lang)
            return JSONResponse({"audio": audio, "mime": mime})
        except VoiceError as exc:
            return JSONResponse({"error": exc.message}, status_code=exc.status)

    @app.get("/api/admin/gaps")
    def gaps() -> dict:
        return {"gaps": log.gaps()}

    @app.post("/api/admin/verify")
    def verify(body: VerifyIn) -> dict:
        """The Verified toggle changes only the log record. It never changes the knowledge base."""
        log.write("verified", term=body.term[:60], verified=body.verified)
        return {"ok": True}

    @app.get("/admin", response_class=HTMLResponse)
    def admin() -> str:
        import html
        from datetime import datetime, timezone

        def day(ts: int) -> str:
            return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")

        rows = "".join(
            f"<tr><td>{html.escape(g['term'])}</td><td>{g['kind']}</td><td>{g['count']}</td><td>{day(g['first_seen'])}</td>"
            f"<td><input type=checkbox {'checked' if g['verified'] else ''} data-term=\"{html.escape(g['term'], quote=True)}\"></td></tr>"
            for g in log.gaps())
        script = ("<script>document.querySelectorAll('input[data-term]').forEach(c=>c.addEventListener('change',()=>"
                  "fetch('/api/admin/verify',{method:'POST',headers:{'Content-Type':'application/json'},"
                  "body:JSON.stringify({term:c.dataset.term,verified:c.checked})})))</script>")
        return ("<!doctype html><meta charset=utf-8><title>Coverage gaps</title>"
                "<body style='font:18px system-ui;margin:2rem'><h1>Coverage gaps</h1>"
                "<p>Unmatched topic words and unrecognised photos. No transcripts are stored. "
                "Prototype page, no login: do not expose publicly.</p>"
                "<table border=1 cellpadding=8><tr><th>Term</th><th>Kind</th><th>Count</th><th>First seen</th><th>Verified</th></tr>"
                f"{rows or '<tr><td colspan=5>None yet</td></tr>'}</table>{script}</body>")

    tess = settings.static_dir.parent / "tessdata"
    if tess.exists():
        app.mount("/tessdata", StaticFiles(directory=str(tess)), name="tessdata")

    if settings.static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(settings.static_dir / "index.html", headers={"Cache-Control": "no-cache"})

    return app

