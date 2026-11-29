# Bank Saathi (v0.1)

A voice-first helper, in Hindi, English and Hinglish, that tells a person what to bring to a bank branch after a family member has died, why, and what to say at the counter. It covers money in a deceased person's account or FD (nominee, joint account, legal heir under or over the limit, a will, a family dispute), lockers, and a claim the bank is taking too long over. It also explains SBI's claim forms (Annex I-A and I-B) one field at a time.

It gives guidance only. It never sees or moves money, and never asks for an account number, PIN, OTP, password, name or phone number.

Specification: [docs/SRS.md](docs/SRS.md). The content in `knowledge/` is a draft written from the PRD. **A person must check every atom against the RBI Directions 2025 and the annex forms before real use.**

## Run it (no keys, no setup)

```bash
docker compose up --build
```

Open http://localhost:3000. This is **guided mode** (no AI): it reads whole sentences with plain rules ("my husband died, I am the nominee, the account is in SBI"), asks only what is missing, and gives the full result, the counter script, the form walkthrough and the print summary. No model and no key are needed. Voice works too: the server speaks with a built-in neural voice and can listen with a built-in speech model.

Without Docker:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn bank_saathi.main:app --port 3000
```

Run the tests (none of them need a model or a key):

```bash
.venv/bin/python -m pytest -q
```

## Where the content comes from

Every rule is tied to a source, kept in the knowledge base and shown on the result screen. Checked on 29 Nov 2026:

- [RBI Directions on Responsible Business Conduct, Section E: Settlement of Claims in respect of Deceased Customers of Banks](https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13140) (RBI/2025-26/170, in force from 1 April 2026).
- [SBI: Deceased Settlement guidelines](https://sbi.bank.in/web/personal-banking/information-services/deceased-settlement) (revised 16 Dec 2025) and [SBI's claim forms, Annex I-A to I-F](https://sbi.bank.in/documents/16012/22770835/18122025_Revised+Deceased+Claim+Forms+for+Deposits+and+Safe+Deposit+Lockers.pdf).

Not verified, and marked "Confirm at branch" in the app: how to escalate to the RBI after SBI (the RBI complaint portal was under maintenance), SBI's own time limit and delay compensation (not stated on SBI's pages, so the RBI rule is quoted), and what the SBI forms I-C, I-D and I-E ask field by field (no walkthrough yet). The PRD's reference RBI/2025-26/82 could not be found as a standalone document; the same rules appear as Section E of the document above. Hindi and Hinglish text is machine-written and needs a native speaker's review.

## How it works

```
Browser  ->  FastAPI  ->  input guard (digits, decline topics)
                          -> agent loop (LLM)  or  deterministic fallback
                          -> tools -> rules engine + knowledge base (SQLite)
                          -> verifier -> response
