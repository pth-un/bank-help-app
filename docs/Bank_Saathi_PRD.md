# Bank Saathi: Product Requirements Document (PRD)

Version 2 · 29 Nov 2026 · Round 2 build · For the builder (Parth)

Read this with `Bank_Saathi_Context.md`. This PRD is the single source of truth. **Part A** says what to build. **Part B** holds every banking rule, question, checklist and form the app may state. **Part C** holds logging, tests, deliverables, open items and the verification log. If a rule is not in Part B, the app does not state it. It says "I don't know" and tells the person what to ask at the branch.

This version replaces the first PRD and Context. It also replaces the separate `Bank_Saathi_Rules.md`, which is now Part B.

**How rules are marked**
- **[RBI]**: a rule in the RBI Directions named in §6 (paragraph numbers are for the team only).
- **[Form]**: written on an RBI standard form, Annex V to IX.
- **[Common]**: banks often ask, but the RBI text does not require it. Never part of a checklist or its count. Shown only as one line after the checklist (§10).
- **[Check at branch]**: the RBI text does not settle it. The app says: "Yeh branch se confirm karein." (Confirm at your branch.)

Paragraph numbers live in the knowledge base (KB) only. They never appear on a screen, in a spoken line, in the print summary or in the result.

**Design decisions**
- Smartphone only. No basic-phone mode.
- Speech output uses the browser voice only. No pre-recorded audio and no paid speech service.
- Rules come only from the verified RBI Directions (§6). Nothing from memory, blogs or bank habits.
- Generic RBI annexes only. No bank-specific headers or layouts. Banks print the same annexes under other labels, so the app matches those labels (§13).
- The form walkthrough happens in person at the branch. It explains fields and stores nothing.
- Another bank gets the blue status ("Confirm at your branch"). SBI gets green, because SBI's published revised claim forms (Annex I-A to I-E) match the RBI annexes (O1, closed, §20 K-22).
- English wording is checked against the RBI text. Hindi and Hinglish wording has had no native review yet, and the app says so (§11).

---

## 1. Goal and scope

Bank Saathi helps people with low or medium literacy prepare for a bank visit to settle a deceased person's deposit. It covers three situations: claim as a **nominee**, claim as the **survivor of a joint account**, and claim as a **legal heir when there is no nominee**. It tells the person **what to bring, why, which form to fill, what each field asks for, and when to ask at the branch.** It is guidance only. It never accesses or changes money or accounts.

**Must work in Round 2:**
1. Voice-first flow in Hindi, English and Hinglish, with a language switch.
2. Keyword router and question flow for the three situations (§8, §9).
3. Results with documents to bring, reasons and source tags (§10).
4. Form walkthrough by voice for five RBI annexes (F1 to F5), done in person at the branch (§13).
5. Photo intake of a blank form, matched to the generic annex (§13.3).
6. Printable branch summary (§14).
7. Statuses: green Answer, blue Point to source, amber I don't know, grey Decline, red Hand to a person (§11).
8. Typed fallback.
9. Admin "Coverage gaps" page (§16).
10. Optional, anonymous visit-outcome question on the end screen (§16.1).
11. A **Listen** button on every answer block (§4.1).

**Stretch:** an "I didn't understand" button that logs the line id (§16.3); better photo recognition; highlight boxes for F3 to F5.

**Out of scope:** bank-specific layouts; account or balance lookup; transactions; OTP, PIN or password handling; real SMS; a real staff hand-off (the hand-off is a mock); login; live telephone calls; digital form filling; uploading personal documents or photographs to a server; safe deposit lockers and safe custody articles; missing persons; claims where the deceased or a claimant is a non-resident or abroad (this PRD does not cover them); sole proprietorship accounts; government savings schemes such as PPF and SCSS; co-operative banks; dormant or inoperative account and unclaimed deposit claims (a different process with its own bank form); legal advice.

---

## 2. Users

- Older people (60+) and daily-wage workers. Many are semi-literate.
- Voice first: every core question and walkthrough step can be completed by voice. Large **Haan / Nahin / Repeat** buttons and visual cues are the alternative.
- Languages: Hindi (Devanagari), English, Hinglish (Roman).
- Devices: **Android Chrome** (primary, tested). Desktop Chrome for development and testing. Desktop Edge also works. Firefox has no speech recognition and Safari support is partial, so those use typed mode. Edge on Android is not tested.

---

## 3. Platform and technical requirements

### 3.1 Stack
- Node.js + Express. Static HTML/CSS/JS, no build step.
- Server binds `0.0.0.0:3000`. `/` is home, `/admin` is the admin page.
- No key needed at runtime. `.env.example` lists optional keys with placeholders. "Key not set" if absent.
- OCR uses Tesseract.js (WebAssembly, in the browser), with `eng` and `hin` data bundled in the repo.
- `docker compose up` must start the app with no `.env` and no secret keys.

### 3.2 Speech input
- `SpeechRecognition` or `webkitSpeechRecognition`. `lang` = `hi-IN` for Hindi and Hinglish, `en-IN` for English.
- `interimResults = true`, `maxAlternatives = 3`.
- Needs `localhost` or HTTPS. A public demo link must use HTTPS. If unavailable or permission is denied, show the voice-unavailable message and switch to typed mode.

### 3.3 Speech output
- `speechSynthesis`, using the nearest voice for the chosen language (`hi-IN` for Hindi and Hinglish, `en-IN` for English).
- Every spoken line is also shown on screen. If no voice is available for the language, say so on screen, hide the Listen buttons, and offer the print summary. The screen text carries the content.
- Delivery rule (§5.1): each spoken turn is **under 60 words**.

### 3.4 Form recognition (photo path)
- Resize the photo to about 1600 px and run Tesseract.js OCR in the browser.
- Look for a form code and any of its labels in §13.2 (for example "Annex V", "Annex I-A", "Annex 1", "Annexure-I-A") and for the title words of the form. Ignore headers and logos.
- If OCR confidence is low, ask for a clearer photo. Never guess.
- Processing happens on the device only. Photos are not uploaded to a server and not stored.

### 3.5 Storage and logs
- Session state in memory. Logs in `data/logs.json` (§16).
- Photos, OCR text and any field values are never stored.

---

## 4. Screens

