"use strict";
/* Bank Saathi client: one conversation, quick-reply buttons, optional hands-free voice mode.
   Plain JavaScript, no build step. Text from the server is always set with textContent. */

const $ = (id) => document.getElementById(id);
const S = {
  cfg: null, lang: localStorage.getItem("lang"), voiceMode: localStorage.getItem("voiceMode") === "on",
  modeChosen: localStorage.getItem("modeChosen") === "1",
  session: null, env: null, busy: false, listening: false, speaking: false, interim: "", idleHint: "",
  micDenied: false, micBroken: false, noSpeech: 0, warned: {}, audio: null,
  topic: null, bank: null, sttOverride: null, transcribing: false,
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

function addAssistant(contents, hearText) {
  const bubble = h("div", { class: "bubble" }, contents);
  if (hearText) bubble.append(h("button", { class: "hear", type: "button", "aria-label": ui("hear_icon"), title: ui("hear_icon"), html: ICON_SPEAKER,
    onclick: () => { speak(hearText, true).then(afterSpeak); } }));
  const node = h("div", { class: "msg assistant" }, bubble);
  $("chat").append(node);
  scrollToNew(node);
  return node;
}

function addUser(text) {
  const node = h("div", { class: "msg user" }, h("div", { class: "bubble" }, text));
  $("chat").append(node);
  scrollToNew(node);
}

/* While the answer is being worked out, say what is happening. The lines move on every few seconds. */
function thinkingSteps() {
  const first = S.topic === "delayed" ? ui("think_delay") : (S.bank === "SBI" ? ui("think_sbi") : ui("think_other"));
  return [first, ui("think_rules"), ui("think_docs"), ui("think_long")];
}

function addTyping() {
  const line = h("div", { class: "think" });
  const steps = thinkingSteps();
  line.textContent = steps[0];
  const node = h("div", { class: "msg assistant" },
    h("div", { class: "bubble typing", "aria-label": ui("status_thinking") }, h("div", { class: "dots" }, h("span"), h("span"), h("span")), line));
  let i = 0;
  node._timer = setInterval(() => { i = Math.min(i + 1, steps.length - 1); line.textContent = steps[i]; }, 2600);
  $("chat").append(node);
  scrollToNew(node);
  return node;
}

function stopTyping(node) { clearInterval(node._timer); node.remove(); }

function statusPill(status) {
  return h("div", {}, h("span", { class: "status-pill " + status }, h("span", { class: "dot" }), ui("status_" + status)));
}

function tagChips(tags) { return h("div", { class: "chips" }, (tags || []).map((t) => h("span", { class: "chip-tag " + t.tag }, t.label))); }

function docRow(d) {
  return h("label", { class: "doc" },
    h("input", { type: "checkbox", "aria-label": d.name }),
    h("div", {}, h("div", { class: "name" }, d.name), d.detail ? h("div", { class: "detail" }, d.detail) : null,
      d.reason ? h("div", { class: "why" }, d.reason) : null, tagChips(d.tags)));
}

function scriptCard(sc) {
  return h("div", {},
    h("div", { class: "card-h" }, ui("counter_title")),
    h("ul", { class: "script" }, sc.lines.map((l) => h("li", {}, l))),
    h("button", { class: "linkbtn", type: "button", onclick: () => { speak(sc.lines.join(" "), true).then(afterSpeak); } }, ui("counter_hear")),
    S.lang !== "en" ? h("details", { class: "visit" }, h("summary", {}, ui("counter_english")), h("ul", { class: "script" }, sc.lines_en.map((l) => h("li", {}, l)))) : null);
}

function sourcesBlock(list, footer) {
  if (!list || !list.length) return null;
  return h("div", {},
    h("div", { class: "card-h" }, ui("sources_title")),
    h("ul", { class: "sources" }, list.map((x) => h("li", {}, h("a", { href: x.url, target: "_blank", rel: "noopener" }, x.title), x.ref ? ` · ${x.ref}` : ""))),
    footer ? h("p", { class: "banner" }, footer) : null);
}

function resultCard(env) {
  const r = env.result;
  const need = r.documents.filter((d) => !d.optional), opt = r.documents.filter((d) => d.optional);
  return h("div", {},
    h("div", { class: "card-h" }, `${ui("what_to_bring")}: ${ui("n_items", { n: r.required_count })}`),
    h("div", { class: "docs" }, need.map(docRow)),
    opt.length ? h("div", { class: "card-h" }, ui("bring_if_have")) : null,
    opt.length ? h("div", { class: "docs" }, opt.map(docRow)) : null,
    h("div", { class: "card-h" }, ui("rules_heading")),
    r.statements.map((s) => h("div", { class: "rules" }, h("div", {}, s.text), tagChips(s.tags))),
    r.script ? scriptCard(r.script) : null,
    r.forms.length ? h("p", { class: "banner" }, `${ui("forms_title")}: ` + r.forms.map((f) => f.annex).join(", ")) : null,
    sourcesBlock(r.sources, env.footer),
    h("button", { class: "linkbtn", type: "button", onclick: () => {
      speak(r.documents.filter((d) => !d.optional).map((d, i) => `${i + 1}. ${d.name}. ${d.reason || ""}`).join(" "), true).then(afterSpeak);
    } }, ui("hear_all")),
    visitBlock());
}

function walkCard(w) {
  return h("div", {},
    h("p", { class: "field-meta" }, `${w.annex} · ${ui("field_of", { i: w.index, n: w.total })}`),
    h("div", { class: "progress" }, h("span", { style: `width:${Math.round((w.index / w.total) * 100)}%` })),
    h("div", { class: "field-label" }, w.label),
    w.bank_only ? h("div", { class: "note" }, ui("bank_part")) : h("p", { class: "field-explain" }, w.explain),
    w.confirm ? h("div", { class: "note" }, ui("confirm_branch")) : null,
    w.index === 1 ? h("p", { class: "banner" }, ui("hand_banner")) : null);
}

function visitBlock() {
  const body = h("div", {});
  const box = h("details", { class: "visit" }, h("summary", {}, ui("visit_title") + " · " + ui("visit_optional")), body);
  const send1 = (extra) => { api("/api/outcome", { session: S.session, ...extra }).catch(() => {}); body.replaceChildren(h("p", { class: "field-meta" }, ui("visit_done"))); };
  body.append(h("button", { class: "opt", type: "button", onclick: () => send1({ worked: "yes" }) }, label("yes")),
    h("button", { class: "opt", type: "button", onclick: () => {
      body.replaceChildren(...["missing_document", "unclear_form", "bank_said_another_visit", "other", "not_sure"].map((k) =>
        h("button", { class: "opt", type: "button", onclick: () => send1({ worked: "no", reason: k, another_visit: k === "other" || k === "not_sure" ? null : "yes" }) }, ui("reason_" + k))));
    } }, label("no")),
    h("button", { class: "opt", type: "button", onclick: () => send1({ worked: "not_yet" }) }, ui("not_yet")));
  return box;
}

function renderEnv(env) {
  const parts = [];
  if (env.status) parts.push(statusPill(env.status));
  const walking = env.phase === "WALKTHROUGH" && env.walk;
  if (env.say && !(walking && env.mode === "system")) parts.push(h("p", { class: "say" }, env.say));
  if (env.ask && env.ask.hint) parts.push(h("div", { class: "hint" }, env.ask.hint));
  if (walking) parts.push(walkCard(env.walk));
  else if (env.result && (env.phase === "RESULT")) parts.push(resultCard(env));
  addAssistant(parts, env.speak || env.say);
}

/* ------------------------------------------------------------------ quick replies */

function chip(text, fn, kind) {
  return h("button", { class: "qr " + (kind || ""), type: "button", onclick: () => fn(text) }, text);
}
function setChips(list) {
  $("chips").replaceChildren(...list);
  const chat = $("chat");
  requestAnimationFrame(() => { if (!S.tallLast) chat.scrollTop = chat.scrollHeight; });
}
const choose = (payload) => (text) => {
  if (payload.tap && payload.tap.slot === "topic") S.topic = payload.tap.value;
  if (payload.tap && payload.tap.slot === "bank") S.bank = payload.tap.value;
  addUser(text); send(payload);
};

function situationChips() {
  return S.cfg.situations.map((s) => chip(label(s.value), choose({ tap: { slot: "topic", value: s.value } })));
}

function chipsFor(env) {
  if (env.phase === "WALKTHROUGH" && env.walk) {
    return [chip(ui("next"), choose({ action: "walk_next" }), "primary"), chip(ui("repeat"), choose({ action: "walk_repeat" })),
      chip(ui("back"), choose({ action: "walk_back" })), chip(ui("ask_branch"), choose({ action: "ask_branch" })),
      chip(ui("stop"), choose({ action: "walk_stop" }), "quiet")];
  }
  if (env.ask) {
    const c = env.ask.options.map((o) => chip(o.label, choose({ tap: { slot: env.ask.slot, value: o.value } }), ["yes", "SBI"].includes(o.value) ? "primary" : ""));
    c.push(chip(ui("back"), choose({ action: "back" }), "quiet"));
    return c;
  }
  if (env.phase === "RESULT") {
    const c = [];
    if (env.can_walk) c.push(chip(ui("walk_form"), choose({ action: "walk_start" }), "primary"));
    c.push(chip(ui("print"), showSummary), chip(ui("talk_person"), choose({ action: "handoff" })), chip(ui("restart"), startChat, "quiet"));
    return c;
  }
  if (env.phase === "HANDOFF") return [chip(ui("print"), showSummary, "primary"), chip(ui("restart"), startChat, "quiet")];
  return [chip(ui("restart"), startChat, "quiet")];
}

/* ------------------------------------------------------------------ sending */

async function send(payload) {
  if (S.busy) return;
  S.busy = true; S.idleHint = "";
  stopSpeaking(); stopListening(true); setChips([]); paintDock();
  const typing = addTyping();
  let env = null;
  try {
    env = await api("/api/turn", { session: S.session, lang: S.lang, ...payload });
    S.session = env.session; S.env = env;
    if (env.known) { S.topic = env.known.topic || S.topic; S.bank = env.known.bank || S.bank; }
    stopTyping(typing);
    renderEnv(env);
    setChips(chipsFor(env));
  } catch (e) {
    stopTyping(typing);
    addAssistant([h("p", { class: "say" }, msg("trouble"))]);
    setChips([chip(ui("restart"), startChat, "quiet")]);
  } finally {
    S.busy = false; paintDock();
  }
  if (env && S.voiceMode) speak(env.speak || env.say).then(afterSpeak);
}

function sendText(text) {
  if (/\bsbi\b|state bank|एसबीआई/i.test(text)) S.bank = "SBI"; // only used to word the progress line
  if (/locker|लॉकर/i.test(text)) S.topic = "locker";
  addUser(text); send({ text });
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

function playUrl(url) {
  return new Promise((resolve, reject) => {
    const a = new Audio(url);
    S.audio = a;
    a.onended = () => resolve();
    a.onerror = () => reject(new Error("audio"));
    a.play().catch(reject);
  });
}

/* Resolves true when the whole reply has been spoken, false if it was cut off or could not start. */
function speak(text, force) {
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
        parts.forEach((part, i) => {
          const u = new SpeechSynthesisUtterance(part);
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
            await playUrl(url);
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
  $("menu-btn").setAttribute("aria-label", ui("menu"));
  paintHeader(); paintDock();
}

function setVoiceMode(on) {
  S.voiceMode = on;
  localStorage.setItem("voiceMode", on ? "on" : "off");
  paintHeader();
  if (on) {
    S.micBroken = false; S.warned = {};
    const last = S.env ? (S.env.speak || S.env.say) : msg("greeting");
    speak(last).then(afterSpeak); // switching voice mode on starts talking straight away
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

function showGate(kind) {
  const g = $("gate");
  g.hidden = false;
  if (kind === "language") {
    const pick = (code) => () => { S.lang = code; localStorage.setItem("lang", code); applyStrings(); S.modeChosen ? (g.hidden = true, startChat()) : showGate("mode"); };
    g.replaceChildren(h("h1", {}, "Choose your language", h("br"), "भाषा चुनिए"),
      big("हिन्दी", "", "", pick("hi"), "hi"), big("English", "", "", pick("en"), "en"), big("Hinglish", "Hindi in English letters", "", pick("hinglish"), "en"));
  } else {
    const pick = (on) => () => {
      S.voiceMode = on; S.modeChosen = true;
      localStorage.setItem("voiceMode", on ? "on" : "off"); localStorage.setItem("modeChosen", "1");
      g.hidden = true; paintHeader(); startChat();
    };
    g.replaceChildren(h("h1", {}, ui("mode_title")), big(ui("mode_voice"), ui("mode_voice_sub"), "primary", pick(true)),
      big(ui("mode_type"), ui("mode_type_sub"), "", pick(false)), h("p", {}, ui("mode_hint")));
  }
}

/* ------------------------------------------------------------------ start */

function startChat() {
  stopSpeaking(); stopListening(true);
  S.session = null; S.env = null; S.busy = false; S.warned = {}; S.micBroken = false; S.noSpeech = 0; S.idleHint = ""; S.topic = null; S.bank = null;
  $("chat").replaceChildren();
  const greet = msg("greeting");
  addAssistant([h("p", { class: "say" }, greet)], greet);
  const chips = situationChips();
  const activated = !navigator.userActivation || navigator.userActivation.hasBeenActive;
  if (S.voiceMode && activated) speak(greet).then(afterSpeak);
  else if (S.voiceMode) chips.unshift(chip(ui("mic_label"), () => { speak(greet).then(afterSpeak); }, "primary")); // browsers need a tap before they may speak
  setChips(chips);
  paintDock();
}

/* ------------------------------------------------------------------ print summary */

async function showSummary() {
  const s = await api(`/api/summary?session=${encodeURIComponent(S.session)}&lang=${S.lang}`);
  const L = s.labels, pa = $("print-area");
  const li = (d) => h("li", {}, h("span", { class: "box" }), h("b", {}, d.name), d.detail ? ` — ${d.detail}` : "", d.reason ? ` (${d.reason})` : "", " [", (d.tags || []).map((t) => t.label).join(", "), "]");
  pa.replaceChildren(...[
    h("h1", {}, s.title), h("p", {}, new Date().toLocaleDateString(S.lang === "en" ? "en-IN" : "hi-IN")),
    s.situation ? h("p", {}, `${L.summary_situation}: ${s.situation}`) : null,
    s.bank ? h("p", {}, `${L.summary_bank}: ${s.bank}`) : null,
    s.handoff ? h("p", {}, h("b", {}, s.handoff)) : null,
    s.documents.length ? h("h2", {}, L.summary_docs) : null, h("ul", { style: "list-style:none;padding:0" }, s.documents.map(li)),
    s.script ? h("h2", {}, L.summary_counter) : null, s.script ? h("ul", {}, s.script.lines.map((x) => h("li", {}, x))) : null,
    s.script && S.lang !== "en" ? h("p", { class: "small" }, L.counter_english) : null,
    s.script && S.lang !== "en" ? h("ul", { lang: "en" }, s.script.lines_en.map((x) => h("li", {}, x))) : null,
    s.forms.length ? h("h2", {}, L.summary_forms) : null, h("ul", {}, s.forms.map((f) => h("li", {}, `${f.annex}: ${f.title}`))),
    s.forms.length ? h("p", { class: "small" }, s.hand_filled_note) : null,
    s.confirm.length ? h("h2", {}, L.summary_confirm) : null, h("ul", {}, s.confirm.map((c) => h("li", {}, c))),
    s.unanswered.length ? h("ul", {}, s.unanswered.map((c) => h("li", {}, c))) : null,
    s.sources && s.sources.length ? h("h2", {}, L.summary_sources) : null, h("ul", {}, (s.sources || []).map((x) => h("li", {}, `${x.title} · ${x.url}`))),
    h("p", { class: "small" }, s.footer), h("p", {}, s.staff_line), h("p", { lang: "en" }, s.staff_line_en)].filter(Boolean));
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
  if (!["hi", "en", "hinglish"].includes(S.lang)) { S.lang = "hi"; showGate("language"); applyStrings(); return; }
  applyStrings();
  if (!S.modeChosen) { showGate("mode"); return; }
  startChat();
})();
