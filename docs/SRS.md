# Bank Saathi: Software Requirements Specification (v0.1)

Status: v0.1 build for the Round 2 hackathon prototype. Read with `Bank_Saathi_PRD.md` and `Bank_Saathi_Context.md`.
Rule tags used in the KB: **[Form]**, **[RBI]**, **[Common]**, **[Check at branch]**. All KB content is a draft authored from the PRD and is flagged `needs_review` until a person checks it against the RBI Directions 2025 and the annex forms.

## 1. Purpose and scope

Bank Saathi is a voice-first agent, in Hindi, English and Hinglish, that tells a person what to bring to a bank branch and why, for three situations: claim as a nominee, settle a joint account after a death, claim as a legal heir with no nominee. It also walks through the generic RBI form (Annex I-A) one field at a time. It is guidance only. It never sees or moves money and never asks for an account number, PIN, OTP, password, name or phone number.

### 1.1 In v0.1
- Three routes in the rules engine (nominee/survivor, legal heir) with hand-off rules.
- Agent mode: a local or hosted LLM (any OpenAI-compatible endpoint) that converses, extracts slots and phrases replies, inside deterministic limits (section 5).
- No-key mode: the full flow without any LLM or key, driven by buttons and authored fallback text. This is the mode judges run.
- Walkthrough of Annex I-A and Annex I-B (the two claim forms), field label and explanation only, checked against SBI's revised forms. Annex I-C, I-D and I-E have no walkthrough yet.
- Voice: a built-in neural voice for spoken replies (no key), browser speech for listening; Sarvam speech-to-text and text-to-speech when `SARVAM_API_KEY` is set. The browser voice is the fallback.
- Printable branch summary, hand-off (mock), optional visit-outcome question, coverage-gap log.
- Minimal elder-friendly UI.

### 1.2 Not in v0.1
Photo/OCR form recognition, F2 to F5 walkthroughs, highlight boxes, real staff hand-off, bank-specific forms, login, admin page UI (coverage gaps are logged and readable at `/api/admin/gaps`), SMS, telephone access.

## 2. Users and environment
Older people (60+) and daily-wage workers, often semi-literate, on an Android phone with Chrome. Desktop Chrome for testing. The app is served on port 3000.

## 3. Functional requirements

| ID | Requirement |
|---|---|
| FR-01 | The app starts and shows the home screen with no `.env` and no key. |
| FR-02 | The user can choose Hindi, English or Hinglish. Every screen and the voice follow the choice. Switching keeps the state. |
| FR-03 | Home offers three starting points (money in an account or FD, a locker, a delayed claim) and a large microphone button. A typed input is available. |
| FR-04 | The engine works out a documented route from the answers: nominee (including a joint account with a survivorship clause), heir under the limit, heir above the limit, will, family dispute, locker (nominee, heir, will or dispute), and a delayed claim (no acknowledgement, still within 15 days, over 15 days). |
| FR-05 | One question at a time. Questions are asked only when they apply (for example the will and amount questions only on the heir path). Each question has answer buttons built from the slot values. |
| FR-06 | Hand-off (red) when a court order stops payment, or when the nominee is alive and the user is a family member (the bank pays the nominee). A will or a family dispute is not a hand-off: each has its own documented route. |
| FR-07 | Two "not sure" answers on the same slot give an amber "I don't know" with a branch pointer. |
| FR-08 | Result: plain answer, rule statements with source tags, the checklist of documents (reason and tag each), what to say at the counter (with an English version to show the staff), the sources, the checked-on footer. |
| FR-09 | Status band: green (SBI), blue (another bank, "Confirm at your branch"), amber, grey, red. |
| FR-10 | Balance, transaction, statement, password, PIN, OTP requests are declined (grey). |
| FR-11 | Typed or spoken input with 6 or more digits in a row is blocked and not stored. |
| FR-12 | Walkthrough of F1: one field at a time, Next, Repeat, Back, Ask at branch, Stop. Bank-office fields are skipped with an explanation. No value is collected. |
| FR-13 | Print summary: documents, forms, points to confirm, sources, staff line. No personal data. |
| FR-14 | Optional anonymous visit-outcome question on the end screen, logged as categories. |
| FR-15 | Unmatched requests are logged as fixed topic terms or "other". The raw text is never stored. |
| FR-16 | No paragraph number of any rule appears in any API response or screen. |

## 4. Agent requirements (agent mode)

| ID | Requirement |
|---|---|
| AG-01 | The model emits one JSON action per step: a tool call or a final reply. At most 4 steps per turn. |
| AG-02 | Tools: `set_slots`, `assess`, `lookup_kb`, `walkthrough`, `handoff`. Only the tools valid for the current phase are offered and accepted. |
| AG-03 | The model writes the user-facing sentence. Route, outcome, status, hand-off, document bundle and tags come only from `assess`. |
| AG-04 | Every factual claim cites atom ids returned by a tool this turn. Ids must exist. |
| AG-05 | The verifier rejects a reply that: is empty or over 60 words; cites an unknown id; contains a number not present in the cited atoms; names a document or legal term not present in the cited atoms; asks for a forbidden item (account number, OTP, PIN, password); is in the wrong script for the chosen language; or asks a slot that is not missing. |
| AG-06 | On a violation the model gets one retry with the critique. After that the reply is the deterministic fallback. |
| AG-07 | If the model is unreachable, slow or returns invalid JSON, the turn uses the deterministic fallback. The user is never blocked. |
| AG-08 | Pure yes/no words and button taps set slots deterministically, before the model runs. |
| AG-09 | The model's reasoning is never stored or shown. Prompts and raw text are never logged. |