### 4.1 Global
- Header: "Bank Saathi" and the language switch **English | हिन्दी | Hinglish**. Switching changes every string and voice, and keeps the answers.
- Progress bar: **1 Tell us, 2 Questions, 3 Documents and form**. Hidden on home.
- Style: deep green `#0B5D3B`, white `#FFFFFF`, text `#1A1A1A`. Rounded cards, 16 px radius. Body text 20 px or more. Buttons 56 px or more. Contrast 4.5:1 or more.
- Every yes/no screen has large **Haan** and **Nahin** buttons, and a **Repeat** button.
- Icons on main actions (mic, camera, document, printer, phone, speaker).
- **Listen button (speaker icon)** on every answer block: the plain answer, the checklist and each walkthrough explanation. It reads that block aloud in the chosen language, in chunks of under 60 words. It costs nothing (device voice). Its limits: the voice quality is the phone's own, and a phone may have no Hindi voice. In that case the button is hidden and the screen text carries the content.
- Under every Hindi or Hinglish answer: "Hindi wording is being improved. English is the reference." The English line is shown beside the Hindi line for every answer (§11).
- Privacy line on home and result: "Never share your PIN, OTP or password here." Also on home: the speech-service line in §15.

### 4.2 Home
- Headline: "Banking help, in your own words."
- Large mic button.
- Buttons: **Ask by voice**, **Select a photo of a blank form**, **I have a form code** (for example "V" or "I-A").
- Three cards: **Claim as a nominee**, **Settle a joint account**, **Claim as a legal heir (no nominee)**.
- "I'd rather type" link.

### 4.3 Listening, confirm, question
Question screens show a small picture where one exists. "Go back", "Hear question" and "Start again" appear on every question.

### 4.4 Form ID screen
- Input: form code (typed or spoken) or photo (camera or file).
- Only blank annex forms may be photographed. The app never asks for photos of personal documents (Aadhaar, PAN, passbook, ID) or of filled-in forms.
- Before a photo is selected, a full-screen warning, spoken and shown: "Select only a photo of a blank form. Do not select a form with your details filled in. Do not select a photo of your Aadhaar, PAN, passbook or any ID." The user taps **Haan** to continue.
- JPG or PNG, up to 8 MB. Resized on the device. Nothing is uploaded to a server.

### 4.5 "Get ready" screen
Before the walkthrough: the checklist for the situation (§10), with reasons, and a note that the form is filled by hand at the branch. Buttons: **Haan, I have these**, **Repeat**, **Go back**.

### 4.6 Walkthrough screen
- The annex page image with a highlight box around the current field. Boxes are placed by hand (§13.4). **F1 and F2 only.** For F3 to F5 the walkthrough shows the field label and explanation with no highlight box.
- The field label, the location phrase ("upar, daayi taraf") and the explanation line. Spoken and shown.
- Buttons: **Haan** (next field), **Repeat**, **Go back**, **Ask at branch**, **Stop**.
- Progress: "Field 3 of 12."
- First-screen banner: "Yeh form branch mein haath se bharna hai. Yahan kuch bhi type nahi karna hai." (This form is filled by hand at the branch. Nothing is typed here.)
- Unverified fields or notes that need confirmation show: "Yeh branch se confirm karein."

### 4.7 Result
- Plain answer, timeline lines (§10.4), checklist with reasons and source tags, the one "some banks also ask" line, source line with the verified date, status band.
- Buttons: **Listen**, **Walk me through the form**, **Print summary**, **Repeat**, **Talk to a person** (mock), **Start again**.

### 4.8 Branch summary screen
Printable one-page summary (§14).

### 4.9 Hand-off, end, admin
- The hand-off is a mock. It shows a summary card and does not contact anyone.
- The end screen asks "Did your visit work?" and the optional outcome questions (§16.1).
- The admin page shows unmatched topic terms and unrecognised photos (§16).

---

## 5. Voice flow

### 5.1 Situation flow and delivery
1. Home. Nothing spoken.
2. Tap mic. Greeting ("Namaste. Aapko kis cheez mein madad chahiye?"). Live transcript.
3. Match to a situation (§8). Read back the match and confirm yes or no.
4. Questions (§9).
5. Result (§10). **Spoken delivery:** first the plain answer. Then offer: "[n] cheezein laayiye. Sunna chahenge?" (number spelled out). If the user says yes, speak **one checklist item per turn** (about 25 words, with its reason) with **Haan**, **Repeat**, **Go back** and **Stop**. The screen shows the full list at the same time.
6. Actions: walk through the form, print summary, talk to a person.
7. End: "Did your visit work?"

**Hard limit:** no spoken turn is longer than 60 words. A longer block is split into turns.

### 5.2 Walkthrough loop
1. Intro: "Yeh [form name] hai. Main ek-ek field batata hoon. Har field ke baad 'haan' boliye. Yeh form branch mein haath se bharna hai."
2. For each field: highlight (F1 and F2 only), speak the label and location, speak the explanation, wait for **Haan**. "Haan," "ji," "ho gaya" or "next" all mean next. "Repeat" or "dobara" repeats. "Go back" or "pichhla" returns, keeping earlier positions. "Madad" or "help" opens **Ask at branch**.
3. Fields marked "Bank office use only" are spoken as "Yeh bank ke liye hai. Aapko ise nahi bharna." and skipped after confirmation.
4. End: "Form ki sab fields ho gayi. Ab branch mein yeh form aur documents dikhayein." Show **Print summary**.

The walkthrough explains each field. It never fills in values, never asks for them, and never stores them.

### 5.3 Yes/no words
- Yes: haan, ha, yes, ji, theek hai, sahi, ho gaya, next, हाँ, ठीक है, हो गया
- No: nahi, nahin, no, galat, नहीं, गलत
- Not sure: pata nahi, not sure, पता नहीं

---


# PART B. Rules, questions, results and forms

Everything in Part B was read against the full RBI text on **29 Nov 2026** (verification log, §20).

## 6. Source

**Source:** Reserve Bank of India (Commercial Banks – Responsible Business Conduct) Directions, 2025. RBI/DOR/2025-26/170, DOR.MCS.REC.No.89/01-01-032/2025-26, 28 Nov 2025, updated as on 1 Oct 2026. Chapter VII, section E, "Settlement of Claims in respect of Deceased Customers of Banks". The claims section applies from 1 April 2026. It does not apply to PPF or SCSS accounts [RBI 282].

This replaces the earlier source in the first PRD (RBI/2025-26/82, 26 Sept 2025). Do not carry its paragraph numbers into the KB.

## 7. Plain-language terms

