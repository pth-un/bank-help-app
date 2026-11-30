"use strict";
/* Bank Saathi client: one conversation, quick-reply buttons, optional hands-free voice mode.
   Plain JavaScript, no build step. Text from the server is always set with textContent. */

const $ = (id) => document.getElementById(id);
const S = {
  cfg: null, lang: localStorage.getItem("lang"), voiceMode: localStorage.getItem("voiceMode") === "on",
  modeChosen: localStorage.getItem("modeChosen") === "1",
  session: null, env: null, busy: false, listening: false, speaking: false, interim: "", idleHint: "",
  micDenied: false, micBroken: false, noSpeech: 0, warned: {}, audio: null,
  entry: null, bank: null, sttOverride: null, transcribing: false, awaitForm: false, ready: null,
};

/* ------------------------------------------------------------------ helpers */

function str(section, key, fmt) {
  const leaf = (S.cfg.strings[section] || {})[key] || {};
  let t = leaf[S.lang] || leaf.hinglish || leaf.en || key;
  if (fmt) for (const [k, v] of Object.entries(fmt)) t = t.replace(`{${k}}`, v);
  return t;
}
const ui = (k, fmt) => str("ui", k, fmt);
const msg = (k, fmt) => str("msg", k, fmt);
const label = (value) => ((S.cfg.strings.values[value] || {})[S.lang]) || value;

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") el.className = v;
    else if (k === "html") el.innerHTML = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
  if (!res.ok && res.status !== 503) throw new Error(path + " " + res.status);
  return res.json();
}

const ICON_SPEAKER = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5 6 9H3v6h3l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg>';

/* ------------------------------------------------------------------ conversation */

/* A short message scrolls to the bottom. A tall one (the result) scrolls to its top, so the opening sentence is what you see. */
function scrollToNew(node) {
  requestAnimationFrame(() => {
    const c = $("chat");
    S.tallLast = !!(node && node.offsetHeight > c.clientHeight * 0.7);
    if (S.tallLast) node.scrollIntoView({ block: "start", behavior: "smooth" });
    else c.scrollTop = c.scrollHeight;
  });
}

/* PRD 3.3: if the device has no voice for the language, say so once and hide every Listen button. The screen text carries the content. */
function voiceAvailable() {
  if (!window.speechSynthesis) return false;
  const vs = speechSynthesis.getVoices();
  if (!vs.length) return true; // the list can load late: assume yes until it says otherwise
  const want = S.lang === "en" ? ["en"] : ["hi"];
  return vs.some((v) => want.some((w) => v.lang.toLowerCase().startsWith(w)));
}

function hindiNote() {
  return S.lang === "en" ? null : h("p", { class: "tiny hindi-note" }, ui("hindi_note"));
}

function addAssistant(contents, hearText, syncList) {
  const bubble = h("div", { class: "bubble" }, contents);
  if (hearText && voiceAvailable()) bubble.append(h("button", { class: "hear", type: "button", "aria-label": ui("listen"), title: ui("listen"), html: ICON_SPEAKER,
    onclick: () => { speakTurns(hearText, true).then(afterSpeak); } }));
  const node = h("div", { class: "msg assistant" }, bubble);
  const sync = syncList && !REDUCED ? makeSync(syncList) : null;
  node._reveal = revealify(bubble, sync);
  node._sync = sync && sync.words.length ? sync : null;
  $("chat").append(node);
  scrollToNew(node);
  return node;
}

/* Reply animation: the bubble unfolds, its parts rise in one after another, and the main sentence appears word by word. Returns how long that takes (ms). */
const REDUCED = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
function revealify(bubble, sync) {
  if (REDUCED) return 0;
  let t = 220, i = 0;
  for (const kid of Array.from(bubble.children)) {
    if (kid.classList.contains("hear")) continue;
    if (sync && (kid.classList.contains("say") || kid.classList.contains("hint")) && kid.childElementCount === 0 && wordifySynced(kid, sync)) {
      i++; continue;
    }
    if (kid.classList.contains("say") && kid.childElementCount === 0 && kid.textContent.length < 420) {
      const words = kid.textContent.split(/(\s+)/);
      const n = words.filter((w) => w.trim()).length || 1;
      const step = Math.min(45, 1100 / n);
      kid.replaceChildren(...words.map((w) => { if (!w.trim()) return document.createTextNode(w); const sp = document.createElement("span"); sp.className = "w"; sp.textContent = w; sp.style.animationDelay = (t += step) + "ms"; return sp; }));
      t += 120;
    } else { kid.classList.add("rv"); kid.style.animationDelay = t + "ms"; t += 140; }
    i++;
  }
  return Math.min(t, 2200);
}

/* Voice sync: when a reply is spoken, its words appear as the voice says them instead of on a timer.
   "full" is exactly the string the voice reads; each word remembers where it sits in that string. */
const speechText = (list) => (Array.isArray(list) ? list : [list]).filter(Boolean).map((t) => String(t).replace(/\s+/g, " ").trim()).join(" ");
function makeSync(list) { return { full: speechText(list), words: [], i: 0, cursor: 0 }; }
function wordifySynced(kid, sync) {
  const text = kid.textContent.replace(/\s+/g, " ").trim();
  const at = text ? sync.full.indexOf(text, sync.cursor) : -1;
  if (at < 0) return false;
  sync.cursor = at + text.length;
  let pos = at;
  kid.replaceChildren(...text.split(/(\s+)/).map((w) => {
    const start = pos; pos += w.length;
    if (!w.trim()) return document.createTextNode(w);
    const sp = document.createElement("span"); sp.className = "w pend"; sp.textContent = w;
    sync.words.push({ el: sp, start });
    return sp;
  }));
  return true;
}
function revealTo(sync, chars) {
  if (!sync) return;
  while (sync.i < sync.words.length && sync.words[sync.i].start <= chars + 3) {
    const el = sync.words[sync.i++].el;
    el.style.animationDelay = "0ms"; el.classList.remove("pend");
  }
}
const revealAll = (sync) => revealTo(sync, Infinity);

function addUser(text) {
  const node = h("div", { class: "msg user" }, h("div", { class: "bubble" }, text));
  $("chat").append(node);
  scrollToNew(node);
}

/* While the answer is being worked out, say what is happening. The lines move on every few seconds. */
function thinkingSteps() {
  const first = S.bank === "SBI" ? ui("think_sbi") : ui("think_other");
  return [first, ui("think_rules"), ui("think_docs"), ui("think_long")];
}