```

- **Rules engine** (`bank_saathi/engine.py`): decides route, result, hand-off and status from the answers. The model cannot change these.
- **Agent** (`bank_saathi/agent.py`): when a model is configured, it reads what the user said, records answers with `set_slots`, looks things up with `lookup_kb`, and writes the sentence the user hears. Five tools only, gated by phase.
- **Verifier** (`bank_saathi/guard.py`): rejects a reply that cites an unknown fact, contains a number or a document term that no cited fact contains, asks for an OTP, PIN or account number, is in the wrong script, is too long, or asks the wrong question. The model gets one retry. After that, or if the model is down, the app uses the deterministic fallback, so the user is never blocked.
- **Knowledge base** (`knowledge/`): YAML files, linted and compiled into `data/kb.sqlite` at build time. Paragraph references live only in the `provenance` table and are never returned by the API.

### Where to edit content

| What | File |
|---|---|
| Documents to bring (with reason, tags, conditions) | `knowledge/atoms/documents.yaml` |
| Rule statements and hand-off reasons | `knowledge/atoms/rules.yaml` |
| What to say at the counter, per route | `knowledge/atoms/scripts.yaml` |
| Sources shown to users | `knowledge/sources.yaml` |
| Glossary and search words | `knowledge/atoms/terms.yaml` |
| Form fields (Annex I-A, I-B) | `knowledge/forms/F1.yaml`, `F2.yaml` |
| Questions, answer values | `knowledge/slots.yaml` |
| Order of questions and hand-off conditions | `knowledge/flow.yaml` |
| Screen text and messages | `knowledge/strings.yaml` |

After editing, run `python scripts/compile_kb.py`. It stops with a list of problems if a language is missing, a tag is unknown, or a paragraph reference slipped in.

## Turn on the assistant: a local model (Qwen3.5-9B)

The assistant is any OpenAI-compatible chat server. For a Mac with 16 GB, run it natively (Docker on a Mac cannot use the GPU).

1. Install llama.cpp:
   ```bash
   brew install llama.cpp
   ```
2. Start the server. The first run downloads the model, about 5.7 GB. For the faster non-thinking mode:
   ```bash
   llama-server -hf unsloth/Qwen3.5-9B-GGUF:Q4_K_M --port 8001 -c 8192 --no-mmproj \
     --reasoning off --temp 0.3 --top-p 0.8 --top-k 20
   ```
   - `-c 8192` keeps the context small. Without it the context comes from the model (very large) and can exhaust 16 GB.
   - `--no-mmproj` skips the unused vision part to save memory.
   - `--reasoning off` turns thinking off for speed (checked on llama.cpp 1.1.0: no reasoning tokens come back). The older `--chat-template-kwargs '{"enable_thinking":false}'` still works but is deprecated.
   - Measured on an M5 MacBook Air: about 19 generated tokens per second and about 300 prompt tokens per second. A turn takes roughly 3 to 9 seconds, and a new session's first turn about 3 seconds more while the model reads the prompt.
3. Check that it answers (one real request):
   ```bash
   curl -s http://127.0.0.1:8001/v1/chat/completions -H 'Content-Type: application/json' \
     -d '{"model":"qwen3.5-9b","messages":[{"role":"user","content":"Reply with only this JSON: {\"ok\": true}"}],"response_format":{"type":"json_object"}}'
   ```
   If the server rejects `response_format`, set `LLM_JSON_MODE=none` (the app also retries without it by itself).
4. Point the app at it. Copy `.env.example` to `.env` and set:
   ```
   LLM_BASE_URL=http://host.docker.internal:8001/v1    # app in Docker
   # LLM_BASE_URL=http://127.0.0.1:8001/v1             # app without Docker
   LLM_MODEL=qwen3.5-9b
   ```
   Restart the app. The badge at the bottom of the page changes to "Assistant on".
5. Measure it on Hinglish, Hindi and English before trusting it:
   ```bash
   LLM_BASE_URL=http://127.0.0.1:8001/v1 .venv/bin/python scripts/smoke_llm.py
   ```
   It prints, for each sentence, what the model understood, how long it took, and whether the agent or the fallback answered.

**Thinking mode.** For better reasoning at a large cost in time, start the server with thinking on, and give the app a bigger budget:

```bash
llama-server -hf unsloth/Qwen3.5-9B-GGUF:Q4_K_M --port 8001 -c 12288 --no-mmproj --reasoning on --reasoning-budget 600 --temp 0.6 --top-p 0.95 --top-k 20
```

In `.env`: `LLM_MAX_TOKENS=2500`, `LLM_TIMEOUT=240`, `LLM_TEMPERATURE=0.6`. On an M5 MacBook Air a trivial extraction took about 27 to 29 seconds with thinking against about 3 without, and the app shows progress text while it waits.

Not verified here: Qwen3.5-9B's Hindi quality and its JSON reliability. Check the smoke output and read a few replies yourself. Ollama (`ollama run qwen3.5:9b`, endpoint `http://localhost:11434/v1`) should also work, but how to switch thinking off there is not confirmed. Use llama.cpp if you can.