- **Nominee:** the person the account holder named to receive the money after death. A registered nominee is shown on the passbook, statement or FD receipt as "Nomination Registered" [RBI 277]. An older passbook may not show it, so a missing line does not prove there is no nominee.
- **Survivorship clause:** in a joint account, the surviving holder receives the money ("either or survivor").
- **Legal heir:** a person who inherits under the law.
- **Legal heir certificate:** a document from a competent authority naming the legal heirs.
- **Succession certificate, probate, letter of administration:** court documents about who inherits. Probate confirms a will. A letter of administration lets someone deal with the estate.
- **Indemnity bond:** a promise that protects the bank if another heir claims later.
- **Surety:** a person who vouches for the claimants.
- **No-objection letter (disclaimer):** a signed letter from other legal heirs who do not object to the claim.
- **OVD (officially valid document):** proof of identity and address. The RBI form lists: passport, driving licence, proof of possession of Aadhaar number, Voter ID, NREGA job card signed by a State Government officer, or National Population Register letter with name and address [Form].
- **Threshold:** **₹15 lakh, or a higher limit the bank fixes** [RBI 283(3)]. The app never assumes a limit above ₹15 lakh.
- **Will (vasiyat), dispute:** a will is a written instruction about who gets the property. A dispute is a disagreement between people claiming the money.

## 8. Routing the first sentence

### 8.1 Order of checks
Check in this order and stop at the first match. Match whole words and phrases, ignoring case and punctuation. Keep Devanagari.

1. **Decline words:** balance, transaction, statement, password, PIN, OTP (also बैलेंस, पासवर्ड, पिन, ओटीपी) → grey Decline (§11).
1a. **Out-of-scope words:** locker, safe deposit, missing, laapata, NRI, abroad, videsh, foreign (also लॉकर, लापता, विदेश) → red hand-off: "This case needs a person. Please ask the branch."
2. **Legal heir (S3):** "no nominee", "nominee nahi", "bina nominee", "legal heir", "vaaris", "warish", "कानूनी वारिस", "वारिस".
3. **Joint (S2):** "joint", "survivor", "संयुक्त", "जॉइंट".
4. **Nominee (S1):** "nominee", "claim", "mrityu", "pati", "patni", "नॉमिनी", "क्लेम", "मृत्यु", "पति". This is also the default entry for any death-related request.
5. No match → amber "I don't know" (§11). Log topic terms only (§16.2).

The router only picks the **entry point and the confirm line** ("You want help with… Yes or No"). The questions in §9 decide the real path. A legal-heir match still passes through Q-N, because a person may say "legal heir" while a nominee exists.

Examples:
- "mere paas koi nominee nahi hai, main legal heir hoon" matches rule 2 first (S3). The old order sent it to the nominee pack. That was a bug.
- "mere pati ka FD claim karna hai, main nominee hoon" reaches rule 4 (S1).
- "joint account mein survivor hoon" matches rule 3 (S2).

Each situation is a JSON file in `knowledge/packs/`. A file `knowledge/packs/_order.json` holds the order `["legal_heir_claim", "joint_account", "nominee_claim"]`. A new keyword or pack needs a file change, not a code change.

| Pack | Keywords (Roman) | Keywords (Devanagari) |
|---|---|---|
| `legal_heir_claim` | no nominee, nominee nahi, bina nominee, legal heir, vaaris, warish | कानूनी वारिस, वारिस |
| `joint_account` | joint, survivor | संयुक्त, जॉइंट |
| `nominee_claim` | nominee, claim, mrityu, pati, patni | नॉमिनी, क्लेम, मृत्यु, पति |

### 8.2 Bank question
Ask: "Which bank is the account in?" Buttons: **SBI** | **Another bank**. It changes only the status label. It never changes the rule or the forms.
- Another bank → blue "Confirm at your branch".
- SBI → green Answer, because SBI's revised forms match the RBI annexes (§20 K-22). Keep a config flag `sbiGreen` (default true) so it can be switched to blue if SBI changes its forms.

## 9. Question flow

If the first sentence matched **Joint (S2)**, start at Q-J1. Otherwise start at Q-N.

**Q-N. "Was a nominee registered?"** Yes / No / Not sure
- Yes → Q-D.
- No → ask "Is it a joint account?" Yes → Q-J1. No → Q-S3a.
- Not sure → hint: "Look for 'Nomination Registered' on the passbook or FD receipt." A second "Not sure" → amber, and say what to ask at the branch.

**Q-J1. "Is this a joint account where the survivor is paid ('either or survivor')?"** Yes / No / Not sure
- Yes → Q-D.
- No, and no nominee → Q-S3a.
- No, but a nominee exists → amber. A nominee's right in a joint account arises only after **all** holders have died [RBI 285]. Say: "Confirm at your branch."
- Not sure → hint: "Check the account opening form or ask the branch." A second "Not sure" → amber.

**Q-D. "Is there a dispute about this money, or a court order?"** Yes / No
- Yes → red hand-off [RBI 284(2), 293; Annex V undertaking 5(ii)].
- No → result **R1**.

**Q-S3a. "Is there a dispute about this money, or a court order?"** Yes → red hand-off [RBI 293]. No → Q-S3b.

**Q-S3b. "Is there a will?"** Yes → red hand-off [RBI 291–292]. No → Q-S3c.

**Q-S3c. "Is the total amount, with interest, under ₹15 lakh?"** No → red hand-off [RBI 290]. Yes → result **R2**.
Prototype safety rule: hand over at ₹15 lakh or more, even if the bank's own limit is higher.

**A will does not change the nominee route (S1, S2).** The nominee or survivor receives the money as trustee of the legal heirs, and the bank cannot demand probate or a succession certificate [RBI 284(3), 286]. The first PRD handed over on a will here. That was stricter than the RBI text, and is removed. A will hands over only on the no-nominee route (Q-S3b).

## 10. Results

### 10.1 R1. Nominee or survivor (S1, S2)

**Plain answer (under 60 words):** "You can claim without a court paper. Bring the signed claim form, the death certificate, and your ID with address proof. The bank should not ask for a succession certificate, probate or an indemnity bond."

**Hinglish draft (not native-reviewed):** "Aap bina court ke kaagaz ke claim kar sakte hain. Signed claim form, death certificate, aur apna ID aur address proof laayiye. Bank aapse succession certificate, probate ya indemnity bond nahi maang sakta."

**Rule:** [RBI 284–286] The bank pays the nominee or survivor on these three documents and "shall not insist" on a succession certificate, letter of administration, probate, or any bond of indemnity or surety, **whatever the amount.**

**Checklist (3 items, so "[n]" = three):**