function addTyping() {
  const line = h("div", { class: "think" });
  const steps = thinkingSteps();
  line.textContent = steps[0];
  const node = h("div", { class: "msg assistant" },
    h("div", { class: "bubble typing", "aria-label": ui("status_thinking") },
      h("div", { class: "typing-top" }, h("img", { class: "typing-av", src: "/static/img/mark.png", alt: "" }), h("div", { class: "dots" }, h("span"), h("span"), h("span"))), line));
  let i = 0;
  node._timer = setInterval(() => { i = Math.min(i + 1, steps.length - 1); line.textContent = steps[i]; }, 2600);
  $("chat").append(node);
  scrollToNew(node);
  return node;
}

function stopTyping(node) {
  clearInterval(node._timer);
  node.classList.add("leave");
  return new Promise((r) => setTimeout(() => { node.remove(); r(); }, REDUCED ? 0 : 220));
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function statusPill(status) {
  return h("div", {}, h("span", { class: "status-pill " + status }, h("span", { class: "dot" }), ui("status_" + status)));
}

function tagChips(tags) { return h("div", { class: "chips" }, (tags || []).map((t) => h("span", { class: "chip-tag " + t.tag }, t.label))); }

function enLine(text) {
  return S.lang !== "en" && text ? h("p", { class: "en-line", lang: "en" }, text) : null;
}

function docRow(d) {
  return h("label", { class: "doc" },
    h("input", { type: "checkbox", "aria-label": d.name }),
    h("div", {}, h("div", { class: "name" }, d.name), enLine(d.name_en),
      d.detail ? h("div", { class: "detail" }, d.detail) : null,
      d.reason ? h("div", { class: "why" }, d.reason) : null, enLine(d.reason_en)));
}

function sourcesBlock(list, footer) {
  if (!list || !list.length) return null;
  return h("div", {},
    h("div", { class: "card-h" }, ui("sources_title")),
    h("ul", { class: "sources" }, list.map((x) => h("li", {}, h("a", { href: x.url, target: "_blank", rel: "noopener" }, x.title), x.ref ? ` · ${x.ref}` : ""))),
    footer ? h("p", { class: "banner" }, footer) : null);
}

function ruleLine(s) {
  return h("div", { class: "rules" }, h("div", {}, s.text), enLine(s.text_en), tagChips(s.tags));
}

/* A button that opens extra detail. Closed by default, so the first view is only what to bring. */
function viewMore(title, ...body) {
  return h("details", { class: "view" }, h("summary", {}, title), body);
}

function resultCard(env) {
  const r = env.result;
  const hasRules = r.timeline.length || r.statements.length;
  return h("div", {},
    h("div", { class: "card-h" }, `${ui("what_to_bring")}: ${ui("n_items", { n: r.required_count })}`),
    h("div", { class: "docs" }, r.documents.map(docRow)),
    r.also_ask ? h("div", { class: "also" }, h("div", {}, r.also_ask.text), enLine(r.also_ask.text_en)) : null,
    r.forms.length ? h("p", { class: "banner" }, `${ui("forms_title")}: ` + r.forms.map((f) => [f.annex].concat(f.also || []).join(" = ")).join("; ")) : null,
    hasRules ? viewMore(ui("view_rules"),
      r.timeline.map(ruleLine), r.statements.length ? h("div", { class: "card-h" }, ui("rules_heading")) : null, r.statements.map(ruleLine)) : null,
    viewMore(ui("view_sources"), sourcesBlock(r.sources, env.footer)),
    visitBlock());
}

function readingCard(rd) {
  return h("div", {},
    h("p", { class: "field-meta" }, `${rd.index} / ${rd.total}`),
    h("div", { class: "progress" }, h("span", { style: `width:${Math.round((rd.index / rd.total) * 100)}%` })),
    h("div", { class: "field-label" }, rd.name), h("p", { class: "field-explain" }, rd.reason));
}

function handoffCard(hd) {
  const m = hd.summary;
  if (!m) return null;
  return h("div", { class: "card" },
    h("div", { class: "card-h" }, ui("handoff_summary")),
    m.situation ? h("p", {}, `${ui("summary_situation")}: ${m.situation}`) : null,
    m.bank ? h("p", {}, `${ui("summary_bank")}: ${m.bank}`) : null,
    m.answers.length ? h("ul", { class: "sources" }, m.answers.map((x) => h("li", {}, `${x.question} ${x.answer}`))) : null,
    h("p", {}, m.reason), h("p", { class: "tiny" }, m.time));
}

function walkCard(w) {
  return h("div", {},
    h("p", { class: "field-meta" }, `${w.annex} · ${ui("field_of", { i: w.index, n: w.total })}`),
    h("div", { class: "progress" }, h("span", { style: `width:${Math.round((w.index / w.total) * 100)}%` })),
    h("div", { class: "field-label" }, w.label), enLine(w.label_en),
    w.bank_only ? h("div", { class: "note" }, ui("bank_part")) : h("p", { class: "field-explain" }, w.explain),
    w.bank_only ? null : enLine(w.explain_en),
    w.confirm ? h("div", { class: "note" }, ui("confirm_branch")) : null,
    w.index === 1 ? h("p", { class: "banner" }, ui("hand_banner")) : null,
    h("p", { class: "tiny" }, w.note));
}

/* Optional, anonymous: categories only. */
function visitBlock() {
  const body = h("div", {});
  const box = h("details", { class: "visit" }, h("summary", {}, ui("visit_title") + " · " + ui("visit_optional")), body);
  const done = () => body.replaceChildren(h("p", { class: "field-meta" }, ui("visit_done")));
  const post = (extra) => api("/api/outcome", { session: S.session, ...extra }).catch(() => {});
  const useful = (first) => {
    body.replaceChildren(h("p", { class: "field-meta" }, ui("walk_useful_q")),
      ...["yes", "no", "did_not_use"].map((k) => h("button", { class: "opt", type: "button", onclick: () => { post({ ...first, walkthrough_useful: k }); done(); } },
        k === "did_not_use" ? ui("did_not_use") : label(k))));
  };
  const another = (first) => {
    body.replaceChildren(h("p", { class: "field-meta" }, ui("another_visit_q")),
      ...["yes", "no"].map((k) => h("button", { class: "opt", type: "button", onclick: () => useful({ ...first, another_visit: k }) }, label(k))));
  };
  body.append(h("button", { class: "opt", type: "button", onclick: () => another({ worked: "yes" }) }, label("yes")),
    h("button", { class: "opt", type: "button", onclick: () => {
      body.replaceChildren(...["missing_document", "unclear_form", "bank_said_another_visit", "other", "not_sure"].map((k) =>
        h("button", { class: "opt", type: "button", onclick: () => another({ worked: "no", reason: k }) }, ui("reason_" + k))));
    } }, label("no")),
    h("button", { class: "opt", type: "button", onclick: () => another({ worked: "not_yet" }) }, ui("not_yet")));
  return box;
}

function renderEnv(env, syncList) {
  const parts = [];
  if (env.status) parts.push(statusPill(env.status));
  const walking = env.phase === "WALKTHROUGH" && env.walk;
  const reading = env.phase === "RESULT" && env.reading;
  if (env.say && !(walking && env.mode === "system") && !reading) parts.push(h("p", { class: "say" }, env.say), enLine(env.say_en));
  if (env.ask && env.ask.hint && env.ask.hint !== env.say) parts.push(h("div", { class: "hint" }, env.ask.hint));
  if (walking) parts.push(walkCard(env.walk));
  else if (env.result && env.phase === "RESULT" && !env.side) {
    if (reading) parts.push(readingCard(env.reading));
    else if (env.offer) parts.push(h("p", { class: "say" }, env.offer), enLine(env.offer_en));
    parts.push(resultCard(env));
  }
  if (env.handoff) parts.push(handoffCard(env.handoff));
  parts.push(hindiNote());
  return addAssistant(parts, env.turns && env.turns.length ? env.turns : (env.speak || env.say), syncList);
}

/* ------------------------------------------------------------------ quick replies */

function chip(text, fn, kind) {
  return h("button", { class: "qr " + (kind || ""), type: "button", onclick: () => fn(text) }, text);
}
/* A few main buttons, and the rest behind one "More" button, so the screen stays calm. */
function setChips(list, more) {
  const row = $("chips");
  row.replaceChildren(...list);
  if (more && more.length) {
    const toggle = h("button", { class: "qr quiet more", type: "button", "aria-expanded": "false",
      onclick: () => { toggle.remove(); row.append(...more); } }, ui("more"));
    row.append(toggle);
  }
  const chat = $("chat");
  requestAnimationFrame(() => { if (!S.tallLast) chat.scrollTop = chat.scrollHeight; });
}
const choose = (payload) => (text) => {
  if (payload.tap && payload.tap.slot === "entry") S.entry = payload.tap.value;
  if (payload.tap && payload.tap.slot === "bank") S.bank = payload.tap.value;
  S.ready = null; S.awaitForm = false;
  addUser(text); send(payload);
};

function situationChips() {
  return [S.cfg.situations.map((x) => chip(label(x.value), choose({ tap: { slot: "entry", value: x.value } })))
    .concat([chip(ui("photo_btn"), askPhoto, "quiet"), chip(ui("form_code_btn"), askFormCode, "quiet")]), []];
}

/* ---- photo of a blank form: warning first, then read on the phone with Tesseract.js. Nothing is uploaded or stored. */
function askPhoto() {
  addUser(ui("photo_btn"));
  const w = ui("photo_warning");
  addAssistant([h("p", { class: "say" }, w), enLine(msg_en("photo_warning")), hindiNote()], w);
  setChips([chip(label("yes"), () => { addUser(label("yes")); $("photo").value = ""; $("photo").click(); }, "primary"),
    chip(ui("back"), () => setChips(...situationChips()), "quiet")]);
  if (S.voiceMode) speak(w).then(afterSpeak);
}

let tessLoading = null;
function loadTesseract() {
  if (window.Tesseract) return Promise.resolve();
  tessLoading = tessLoading || new Promise((ok, bad) => {
    const s = document.createElement("script");
    s.src = "/static/vendor/tesseract/tesseract.min.js"; s.onload = ok; s.onerror = bad;
    document.head.append(s);
  });
  return tessLoading;
}

async function shrink(file) {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  bmp.close && bmp.close();
  return c;
}

async function readPhoto(file) {
  if (!file) return;
  if (!/^image\/(jpeg|png)$/.test(file.type) || file.size > 8 * 1024 * 1024) {
    addAssistant([h("p", { class: "say" }, msg("photo_big"))]); setChips(...situationChips()); return;
  }
  const note = addAssistant([h("p", { class: "say" }, ui("photo_reading"))]);
  setChips([]);
  let worker = null, text = "", conf = 0;
  try {
    const canvas = await shrink(file);
    await loadTesseract();
    const run = (async () => {
      worker = await Tesseract.createWorker(["eng", "hin"], 1, {
        workerPath: "/static/vendor/tesseract/worker.min.js", corePath: "/static/vendor/tesseract/",
        langPath: "/tessdata", gzip: false, workerBlobURL: false });
      const r = await worker.recognize(canvas);
      return r.data;
    })();
    const data = await Promise.race([run, new Promise((_, no) => setTimeout(() => no(new Error("slow")), 20000))]);
    text = data.text || ""; conf = data.confidence || 0;
  } catch (e) { text = ""; conf = 0; }   // too slow or failed: the server answers "please send a clearer photo"
  if (worker) { try { await worker.terminate(); } catch (e) { /* already gone */ } }
  note.remove();
  send({ action: "photo", text, confidence: conf });   // only the text is sent; the photo never leaves the phone
}
$("photo").addEventListener("change", (e) => readPhoto(e.target.files[0]));

function askFormCode() {
  S.awaitForm = true;
  addUser(ui("form_code_btn"));
  addAssistant([h("p", { class: "say" }, ui("form_code_prompt")), enLine(msg_en("form_code_prompt"))], ui("form_code_prompt"));
  setChips(formPickChips());
  $("typed").focus();
}
const msg_en = (k) => ((S.cfg.strings.ui[k] || {}).en);

function formPickChips() {
  return S.cfg.forms.map((f) => chip(`${f.annex}`, () => { addUser(f.annex); send({ action: "form_code", text: f.annex }); }));
}

/* PRD 4.5: before the walkthrough, the checklist and the note that the form is filled by hand. */
function getReady(env, formId) {
  S.ready = formId;
  const r = env.result;
  addAssistant([h("div", { class: "card-h" }, ui("get_ready_title")),
    h("ul", { class: "sources" }, r.documents.map((d) => h("li", {}, `${d.name}: ${d.reason}`))),
    h("p", { class: "banner" }, r.ready_note)], `${ui("get_ready_title")}. ${r.documents.map((d) => d.name).join(". ")}. ${r.ready_note}`);
  setChips([chip(ui("have_these"), choose({ action: "walk_start:" + formId }), "primary"),
    chip(ui("repeat"), () => getReady(env, formId)), chip(ui("back"), () => setChips(...chipsFor(env)), "quiet")]);
}

/* Returns [main buttons, buttons behind "More"]. */
function chipsFor(env) {
  const restart = chip(ui("restart"), startChat, "quiet");
  if (env.form_confirm) {
    return [[chip(label("yes"), choose({ action: "form_confirm" }), "primary")], [chip(ui("walk_another"), () => setChips(formPickChips()), "quiet"), restart]];
  }
  if (env.pick_forms) return [formPickChips(), [chip(ui("photo_btn"), askPhoto, "quiet"), chip(ui("talk_person"), choose({ action: "handoff" }), "quiet")]];
  if (env.phase === "WALKTHROUGH" && env.walk) {
    return [[chip(label("yes"), choose({ action: "walk_next" }), "primary"), chip(ui("repeat"), choose({ action: "walk_repeat" }))],
      [chip(ui("back"), choose({ action: "walk_back" })), chip(ui("stop"), choose({ action: "walk_stop" }), "quiet")]];
  }
  if (env.ask) {
    const main = env.ask.options.map((o) => chip(o.label, choose({ tap: { slot: env.ask.slot, value: o.value } }), ["yes", "SBI"].includes(o.value) ? "primary" : ""));
    main.push(chip(ui("hear_question"), () => speak(env.ask.question, true).then(afterSpeak), "quiet"));
    return [main, [chip(ui("back"), choose({ action: "back" }), "quiet"), restart]];
  }
  if (env.phase === "RESULT" && env.reading) {
    return [[chip(ui("list_next"), choose({ action: "read_next" }), "primary"), chip(ui("repeat"), choose({ action: "read_repeat" }))],
      [chip(ui("back"), choose({ action: "read_back" })), chip(ui("stop"), choose({ action: "read_stop" }), "quiet")]];
  }
  if (env.phase === "RESULT") {
    const main = [chip(ui("hear_all"), choose({ action: "read_start" }), "primary")];
    if (env.can_walk) main.push(chip(ui("walk_form"), () => explainForm(env)));
    main.push(chip(ui("print"), showSummary));
    return [main, [chip(ui("talk_person"), choose({ action: "handoff" }), "quiet"), restart]];
  }
  if (env.phase === "HANDOFF") return [[chip(ui("print"), showSummary, "primary")], [restart]];
  return [[restart], []];
}

/* One form: go straight to "get ready". Several (a legal-heir claim): pick which one first. */
function explainForm(env) {
  addUser(ui("walk_form"));
  const forms = env.result.forms;
  if (forms.length === 1) return getReady(env, forms[0].id);
  addAssistant([h("p", { class: "say" }, ui("pick_form"))]);
  setChips(forms.map((f) => chip(`${f.annex}: ${f.title.split(": ").slice(1).join(": ")}`, () => { addUser(f.annex); getReady(env, f.id); }))
    .concat([chip(ui("back"), () => setChips(...chipsFor(env)), "quiet")]));
}

/* ------------------------------------------------------------------ sending */

async function send(payload) {
  if (S.busy) return;
  S.busy = true; S.idleHint = "";
  stopSpeaking(); stopListening(true); setChips([]); paintDock();
  const typing = addTyping();
  $("app").classList.add("busy");
  const t0 = Date.now(), token = (S.sendToken = (S.sendToken || 0) + 1);
  let env = null, spoken = null, syncNode = null;
  try {
    env = await api("/api/turn", { session: S.session, lang: S.lang, ...payload });
    S.session = env.session; S.env = env;
    if (env.known) { S.entry = env.known.entry || S.entry; S.bank = env.known.bank || S.bank; }
    /* a reply should feel considered, not instant: keep the typing indicator up for a natural beat */
    const want = REDUCED ? 0 : Math.min(2300, 1100 + ((env.say || "").length * 7));
    await sleep(Math.max(0, want - (Date.now() - t0)));
    paintProgress(env);
    await stopTyping(typing);
    spoken = S.voiceMode ? (env.turns && env.turns.length ? env.turns : [env.speak || env.say]) : null;
    const node = renderEnv(env, spoken);
    syncNode = node && node._sync;
    const wait = (node && node._reveal) || 0;
    await sleep(Math.min(wait, 1400));   // buttons arrive once the reply has been read in
    if (token === S.sendToken) setChips(...chipsFor(env));
  } catch (e) {
    await stopTyping(typing);
    addAssistant([h("p", { class: "say" }, msg("trouble"))]);
    setChips([chip(ui("restart"), startChat, "quiet")]);
  } finally {
    S.busy = false; $("app").classList.remove("busy"); paintDock();
  }
  if (env && S.voiceMode) speakTurns(spoken || (env.turns && env.turns.length ? env.turns : [env.speak || env.say]), false, syncNode).then(afterSpeak);
}

function sendText(text) {
  if (/\bsbi\b|state bank|एसबीआई/i.test(text)) S.bank = "SBI"; // only used to word the progress line
  addUser(text);
  if (S.awaitForm) { S.awaitForm = false; send({ action: "form_code", text }); return; }
  send({ text });
}

/* PRD 4.1: 1 Tell us, 2 Questions, 3 Documents and form. Hidden on home. */
function paintProgress(env) {
  const bar = $("progress");
  if (!env) { bar.hidden = true; return; }
  const step = (env.phase === "RESULT" || env.phase === "WALKTHROUGH") ? 3 : (env.known && env.known.entry ? 2 : 1);
  bar.hidden = false;
  [...bar.children].forEach((li, i) => { li.classList.toggle("on", i + 1 <= step); li.classList.toggle("now", i + 1 === step); });
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("typed").value.trim();
  if (!v) return;
  $("typed").value = "";
  sendText(v);
});