**A hosted provider instead** (for the demo link or judges): set `LLM_BASE_URL` to the provider's OpenAI-compatible URL, `LLM_API_KEY` to your key, and `LLM_MODEL` to the model id on the provider's page (DeepInfra and Together both list Qwen3.5-9B). Never commit the key: `.env` is ignored by git.

## Turn on better voice: Sarvam

Without a key the browser's speech tools are used. With a key, speech-to-text and text-to-speech go through Sarvam, via the backend (the key never reaches the browser).

1. Create a key at https://indus.sarvam.ai/key-management. New accounts get ₹100 of free credit (as of 28 Nov 2026; confirm on the pricing page).
2. Put it in `.env`:
   ```
   SARVAM_API_KEY=your-key
   ```
   Restart. `GET /api/config` now shows `"voice": {"stt": "sarvam", "tts": "sarvam"}`.
3. What it uses (from Sarvam's docs): speech-to-text `saaras:v4` (REST limit 30 seconds, so the app stops recording at 25), text-to-speech `bulbul:v3` with the speakers `priya` (Hindi) and `ishita` (English). Change them with `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `SARVAM_SPEAKER_HI`, `SARVAM_SPEAKER_EN`.
4. Cost: about ₹0.49 per minute of speech-to-text and ₹3 per 1,000 characters for Bulbul v3. The app caches every spoken line, so a repeated line costs nothing. Credits ending returns an error, and the app falls back to the browser voice.

Not verified here (needs a real key): that a browser `MediaRecorder` WebM upload is accepted, and how Roman-script Hinglish sounds in Bulbul. Try both once. If WebM is rejected, tell me the error body and I will switch the recorder to WAV.

## Voice mode and voice quality

On the first visit you pick a language once, then "Talk to me" or "Type or tap" (both can be changed in the menu). With voice mode on, every reply is spoken and the microphone opens by itself after each reply, until you switch it off. Tapping the mic while the app is speaking stops it and lets you talk.

- **Listening.** Chrome's own recognition is tried first. If the browser's speech service is unreachable (Brave, Arc, VPNs, ad blockers) or the browser has none, the page records your voice and the server transcribes it with a built-in Whisper model (`small`, about 480 MB, downloaded on first run and baked into the Docker image). Set `LOCAL_STT=off` to disable it. The in-app preview panes block the microphone entirely; use Chrome.
- **Check voice end to end without a microphone:** `.venv/bin/python scripts/voice_e2e.py` speaks sentences, recognises them, runs the conversation and speaks the replies.
- **Spoken replies: built in, nothing to set up.** The server makes the voice with Microsoft's Indian neural voices through the `edge-tts` package: Swara for Hindi, Neerja for English and Hinglish, slowed slightly for a calm pace. It needs no key and no model download, only an internet connection. Each line is cached, and the browser's own voice takes over if the service cannot be reached. Set `NEURAL_TTS=off` to turn it off. Caveat: `edge-tts` uses Microsoft's free read-aloud service without an official agreement, which is fine for a prototype but not a production dependency. List it in the pitch deck with its fallback.
- **Even more natural, optional.** Set `SARVAM_API_KEY` (see below) to use Sarvam's Bulbul voices, and to have Sarvam listen instead of the browser, which also avoids the browser speech-service errors. Not yet tested with a real key.

## Privacy

- No audio, photo, name, number or transcript is stored. The log (`data/logs.jsonl`) holds categories only: session id, language, route, bank, phase, status, mode, and fixed topic words.
- Typed or spoken input with 6 or more digits in a row is blocked and never sent to the model.
- The browser's speech service, or Sarvam, and the model server see what the user says. The screen says so.
- `/admin` has no login. Do not expose it publicly.

## Known limits of v0.1

- Only Annex I-A has a walkthrough. The other four annexes, photo recognition and highlight boxes are not built.
- The hand-off is a mock: it shows a summary and contacts nobody.
- All Hindi and Hinglish text is a machine-written draft awaiting a native speaker's review.
- Run one server process only: sessions are in memory.