| Item | Reason | Tag |
|---|---|---|
| Claim form, Annex V, signed by the nominee or survivor | It is your request to the bank | [RBI][Form] |
| Death certificate (show the original; a copy is enclosed with the form) | Proof of the death | [RBI][Form] |
| OVD of the claimant, for identity and address | So the bank can verify you | [RBI][Form] |

**After the checklist, one line, tagged [Common] and [Check at branch]. It is not counted in "[n] cheezein":** "Some banks also ask for photographs, a PAN card or the passbook. Ask your branch before you go." These items are not in the RBI text and are not verified. The first PRD listed them as checklist items. That is removed.

**If the branch asks for more than the three items:** if the branch asks for a succession certificate, probate or an indemnity bond on this route, say: "RBI's rule says the bank should not ask for this when you are the nominee or survivor. Ask the branch to give the request in writing." [RBI 284–286]

**If the claimant cannot sign:** a thumb impression is allowed in the presence of a witness known to the bank [Form, Annex V note]. The form asks for the witness's name, address and signature. Whether the witness must be unrelated to the claimant is **not** settled → [Check at branch].

Form: **F1** (Annex V).

### 10.2 R2. Legal heir, no nominee, under ₹15 lakh (S3)

Conditions for this simpler route [RBI 287]: the total payable with interest is below the threshold; no nomination (or a joint account without a nominee or survivorship clause); no will; no contesting claim; no court order.

**Plain answer (under 60 words):** "Because the amount is small and there is no will or dispute, the bank follows a simpler route. Bring a claim form, the death certificate, your ID, a bond of indemnity, a no-objection letter from other heirs if any, and a legal heir certificate or a declaration by an independent person."

**Hinglish draft (not native-reviewed):** "Rakam chhoti hai aur koi will ya vivaad nahi hai, isliye bank aasaan raasta apnata hai. Claim form, death certificate, aapka ID, indemnity bond, doosre vaaris ka no-objection letter (agar hai), aur legal heir certificate ya kisi doosre vyakti ka declaration laayiye."

**Checklist [RBI 288] (6 items):**

| Item | Reason | Tag |
|---|---|---|
| Claim form, Annex VI, signed by the claimants (not by those who sign a no-objection letter) | It is your request to the bank | [RBI][Form] |
| Death certificate | Proof of the death | [RBI][Form] |
| OVD of the claimant | So the bank can verify you | [RBI][Form] |
| Bond of indemnity, Annex VII, signed by the claimants | It protects the bank if another heir claims later | [RBI][Form] |
| Letter of no objection, Annex VIII, from each legal heir who is not claiming, if any | Other heirs say they do not object | [RBI][Form] |
| **Either** a legal heir certificate from a competent authority, **or** a declaration, Annex IX, by an independent person who knows the family, is not part of the claim, and is acceptable to the bank | Confirms who the legal heirs are | [RBI][Form] |

- **No surety from a third party** is needed up to the threshold [RBI 289].
- **The indemnity bond is a plain [RBI] item on this route** [RBI 288]. It is no longer "Check at branch". It is not asked on the nominee route.
- **Stamping:** Annexes VII, VIII and IX say "to be duly stamped as per the Stamp Act applicable to the State" [Form]. Whether the no-objection letter must also be notarised is not settled → [Check at branch].
- **Succession certificate:** not required by the RBI text on this route below the threshold [RBI 288–289]. Do not say what "many banks" do. If the user asks, say: "RBI's list for this route does not include one. If the branch asks for it, ask for the request in writing."
- The **same "some banks also ask" line** as R1 is shown after the checklist.
- The declaration, Annex IX, is a sworn affidavit before a notary, judge or magistrate **only above the threshold** [RBI 290(ii)]. That case is handed over.

Forms: **F2** (Annex VI), **F3** (Annex VII), **F4** (Annex VIII, from non-claiming heirs), **F5** (Annex IX, if the declaration route is used).

### 10.3 Hand-off to a person (red)

The hand-off is a mock. It shows a summary card (situation, bank, answers, reason, time) and no names or numbers.

| Case | Why | Rule |
|---|---|---|
| Dispute or contesting claim, or a court order | The bank needs probate, a letter of administration, a succession certificate or a court order. A restraining order stops the claim while it is in force. | [RBI 293] |
| A will, on the no-nominee route | The bank settles on probate or a letter of administration, or may act on an undisputed will it is satisfied about | [RBI 291–292] |
| ₹15 lakh or more | Succession certificate, or a legal heir certificate or sworn affidavit; the bank may also ask for third-party sureties | [RBI 290] |
| Two failures in a row, or "Talk to a person" | The app is not understanding | n/a |

**Not a hand-off:** a joint account without a survivorship clause but with a nominee is **amber**, "Confirm at your branch", because a nominee's right in a joint account arises only after all holders die [RBI 285].

### 10.4 Timeline and acknowledgment (show on both results)

- "Once the bank has all your documents, it must settle the claim within **15 days**." [RBI 319: 15 calendar days from receipt of all required documents]. The clock start is no longer "Check at branch".
- "You can lodge the claim at **any branch**, and the bank must give you an **acknowledgment**. If all your documents are in, it must also give you a **confirmation**. If something is missing, it must tell you **what is missing** when it acknowledges the claim, and give the confirmation once you submit the rest." [RBI 317]
- Optional line: "If the bank is late for its own reasons, RBI requires it to pay interest on the amount for the delay." [RBI 321: not less than Bank Rate + 4% a year, counted from the date all documents were received]
- Banks must keep the standard forms and the list of required documents at all branches **and on their websites** [RBI 316]. Some banks also take claims online [RBI 318].
- Deposit closed early because of the death: RBI requires banks to allow premature closing of a term deposit without a penalty [RBI 296]. For a joint term deposit, the survivor and the legal heirs of the deceased holder must normally consent, unless the holders gave a specific joint mandate earlier [RBI 297]. Show only when the user mentions an FD.

**Footer on every result:** "Rules checked against the RBI Directions on 29 Nov 2026. Confirm at your branch." No paragraph numbers.

**Checklist display:** each item has its name, a reason, a source tag, and a tick box. Do not invent reasons.

## 11. How the assistant behaves, and statuses