/* ------------------------------------------------------------------ voice out */

let speakToken = 0, ttsTimer = null;

function stopSpeaking() {
  speakToken++;
  clearTimeout(ttsTimer);
  if (window.speechSynthesis) speechSynthesis.cancel();
  if (S.audio) { S.audio.pause(); S.audio = null; }
  if (S.speaking) { S.speaking = false; paintDock(); }
}

/* Prefer the most natural voice the device has: Premium, Enhanced, Neural, Siri or Google voices beat the basic ones. */
function pickVoice() {
  const voices = speechSynthesis.getVoices();
  const want = S.lang === "hi" ? ["hi-IN", "hi"] : ["en-IN", "en-GB", "en-US", "en"];
  const score = (v) => (/premium|enhanced|natural|neural|siri/i.test(v.name) ? 8 : 0) + (/google/i.test(v.name) ? 5 : 0)
    + (/female|lekha|veena|kalpana|heera|swara|neerja|aditi|raveena|zira|samantha|karen|tessa|moira|google हिन्दी/i.test(v.name) ? 6 : 0) + (/hemant|rishi|madhur|ravi|prabhat|male|daniel|alex|fred/i.test(v.name) && !/female/i.test(v.name) ? -6 : 0)
    + (/compact|novelty|eloquence/i.test(v.name) ? -4 : 0) + (v.localService === false ? 1 : 0);
  for (const code of want) {
    const m = voices.filter((v) => v.lang.replace("_", "-") === code || v.lang.replace("_", "-").startsWith(code));
    if (m.length) return m.sort((a, b) => score(b) - score(a))[0];
  }
  return null;
}