## 5. Data requirements

The KB is authored in YAML under `knowledge/`, validated and compiled into SQLite (`data/kb.sqlite`, FTS5 search).

- **Atom**: id, kind (`document`, `rule`, `term`, `field`), per-language text (`en`, `hinglish`, `hi`), tags, `applies_when`, order, provenance (internal), `needs_review`.
- **Slots**: allowed values, meaning for the model, authored fallback question per language.
- **Rules**: ordered decisions over slots that produce route, outcome, hand-off and status.
- Lint stops the build when: a language is missing, a tag is unknown, a related id does not exist, or a paragraph reference appears in user-facing text.

## 6. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-01 | `docker compose up` works with no `.env`; port 3000 serves the app. |
| NFR-02 | UI: body text 22 px or more, buttons 64 px or more tall, contrast 4.5:1 or more, one question per screen, every spoken line also shown. |
| NFR-03 | Logs hold only: session id, language, route, bank, phase, status, mode, topic terms, outcome categories. |
| NFR-04 | No secret in the repo. Keys live in `.env` (ignored). Sarvam and LLM calls go through the backend. |
| NFR-05 | Single worker process (sessions are in memory). Sessions expire after 2 hours. |
| NFR-06 | Privacy line on home and result: "Never share your PIN, OTP or password here." plus the voice line: audio may be processed by the browser or Sarvam speech service; the app saves no audio. |

## 7. Architecture

```
Browser (static HTML/JS)  ->  FastAPI
  voice in/out                 input guard -> turn controller
                               -> agent loop (LLM) | fallback driver
                               -> tools -> engine + KB (SQLite)
                               -> verifier -> envelope
```
Modes: `agent` (LLM configured and healthy) or `fallback` (no LLM, or the agent failed). The envelope shape is identical in both modes.

## 8. API

| Endpoint | Purpose |
|---|---|
| `GET /api/config` | Mode, voice provider, languages, strings for the client |
| `POST /api/session` | New session |
| `POST /api/turn` | One user event: `text`, `tap`, or `action`. Returns the envelope |
| `GET /api/summary` | Print summary data |
| `POST /api/outcome` | Optional visit outcome (categories) |
| `POST /api/stt`, `POST /api/tts` | Sarvam proxies; 503 "key not set" when unconfigured |
| `GET /api/admin/gaps` | Coverage gaps (no login in the prototype) |

## 9. Acceptance tests (automated, none need a live model)

AT-1 no-env start serves `/`; AT-2 nominee path SBI to R1; AT-3 will/dispute to red; AT-4 joint path to R1; AT-5 legal heir under limit to R2 with succession certificate note; AT-6 legal heir at or over limit to red; AT-7 other bank gives blue; AT-8 balance request gives grey; AT-9 digits blocked and not logged; AT-10 not-the-nominee goes to red; AT-11 two unsure answers give amber; AT-12 "nominee nahi hai, legal heir hoon" routes to legal heir; AT-13 verifier rules; AT-14 agent loop with a scripted fake model: valid action, bad JSON, timeout, invalid claim each end correctly; AT-15 KB lint and no paragraph numbers; AT-16 walkthrough order, back, repeat, skip bank-only fields; AT-17 logs hold no raw text.

## 10. Open items
Confirm every atom against the RBI Directions 2025 and the annex forms; native-speaker review of Hindi and Hinglish; test Qwen3.5-9B structured output and Hindi quality; test Sarvam with a browser WebM upload; add F2 to F5 and photo recognition after v0.1.

## 11. Changes in v0.2

- **Sources.** The rules were re-checked on 29 Nov 2026 against RBI's Responsible Business Conduct Directions 2025 (Section E, Settlement of Claims in respect of Deceased Customers of Banks), SBI's deceased-settlement guidelines (revised 16 Dec 2025) and SBI's claim forms (Annex I-A to I-F). The PRD's reference RBI/2025-26/82 could not be found as a standalone document. Paragraph numbers are kept internally and never shown.
- **Use cases.** A will, a family dispute, claims above the limit, lockers and delayed claims now have documented routes. A registered nominee is paid with no limit and no succession certificate, so "will or dispute means hand off" no longer applies to nominees.
- **Counter script.** Every route has a short script of what to say and ask for at the branch, with an English version.
- **Guided mode.** Without a model, plain rules read whole sentences (including amounts in words and delays in days).
- **Voice.** Built-in neural voice for speaking and a built-in Whisper model for listening, with the browser's own recognition tried first.
- **Thinking mode.** The model can run with reasoning on; progress text shows while it works.
