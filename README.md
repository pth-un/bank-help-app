# Bank Saathi (v0.2, PRD v2)

A voice-first helper, in Hindi, English and Hinglish, that tells a person what to bring to a bank branch to settle a deceased person's deposit, why, and which RBI form to fill. It covers three situations: claim as a **nominee**, claim as the **survivor of a joint account**, and claim as a **legal heir when there is no nominee**. It also explains five standard RBI claim forms (Annex V to IX, also printed as Annex I-A to I-E) one field at a time.

It gives guidance only. It never sees or moves money, and never asks for an account number, PIN, OTP, password, name or phone number.

Specification: [docs/Bank_Saathi_PRD.md](docs/Bank_Saathi_PRD.md) (v2, the source of truth) and the older [docs/SRS.md](docs/SRS.md). The content in `knowledge/` follows PRD Part B. **A person must check the Hindi and Hinglish wording (no native review yet) and re-verify the rules against the RBI Directions at least monthly.**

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
- **Spoken replies: the browser's own voice, nothing to set up** (PRD design decision). Every answer block has a **Listen** button. If the phone has no voice for the language, the button is hidden and the screen text carries the content. The optional neural voice (`NEURAL_TTS=on`), the optional local Whisper model (`LOCAL_STT=on`) and Sarvam are **off by default**.
- **Privacy line shown on the home menu:** your voice may be turned into text by your browser's speech service; the app does not save your voice.

## Privacy

- No audio, photo, name, number or transcript is stored. The log (`data/logs.json`, one JSON object per line) holds categories only: session id, language, route, bank, phase, status, mode, and fixed topic words.
- Typed or spoken input with 6 or more digits in a row is blocked and never sent to the model.
- The browser's speech service, or Sarvam, and the model server see what the user says. The screen says so.
- `/admin` has no login. Do not expose it publicly.

## What changed in v0.2 (PRD v2)

- Questions follow PRD section 9 (Q-N, Q-J1, Q-D, Q-S3a/b/c). The first sentence only picks the entry point; a short confirm line follows.
- Results are exactly R1 (3 items) and R2 (6 items), the indemnity bond is an RBI item on the legal-heir route, and "some banks also ask" is one untickable line.
- A dispute, a will (no-nominee route) and ₹15 lakh or more are red hand-offs with a summary card. A nominee in a joint account without survivorship is amber.
- Out of scope, straight to a person: locker, missing person, NRI or abroad.
- Walkthroughs for all five forms (F1 to F5), opened from a result, from a form code (V, I-A, Annex 1 ...), or by picking a form.
- Spoken delivery: plain answer, then "Three things to bring. Would you like to hear them?", then one checklist item per turn. No turn is over 60 words.
- Removed because they are not in PRD Part B: lockers, the delayed-claim route, the "nominee is alive" hand-off, counter scripts, a will as a hand-off on the nominee route.
- `SBI_GREEN=off` shows SBI as blue ("Confirm at your branch") if SBI changes its forms.
- `/admin` lists unmatched topic words and unrecognised forms with count, first-seen date and a Verified toggle.

## Known limits

- **Photo recognition of a blank form** runs on the phone with Tesseract.js (`static/vendor/tesseract/`, about 13 MB) and the `eng` and `hin` "fast" models (`tessdata/`, about 5 MB), all served locally. Only the extracted text reaches the server, which matches the annex code or title; the photo and the text are never stored. It identifies the form only: it does not make highlight boxes.
- **No page images or highlight boxes.** The `forms/` page images and `Bank_Saathi_Context.md` were not available, so every walkthrough shows the field label and explanation only. Boxes for F1 and F2 need the images and a hand-placed `x, y, w, h` per field.
- F1 and F2 field text was written from SBI's published Annex I-A and I-B, and F3 to F5 from PRD section 13.5. Check them against the RBI annex images.
- Hindi and Hinglish wording has had no native review. The app says so under every Hindi or Hinglish answer.
- Stack: the PRD names Node and Express and JSON packs. This repo keeps its existing Python (FastAPI) server and YAML knowledge files; behaviour follows the PRD.
- Dispute, will and amount are asked as plain yes/no questions. The `₹15 lakh` figure is never raised, even if a bank sets a higher limit.