/* Chrome stops long utterances after about 15 seconds, so speak sentence by sentence. */
function sentences(text) {
  const parts = text.match(/[^.!?।]+[.!?।]*/g) || [text];
  const out = [];
  for (const p of parts.map((x) => x.trim()).filter(Boolean)) {
    if (out.length && out[out.length - 1].length < 40) out[out.length - 1] += " " + p; else out.push(p);
  }
  return out;
}

/* The built-in neural voice: split the reply into a few pieces, fetch them all at once, play them in order.
   The first piece arrives in about a second, so it starts talking quickly. */
function serverChunks(text) {
  const parts = (text.match(/[^.!?।]+[.!?।]*/g) || [text]).map((x) => x.trim()).filter(Boolean);
  const target = Math.max(60, Math.ceil(text.length / 5));
  const out = [];
  for (const p of parts) {
    const last = out[out.length - 1];
    if (last && last.length < target) out[out.length - 1] = last + " " + p; else out.push(p);
  }
  return out;
}

function fetchAudio(text) {
  return fetch("/api/tts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, lang: S.lang }) })
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error("tts"))))
    .then((j) => `data:${j.mime};base64,${j.audio}`);
}

/* One audio element for the whole page. Browsers only let a page play sound on its own (auto-speak after a reply)
   once an element has been started by a tap, so the first tap anywhere unlocks it. Without this the reply fell back
   to the device voice and only the Listen button, which is a tap, used the Sarvam voice. */