- **Answer only from Part B.** No general advice, no guesses, no rules from memory.
- **Say "I don't know" plainly** when nothing matches, and say what to ask at the branch.
- **Show the source tag and the verified date** with every answer. Verified date: **29 Nov 2026**.
- **Keep each spoken turn under 60 words** and follow the delivery rule in §5.1.
- **Speak simply.** Use "aap". Explain a banking term the first time it is needed.
- **Reply in the language the user chose**, even if they speak a mix.
- **Never ask for** account numbers, OTPs, PINs, passwords, names, phone numbers, or photos of personal documents or filled-in forms. A photo of a **blank** form is the only photo the app accepts.
- **Never give legal advice.** A dispute, a will on the no-nominee route, or a court order goes to a person.
- **Never show a paragraph number.**
- **When in doubt, hand over.** A wrong answer can cause the repeat visit this product exists to prevent.

### 11.1 Language status
English wording is checked against the RBI text. Hindi and Hinglish wording is a machine-drafted team draft and has **not** had a native-speaker review. Under every Hindi or Hinglish answer show: "Hindi wording is being improved. English is the reference." Show the English line beside the Hindi line for every answer.

### 11.2 Hindi and Hinglish writing rules
- Short fixed templates of 12 to 20 words. Plain words.
- Keep the terms people say in English: nominee, death certificate, claim form, ID proof, branch.
- Before release, play every spoken line through the phone's `hi-IN` voice and fix any garbled word.

### 11.3 Statuses

| Status | Colour | Used when |
|---|---|---|
| Answer | Green | A rule from this PRD, bank is SBI (`sbiGreen` on) |
| Point to source | Blue | A rule from this PRD, another bank (or SBI if `sbiGreen` is switched off). "Confirm at your branch." |
| I don't know | Amber | No match; unrecognised photo; "Not sure" twice; a joint account with a nominee but no survivorship; topic not in this PRD |
| Decline | Grey | Balance, transaction, statement, PIN, OTP, password, typed legal advice |
| Hand to a person | Red | Dispute, court order, will (no-nominee route), ₹15 lakh or more, two failures, "Talk to a person" |

Tier labels are not used in the app. Source tags replace them.

## 12. Items the app marks "Confirm at your branch"

The sources do not settle these. The app shows "Yeh branch se confirm karein", not a rule.

1. Whether the bank sets a limit above ₹15 lakh.
2. Whether a co-operative bank follows different rules. (No limit figure is stated.)
3. Whether the no-objection letter (Annex VIII) must also be notarised.
4. Whether the witness for a thumb impression must be unrelated to the claimant.
5. Whether the bank requires a PAN card (it is not in the OVD list on the form).
6. Whether the bank asks for a succession certificate on the no-nominee route.
7. Whether a joint account without survivorship, with a nominee, can be settled.
8. The [Common] items (photographs, PAN card, the deceased's Aadhaar or PAN, passbook): shown only as the single "some banks also ask" line.
9. Whether a bank's own claim format asks for anything beyond the RBI annex. SBI's revised forms do not (§20 K-22).

Removed from this list because the full RBI text settles them: the indemnity bond on the no-nominee route (required, §10.2), the 15-day clock (§10.4), and a will on the joint-account path (a will does not change the nominee or survivor route).

## 13. Forms: F1 to F5

### 13.1 Forms
The RBI Directions require banks to use these standard forms [RBI 315]. The walkthrough explains each field, never collects a value, and says "Yeh branch mein haath se bharna hai."

| Code | Form | Used in | Signed by |
|---|---|---|---|
| **F1** | **Annex V**, claim form, accounts with nominee or survivorship clause | R1 | Nominee or survivor |
| **F2** | **Annex VI**, claim form, accounts without nominee or survivorship clause | R2 | Claimants |
| **F3** | **Annex VII**, bond of indemnity (and surety above the threshold) | R2 | Claimants; sureties only above threshold |
| **F4** | **Annex VIII**, letter of disclaimer / no objection | R2, from non-claiming heirs | Each non-claiming legal heir |
| **F5** | **Annex IX**, declaration / affidavit on the legal heirs | R2 | An independent person |

Page images: F1 has 5 pages, F2 has 3, F3 has 2, F4 has 2, F5 has 2, at 110 dpi. The images come from the generic forms supplied for the project, which print the older labels (Annex I-A to I-E). If an image's wording or field order differs from the lists below, the walkthrough follows the image for the field label, and the KB notes the difference. Rule text always comes from Part B.

### 13.2 Labels to match
Banks print the same forms under other labels. The code input and the photo reader must match all of these, and the title words:
- F1 = Annex V = Annex I-A = Annex 1 = Annexure-I-A
- F2 = Annex VI = Annex I-B = Annex 2
- F3 = Annex VII = Annex I-C
- F4 = Annex VIII = Annex I-D
- F5 = Annex IX = Annex I-E

Labels seen on bank copies: ICICI "Annex 1", ESAF "Annex V", IOB and Central Bank "Annex I-A", Canara "Form 1100" and "NF 1158". **SBI** now publishes the standard forms as "Annex I-A" to "Annex I-E" (revised set, §20 K-22). **Older SBI forms** use a different set: "Application Form for Settlement of Claim of Deceased Constituents" with **Annexure A** = letter of disclaimer, **B** = affidavit, **C** = letter of indemnity, **D** = opinion report on the surety, **E, F, G** = locker and safe custody. **Caution: that "Annexure A" is not the nominee claim form.** Other banks print "Annex I-A" for the nominee claim form (F1). So a bare "Annexure A", "B", "C" or "D" must never be matched by code alone. Match it by title words: "Letter of Disclaimer" → F4, "Affidavit" → F5, "Letter of Indemnity" → F3, "Opinion Report on Surety" → say it is not covered. When the title is "Application Form for Settlement of Claim of Deceased Constituents", say: "Yeh SBI ka purana form lagta hai. SBI ab standard form (Annex I-A se I-E) deta hai. Branch se poochhiye kaun sa form chalega." Some banks use their own form numbers, so match on the **title words** as well as the code. If nothing matches, say so, offer the five forms to choose from, or hand over.

### 13.3 Photos
- Recognised form code or title: "Yeh [form name] hai." Confirm with **Haan**, then start the walkthrough.
- Unrecognised: "Mujhe yeh form pehchaanne mein dikkat ho rahi hai." Offer the five forms to choose from, or **Talk to a person**. Log it.
- Filled form (values visible): "Yeh form bhara hua lag raha hai. Kripya khali form ki photo dijiye." Nothing is stored or shown.
- Only blank annex forms are accepted. Photos of personal documents are never requested.

### 13.4 Highlight boxes (manual)
Boxes are placed by hand. Automatic detection does not reliably find field positions on these forms. For each page, read the position of each field from the rendered image and write normalised coordinates (`x, y, w, h`, 0 to 1) into the form JSON. Check each box in the walkthrough. **Scope:** F1 and F2 only. F3 to F5 use field labels and explanations only.

The app presents boxes as illustrative. Each form's note says: "Yeh sirf samjhane ke liye hai. Bank ka form hi sahi hai." (This is for explanation only. The bank's own form is the one that counts.)

