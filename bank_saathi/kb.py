"""Knowledge base: YAML sources -> lint -> SQLite (with FTS5) -> in-memory atoms for the app.

The SQLite file is the runtime source of truth. Paragraph references live only in the
`provenance` table and are never returned by any API.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from .conditions import evaluate, norm_value, slots_in

LANGS = ("en", "hinglish", "hi")
TAGS = {"FORM", "RBI", "SBI", "COMMON", "CHECK"}
KINDS = {"document", "rule", "term", "field", "form", "script"}
TEXT_FIELDS = ("name", "detail", "reason", "text", "label", "explain", "title", "say")

# Whole-word matches of these are never allowed in user-facing KB text.
PARA_REF = re.compile(r"\bparas?\.?\s*\d|\bparagraph\s*\d|RBI/\d{4}-\d{2}/\d+|\b\d+\([a-z]\)", re.I)

STOPWORDS = set(
    """what is the a an of to in me my i do does mean means meaning about tell explain please are it this that
    kya hota hoti hote hai hain ka ki ke ko se mein me matlab batao bataiye bataiyen samjhao samjhaiye yeh ye woh wo
    aur ya to toh bhi hoon tha the kaise kyun kyon mera mere meri kahan kab kitna kitne kuch koi
    क्या होता है हैं का की के को से में मतलब बताओ बताइए समझाओ समझाइए यह ये और या भी हूँ था कैसे क्यों मेरा मेरे मेरी कहाँ कब कितना कुछ कोई""".split()
)


class KBError(Exception):
    pass


def norm(text: str) -> str:
    """Lowercase; keep letters, digits and Devanagari letters and marks; everything else is a space."""
    out = []
    for ch in text.lower():
        if ch in "।॥":
            out.append(" ")
        elif ch.isalnum() or "ऀ" <= ch <= "ॿ":
            out.append(ch)
        else:
            out.append(" ")
    return " ".join("".join(out).split())


class Atom(BaseModel):
    id: str
    kind: str
    order: int = 0
    tags: list[str] = Field(default_factory=list)
    applies_when: Any = "always"
    outcome: list[str] = Field(default_factory=list)
    optional: bool = False
    form: str | None = None
    aliases: list[str] = Field(default_factory=list)
    fields: dict[str, dict[str, str]] = Field(default_factory=dict)
    extra: dict[str, Any] = Field(default_factory=dict)

    def t(self, field: str, lang: str, default: str = "") -> str:
        by_lang = self.fields.get(field, {})
        return by_lang.get(lang) or by_lang.get("hinglish") or by_lang.get("en") or default

    def all_text(self) -> str:
        parts = [v for by_lang in self.fields.values() for v in by_lang.values()]
        return " ".join(parts)


# ---------------------------------------------------------------- loading and lint


def _read_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _norm_cond(c: Any) -> Any:
    if isinstance(c, dict):
        return {k: (norm_value(v) if k in ("eq", "ne", "in") else _norm_cond(v)) for k, v in c.items()}
    if isinstance(c, list):
        return [_norm_cond(x) for x in c]
    return c


def _atom_from_raw(raw: dict, default_kind: str | None = None) -> Atom:
    raw = dict(raw)
    fields: dict[str, dict[str, str]] = {}
    for f in TEXT_FIELDS:
        if f in raw and isinstance(raw[f], dict):
            fields[f] = {k: str(v) for k, v in raw.pop(f).items()}
    prov = raw.pop("provenance", [])
    extra = {k: raw.pop(k) for k in ("fill", "confirm", "seq", "annex", "used_by") if k in raw}
    atom = Atom(
        id=raw["id"],
        kind=raw.get("kind", default_kind or ""),
        order=int(raw.get("order", extra.get("seq", 0))),
        tags=list(raw.get("tags", [])),
        applies_when=_norm_cond(raw.get("applies_when", "always")),
        outcome=list(raw.get("outcome", [])),
        optional=bool(raw.get("optional", False)),
        form=raw.get("form"),
        aliases=list(raw.get("aliases", [])),
        fields=fields,
        extra=extra,
    )
    atom.extra["_provenance"] = prov
    return atom


def load_sources(kb_dir: Path) -> dict:
    data: dict[str, Any] = {}
    slots = _read_yaml(kb_dir / "slots.yaml")["slots"]
    for spec in slots.values():
        spec["values"] = [norm_value(v) for v in spec["values"]]
    data["slots"] = slots
    flow = _read_yaml(kb_dir / "flow.yaml")
    flow["steps"] = [_norm_cond(s) for s in flow["steps"]]
    flow["decisions"] = [_norm_cond(d) for d in flow["decisions"]]
    data["flow"] = flow
    data["strings"] = _read_yaml(kb_dir / "strings.yaml")
    data["lexicon"] = _read_yaml(kb_dir / "lexicon.yaml")
    data["topics"] = _read_yaml(kb_dir / "topics.yaml")
    data["sources"] = _read_yaml(kb_dir / "sources.yaml")["sources"]

    atoms: list[Atom] = []
    for path in sorted((kb_dir / "atoms").glob("*.yaml")):
        for raw in _read_yaml(path) or []:
            atoms.append(_atom_from_raw(raw))
    for path in sorted((kb_dir / "forms").glob("*.yaml")):
        doc = _read_yaml(path)
        meta = dict(doc["form"])
        form_id = meta["id"]
        form_atom = _atom_from_raw(
            {"id": f"form.{form_id}", "kind": "form", "title": meta["title"], "annex": meta.get("annex"),
             "used_by": meta.get("used_by"), "provenance": meta.get("provenance", []), "aliases": meta.get("aliases", [])}
        )
        form_atom.form = form_id
        atoms.append(form_atom)
        for raw in doc["fields"]:
            atom = _atom_from_raw(raw, default_kind="field")
            atom.kind = "field"
            atom.form = form_id
            atoms.append(atom)
    data["atoms"] = atoms
    return data


def lint(data: dict) -> list[str]:
    errors: list[str] = []
    atoms: list[Atom] = data["atoms"]
    ids = [a.id for a in atoms]
    for dup in {i for i in ids if ids.count(i) > 1}:
        errors.append(f"duplicate atom id: {dup}")
    id_set = set(ids)
    slot_names = set(data["slots"])

    for a in atoms:
        if a.kind not in KINDS:
            errors.append(f"{a.id}: unknown kind {a.kind!r}")
        for tag in a.tags:
            if tag not in TAGS:
                errors.append(f"{a.id}: unknown tag {tag!r}")
        if not a.fields:
            errors.append(f"{a.id}: has no text")
        for field, by_lang in a.fields.items():
            for lang in LANGS:
                if not by_lang.get(lang, "").strip():
                    errors.append(f"{a.id}.{field}: missing language {lang}")
            for lang, text in by_lang.items():
                if PARA_REF.search(text):
                    errors.append(f"{a.id}.{field}.{lang}: contains a paragraph reference")
        for alias in a.aliases:
            if PARA_REF.search(alias):
                errors.append(f"{a.id}: alias contains a paragraph reference")
        for s in slots_in(a.applies_when):
            if s not in ("route", "path") and s not in slot_names:
                errors.append(f"{a.id}: applies_when uses unknown slot {s!r}")
        if a.kind == "document" and not a.fields.get("name"):
            errors.append(f"{a.id}: document needs a name")
        if a.kind == "script" and not a.fields.get("say"):
            errors.append(f"{a.id}: script needs say")
        if a.kind == "rule" and not a.fields.get("text"):
            errors.append(f"{a.id}: rule needs text")
        if a.kind == "field" and not (a.fields.get("label") and a.fields.get("explain")):
            errors.append(f"{a.id}: field needs label and explain")

    flow = data["flow"]
    for step in flow["steps"]:
        if step["slot"] not in slot_names:
            errors.append(f"flow step uses unknown slot {step['slot']!r}")
        for s in slots_in(step.get("when")):
            if s not in ("route", "path") and s not in slot_names:
                errors.append(f"flow step {step['slot']} uses unknown slot {s!r}")
    for d in flow["decisions"]:
        if d["atom"] not in id_set:
            errors.append(f"decision {d['id']}: atom {d['atom']} does not exist")
    for key in ("unsure_atom", "user_handoff_atom", "stuck_atom", "out_of_scope_atom"):
        if flow.get(key) and flow[key] not in id_set:
            errors.append(f"flow.{key}: atom {flow[key]} does not exist")
    for name, spec in data["slots"].items():
        for lang in LANGS:
            if not spec.get("ask", {}).get(lang):
                errors.append(f"slot {name}: missing ask text for {lang}")
        if spec.get("hint_atom") and spec["hint_atom"] not in id_set:
            errors.append(f"slot {name}: hint_atom {spec['hint_atom']} does not exist")

    for name, spec in data["slots"].items():  # every answer needs a button label in all languages
        for v in spec["values"]:
            leaf = data["strings"].get("values", {}).get(v)
            if not leaf or not all(leaf.get(lang) for lang in LANGS):
                errors.append(f"slot {name}: value {v!r} has no label in strings.values")

    def check_strings(section: str, tree: dict) -> None:
        for key, leaf in tree.items():
            if not isinstance(leaf, dict):
                errors.append(f"strings.{section}.{key}: not a mapping")
                continue
            for lang in LANGS:
                if not str(leaf.get(lang, "")).strip():
                    errors.append(f"strings.{section}.{key}: missing language {lang}")
                elif PARA_REF.search(str(leaf[lang])):
                    errors.append(f"strings.{section}.{key}.{lang}: contains a paragraph reference")

    for section in ("ui", "values", "msg", "tags"):
        check_strings(section, data["strings"].get(section, {}))
    return errors


# ---------------------------------------------------------------- sqlite


SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE atoms(
  id TEXT PRIMARY KEY, kind TEXT, ord INTEGER, optional INTEGER, form TEXT,
  tags TEXT, applies_when TEXT, outcome TEXT, aliases TEXT, extra TEXT, needs_review INTEGER DEFAULT 1);
CREATE TABLE atom_text(atom_id TEXT, field TEXT, lang TEXT, text TEXT, PRIMARY KEY(atom_id, field, lang));
CREATE TABLE edges(src TEXT, rel TEXT, dst TEXT);
CREATE TABLE provenance(atom_id TEXT, src TEXT, loc TEXT);
CREATE VIRTUAL TABLE atoms_fts USING fts5(
  atom_id UNINDEXED, body, tokenize = "unicode61 remove_diacritics 0 categories 'L* N* Co Mn Mc'");
"""