const SPEAKER_EL = new Audio();
const SILENT_WAV = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
function unlockAudio() {
  SPEAKER_EL.src = SILENT_WAV;
  SPEAKER_EL.play().then(() => SPEAKER_EL.pause()).catch(() => {});
  document.removeEventListener("pointerdown", unlockAudio, true);
  document.removeEventListener("keydown", unlockAudio, true);
}
document.addEventListener("pointerdown", unlockAudio, true);
document.addEventListener("keydown", unlockAudio, true);

function playUrl(url, onFrac) {
  return new Promise((resolve, reject) => {
    const a = SPEAKER_EL;
    a.onplaying = a.onended = a.onerror = null;
    a.src = url;
    S.audio = a;
    let raf = 0;
    const tick = () => {
      if (S.audio !== a) return;
      if (onFrac && isFinite(a.duration) && a.duration > 0) onFrac(Math.min(1, a.currentTime / a.duration));
      raf = requestAnimationFrame(tick);
    };
    a.onplaying = () => { if (onFrac) onFrac(0); cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); };
    a.onended = () => { cancelAnimationFrame(raf); if (onFrac) onFrac(1); resolve(); };
    a.onerror = () => { cancelAnimationFrame(raf); reject(new Error("audio")); };
    a.play().catch(reject);
  });
}

/* Resolves true when the whole reply has been spoken, false if it was cut off or could not start. */
function speak(text, force, prog) {
  stopSpeaking();
  if (!text || (!S.voiceMode && !force)) return Promise.resolve(false);
  const token = speakToken;
  S.speaking = true; paintDock();
  return new Promise((resolve) => {
    let finished = false;
    const done = (ok) => {
      if (finished) return;
      finished = true; clearTimeout(ttsTimer);
      if (token === speakToken) { S.speaking = false; paintDock(); }
      resolve(ok && token === speakToken);
    };
    const viaBrowser = (t) => {
      if (!window.speechSynthesis) return done(false);
      ttsTimer = setTimeout(() => done(true), t.length * 90 + 5000); // in case the engine never reports the end
      setTimeout(() => { // Chrome ignores speak() issued right after cancel()
        if (token !== speakToken) return;
        speechSynthesis.resume();
        const voice = pickVoice(), parts = sentences(t);
        const offs = []; let o = 0;
        for (const part of parts) { const at = t.indexOf(part, o); offs.push(at < 0 ? o : at); o = (at < 0 ? o : at) + part.length; }
        let sawBoundary = false, cur = -1, startedAt = 0, raf = 0;
        const frac = (chars) => prog && prog(Math.min(1, chars / Math.max(1, t.length)));
        const tick = () => {
          if (token !== speakToken || cur < 0) return;
          if (!sawBoundary) frac(offs[cur] + Math.min(0.97, (performance.now() - startedAt) / (parts[cur].length * 78)) * parts[cur].length);
          raf = requestAnimationFrame(tick);
        };
        parts.forEach((part, i) => {
          const u = new SpeechSynthesisUtterance(part);
          u.onstart = () => { cur = i; startedAt = performance.now(); frac(offs[i]); cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); };
          u.onboundary = (e) => { if (e.name && e.name !== "word") return; sawBoundary = true; frac(offs[i] + (e.charIndex || 0)); };
          u.lang = voice ? voice.lang : (S.lang === "hi" ? "hi-IN" : "en-IN");
          if (voice) u.voice = voice;
          u.rate = 0.92;
          if (i === parts.length - 1) { u.onend = () => done(true); u.onerror = () => done(false); }
          speechSynthesis.speak(u);
        });
      }, 120);
    };
    if (S.cfg.voice.tts !== "browser") {
      const parts = serverChunks(text);
      const pending = parts.map(fetchAudio);
      pending.forEach((p) => p.catch(() => {})); // failures are handled where each piece is awaited
      (async () => {
        for (let i = 0; i < parts.length; i++) {
          if (token !== speakToken) return done(false);
          try {
            const url = await pending[i];
            if (token !== speakToken) return done(false);
            const before = parts.slice(0, i).join(" ").length + (i ? 1 : 0), len = Math.max(1, parts[i].length), total = Math.max(1, parts.join(" ").length);
            await playUrl(url, prog ? (f) => prog((before + f * len) / total) : null);
          } catch (e) {
            if (token !== speakToken) return done(false);
            return viaBrowser(parts.slice(i).join(" ")); // offline or blocked: the device's own voice takes over
          }
        }
        done(true);
      })();
    } else viaBrowser(text);
  });
}

/* PRD 5.1: each spoken turn is under 60 words. The server splits the reply into turns; speak them one after another. */
async function speakTurns(list, force, sync) {
  const turns = (Array.isArray(list) ? list : [list]).filter(Boolean);
  try {
    let before = 0;
    for (const t of turns) {
      const start = before, len = String(t).replace(/\s+/g, " ").trim().length;
      before += len + 1;
      if (!(await speak(t, force, sync ? (f) => revealTo(sync, start + f * len) : null))) return false;
    }
    return turns.length > 0;
  } finally { revealAll(sync); } // however the voice ends (cut off, failed, done), nothing stays hidden
}