### 13.5 Field lists
Each field is explained in the walkthrough. Values are filled by hand at the branch. "(Delete whichever is not applicable)" on the forms means: cross out the option that does not apply.

- **F1 (Annex V):** branch manager and bank; date. Claim as nominee, survivor, or guardian of a minor. Name of the deceased. **Section 2, about the deceased:** date and place of death; death certificate number, date and issuing authority (original shown for verification); age at death; marital status; address. **Section 3, what is claimed:** deposit accounts (type, number, amount, maturity date for a term deposit, total); locker number; safe custody receipt. **Section 4, the nominee:** name and address, mobile, email, bank name, account type, number and IFSC; minor nominee and guardian. **Section 5, undertakings:** hold the money as trustee for the rightful heirs; the accounts are not in dispute and no court order stops the claim; the bank may deduct the deceased's dues. **Section 6, documents attached:** death certificate; OVD. **Section 7:** statement that the facts are true. **Section 8:** name and signature or thumb impression of each nominee; witness name, address and signature if a thumb impression. "For office use" is for the bank only.
- **F2 (Annex VI):** same opening as F1. **Section 2:** the same details of the deceased, plus **religion and the law of succession** that applies, and a **table of legal heirs** (name, address, age, relation, mobile and email, whether they sign a no-objection letter) and guardians of minor heirs. **Section 3:** accounts claimed. **Section 4.1, undertakings:** trustee; no dispute or court order; deduction of dues; indemnity. **Section 4.2:** choose one: no will, or a will that is not disputed. **Section 4.3:** choose the legal document relied on (will with or without probate, letter of administration, succession certificate, court decree, legal heir certificate, or declaration by an independent person). **Section 5:** the claimant's bank account for transfer; minor claimants. **Section 6:** documents attached (a tick list that includes the indemnity bond and the no-objection letter). **Section 7:** truth statement. **Section 8:** signatures or thumb impressions, with a witness if needed. A note says the bank may ask for a legal document if there is a dispute among heirs, and will keep the claim on hold if there are multiple claims, disputes, or a will produced by a third party until a court order or probate is produced. "For office use" is for the bank only.
- **F3 (Annex VII, bond of indemnity):** stamped as per the State Stamp Act. Names of the claimants; the sum and the deposit accounts; the promise to protect the bank; signatures of the claimants; surety signatures **only for claims above the threshold**.
- **F4 (Annex VIII, no objection):** stamped. The deceased's accounts; a statement that the signers have no interest and no objection; the names of those to be paid; a promise not to revoke; names, ages and signatures of the heirs who give up their rights.
- **F5 (Annex IX, declaration):** stamped. The declarant's name, parentage and address; the deceased's name, date and place of death, and that the deceased died without a will; how many years the declarant has known the family; the legal heirs (name, age, relationship); that the declarant is not related to the deceased or the heirs and has no claim; the bank and branch; signature.

Every field has a plain-language explanation, and each field is marked either "fill by hand" or "bank office use only."

### 13.6 Ask at branch
When the user taps **Ask at branch** or says "madad": "Is field ke baare mein branch se poochhiye." Show one sentence to ask. Offer **Print summary** and **Talk to a person** (mock). The position is kept.

### 13.7 Death certificate, will and court-order details
- **Death certificate:** explain the number, date and issuing authority as "the number printed on it," "the date printed on it," and "the office that issued it."
- **Will and court orders:** explain only the options the form lists (F2, sections 4.2 and 4.3). The app does not decide whether a will is valid or needed for the person.

## 14. Printable branch summary

Generated on screen when the user taps **Print summary**. Not stored.

Contents, in the chosen language with an English line for staff:
1. Header: "Bank Saathi: Branch summary" and the date.
2. Situation (S1, S2 or S3 title).
3. Bank: SBI or Another bank. Another bank: "Confirm at your branch."
4. Documents to bring: checklist with tick boxes, reasons and source tags.
5. The line "Some banks also ask for photographs, a PAN card or the passbook." (not ticked, not counted).
6. Forms: code and title with the other labels in §13.2, and the note that the form is filled by hand at the branch.
7. What the bank must give: acknowledgment, confirmation or a list of what is missing, settlement within 15 days of all documents (§10.4).
8. Points to confirm at the branch (every item from §12 that applies).
9. Questions the user could not answer.
10. Sources and verification date.
11. Staff line: "Yeh customer Bank Saathi se yeh documents aur forms dekh kar aaye hain. Kripya madad kar dijiye." / "This customer used Bank Saathi to review the documents and forms listed."

No names, account numbers, PIN, OTP, photos, typed digits, or any values entered on a form. Print stylesheet: A4, black on white, buttons hidden.

---


# PART C. Failures, privacy, logs, tests, deliverables, open items

## 15. Failure handling and privacy

### 15.1 Failure handling

| Situation | What the app does |
|---|---|
| No speech, low confidence (below 0.5), 6 seconds of silence | "I couldn't hear that clearly. Please say it again, or type it." Not a failure. |
| No keyword match | Amber "I don't know." Failure. Buttons: Try again, I'd rather type, Talk to a person. |
| "No" at confirm | Failure. |
| Two failures in a row | Red hand-off. |
| Recognition unavailable | "Voice is not available here. Please type." Typed mode. |
| No voice for the language | Say so on screen, hide Listen buttons, offer the print summary. |
| OCR slow (over 20 seconds) or low confidence | "Photo padhne mein dikkat hai. Saaf photo lijiye, ya form code boliye." |
| Typed input has 6 or more digits | Blocked: "Please don't type account numbers, OTPs or PINs here." Not stored. |
| Balance, transaction, PIN, OTP, password | Grey Decline. |
| Typed legal-advice question | Grey Decline. |
| A typed dispute question | Declined (grey). A dispute **answered inside the question flow** goes to the red hand-off. |