def source_hash(kb_dir: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(kb_dir.rglob("*.yaml")):
        h.update(str(path.relative_to(kb_dir)).encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def compile_kb(kb_dir: Path, db_path: Path | str) -> None:
    data = load_sources(kb_dir)
    errors = lint(data)
    if errors:
        raise KBError("KB lint failed:\n  " + "\n  ".join(errors))
    if db_path != ":memory:":
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            db_path.unlink()
    db = sqlite3.connect(str(db_path))
    db.executescript(SCHEMA)
    db.execute("INSERT INTO meta VALUES('hash', ?)", (source_hash(kb_dir),))
    for key in ("slots", "flow", "strings", "lexicon", "topics", "sources"):
        db.execute("INSERT INTO kv VALUES(?, ?)", (key, json.dumps(data[key], ensure_ascii=False)))
    for a in data["atoms"]:
        extra = {k: v for k, v in a.extra.items() if k != "_provenance"}
        db.execute(
            "INSERT INTO atoms VALUES(?,?,?,?,?,?,?,?,?,?,1)",
            (a.id, a.kind, a.order, int(a.optional), a.form, json.dumps(a.tags),
             json.dumps(a.applies_when), json.dumps(a.outcome), json.dumps(a.aliases, ensure_ascii=False),
             json.dumps(extra, ensure_ascii=False)),
        )
        for field, by_lang in a.fields.items():
            for lang, text in by_lang.items():
                db.execute("INSERT INTO atom_text VALUES(?,?,?,?)", (a.id, field, lang, text))
        for p in a.extra.get("_provenance", []):
            db.execute("INSERT INTO provenance VALUES(?,?,?)", (a.id, p.get("src"), p.get("loc")))
        if a.kind == "document" and a.form:
            db.execute("INSERT INTO edges VALUES(?,?,?)", (a.id, "uses_form", f"form.{a.form}"))
        if a.kind == "field" and a.form:
            db.execute("INSERT INTO edges VALUES(?,?,?)", (a.id, "part_of", f"form.{a.form}"))
        body = norm(a.all_text() + " " + " ".join(a.aliases))
        db.execute("INSERT INTO atoms_fts VALUES(?,?)", (a.id, body))
    db.commit()
    db.close()


class KB:
    """Read-only view of the compiled KB."""

    def __init__(self, kb_dir: Path, db_path: Path | str | None = None):
        self.kb_dir = Path(kb_dir)
        want = source_hash(self.kb_dir)
        self.db: sqlite3.Connection | None = None
        if db_path:
            path = Path(db_path)
            rebuild = True
            if path.exists():
                try:
                    probe = sqlite3.connect(str(path))
                    row = probe.execute("SELECT value FROM meta WHERE key='hash'").fetchone()
                    probe.close()
                    rebuild = not (row and row[0] == want)
                except sqlite3.Error:
                    rebuild = True
            try:
                if rebuild:
                    compile_kb(self.kb_dir, path)
                self.db = sqlite3.connect(str(path), check_same_thread=False)
            except OSError:
                self.db = None  # read-only location: fall back to an in-memory copy
        if self.db is None:
            self.db = self._build_memory()
        self.lock = threading.Lock()
        self._load()

    def _build_memory(self) -> sqlite3.Connection:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "kb.sqlite"
            compile_kb(self.kb_dir, path)
            disk = sqlite3.connect(str(path))
            mem = sqlite3.connect(":memory:", check_same_thread=False)
            disk.backup(mem)
            disk.close()
        return mem

    def _load(self) -> None:
        cur = self.db.cursor()
        kv = {k: json.loads(v) for k, v in cur.execute("SELECT key, value FROM kv")}
        self.slots: dict = kv["slots"]
        self.flow: dict = kv["flow"]
        self.strings: dict = kv["strings"]
        self.lexicon: dict = kv["lexicon"]
        self.topics: dict = kv["topics"]
        self.sources: dict = kv["sources"]
        text: dict[str, dict[str, dict[str, str]]] = {}
        for atom_id, field, lang, t in cur.execute("SELECT atom_id, field, lang, text FROM atom_text"):
            text.setdefault(atom_id, {}).setdefault(field, {})[lang] = t
        self.atoms: dict[str, Atom] = {}
        for row in cur.execute("SELECT id, kind, ord, optional, form, tags, applies_when, outcome, aliases, extra FROM atoms"):
            id_, kind, ord_, opt, form, tags, aw, outcome, aliases, extra = row
            self.atoms[id_] = Atom(
                id=id_, kind=kind, order=ord_, optional=bool(opt), form=form, tags=json.loads(tags),
                applies_when=json.loads(aw), outcome=json.loads(outcome), aliases=json.loads(aliases),
                fields=text.get(id_, {}), extra=json.loads(extra),
            )
        self._search_text = {a.id: set(norm(a.all_text() + " " + " ".join(a.aliases)).split()) for a in self.atoms.values()}

    # ------------------------------------------------------------ simple accessors

    def get(self, atom_id: str) -> Atom | None:
        return self.atoms.get(atom_id)

    def s(self, key: str, lang: str, section: str = "ui", **fmt: Any) -> str:
        leaf = self.strings[section][key]
        text = leaf.get(lang) or leaf.get("hinglish") or leaf["en"]
        return text.format(**fmt) if fmt else text

    def value_label(self, value: str, lang: str) -> str:
        leaf = self.strings["values"].get(value)
        return (leaf.get(lang) or leaf.get("hinglish") or leaf["en"]) if leaf else value

    def slot_ask(self, slot: str, lang: str) -> str:
        ask = self.slots[slot]["ask"]
        return ask.get(lang) or ask.get("hinglish") or ask["en"]

    def by_kind(self, kind: str) -> list[Atom]:
        return sorted((a for a in self.atoms.values() if a.kind == kind), key=lambda a: (a.order, a.id))

    def documents_for(self, ctx: dict) -> list[Atom]:
        return [a for a in self.by_kind("document") if evaluate(a.applies_when, ctx)]

    def statements_for(self, outcome: str, ctx: dict) -> list[Atom]:
        out = [
            a for a in self.by_kind("rule")
            if outcome in a.outcome and evaluate(a.applies_when, ctx) and not a.id.startswith("step.")
        ]
        return sorted(out, key=lambda a: (a.order, a.id))

    def steps_for(self, key: str, ctx: dict) -> list[Atom]:
        """Next steps at the bank for a route (nominee, heir_small) or a hand-off atom id, in order."""
        out = [a for a in self.by_kind("rule") if a.id.startswith("step.") and key in a.outcome and evaluate(a.applies_when, ctx)]
        return sorted(out, key=lambda a: (a.order, a.id))

    def scripts_for(self, route: str) -> list[Atom]:
        return [a for a in self.by_kind("script") if route in a.outcome]

    def public_sources(self, bank: str | None) -> list[dict]:
        """Where the answer comes from. SBI's pages are shown for SBI, and as examples for another bank."""
        out = []
        for sid, src in self.sources.items():
            if src.get("public") and src.get("url"):
                out.append({"id": sid, "title": src.get("short") or src.get("title"), "url": src["url"], "ref": src.get("ref", "")})
        return out

    def form_fields(self, form_id: str) -> list[Atom]:
        return sorted((a for a in self.atoms.values() if a.kind == "field" and a.form == form_id), key=lambda a: a.order)

    def form(self, form_id: str) -> Atom | None:
        return self.atoms.get(f"form.{form_id}")

    def provenance(self, atom_id: str) -> list[dict]:
        rows = self.db.execute("SELECT src, loc FROM provenance WHERE atom_id=?", (atom_id,)).fetchall()
        return [{"src": s, "loc": l} for s, l in rows]

    # ------------------------------------------------------------ search

    def search(self, query: str, kinds: list[str] | None = None, limit: int = 3) -> list[dict]:
        qn = norm(query)
        if not qn:
            return []
        kinds_set = set(kinds) if kinds else {"term", "document", "rule"}
        toks = [t for t in qn.split() if t not in STOPWORDS and len(t) > 1]
        scores: dict[str, float] = {}

        def eligible(a: Atom) -> bool:
            return a.kind in kinds_set and not a.id.startswith(("handoff.", "amber.", "step."))

        padded = f" {qn} "
        for a in self.atoms.values():
            if not eligible(a):
                continue
            best = 0.0
            for al in a.aliases:
                an = norm(al)
                if an and f" {an} " in padded:
                    best = max(best, 0.7 + min(0.25, 0.04 * len(an.split()) + 0.005 * len(an)))
            if best:
                scores[a.id] = best

        if toks:
            fts_query = " OR ".join('"%s"' % t.replace('"', '""') for t in toks)
            with self.lock:
                try:
                    rows = self.db.execute(
                        "SELECT atom_id FROM atoms_fts WHERE atoms_fts MATCH ? ORDER BY bm25(atoms_fts) LIMIT 10",
                        (fts_query,),
                    ).fetchall()
                except sqlite3.Error:
                    rows = []
            for (atom_id,) in rows:
                a = self.atoms[atom_id]
                if not eligible(a):
                    continue
                overlap = sum(1 for t in toks if t in self._search_text[atom_id]) / len(toks)
                if overlap < 0.5:
                    continue
                scores[atom_id] = max(scores.get(atom_id, 0.0), round(0.2 + 0.45 * overlap, 3))

        ranked = sorted(((s, i) for i, s in scores.items() if s >= 0.4), reverse=True)[:limit]
        return [{"id": i, "kind": self.atoms[i].kind, "score": round(s, 2)} for s, i in ranked]