/* In voice mode, listen again as soon as the reply has been spoken. */
function afterSpeak(ok) {
  if (ok && S.voiceMode && !S.micBroken && !S.busy && !S.listening) startListening();
}

/* ------------------------------------------------------------------ voice in */

let recog = null, discard = false, listenTimer = null;

const hasBrowserSR = () => !!(window.SpeechRecognition || window.webkitSpeechRecognition);
const hasRecorder = () => !!(navigator.mediaDevices && window.MediaRecorder);
const sttMode = () => S.sttOverride || S.cfg.voice.stt; // browser | sarvam | local

function micSupported() {
  if (sttMode() === "browser") return hasBrowserSR() || (S.cfg.voice.local_stt && hasRecorder());
  return hasRecorder();
}

function micProblem(kind) {
  S.micBroken = true; S.listening = false; paintDock();
  if (S.warned[kind]) return;
  S.warned[kind] = true;
  const text = ui({ blocked: "mic_blocked", network: "mic_network", unsupported: "mic_unsupported" }[kind], { url: location.origin });
  addAssistant([h("p", { class: "say" }, text), S.voiceMode ? h("p", { class: "say" }, ui("text_only_voice")) : null]);
}

function noSpeech() {
  S.listening = false;
  if (S.voiceMode && S.noSpeech < 1) { S.noSpeech++; setTimeout(startListening, 300); return; }
  S.noSpeech = 0; S.idleHint = ui("tap_mic_hint"); paintDock();
}

function startListening() {
  if (S.listening || S.busy) return;
  if (!micSupported()) return micProblem("unsupported");
  if (S.micDenied) return micProblem("blocked");
  stopSpeaking();
  discard = false; S.interim = ""; S.idleHint = "";
  if (sttMode() === "browser" && !hasBrowserSR() && S.cfg.voice.local_stt) S.sttOverride = "local"; // this browser cannot listen
  (sttMode() === "browser" ? listenBrowser : listenRecorded)();
}

function listenBrowser() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const r = new SR();
  recog = r;
  r.lang = S.lang === "en" ? "en-IN" : "hi-IN";
  r.interimResults = true; r.continuous = false; r.maxAlternatives = 1;
  let finalText = "", failed = false, switchToLocal = false;
  r.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (e.results[i].isFinal) finalText += e.results[i][0].transcript; else interim += e.results[i][0].transcript;
    }
    S.interim = finalText || interim; paintDock();
  };
  r.onerror = (e) => {
    failed = true;
    if (e.error === "not-allowed") { S.micDenied = true; micProblem("blocked"); }
    else if (e.error === "network" || e.error === "service-not-allowed") {
      // The browser's own speech service is unreachable. The built-in model on the server takes over, if there is one.
      if (S.cfg.voice.local_stt && hasRecorder()) switchToLocal = true; else micProblem("network");
    }
    else if (e.error === "audio-capture") micProblem("blocked");
    else if (e.error === "no-speech") failed = false; // handled in onend
  };
  r.onend = () => {
    clearTimeout(listenTimer);
    const wasListening = S.listening;
    S.listening = false; S.interim = ""; paintDock();
    if (discard) { discard = false; return; }
    const text = finalText.trim();
    if (switchToLocal) { S.sttOverride = "local"; startListening(); return; }
    if (text) { S.noSpeech = 0; sendText(text); }
    else if (wasListening && !failed) noSpeech();
  };
  try { r.start(); } catch (e) { return micProblem("unsupported"); }
  S.listening = true; paintDock();
  listenTimer = setTimeout(() => { try { r.stop(); } catch (e) { /* already stopped */ } }, 15000);
}

/* Server-side speech-to-text (the built-in model, or Sarvam if a key is set): record, stop on silence, upload. */
async function listenRecorded() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const ac = new (window.AudioContext || window.webkitAudioContext)();
    const an = ac.createAnalyser(); an.fftSize = 1024;
    ac.createMediaStreamSource(stream).connect(an);
    const buf = new Uint8Array(an.fftSize);
    const type = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "";
    const rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    const chunks = []; rec.ondataavailable = (e) => chunks.push(e.data);
    let heard = false, lastVoice = Date.now(), stopped = false;
    const t0 = Date.now();
    const finish = () => { if (stopped) return; stopped = true; clearInterval(iv); try { rec.stop(); } catch (e) { /* already stopped */ } };
    const iv = setInterval(() => {
      an.getByteTimeDomainData(buf);
      let sum = 0; for (const v of buf) { const d = (v - 128) / 128; sum += d * d; }
      const now = Date.now();
      if (Math.sqrt(sum / buf.length) > 0.03) { heard = true; lastVoice = now; }
      if ((heard && now - lastVoice > 1300) || (!heard && now - t0 > 7000) || now - t0 > 25000) finish(); // REST limit is 30 s
    }, 100);
    recog = { stop: finish, abort: () => { discard = true; finish(); } };
    rec.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop()); ac.close();
      S.listening = false; paintDock();
      if (discard) { discard = false; return; }
      if (!heard) return noSpeech();
      S.transcribing = true; paintDock();
      const fd = new FormData();
      fd.append("file", new Blob(chunks, { type: rec.mimeType || "audio/webm" }), "speech.webm");
      fd.append("lang", S.lang);
      try {
        const r = await fetch("/api/stt", { method: "POST", body: fd });
        const j = await r.json();
        S.transcribing = false; paintDock();
        if (r.ok && j.text) { S.noSpeech = 0; sendText(j.text); } else noSpeech();
      } catch (e) { S.transcribing = false; noSpeech(); }
    };
    rec.start();
    S.listening = true; paintDock();
  } catch (e) { S.micDenied = true; micProblem("blocked"); }
}

function stopListening(abort) {
  if (!S.listening) return;
  if (abort) discard = true;
  try { if (recog) (abort ? recog.abort : recog.stop).call(recog); } catch (e) { /* already stopped */ }
  if (abort) { S.listening = false; S.interim = ""; paintDock(); }
}

$("mic").addEventListener("click", () => {
  if (S.listening) return stopListening(false); // done speaking: send what was heard
  stopSpeaking(); S.micBroken = false; S.noSpeech = 0; S.warned = {};
  startListening();
});

/* ------------------------------------------------------------------ dock and header */

function paintDock() {
  const mic = $("mic");
  mic.classList.toggle("on", S.listening);
  mic.setAttribute("aria-label", S.listening ? ui("mic_stop_label") : ui("mic_label"));
  let t = S.idleHint;
  if (S.listening) t = S.interim ? `“${S.interim}”` : ui("status_listening");
  else if (S.speaking) t = ui("status_speaking");
  else if (S.busy || S.transcribing) t = ui("status_thinking");
  $("status").textContent = t;
}