### 15.2 Privacy
- Never ask for account numbers, OTPs, PINs, passwords, names, phone numbers, photographs of personal documents or filled-in forms, Aadhaar, PAN or passbook copies.
- Blank form photos only. The warning is mandatory before a photo is selected. Selected photos are processed on the device. "Upload" is not used for this step.
- OCR runs in the browser. No photo is sent to a server or stored.
- Unmatched speech is never stored as raw text. Only the fixed topic terms in §16.2 are kept, or the category "other."
- The walkthrough collects no values. Answers are yes/no or button taps.
- Speech recognition in Chrome may send audio to the browser's speech service, which may turn the user's voice into text. The app stores no audio. The user-facing privacy line reads: "Aapki awaaz browser ki speech service se shabd mein badli ja sakti hai. Yeh app awaaz save nahi karta." (Your voice may be turned into text by your browser's speech service. This app does not save your voice.) Do not say the app processes no audio at all.
- The admin page has no login in the prototype. Do not deploy it publicly without adding one.

## 16. Logging, outcome and admin

- Log to `data/logs.json`, one JSON object per line: random session id, language, situation, bank choice, drop-off step, result status, form code (if recognised), photo outcome, and unmatched topic terms (§16.2).
- Never log raw transcripts, names, photos, OCR text, field values, audio or typed text.
- `/admin`: unmatched topic terms and unrecognised photos, with count and first-seen date, and a Verified toggle that updates only the log record. Prototype only, no login.

### 16.1 Visit outcome (end screen)
The end screen ("Did your visit work?") is optional and anonymous. Each answer is logged as a category only. No free text.
- **Visit completed:** yes / no / not yet.
- **If not completed, reason:** missing document / unclear form / bank said another visit needed / other / not sure.
- **Another visit needed:** yes / no.
- **Walkthrough useful:** yes / no / did not use it.

The log separates visits that failed because of missing documents from visits that failed for another reason, so paperwork-related repeat visits can be counted.

### 16.2 Coverage-gap logging
- For an unmatched request, the app checks the words against a fixed list of topic words, in Roman and Devanagari script. The list covers banking and everyday life terms such as ghar, address, loan, passbook, FD, cheque, insurance and pension. The list is kept in the KB.
- The app logs up to three matched topic words. If none match, it logs the category "other."
- Names, numbers and free text are never logged. The raw transcript is never stored.
- Adding a term means adding it to the KB list, not storing new text. A person reviews the list and decides what to add. Nothing updates automatically.

### 16.3 Wording feedback (stretch)
- An **"I didn't understand"** button on each answer block. A tap logs only the line id, the language, and the category "unclear." A "Repeat" or "Go back" on the same line also counts.
- A person reviews this weekly. Changed wording goes live only after that person signs off.
- **Rule text (documents, thresholds, routes, hand-offs) is never changed by this loop.** Only the phrasing layer can change.
- The browser's speech engine is not ours and does not learn from this loop.
- If it is not built by the deadline, the deck says "planned". It never says "live".

---

## 17. Acceptance tests

**Start and routing**
1. `docker compose up` starts with no `.env` and no keys. `http://localhost:3000` shows home.
2. Say "mere pati ka FD claim karna hai, main nominee hoon." The nominee situation is matched and confirmed. Q-N is asked.
3. Say "joint account mein survivor hoon." The joint situation is matched. The flow starts at Q-J1.
4. Say "mere paas koi nominee nahi hai, main legal heir hoon." The **legal heir** situation is matched, not nominee. Q-N is still asked.
5. Say "mera ghar kahan hai." Amber "I don't know." The log holds only topic terms or "other." No raw transcript is stored.
6. Say "mera balance batao." Grey Decline.

**Question flow and results**
7. Nominee path: Q-N Yes, Q-D No. R1 with three items. The spoken answer is under 60 words, then "teen cheezein laayiye. Sunna chahenge?"
8. Nominee and joint paths **never ask about a will**. A nominee claim with a will in the family still reaches R1.
9. Q-D Yes. Red hand-off with a summary card.
10. Joint path: Q-J1 Yes, Q-D No. R1. Q-J1 No with no nominee goes to Q-S3a. Q-J1 No with a nominee gives amber and "Confirm at your branch."
11. Q-N No, then "Is it a joint account?" Yes goes to Q-J1. No goes to Q-S3a.
12. Q-N "Not sure" twice. Amber with what to ask at the branch.
13. Legal heir path: no dispute, no will, under ₹15 lakh. R2 with six items. The indemnity bond is tagged [RBI], not "Check at branch." There is no "many banks ask for a succession certificate" line.
14. Legal heir path: a dispute, a will, or ₹15 lakh or more. Each gives a red hand-off, in that order of questions.
15. SBI gives green (config flag `sbiGreen`, default true). Another bank gives blue and "Confirm at your branch."
16. The "some banks also ask" line appears after the checklist on R1 and R2. It has no tick box and is not in the spoken count.
17. Both results show the 15-day line and the any-branch and acknowledgment line. The 15-day line has no "check at branch" note.

**Voice and language**
18. No spoken turn is over 60 words. After the plain answer, checklist items are spoken one per turn with Haan, Repeat, Go back and Stop.
19. Under Hindi and Hinglish answers, the line "Hindi wording is being improved. English is the reference." and the English line are visible.
20. A Listen button reads each answer block. With no voice for the language, the buttons are hidden and the screen text carries the content.
21. Type "9876543210." Blocked and not logged.
22. Silence for 6 seconds. Retry message.
23. Android Chrome: the core flow and walkthrough work by voice, with tap as backup.

**Forms and walkthrough**
24. The codes "V", "Annex V", "Annex I-A", "Annex 1" each open F1. "VI", "I-B", "Annex 2" open F2. "VII" and "I-C" open F3. "VIII" and "I-D" open F4. "IX" and "I-E" open F5.
25. Each of the five forms can be selected by code or photo, and its walkthrough begins with the correct form name.
26. Walkthrough: say "haan" through three fields, "repeat" once, "go back" once. Order is correct. No values are stored.
27. A bank-office field is skipped with the spoken explanation. Each field is marked "fill by hand" or "bank office use only."
28. Death-certificate fields are explained without asking for any entry.
29. Haan, Repeat, Go back and Ask at branch work at the first field, a middle field and the last field of each of the five forms.
30. Every field in F1 to F5 has a plain-language explanation.
31. Walkthrough on every form: no value is requested, typed, stored or logged.
32. F1 and F2 show the highlight box. F3 to F5 show labels and explanations with no highlight box.
33. Photo of a blank form: warning first, then matched after Haan. Walkthrough starts. A blank-form photo of each annex matches the correct form.
34. Photo of an unrecognised form: "unrecognised" message and the five forms to choose from. Nothing stored.
35. Photo of a filled form: warning. Nothing displayed or stored.
36. Language switch mid-walkthrough: screen and voice change, and the position is kept.

**Print, logs, privacy**
37. Printed summary: documents, form codes with their other labels, the acknowledgment and 15-day lines, "Check at branch" items, sources, date and staff line. No names or digits.
38. End screen: an outcome answer is logged as categories only (§16.1). The log has no name, no free text and no audio.
39. No paragraph number appears anywhere in the UI, print summary, result or spoken line.
40. The privacy and speech-service line from §15.2 appears on the home screen.
41b. Typing or photographing "Annexure A" alone does not open F1. A photo titled "Letter of Disclaimer" opens F4. "Opinion Report on Surety" says it is not covered. A photo titled "Application Form for Settlement of Claim of Deceased Constituents" gives the older-SBI-form message in §13.2.
41c. "mere pita ka locker hai", "NRI hoon" or "woh laapata hain" each give a red hand-off with no questions.
41. (Stretch) Tapping "I didn't understand" logs only the line id, the language and "unclear."

---

## 18. Deliverables
- Code runs with `docker compose up`.
- `Dockerfile`, `docker-compose.yml`, `.env.example`, README (run command; Android Chrome for voice; localhost or HTTPS note; how to add a situation pack or a form; the `sbiGreen` flag).
- `knowledge/packs/*.json` with `_order.json`, `knowledge/forms/F1.json` to `F5.json`, `knowledge/documents.json`, `knowledge/bank_saathi_kb.json` (with internal paragraph numbers, from the verification log in §20).
- `forms/` page images for F1 to F5.
- `tessdata/` for `eng` and `hin`.
- `data/` created at runtime. Real logs are not committed.
- A public GitHub repo, with this PRD and the Context file in `docs/`.

---

## 19. Open items for the team

- **O1. SBI's claim forms. Closed (29 Nov).** SBI's "Revised Deceased Claim Forms for Deposits and Safe Deposit Lockers" (from sbi.bank.in; file name dated 18 Dec 2025) were compared with RBI Annex V to IX. They are the same forms (Annex I-A to I-E): the same documents, undertakings and footnotes, and "sureties are waived" at ₹15,00,000 in the office-use section. SBI therefore shows green. Re-check if SBI republishes its forms. A different, older SBI form was seen earlier (it printed ₹5,00,000 and asked for a notarised disclaimer). Treat it as superseded and do not state its extras. The "Unclaimed Deposits / Inoperative Accounts" form is a different process.
- **O2. Bank labels (Parth).** Add the label synonyms in §13.2 to the code input and the photo reader, and match on title words.
- **O3. Dates (Parth).** Update the verified date in §11 and the footer whenever K-01 to K-20 are re-read.
- **O4. Hindi and Hinglish text (team).** A team draft with no native review yet. It ships with the language-status label (§11.1). Closing it: the user-testing scenario cards add "Was any word unclear?", and the first native reader fixes the lines. The team can run a back-translation check (Hindi to English, compared with the source), which is a sanity check only.
- **O5. Wording feedback loop (§16.3).** Stretch. Describe it in the deck as planned, with human sign-off, until it is built.
- **O6. Knowledge base rebuild (Parth).** Rebuild the paragraph references in the KB from §20. Remove the old numbers from RBI/2025-26/82.
- **O7. Highlight boxes (Parth).** Placed by hand for F1 and F2 only.
- **O8. [Common] items (team).** Not in the RBI text and not verified. They stay out of every checklist. If the team checks five bank sites later, an item may be shown as "most banks also ask", with the page and date logged.

---

## 20. Verification log

All entries were read in the full RBI text on 29 Nov 2026.

| ID | What the app states | Paragraph or annex | Status |
|---|---|---|---|
| K-01 | "Nomination Registered" is shown on passbook, statement, TDR | 277 | Verified |
| K-02 | Claims section applies from 1 April 2026; not for PPF, SCSS | 282 | Verified |
| K-03 | Threshold: ₹15 lakh or a higher limit fixed by the bank | 283(3) | Verified |
| K-04 | Nominee or survivor route; valid discharge; no court order; trustee | 284 | Verified |
| K-05 | Joint account: nominee's right arises after all holders die | 285 | Verified |
| K-06 | Nominee route: three documents; no succession certificate, probate, letter of administration, or bond, whatever the amount | 286 | Verified |
| K-07 | No-nominee simplified route: four conditions | 287 | Verified |
| K-08 | No-nominee route: six documents | 288 | Verified |
| K-09 | No third-party surety up to the threshold | 289 | Verified |
| K-10 | Above threshold: succession certificate, or legal heir certificate or sworn affidavit; third-party surety possible | 290 | Verified |
| K-11 | Will: probate or letter of administration; bank may act on an undisputed will | 291–292 | Verified |
| K-12 | Dispute or court order: court document needed; restraining order stops the claim | 293 | Verified |
| K-13 | Premature closing of term deposit on death, no penalty | 296–297 | Verified |
| K-14 | Standard forms Annex V to XII | 315 | Verified |
| K-15 | Forms and document list at branches and on websites | 316 | Verified |
| K-16 | Lodge at any branch; acknowledgment; confirmation or pending list | 317 | Verified |
| K-17 | Online lodgement possible | 318 | Verified |
| K-18 | Settle within 15 calendar days of all documents | 319 | Verified |
| K-19 | Delay compensation, Bank Rate + 4% | 321 | Verified |
| K-20 | OVD list; thumb impression with a witness known to the bank; stamping on Annex VII, VIII, IX; Annex IX contents | Annex V to IX | Verified |
| K-21 | [Common] items: photos, PAN, deceased's Aadhaar or PAN, passbook, succession certificate asked in practice | Bank policies and commentary | **Not in RBI text. Not verified.** Shown only as the one "some banks also ask" line, outside the checklist. |
| K-22 | SBI's revised claim forms (Annex I-A to I-E, file dated 18 Dec 2025 in its name) match the RBI annexes: nominee form needs only the death certificate and OVD; no-nominee form adds the bond, disclaimer and declaration; I-D is stamped (no notary); I-E is sworn before a notary only above the threshold; office-use line waives sureties up to ₹15,00,000 | SBI forms PDF, 24 pages, read in full 29 Nov 2026 | Verified. Compared on documents, undertakings, footnotes and thresholds, not word for word. |

**Re-verify** whenever RBI issues an amendment, and at least monthly. A wrong entry here is a wrong answer in the product. If a rule is wrong, switch that entry off until it is rechecked.