function paintHeader() {
  $("voice-pill").setAttribute("aria-pressed", String(S.voiceMode));
  $("voice-pill-text").textContent = S.voiceMode ? ui("voice_on") : ui("voice_off");
  document.querySelectorAll(".menu-lang").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === S.lang)));
}

function applyStrings() {
  document.documentElement.lang = S.lang === "en" ? "en" : "hi";
  $("typed").placeholder = ui("chat_placeholder");
  $("send").setAttribute("aria-label", ui("send_label"));
  $("privacy").textContent = ui("privacy");
  $("voice-privacy").textContent = ui("voice_privacy");
  $("mode-badge").textContent = S.cfg.mode === "agent" ? ui("mode_agent") : ui("mode_guided");
  $("draft-notice").textContent = ui("draft_notice");
  $("menu-lang-label").textContent = ui("menu_language");
  $("menu-restart").textContent = ui("restart");
  $("home-btn").setAttribute("aria-label", ui("restart")); $("home-btn").title = ui("restart");
  $("menu-btn").setAttribute("aria-label", ui("menu"));
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = ui(el.dataset.i18n); });
  paintHeader(); paintDock();
}

function setVoiceMode(on) {
  S.voiceMode = on;
  localStorage.setItem("voiceMode", on ? "on" : "off");
  paintHeader();
  if (on) {
    S.micBroken = false; S.warned = {};
    const last = S.env ? (S.env.turns && S.env.turns.length ? S.env.turns : [S.env.speak || S.env.say]) : [msg("greeting")];
    speakTurns(last).then(afterSpeak); // switching voice mode on starts talking straight away
  } else { stopSpeaking(); stopListening(true); }
}

$("voice-pill").addEventListener("click", () => setVoiceMode(!S.voiceMode));
$("menu-btn").addEventListener("click", () => {
  const m = $("menu"); m.hidden = !m.hidden;
  $("menu-btn").setAttribute("aria-expanded", String(!m.hidden));
});
document.addEventListener("click", (e) => {
  if (!$("menu").hidden && !$("menu").contains(e.target) && !$("menu-btn").contains(e.target)) { $("menu").hidden = true; $("menu-btn").setAttribute("aria-expanded", "false"); }
});
$("menu-restart").addEventListener("click", () => { $("menu").hidden = true; startChat(); });
$("home-btn").addEventListener("click", () => { $("menu").hidden = true; startChat(); });
document.querySelectorAll(".menu-lang").forEach((b) => b.addEventListener("click", () => {
  $("menu").hidden = true;
  if (b.dataset.lang === S.lang) return;
  S.lang = b.dataset.lang; localStorage.setItem("lang", S.lang);
  applyStrings();
  if (S.session) send({ action: "refresh" }); else startChat();
}));

/* ------------------------------------------------------------------ first run: language once, then how to talk */

function big(title, sub, cls, onclick, lang) {
  return h("button", { class: "big " + (cls || ""), type: "button", onclick, lang: lang || null }, title, sub ? h("small", {}, sub) : null);
}

function showGate() {
  const g = $("gate");
  g.hidden = false;
  const pick = (code) => () => { S.lang = code; localStorage.setItem("lang", code); S.modeChosen = true; localStorage.setItem("modeChosen", "1"); applyStrings(); g.hidden = true; startChat(); };
  g.replaceChildren(h("h1", {}, "Choose your language", h("br"), "भाषा चुनिए"),
    big("हिन्दी", "", "", pick("hi"), "hi"), big("English", "", "", pick("en"), "en"), big("Hinglish", "Hindi in English letters", "", pick("hinglish"), "en"));
}

/* ------------------------------------------------------------------ start */

function resetState() {
  stopSpeaking(); stopListening(true);
  S.session = null; S.env = null; S.busy = false; S.warned = {}; S.micBroken = false; S.noSpeech = 0; S.idleHint = ""; S.entry = null; S.bank = null; S.awaitForm = false; S.ready = null;
  paintProgress(null);
  $("chat").replaceChildren(); setChips([]);
}

/* The home screen: one idea per screen. Basic steps and one big Speak button; everything else is behind a button. */
function startChat() {
  resetState();
  $("app").classList.add("home");
  const home = $("home");
  const L = (o) => o[S.lang] || o.en;
  const T = {
    sub: L({ en: "Tell us your situation, and we'll help you with the right form and next steps.", hinglish: "Apni sthiti batayiye, hum sahi form aur agle kadam mein madad karenge.", hi: "अपनी स्थिति बताइए, हम सही फ़ॉर्म और अगले कदम में मदद करेंगे।" }),
    ask: L({ en: "Ask Bank Saathi", hinglish: "Bank Saathi se poochhiye", hi: "बैंक साथी से पूछें" }),
    scan: L({ en: "Scan bank form", hinglish: "Bank form scan karein", hi: "बैंक फ़ॉर्म स्कैन करें" }),
    code: L({ en: "I have a form code", hinglish: "Mere paas form code hai", hi: "मेरे पास फ़ॉर्म कोड है" }),
    todo: L({ en: "What do you want to do?", hinglish: "Aap kya karna chahte hain?", hi: "आप क्या करना चाहते हैं?" }),
  };
  const ico = (d) => `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const I = {
    doc: ico('<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>'),
    cam: ico('<path d="M4 8h3l1.5-2h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>'),
    kbd: ico('<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10"/>'),
    one: ico('<circle cx="12" cy="8" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/>'),
    two: ico('<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.2A5 5 0 0 1 21 19"/>'),
    three: ico('<circle cx="6" cy="7" r="2"/><circle cx="12" cy="7" r="2"/><circle cx="18" cy="7" r="2"/><path d="M3 18v-4a3 3 0 0 1 6 0v4M9 18v-4a3 3 0 0 1 6 0v4M15 18v-4a3 3 0 0 1 6 0v4"/>'),
    chev: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>',
  };
  const sitIcon = { nominee: I.one, joint: I.two, heir: I.three };
  const tile = (icon, text, onclick) => h("button", { class: "tile", type: "button", onclick, html: `<span class="tile-i">${icon}</span><span>${text}</span>` });
  const rows = h("div", { class: "home-list" },
    S.cfg.situations.map((x) => h("button", { class: "row", type: "button", onclick: () => { enterChat(false); choose({ tap: { slot: "entry", value: x.value } })(label(x.value)); },
      html: `<span class="row-i">${sitIcon[x.value] || I.one}</span><span class="row-t"></span><span class="row-c">${I.chev}</span>` })));
  S.cfg.situations.forEach((x, i) => { rows.children[i].querySelector(".row-t").textContent = label(x.value); });
  const about = h("div", { class: "home-about", hidden: true },
    h("ol", { class: "home-steps" }, h("li", {}, ui("home_step1")), h("li", {}, ui("home_step2")), h("li", {}, ui("home_step3"))),
    h("p", {}, ui("home_what")), h("p", {}, ui("home_not")), h("p", {}, ui("home_forms")), h("p", {}, ui("voice_privacy")),
    S.lang !== "en" ? h("p", {}, ui("hindi_note")) : null, h("p", {}, ui("verified_footer")));
  const moreBtn = h("button", { class: "home-link", type: "button", "aria-expanded": "false", onclick: () => {
    about.hidden = !about.hidden; moreBtn.textContent = about.hidden ? ui("home_show_more") : ui("home_show_less"); moreBtn.setAttribute("aria-expanded", String(!about.hidden));
  } }, ui("home_show_more"));
  home.replaceChildren(
    h("section", { class: "hero" }, h("h1", {}, ui("tagline")), h("p", { class: "hero-sub" }, T.sub)),
    h("button", { class: "home-btn primary", type: "button", onclick: speakStart, html: `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg><span>${T.ask}</span>` }),
    h("div", { class: "tiles" },
      tile(I.doc, T.code, () => { enterChat(false); askFormCode(); }),
      tile(I.cam, T.scan, () => { enterChat(false); askPhoto(); }),
      tile(I.kbd, ui("home_type"), () => { enterChat(true); $("typed").focus(); })),
    h("h2", { class: "home-h2" }, T.todo), rows, moreBtn, about);
  paintDock();
}

/* Leave the home screen for the conversation. With a greeting, the three situations appear as buttons. */
function enterChat(greeting) {
  resetState();
  $("app").classList.remove("home");
  if (!greeting) return null;
  const greet = msg("greeting");
  addAssistant([h("p", { class: "say" }, greet)], greet);
  setChips(...situationChips());
  return greet;
}

/* "Speak": turn voice on, say hello, then listen. Starts from a tap, so the browser allows sound and the microphone. */
function speakStart() {
  S.voiceMode = true; S.modeChosen = true;
  localStorage.setItem("voiceMode", "on"); localStorage.setItem("modeChosen", "1");
  paintHeader();
  const greet = enterChat(true);
  speak(greet).then((ok) => { if (ok) afterSpeak(true); else startListening(); });
}

/* ------------------------------------------------------------------ print summary */

/* The title already names the annex and its main alias: add only the other labels, so nothing is printed twice. */
function formLine(f) {
  const more = (f.also || []).filter((x) => !f.title.includes(x));
  return more.length ? `${f.title} (${more.join(", ")})` : f.title;
}

async function showSummary() {
  const s = await api(`/api/summary?session=${encodeURIComponent(S.session)}&lang=${S.lang}`);
  const L = s.labels, pa = $("print-area");
  const seen = new Set();                      // a line is printed once, however many sections would carry it
  const once = (text) => { const k = String(text || "").trim().toLowerCase(); if (!k || seen.has(k)) return false; seen.add(k); return true; };
  const p1 = (text, cls) => (once(text) ? h("p", cls ? { class: cls } : {}, text) : null);
  const doc = (d) => h("li", {}, h("span", { class: "box" }), h("b", {}, d.name), d.detail ? ` — ${d.detail}` : "", d.reason ? ` (${d.reason})` : "");
  const told = s.told.filter((x) => once(x.question + x.answer));
  pa.replaceChildren(...[
    h("h1", {}, s.title), h("p", {}, new Date().toLocaleDateString(S.lang === "en" ? "en-IN" : "hi-IN")),
    s.situation ? p1(`${L.summary_situation}: ${s.situation}`) : null,
    s.bank ? p1(`${L.summary_bank}: ${s.bank}`) : null,
    told.length ? h("h2", {}, L.summary_told) : null,
    told.length ? h("ul", {}, told.map((x) => h("li", {}, `${x.question} `, h("b", {}, x.answer)))) : null,
    s.meaning && once(s.meaning) ? h("h2", {}, L.summary_meaning) : null,
    s.meaning ? h("p", {}, s.meaning) : null,
    s.documents.length ? h("h2", {}, L.summary_docs) : null,
    s.documents.length ? h("ul", { style: "list-style:none;padding:0" }, s.documents.map(doc)) : null,
    s.forms.length ? h("h2", {}, L.summary_forms) : null,
    s.forms.length ? h("ul", {}, s.forms.map((f) => h("li", {}, formLine(f)))) : null,
    s.forms.length ? p1(s.forms_note, "small") : null,
    s.steps.length ? h("h2", {}, L.summary_steps) : null,
    s.steps.length ? h("ol", {}, s.steps.map((x) => h("li", {}, x))) : null,
    s.unanswered.length ? h("h2", {}, L.summary_unanswered) : null,
    s.unanswered.length ? h("ul", {}, s.unanswered.map((c) => h("li", {}, c))) : null,
    s.sources && s.sources.length ? h("h2", {}, L.summary_sources) : null,
    h("ul", {}, (s.sources || []).map((x) => h("li", {}, `${x.title} · ${x.url}`))),
    p1(s.footer, "small"), p1(s.staff_line), s.staff_line_en ? h("p", { lang: "en" }, s.staff_line_en) : null].filter(Boolean));
  window.print();
}

(async function init() {
  try {
    S.cfg = await api("/api/config");
  } catch (e) {
    $("chat").textContent = "Bank Saathi could not start. Please reload the page.";
    return;
  }
  if (window.speechSynthesis) { speechSynthesis.getVoices(); speechSynthesis.onvoiceschanged = () => {}; }
  if (navigator.permissions && navigator.permissions.query) {
    navigator.permissions.query({ name: "microphone" }).then((p) => {
      S.micDenied = p.state === "denied";
      p.onchange = () => { S.micDenied = p.state === "denied"; if (!S.micDenied) { S.micBroken = false; S.warned = {}; } };
    }).catch(() => {});
  }
  if (!["hi", "en", "hinglish"].includes(S.lang)) { S.lang = "hi"; showGate(); applyStrings(); return; }
  applyStrings();
  startChat();
})();

/* ---- motion: header lift + hero parallax on scroll ---- */
(() => {
  const app = document.getElementById("app");
  const onScroll = (el) => () => {
    const y = el.scrollTop;
    app.classList.toggle("scrolled", y > 6);
    app.style.setProperty("--sy", Math.min(y, 400));
  };
  for (const id of ["home", "chat"]) { const el = document.getElementById(id); if (el) el.addEventListener("scroll", onScroll(el), { passive: true }); }
})();
