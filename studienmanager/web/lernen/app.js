/* Lernset – Oberfläche */
(() => {
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const main = $("#main");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = { view: "library", settings: null, library: null, session: null, setId: null, topics: [] };

/* ---------- Hilfsfunktionen ---------- */
const TOKEN = (document.querySelector('meta[name="app-token"]') || {}).content || "";
const PARAMS = new URLSearchParams(location.search);
if (PARAMS.get("embedded") === "1") document.body.classList.add("embedded");
async function api(path, body) {
  const opt = body === undefined ? { headers: {} } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  opt.headers["X-App-Token"] = TOKEN;
  const res = await fetch("/lernen" + path, opt);
  const data = await res.json().catch(() => ({ error: "Ungültige Antwort vom Programm" }));
  if (!res.ok || data.error) throw new Error(data.error || `Fehler ${res.status}`);
  return data;
}

function toast(msg, ms = 2600) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

function dialog(html, onMount) {
  const m = $("#modal");
  m.innerHTML = `<div class="dialog" role="dialog" aria-modal="true">${html}</div>`;
  m.hidden = false;
  const close = () => { m.hidden = true; m.innerHTML = ""; };
  m.onclick = (e) => { if (e.target === m) close(); };
  onMount && onMount(m, close);
  const f = $("button, input, textarea", m); f && f.focus();
  return close;
}

function confirmBox(title, text, okLabel = "OK", danger = false) {
  return new Promise((resolve) => {
    dialog(`<h2>${esc(title)}</h2><p>${esc(text)}</p><div class="row" style="justify-content:flex-end;margin-top:16px">
      <button class="btn" data-x="no">Abbrechen</button><button class="btn ${danger ? "danger" : "primary"}" data-x="yes">${esc(okLabel)}</button></div>`,
      (m, close) => m.addEventListener("click", (e) => {
        const b = e.target.closest("[data-x]"); if (!b) return;
        close(); resolve(b.dataset.x === "yes");
      }));
  });
}

function rel(ts) {
  if (!ts) return "nie";
  const d = (ts * 1000 - Date.now()) / 1000;
  const a = Math.abs(d), fut = d > 0;
  let s;
  if (a < 60) s = "gerade eben";
  else if (a < 3600) s = `${Math.round(a / 60)} min`;
  else if (a < 86400) s = `${Math.round(a / 3600)} h`;
  else { const days = Math.round(a / 86400); s = days === 1 ? (fut ? "morgen" : "gestern") : `${days} Tagen`; if (days === 1) return s; }
  if (s === "gerade eben") return s;
  return fut ? `in ${s}` : `vor ${s}`;
}
const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)} %`);
const typeName = { mc: "Multiple Choice", text: "Freitext", number: "Rechnung", code: "Code" };
const langName = { python: "Python", c: "C", cpp: "C++", java: "Java", javascript: "JavaScript", bash: "Bash", vhdl: "VHDL", verilog: "Verilog", asm: "Assembler" };
const cmMode = { python: "python", c: "text/x-csrc", cpp: "text/x-c++src", java: "text/x-java", javascript: "javascript", bash: "shell", vhdl: "vhdl", verilog: "text/x-verilog", asm: "gas" };
const langAlias = { py: "python", "c++": "cpp", js: "javascript", sh: "bash", shell: "bash", sv: "verilog", systemverilog: "verilog", s: "asm", assembler: "asm" };
const gradeNames = { 1: "Nochmal", 2: "Schwer", 3: "Gut", 4: "Leicht" };

/* Kleines Markdown: Absätze, **fett**, *kursiv*, `code`, ```code```, Listen */
function md(text) {
  const blocks = [];
  let src = String(text ?? "").replace(/```(\w+)?\n?([\s\S]*?)```/g, (_, lang, code) => {
    blocks.push(`<pre data-lang="${esc((lang || "").toLowerCase())}"><code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000${blocks.length - 1}\u0000`;
  });
  const inline = (s) => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
  const out = [];
  for (const para of src.split(/\n{2,}/)) {
    const lines = para.split("\n");
    if (/^\u0000\d+\u0000$/.test(para.trim())) { out.push(blocks[+para.trim().slice(1, -1)]); continue; }
    if (lines.every((l) => /^\s*[-*] /.test(l))) { out.push("<ul>" + lines.map((l) => `<li>${inline(l.replace(/^\s*[-*] /, ""))}</li>`).join("") + "</ul>"); continue; }
    if (lines.every((l) => /^\s*\d+[.)] /.test(l))) { out.push("<ol>" + lines.map((l) => `<li>${inline(l.replace(/^\s*\d+[.)] /, ""))}</li>`).join("") + "</ol>"); continue; }
    out.push("<p>" + lines.map((l) => l.replace(/\u0000(\d+)\u0000/g, (_, i) => blocks[+i]).split(/(<pre[\s\S]*?<\/pre>)/).map((x, j) => (j % 2 ? x : inline(x))).join("")).join("<br>") + "</p>");
  }
  return out.join("");
}

function highlight(root = document) {
  if (!window.CodeMirror || !CodeMirror.runMode) return;
  for (const pre of $$("pre[data-lang]", root)) {
    if (pre.dataset.done) continue;
    const mode = cmMode[pre.dataset.lang] || cmMode[langAlias[pre.dataset.lang]] || null;
    if (!mode) continue;
    const code = pre.textContent;
    const target = $("code", pre) || pre;
    target.textContent = "";
    CodeMirror.runMode(code, mode, target);
    pre.classList.add("cm-s-default");
    pre.dataset.done = "1";
  }
}

function applyTheme() {
  const t = PARAMS.get("theme") || state.settings?.theme || "auto";
  const dark = t === "dark" || (t === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);

function setNav(view) {
  $$(".nav").forEach((b) => { if (b.dataset.go === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
}

async function go(view, params = {}) {
  if (state.session && state.session.active && view !== "session") {
    const ok = await confirmBox("Sitzung verlassen?", "Bereits bewertete Fragen sind gespeichert. Die übrigen Fragen dieser Sitzung verfallen.", "Verlassen");
    if (!ok) return;
    endSession(false);
  }
  state.view = view;
  Object.assign(state, params);
  setNav(view);
  main.scrollTop = 0;
  try {
    if (view === "library") await renderLibrary();
    else if (view === "set") await renderSet();
    else if (view === "stats") await renderStats();
    else if (view === "settings") await renderSettings();
    else if (view === "help") await renderHelp();
  } catch (err) {
    main.innerHTML = `<div class="page"><h1>Etwas ist schiefgelaufen</h1><p class="muted">${esc(err.message)}</p><button class="btn" data-go="library">Zur Bibliothek</button></div>`;
  }
  main.focus();
}

document.addEventListener("click", (e) => {
  const g = e.target.closest("[data-go]");
  if (g) { e.preventDefault(); go(g.dataset.go, g.dataset.set ? { setId: g.dataset.set } : {}); }
});

/* ---------- Bibliothek ---------- */
async function renderLibrary() {
  const lib = await api("/api/library");
  state.library = lib;
  const due = lib.sets.reduce((a, s) => a + s.due, 0);
  const setsDue = lib.sets.filter((s) => s.due > 0).length;
  const newAvail = lib.sets.reduce((a, s) => a + s.new_available, 0);
  $("#side-foot").textContent = due ? `${due} Fragen fällig` : "Nichts fällig";
  const cards = lib.sets.map((s) => {
    const k = s.total ? (s.knowledge) : 0;
    const seen = s.total ? Math.round((s.seen / s.total) * 100) : 0;
    let next;
    if (!s.seen) next = `<span class="tag acc">Noch nicht begonnen</span>`;
    else if (s.due) next = `<span class="tag due">${s.due} fällig</span>`;
    else if (s.next_due) next = `<span class="tag">Nächste Wiederholung ${esc(rel(s.next_due))}</span>`;
    else next = `<span class="tag good">Alles erledigt</span>`;
    const exam = s.exam_days_left != null && s.exam_days_left >= 0
      ? `<span class="tag ${s.exam_days_left <= 7 ? "bad" : ""}">Prüfung ${s.exam_days_left === 0 ? "heute" : `in ${s.exam_days_left} T`}</span>` : "";
    return `<article class="card click" data-open="${esc(s.id)}" tabindex="0">
      <div class="spread" style="flex-wrap:nowrap"><div><h3 style="margin:0">${esc(s.title)}</h3><div class="muted small">${esc(s.subject || s.file)}</div></div>
      <div style="text-align:right"><div class="big">${k}<span style="font-size:15px"> %</span></div><div class="muted small">Wissen</div></div></div>
      <div class="bar" style="margin:12px 0 6px" title="${s.mastered} gemeistert, ${s.seen} gesehen von ${s.total}"><i class="k" style="width:${k}%"></i><i class="s" style="width:${Math.max(0, seen - k)}%"></i></div>
      <div class="muted small">${s.total} Fragen · ${s.seen} gelernt · ${s.mastered} gemeistert · zuletzt ${esc(rel(s.last_review))}</div>
      <div class="row" style="margin-top:10px">${next}${exam}${s.new_available && s.seen ? `<span class="tag">${s.new_available} neu</span>` : ""}${s.warnings.length ? `<span class="tag bad" title="${esc(s.warnings.join("\n"))}">${s.warnings.length} Hinweise</span>` : ""}</div>
      <div class="row" style="margin-top:12px"><button class="btn primary small" data-learn="${esc(s.id)}">${s.due || s.new_available ? "Jetzt lernen" : "Trotzdem üben"}</button></div>
    </article>`;
  }).join("");
  const problems = lib.problems.length ? `<div class="card" style="margin-top:18px;border-color:var(--bad)"><h3>Fehlerhafte Dateien</h3>${lib.problems.map((p) => `<p><b>${esc(p.file)}</b>: ${esc(p.error)}</p>`).join("")}</div>` : "";
  main.innerHTML = `<div class="page">
    <div class="spread"><div><h1>Bibliothek</h1>
      <p class="muted">${due ? `<b style="color:var(--ink)">${due} Fragen</b> in ${setsDue} Lernset${setsDue === 1 ? "" : "s"} sind heute fällig${newAvail ? `, dazu ${newAvail} neue` : ""}.` : newAvail ? `Nichts fällig – ${newAvail} neue Fragen warten.` : "Alles wiederholt. Gut gemacht."}</p></div>
      <div class="row"><button class="btn" id="imp">Lernset importieren</button><button class="btn" id="opendir">Ordner öffnen</button><button class="btn" id="reload">Neu laden</button></div></div>
    ${lib.sets.length ? `<div class="grid" style="margin-top:12px">${cards}</div>` : `<div class="card" style="margin-top:12px"><h3>Noch keine Lernsets</h3><p class="muted">Lege .LRNSET-Dateien in den Lernset-Ordner oder importiere sie hier.</p></div>`}
    <div class="drop" id="drop" style="margin-top:18px">.LRNSET-Dateien hierher ziehen, um sie zu importieren<br><span class="small">Ordner: ${esc(lib.sets_dir)}</span></div>
    ${problems}</div>`;
  $("#imp").onclick = () => $("#file-input").click();
  $("#opendir").onclick = () => api("/api/open", { what: "sets" });
  $("#reload").onclick = async () => { await api("/api/reload", {}); renderLibrary(); toast("Lernsets neu geladen"); };
  $$("[data-open]").forEach((el) => {
    el.addEventListener("click", (e) => { if (e.target.closest("[data-learn]")) return; go("set", { setId: el.dataset.open, topics: [] }); });
    el.addEventListener("keydown", (e) => { if (e.key === "Enter") go("set", { setId: el.dataset.open, topics: [] }); });
  });
  $$("[data-learn]").forEach((b) => b.onclick = () => {
    const s = lib.sets.find((x) => x.id === b.dataset.learn);
    startSession(s.id, s.due || s.new_available ? "learn" : "cram");
  });
  const drop = $("#drop");
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => importFiles(e.dataTransfer.files));
}

document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => { if (!e.target.closest("#drop")) { e.preventDefault(); if (e.dataTransfer.files.length) importFiles(e.dataTransfer.files); } });
$("#file-input").addEventListener("change", (e) => { importFiles(e.target.files); e.target.value = ""; });

async function importFiles(files) {
  for (const f of files) {
    const content = await f.text();
    let res = await api("/api/import", { filename: f.name, content });
    if (!res.ok && res.exists) {
      if (await confirmBox("Lernset ersetzen?", res.message, "Ersetzen")) res = await api("/api/import", { filename: f.name, content, overwrite: true });
      else continue;
    }
    if (res.ok) toast(`„${res.title}“ importiert (${res.questions} Fragen)`);
    else await confirmBox("Import fehlgeschlagen", `${f.name}: ${res.message}`, "OK");
  }
  if (state.view === "library") renderLibrary();
}

/* ---------- Lernset-Ansicht ---------- */
async function renderSet() {
  const d = await api(`/api/set?id=${encodeURIComponent(state.setId)}`);
  const s = d.summary;
  const tsel = new Set(state.topics || []);
  const modes = [
    ["learn", "Lernen", `${s.due} fällig + ${s.new_available} neu`, "Fällige Wiederholungen und neue Fragen im optimalen Rhythmus", !(s.due || s.new_available)],
    ["weak", "Schwächen üben", `${Math.min(20, s.seen)} Fragen`, "Fragen, die du oft falsch hattest oder bald vergisst", !s.seen],
    ["exam", "Prüfungssimulation", `${state.settings.exam_questions} Fragen · ${state.settings.exam_minutes} min`, "Mit Zeitlimit, Auswertung erst am Ende", false],
    ["cram", "Alles durchgehen", `${s.total} Fragen`, "Freies Üben – verändert deinen Wiederholungsplan nicht", false],
  ];
  const topicRows = d.topics.map((t) => `<tr><td>${esc(t.topic)}</td><td>${t.total}</td><td>${t.seen}</td><td>${t.due ? `<span class="tag due">${t.due}</span>` : "–"}</td>
    <td style="min-width:140px"><div class="bar"><i class="k" style="width:${t.knowledge}%"></i></div></td><td>${t.accuracy == null ? "–" : t.accuracy + " %"}</td></tr>`).join("");
  const stateName = { new: "neu", learning: "lernt", relearning: "wiederlernen", review: "Wiederholung" };
  const qRows = d.questions.map((q) => `<tr><td>${esc(typeName[q.type])}</td><td>${esc(q.topic)}</td><td>${esc(q.question)}</td>
    <td>${esc(stateName[q.state])}</td><td>${q.state === "new" ? "–" : esc(rel(q.due))}</td><td>${q.state === "new" ? "–" : q.retention + " %"}</td><td>${q.answered ? `${q.right}/${q.answered}` : "–"}</td></tr>`).join("");
  main.innerHTML = `<div class="page">
    <button class="btn small" data-go="library">← Bibliothek</button>
    <div class="spread" style="margin-top:14px"><div><h1>${esc(s.title)}</h1><p class="muted" style="max-width:62ch">${esc(s.description || s.subject)}</p></div>
      <div style="text-align:right"><div class="big">${s.knowledge}<span style="font-size:15px"> %</span></div><div class="muted small">geschätztes Wissen</div></div></div>
    <div class="stats4" style="margin:8px 0 18px">
      <div class="stat"><b>${s.due}</b><span>heute fällig</span></div><div class="stat"><b>${s.new}</b><span>noch neu</span></div>
      <div class="stat"><b>${s.seen}</b><span>gelernt</span></div><div class="stat"><b>${s.mastered}</b><span>gemeistert (≥ 21 Tage)</span></div></div>
    <h2>Lernmodus wählen</h2>
    <div class="row" style="margin-bottom:10px"><span class="muted small">Themen:</span>${s.topics.map((t) => `<button class="chip" data-topic="${esc(t)}" aria-pressed="${tsel.has(t)}">${esc(t)}</button>`).join("")}${tsel.size ? `<button class="chip" id="tclear">alle</button>` : ""}</div>
    <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(230px,1fr))">${modes.map(([m, t, c, desc, dis]) => `
      <button class="card click" data-mode="${m}" style="text-align:left;font:inherit;color:inherit;${dis ? "opacity:.55" : ""}"><h3 style="margin:0 0 2px">${t}</h3><div class="small" style="font-weight:600">${c}</div><div class="muted small" style="margin-top:4px">${desc}</div></button>`).join("")}</div>
    <div class="spread" style="margin-top:26px">
      <div class="card" style="flex:1 1 320px"><h3>Prüfungstermin</h3><p class="muted small">Mit Termin plant Lernset alle Wiederholungen so, dass jede Frage spätestens am Vortag noch einmal drankommt.</p>
        <div class="row"><input type="date" id="exam" value="${esc(s.exam_date)}"><button class="btn small" id="examsave">Speichern</button>${s.exam_source === "eigener Eintrag" ? `<button class="btn small" id="examdel">Eigenen Termin entfernen</button>` : ""}</div>
        ${s.exam_source ? `<p class="muted small" style="margin:6px 0 0">Quelle: ${esc(s.exam_source)}${s.exam_source.startsWith("Kalender") ? " – wird automatisch aus deinem Kalender übernommen." : ""}</p>` : ""}
        ${s.exam_days_left != null && s.exam_days_left >= 0 ? `<p style="margin:8px 0 0"><b>Noch ${s.exam_days_left} Tage.</b> ${s.new ? `${s.new} Fragen sind noch nie gelernt – das sind ${Math.ceil(s.new / Math.max(1, s.exam_days_left))} pro Tag.` : ""}</p>` : ""}</div>
      <div class="card" style="flex:1 1 320px"><h3>Datei</h3><p class="muted small">${esc(s.file)}${s.author ? ` · von ${esc(s.author)}` : ""} · zuletzt gelernt ${esc(rel(s.last_review))}</p>
        <div class="row"><button class="btn small" id="openset">Im Finder zeigen</button><button class="btn small danger" id="reset">Fortschritt zurücksetzen</button></div>
        ${s.warnings.length ? `<details style="margin-top:8px"><summary class="small">${s.warnings.length} Hinweise zur Datei</summary><ul class="small">${s.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></details>` : ""}</div>
    </div>
    <h2 style="margin-top:26px">Themen</h2>
    <div class="card scroll"><table><thead><tr><th>Thema</th><th>Fragen</th><th>gelernt</th><th>fällig</th><th>Wissen</th><th>Trefferquote</th></tr></thead><tbody>${topicRows}</tbody></table></div>
    <h2 style="margin-top:26px">Alle Fragen</h2>
    <div class="card scroll"><table><thead><tr><th>Typ</th><th>Thema</th><th>Frage</th><th>Stand</th><th>Fällig</th><th>Abruf</th><th>richtig</th></tr></thead><tbody>${qRows}</tbody></table></div>
  </div>`;
  $$("[data-topic]").forEach((b) => b.onclick = () => { const t = b.dataset.topic; tsel.has(t) ? tsel.delete(t) : tsel.add(t); state.topics = [...tsel]; renderSet(); });
  $("#tclear") && ($("#tclear").onclick = () => { state.topics = []; renderSet(); });
  $$("[data-mode]").forEach((b) => b.onclick = () => startSession(s.id, b.dataset.mode, state.topics));
  $("#examsave").onclick = async () => { await api("/api/set/exam-date", { set_id: s.id, date: $("#exam").value }); toast("Prüfungstermin gespeichert"); renderSet(); };
  $("#examdel") && ($("#examdel").onclick = async () => { await api("/api/set/exam-date", { set_id: s.id, date: "" }); renderSet(); });
  $("#openset").onclick = () => api("/api/open", { set_id: s.id });
  $("#reset").onclick = async () => {
    if (await confirmBox("Fortschritt löschen?", `Alle Lerndaten zu „${s.title}“ werden gelöscht. Die Datei selbst bleibt erhalten.`, "Löschen", true)) {
      await api("/api/set/reset", { set_id: s.id }); toast("Fortschritt zurückgesetzt"); renderSet();
    }
  };
}

/* ---------- Lernsitzung ---------- */
async function startSession(setId, mode, topics = [], extra = {}) {
  let data;
  try { data = await api("/api/session/start", { set_id: setId, mode, topics, ...extra }); }
  catch (err) { toast(err.message); return; }
  if (!data.questions.length) {
    toast(mode === "learn" ? "Gerade ist nichts fällig und das Tageslimit für neue Fragen ist erreicht." : "Keine passenden Fragen.");
    return;
  }
  state.view = "session"; setNav("");
  state.session = {
    id: data.session_id, mode, setId, set: data.set, queue: data.questions.slice(), total: data.questions.length,
    done: 0, answered: 0, correct: 0, log: [], active: true, started: Date.now(),
    exam: mode === "exam" ? { answers: {}, allQuestions: data.questions.slice(), deadline: Date.now() + data.exam_minutes * 60000 } : null,
  };
  if (state.session.exam) startExamTimer();
  showQuestion();
}

function endSession(render = true) {
  const s = state.session;
  if (!s) return;
  s.active = false;
  clearInterval(s.timer);
  api("/api/session/end", { session_id: s.id, answered: s.answered, correct: s.correct }).catch(() => {});
  if (render) renderSummary();
}

function sessionHeader() {
  const s = state.session;
  const modeName = { learn: "Lernen", new: "Neue Fragen", weak: "Schwächen üben", cram: "Alles durchgehen", exam: "Prüfungssimulation" }[s.mode];
  const prog = s.exam ? (Object.keys(s.exam.answers).length / s.total) : s.done / (s.done + s.queue.length || 1);
  return `<div class="spread"><div><div class="muted small">${esc(s.set.title)} · ${modeName}</div>
    <div style="font-weight:700">${s.exam ? `Frage ${Math.min(s.total, Object.keys(s.exam.answers).length + 1)} von ${s.total}` : `${s.queue.length} übrig · ${s.answered} beantwortet`}</div></div>
    <div class="row">${s.exam ? `<span class="timer" id="timer"></span>` : ""}<button class="btn small" id="quit">${s.exam ? "Abgeben" : "Beenden"}</button></div></div>
    <div class="progress"><i style="width:${Math.round(prog * 100)}%"></i></div>`;
}

function showQuestion() {
  const s = state.session;
  if (!s.queue.length) {
    if (s.exam) return finishExam();
    return endSession(true);
  }
  const q = s.queue[0];
  s.q = q; s.qStart = Date.now(); s.result = null; s.selected = new Set(); s.editor = null;
  const meta = `<div class="row" style="margin-bottom:10px"><span class="tag acc">${esc(typeName[q.type])}${q.type === "code" ? " · " + esc(langName[q.language]) : ""}</span><span class="tag">${esc(q.topic)}</span>${q.state === "new" ? `<span class="tag good">neu</span>` : ""}</div>`;
  let body = "";
  if (q.type === "mc") {
    body = `<div class="opts" role="${q.multi ? "group" : "radiogroup"}">${q.options.map((o, i) => `<button class="opt" role="${q.multi ? "checkbox" : "radio"}" aria-checked="false" data-opt="${o.index}"><span class="n">${i + 1}</span><span>${md(o.text).replace(/^<p>|<\/p>$/g, "")}</span></button>`).join("")}</div>
      ${q.multi ? `<p class="muted small">Mehrere Antworten können richtig sein.</p>` : ""}`;
  } else if (q.type === "text") {
    body = `<textarea id="ans" placeholder="Deine Antwort in eigenen Worten …" style="margin-top:14px"></textarea>`;
  } else if (q.type === "number") {
    body = `<div class="row" style="margin-top:14px"><input type="text" id="ans" inputmode="decimal" autocomplete="off" placeholder="z. B. 3,25k oder 17,5 m" style="font-size:18px;width:240px">${q.unit ? `<span style="font-size:18px;font-weight:600">${esc(q.unit)}</span>` : ""}</div>
      <p class="muted small">Komma oder Punkt, Vorsilben wie m, k, µ und Zehnerpotenzen (1e-3) sind erlaubt.</p>`;
  } else if (q.type === "code") {
    body = `<div class="editor"><div class="bar2"><span>${esc(langName[q.language])} · Tab rückt ein · ⌘/ kommentiert · ⌘⏎ testet</span><span id="cursor"></span></div><textarea id="code"></textarea></div>
      ${q.test_names.length ? `<p class="muted small" style="margin:8px 0 0">Tests: ${q.test_names.map((t) => `<code>${esc(t)}</code>`).join(" ")}</p>` : ""}
      <div id="runout"></div>`;
  }
  const isExam = !!s.exam;
  main.innerHTML = `<div class="session">${sessionHeader()}
    <div class="qcard">${meta}<div class="qtext">${md(q.question)}</div>${body}
      <div id="fb"></div>
      <div class="row" id="actions" style="margin-top:16px">
        ${q.type === "code" && !isExam ? `<button class="btn" id="run">Tests ausführen <span class="kbd">⌘⏎</span></button>` : ""}
        <button class="btn primary" id="check">${isExam ? "Weiter" : q.type === "code" ? "Abschließen" : "Prüfen"} <span class="kbd">${q.type === "code" && !isExam ? "⇧⌘⏎" : q.type === "text" || q.type === "code" ? "⌘⏎" : "⏎"}</span></button>
        ${q.hint && !isExam ? `<button class="btn" id="hint">Tipp</button>` : ""}
        ${!isExam ? `<button class="btn" id="skip">Weiß ich nicht</button>` : ""}
      </div></div></div>`;
  highlight(main);
  $("#quit").onclick = async () => {
    if (s.exam) { if (await confirmBox("Prüfung abgeben?", "Nicht beantwortete Fragen zählen als falsch.", "Abgeben")) finishExam(); }
    else endSession(true);
  };
  $("#check").onclick = () => submit();
  $("#hint") && ($("#hint").onclick = () => { $("#fb").innerHTML = `<div class="feedback"><h4>Tipp</h4>${md(q.hint)}</div>`; highlight($("#fb")); });
  $("#skip") && ($("#skip").onclick = () => submit(true));
  if (q.type === "mc") {
    $$(".opt").forEach((b) => b.onclick = () => toggleOpt(+b.dataset.opt));
  }
  if (q.type === "code") {
    const ta = $("#code");
    ta.value = (s.exam && s.exam.answers[q.id]) || q.starter || "";
    const cm = CodeMirror.fromTextArea(ta, {
      mode: cmMode[q.language], lineNumbers: true, indentUnit: 4, tabSize: 4, indentWithTabs: false,
      smartIndent: true, electricChars: true, matchBrackets: true, autoCloseBrackets: true, styleActiveLine: true,
      lineWrapping: false, viewportMargin: Infinity,
      extraKeys: {
        Tab: (c) => c.somethingSelected() ? c.indentSelection("add") : c.replaceSelection(" ".repeat(c.getOption("indentUnit"))),
        "Shift-Tab": (c) => c.indentSelection("subtract"),
        "Cmd-/": "toggleComment", "Ctrl-/": "toggleComment",
        "Cmd-Enter": () => (s.exam ? submit() : runTests()), "Ctrl-Enter": () => (s.exam ? submit() : runTests()),
        "Shift-Cmd-Enter": () => submit(), "Shift-Ctrl-Enter": () => submit(),
      },
    });
    cm.getWrapperElement().style.fontSize = (state.settings.editor_font_size || 14) + "px";
    cm.on("cursorActivity", () => { const p = cm.getCursor(); $("#cursor").textContent = `Zeile ${p.line + 1}, Spalte ${p.ch + 1}`; });
    s.editor = cm;
    setTimeout(() => { cm.refresh(); cm.focus(); cm.setCursor(cm.lineCount(), 0); }, 30);
    $("#run") && ($("#run").onclick = runTests);
  } else {
    const a = $("#ans");
    if (a) { if (s.exam && s.exam.answers[q.id] != null) a.value = s.exam.answers[q.id]; setTimeout(() => a.focus(), 30); }
  }
}

function toggleOpt(index) {
  const s = state.session;
  if (s.result) return;
  if (s.q.multi) { s.selected.has(index) ? s.selected.delete(index) : s.selected.add(index); }
  else { s.selected = new Set([index]); }
  $$(".opt").forEach((b) => b.setAttribute("aria-checked", s.selected.has(+b.dataset.opt)));
}

function currentAnswer() {
  const s = state.session, q = s.q;
  if (q.type === "mc") return [...s.selected];
  if (q.type === "code") return s.editor ? s.editor.getValue() : "";
  return $("#ans") ? $("#ans").value : "";
}

function renderTests(run) {
  if (!run) return "";
  const rows = (run.tests || []).map((t) => `<div class="test ${t.ok ? "ok" : "no"}"><span class="mark">${t.ok ? "✓" : "✗"}</span><div><b>${esc(t.name)}</b>
    ${t.ok ? "" : `${t.error ? `<pre>${esc(t.error)}</pre>` : ""}${t.expected != null && !t.error ? `<div class="small">erwartet: <code>${esc(t.expected)}</code> · erhalten: <code>${esc(t.got ?? "")}</code></div>` : ""}`}</div></div>`).join("");
  return `<div class="feedback ${run.ok ? "good" : run.passed ? "mid" : "bad"}"><h4>${esc(run.message)}</h4>
    ${run.compile_output ? `<pre>${esc(run.compile_output)}</pre>` : ""}<div class="tests">${rows}</div></div>`;
}

async function runTests() {
  const s = state.session;
  const btn = $("#run"); if (!btn || s.result) return;
  btn.disabled = true; btn.textContent = "Teste …";
  try {
    const res = await api("/api/grade", { set_id: s.setId, qid: s.q.id, answer: currentAnswer() });
    s.lastRun = res;
    $("#runout").innerHTML = res.run ? renderTests(res.run) : `<div class="feedback">${esc(res.message)}</div>`;
  } catch (err) { toast(err.message); }
  btn.disabled = false; btn.innerHTML = `Tests ausführen <span class="kbd">⌘⏎</span>`;
}

async function submit(dontKnow = false) {
  const s = state.session, q = s.q;
  if (s.result || s.busy) return;
  const answer = dontKnow ? (q.type === "mc" ? [] : "") : currentAnswer();
  if (s.exam) {
    s.exam.answers[q.id] = answer;
    s.queue.shift(); s.done++;
    showQuestion();
    return;
  }
  if (!dontKnow && q.type === "mc" && !answer.length) { toast("Wähle zuerst eine Antwort."); return; }
  s.busy = true;
  $("#check").disabled = true;
  let res;
  try { res = await api("/api/grade", { set_id: s.setId, qid: q.id, answer }); }
  catch (err) { toast(err.message); s.busy = false; $("#check").disabled = false; return; }
  s.busy = false;
  if (dontKnow) { res.suggested = 1; res.correct = false; }
  s.result = res;
  s.duration = (Date.now() - s.qStart) / 1000;
  if (s.editor) s.editor.setOption("readOnly", true);
  $$("#ans").forEach((a) => (a.readOnly = true));
  showFeedback(res, dontKnow);
}

function showFeedback(res, dontKnow) {
  const s = state.session, q = s.q;
  const tone = res.correct === true ? "good" : res.correct === false ? "bad" : "mid";
  let html = "";
  if (q.type === "mc") {
    $$(".opt").forEach((b) => {
      const i = +b.dataset.opt;
      if (res.correct_options.includes(i)) b.classList.add("right");
      else if (res.chosen.includes(i)) b.classList.add("wrong");
    });
    html = `<div class="feedback ${tone}"><h4>${res.correct ? "Richtig" : dontKnow ? "Richtige Antwort markiert" : "Leider falsch"}</h4>${res.explanation ? md(res.explanation) : ""}</div>`;
  } else if (q.type === "text") {
    html = `<div class="feedback ${tone}"><h4>${esc(res.message)}</h4>
      ${res.found?.length || res.missing?.length ? `<div>${res.found.map((k) => `<span class="kw y">✓ ${esc(k)}</span>`).join("")}${res.missing.map((k) => `<span class="kw n">✗ ${esc(k)}</span>`).join("")}</div>` : ""}
      <h4 style="margin-top:10px">Musterlösung</h4>${md(res.model_answer)}${res.explanation ? `<h4 style="margin-top:10px">Erklärung</h4>${md(res.explanation)}` : ""}</div>`;
  } else if (q.type === "number") {
    html = `<div class="feedback ${tone}"><h4>${esc(res.message)} ${res.parsed ? `Deine Eingabe: ${esc(res.parsed)}` : ""}</h4>
      <div>Richtig: <b>${esc(res.expected)}</b></div>${res.hint_prefix ? `<p><b>${esc(res.hint_prefix)}</b></p>` : ""}
      ${res.solution ? `<h4 style="margin-top:10px">Lösungsweg</h4>${md(res.solution)}` : ""}${res.explanation ? md(res.explanation) : ""}</div>`;
  } else {
    html = (res.run ? renderTests(res.run) : `<div class="feedback ${tone}"><h4>${esc(res.message)}</h4></div>`) +
      (res.solution ? `<div class="feedback" style="margin-top:10px"><h4>Musterlösung</h4><pre data-lang="${esc(q.language)}"><code>${esc(res.solution)}</code></pre>${res.explanation ? md(res.explanation) : ""}</div>` : res.explanation ? `<div class="feedback">${md(res.explanation)}</div>` : "");
    $("#runout") && ($("#runout").innerHTML = "");
  }
  const learnMode = ["learn", "new", "weak"].includes(s.mode);
  const sug = res.suggested;
  const grades = [1, 2, 3, 4].map((g) => `<button class="grade g${g} ${sug === g ? "sug" : ""}" data-grade="${g}"><b>${gradeNames[g]} <span class="kbd">${g}</span></b><span>${learnMode && res.preview ? esc(res.preview[g]) : { 1: "nochmal üben", 2: "mühsam", 3: "gewusst", 4: "sofort gewusst" }[g]}</span></button>`).join("");
  $("#fb").innerHTML = html + `<p class="muted small" style="margin:14px 0 0">${sug ? `Vorschlag: <b>${gradeNames[sug]}</b>. ` : ""}Wie gut wusstest du es? Danach kommt die Frage ${learnMode ? "wieder, wenn du sie sonst vergessen würdest" : "in dieser Runde ggf. noch einmal"}.</p><div class="grades">${grades}</div>`;
  $("#actions").innerHTML = "";
  highlight($("#fb"));
  $$("[data-grade]").forEach((b) => b.onclick = () => rate(+b.dataset.grade));
  if (s.editor) s.editor.getInputField().blur();
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  const focusBtn = $(`[data-grade="${sug || 3}"]`); if (focusBtn) focusBtn.focus({ preventScroll: true });
  $("#fb").scrollIntoView({ block: "nearest", behavior: "smooth" });
}

async function rate(grade) {
  const s = state.session, q = s.q, res = s.result;
  if (!res || s.busy) return;
  s.busy = true;
  const correct = res.correct === null || res.correct === undefined ? grade >= 3 : res.correct && grade >= 2;
  let rv = { requeue: false };
  try { rv = await api("/api/review", { set_id: s.setId, qid: q.id, grade, correct, mode: s.mode, duration: s.duration }); }
  catch (err) { toast(err.message); }
  s.busy = false;
  const first = !s.log.some((l) => l.id === q.id);
  if (first) { s.answered++; if (correct) s.correct++; }
  s.log.push({ id: q.id, question: q.question, topic: q.topic, grade, correct, next: rv.next });
  s.queue.shift(); s.done++;
  const again = rv.requeue || (s.mode === "cram" && grade === 1);
  if (again) {
    const pos = Math.min(s.queue.length, grade === 1 ? 3 : 6);
    s.queue.splice(pos, 0, { ...q, state: "learning" });
  }
  showQuestion();
}

document.addEventListener("keydown", (e) => {
  const s = state.session;
  if (state.view !== "session" || !s || !s.active) return;
  if (!$("#modal").hidden) return;
  const inField = e.target.matches("textarea, input") || e.target.closest(".CodeMirror");
  if (s.result) {
    // Nach der Antwort sind alle Eingabefelder gesperrt – Tasten gehen an die Bewertung.
    if (["1", "2", "3", "4"].includes(e.key) && !e.metaKey && !e.ctrlKey) { e.preventDefault(); rate(+e.key); }
    if (e.key === "Enter" && s.result.suggested && !e.target.closest("button")) { e.preventDefault(); rate(s.result.suggested); }
    return;
  }
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.target.closest(".CodeMirror")) { e.preventDefault(); submit(); return; }
  if (inField) { if (e.key === "Enter" && e.target.matches("input")) { e.preventDefault(); submit(); } return; }
  if (s.q?.type === "mc" && /^[1-9]$/.test(e.key)) { const b = $$(".opt")[+e.key - 1]; if (b) toggleOpt(+b.dataset.opt); }
  if (e.key === "Enter") { e.preventDefault(); submit(); }
});

/* ---------- Prüfungsmodus ---------- */
function startExamTimer() {
  const s = state.session;
  const tick = () => {
    const left = Math.max(0, s.exam.deadline - Date.now());
    const el = $("#timer");
    if (el) { const m = Math.floor(left / 60000), sec = Math.floor((left % 60000) / 1000); el.textContent = `${m}:${String(sec).padStart(2, "0")}`; el.classList.toggle("low", left < 120000); }
    if (left <= 0) { clearInterval(s.timer); toast("Zeit abgelaufen"); finishExam(); }
  };
  s.timer = setInterval(tick, 500); tick();
}

async function finishExam() {
  const s = state.session;
  if (!s || s.exam.finished) return;
  s.exam.finished = true; clearInterval(s.timer);
  main.innerHTML = `<div class="session"><h1>Auswertung …</h1><p class="muted">Antworten werden geprüft (Code-Tests laufen).</p></div>`;
  const qs = s.exam.allQuestions;
  const results = [];
  for (const q of qs) {
    const ans = s.exam.answers[q.id];
    let res;
    if (ans === undefined || (Array.isArray(ans) && !ans.length) || ans === "") res = { correct: false, message: "Nicht beantwortet", suggested: 1, skipped: true };
    else { try { res = await api("/api/grade", { set_id: s.setId, qid: q.id, answer: ans }); } catch (err) { res = { correct: false, message: err.message }; } }
    results.push({ q, ans, res, self: res.correct });
  }
  s.exam.results = results;
  renderExamResults();
}

function renderExamResults() {
  const s = state.session, results = s.exam.results;
  const open = results.filter((r) => r.self === null || r.self === undefined);
  const right = results.filter((r) => r.self === true).length;
  const minutes = Math.round((Date.now() - s.started) / 60000);
  const rows = results.map((r, i) => {
    const q = r.q, res = r.res;
    let detail = "";
    if (q.type === "mc") detail = `<div class="small">Richtig: ${res.correct_options ? res.correct_options.map((k) => esc(res.options[k])).join(" · ") : ""}</div>`;
    if (q.type === "number") detail = `<div class="small">Deine Eingabe: ${esc(r.ans || "–")} · richtig: <b>${esc(res.expected || "")}</b></div>${res.solution ? `<div class="small">${md(res.solution)}</div>` : ""}`;
    if (q.type === "text") detail = `<div class="small"><b>Deine Antwort:</b> ${esc(r.ans || "–")}</div><div class="small"><b>Musterlösung:</b> ${md(res.model_answer || "")}</div>`;
    if (q.type === "code") detail = `${res.run ? `<div class="small">${esc(res.run.message)}</div>` : `<div class="small">${esc(res.message || "")}</div>`}${res.solution ? `<details><summary class="small">Musterlösung</summary><pre data-lang="${esc(q.language)}"><code>${esc(res.solution)}</code></pre></details>` : ""}`;
    const selfBtns = (r.self === null || r.self === undefined || r.manual || q.type === "text") && !r.res.skipped
      ? `<div class="row" style="margin-top:6px"><span class="small">Selbst bewerten:</span><button class="chip" data-self="${i}" data-v="1" aria-pressed="${r.self === true}">richtig</button><button class="chip" data-self="${i}" data-v="0" aria-pressed="${r.self === false}">falsch</button></div>` : "";
    const mark = r.self === true ? `<span class="tag good">richtig</span>` : r.self === false ? `<span class="tag bad">${r.res.skipped ? "nicht beantwortet" : "falsch"}</span>` : `<span class="tag due">selbst bewerten</span>`;
    return `<div class="card" style="margin-bottom:10px"><div class="spread"><div class="small muted">${i + 1}. ${esc(typeName[q.type])} · ${esc(q.topic)}</div>${mark}</div><div class="qtext" style="font-size:15px">${md(q.question)}</div>${detail}${selfBtns}</div>`;
  }).join("");
  const graded = results.length - open.length;
  main.innerHTML = `<div class="session"><h1>Prüfungsergebnis</h1>
    <div class="stats4" style="margin:12px 0 18px"><div class="stat"><b>${right} / ${results.length}</b><span>richtig</span></div>
      <div class="stat"><b>${results.length ? Math.round(right / results.length * 100) : 0} %</b><span>Quote</span></div>
      <div class="stat"><b>${minutes} min</b><span>Zeit</span></div><div class="stat"><b>${open.length}</b><span>noch selbst bewerten</span></div></div>
    <div class="row" style="margin-bottom:16px"><button class="btn primary" id="exdone" ${open.length ? "disabled" : ""}>Ergebnis speichern</button>
      <button class="btn" id="exwrong">Falsche jetzt üben</button><button class="btn" data-go="set" data-set="${esc(s.setId)}">Zum Lernset</button></div>
    ${rows}</div>`;
  highlight(main);
  $$("[data-self]").forEach((b) => b.onclick = () => { const r = results[+b.dataset.self]; r.self = b.dataset.v === "1"; r.manual = true; renderExamResults(); });
  $("#exdone").onclick = () => saveExam(true);
  $("#exwrong").onclick = async () => {
    await saveExam(false);
    const ids = results.filter((r) => r.self !== true).map((r) => r.q.id);
    if (!ids.length) { toast("Alles richtig – nichts zu üben."); return; }
    startSession(s.setId, "cram", [], { qids: ids });
  };
}

async function saveExam(render) {
  const s = state.session;
  if (!s.exam.saved) {
    s.exam.saved = true;
    for (const r of s.exam.results) {
      await api("/api/review", { set_id: s.setId, qid: r.q.id, grade: null, correct: r.self === true, mode: "exam", duration: null }).catch(() => {});
    }
    s.answered = s.exam.results.length; s.correct = s.exam.results.filter((r) => r.self === true).length;
    endSession(false);
  }
  if (render) { toast("Prüfungsergebnis gespeichert"); go("set", { setId: s.setId }); }
}

/* ---------- Zusammenfassung ---------- */
function renderSummary() {
  const s = state.session;
  const mins = Math.max(1, Math.round((Date.now() - s.started) / 60000));
  const firstTry = {};
  for (const l of s.log) if (!(l.id in firstTry)) firstTry[l.id] = l;
  const items = Object.values(firstTry);
  const wrong = items.filter((l) => !l.correct);
  const byTopic = {};
  for (const l of items) { const t = byTopic[l.topic] || (byTopic[l.topic] = { n: 0, r: 0 }); t.n++; t.r += l.correct ? 1 : 0; }
  main.innerHTML = `<div class="session"><h1>${items.length ? "Sitzung geschafft" : "Sitzung beendet"}</h1>
    <div class="stats4" style="margin:12px 0 18px"><div class="stat"><b>${items.length}</b><span>Fragen</span></div>
      <div class="stat"><b>${items.length ? Math.round((items.length - wrong.length) / items.length * 100) : 0} %</b><span>beim ersten Versuch richtig</span></div>
      <div class="stat"><b>${s.log.length}</b><span>Antworten inkl. Wiederholungen</span></div><div class="stat"><b>${mins} min</b><span>Lernzeit</span></div></div>
    ${Object.keys(byTopic).length ? `<div class="card"><h3>Nach Thema</h3><table><tbody>${Object.entries(byTopic).map(([t, v]) => `<tr><td>${esc(t)}</td><td style="width:50%"><div class="bar"><i class="k" style="width:${Math.round(v.r / v.n * 100)}%"></i></div></td><td>${v.r}/${v.n}</td></tr>`).join("")}</tbody></table></div>` : ""}
    ${wrong.length ? `<div class="card" style="margin-top:12px"><h3>Daran solltest du arbeiten</h3><ul>${wrong.map((l) => `<li>${esc(l.question.slice(0, 140))}</li>`).join("")}</ul></div>` : ""}
    <div class="row" style="margin-top:18px"><button class="btn primary" data-go="set" data-set="${esc(s.setId)}">Zum Lernset</button><button class="btn" data-go="library">Bibliothek</button>
    ${wrong.length ? `<button class="btn" id="again">Fehler nochmal üben</button>` : ""}</div></div>`;
  $("#again") && ($("#again").onclick = () => startSession(s.setId, "cram", [], { qids: wrong.map((l) => l.id) }));
}

/* ---------- Statistik ---------- */
async function renderStats() {
  const st = await api("/api/stats");
  const days = [];
  const today = new Date(st.today + "T12:00:00");
  const start = new Date(today); start.setDate(start.getDate() - (7 * 16 + ((today.getDay() + 6) % 7)));
  for (let d = new Date(start); d <= today; d.setDate(d.getDate() + 1)) {
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const v = st.per_day[key];
    const n = v ? v.n : 0;
    const lvl = n === 0 ? 0 : n < 10 ? 1 : n < 30 ? 2 : n < 60 ? 3 : 4;
    days.push(`<i class="l${lvl}" title="${d.toLocaleDateString("de-DE")}: ${n} Antworten${v && v.graded ? `, ${Math.round(v.right / v.graded * 100)} % richtig` : ""}"></i>`);
  }
  const todayKey = st.today;
  const t = st.per_day[todayKey] || { n: 0, right: 0, graded: 0, seconds: 0 };
  const maxF = Math.max(1, ...st.forecast);
  const fl = st.forecast.map((n, i) => {
    const d = new Date(today); d.setDate(d.getDate() + i);
    return `<div title="${n} Fragen"><span>${n || ""}</span><i style="height:${(n / maxF) * 100}%"></i><span>${i === 0 ? "heute" : d.toLocaleDateString("de-DE", { weekday: "short" })}</span></div>`;
  }).join("");
  main.innerHTML = `<div class="page"><h1>Statistik</h1>
    <div class="stats4" style="margin:8px 0 18px"><div class="stat"><b>${st.streak}</b><span>Tage in Folge gelernt</span></div>
      <div class="stat"><b>${t.n}</b><span>Antworten heute</span></div><div class="stat"><b>${t.graded ? Math.round(t.right / t.graded * 100) + " %" : "–"}</b><span>heute richtig</span></div>
      <div class="stat"><b>${st.total_reviews}</b><span>Antworten insgesamt</span></div></div>
    <div class="card"><h3>Lernaktivität der letzten 17 Wochen</h3><div class="scroll"><div class="heat">${days.join("")}</div></div><p class="muted small">Jedes Kästchen ist ein Tag (Mo oben). Je dunkler, desto mehr Antworten.</p></div>
    <div class="card" style="margin-top:14px"><h3>Anstehende Wiederholungen (14 Tage)</h3><div class="fbars">${fl}</div></div>
    <div class="card" style="margin-top:14px"><h3>Lernsets</h3><table><thead><tr><th>Lernset</th><th>Wissen</th><th></th><th>fällig</th><th>Trefferquote 7 T</th><th>zuletzt</th></tr></thead><tbody>
    ${st.sets.map((s) => `<tr><td><a href="#" data-go="set" data-set="${esc(s.id)}">${esc(s.title)}</a></td><td style="width:30%"><div class="bar"><i class="k" style="width:${s.knowledge}%"></i></div></td><td>${s.knowledge} %</td><td>${s.due}</td><td>${pct(s.accuracy7)}</td><td>${esc(rel(s.last_review))}</td></tr>`).join("")}
    </tbody></table></div></div>`;
}

/* ---------- Einstellungen ---------- */
async function renderSettings() {
  const d = await api("/api/settings");
  state.settings = d.settings;
  const v = d.settings;
  const time = `${String(v.reminder_hour).padStart(2, "0")}:${String(v.reminder_minute).padStart(2, "0")}`;
  main.innerHTML = `<div class="page"><h1>Einstellungen</h1>
    <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(340px,1fr))">
    <div class="card"><h3>Lernsets</h3>
      <label class="field">Ordner mit .LRNSET-Dateien<input type="text" id="sets_dir" value="${esc(v.sets_dir)}" placeholder="${esc(d.sets_dir)}"></label>
      <p class="muted small">Leer lassen für den Standardordner: ${esc(d.sets_dir)}</p>
      <div class="row"><button class="btn small" id="opensets">Ordner öffnen</button></div></div>
    <div class="card"><h3>Lernen</h3>
      <label class="field">Neue Fragen pro Tag und Lernset<input type="number" id="new_per_day" min="0" max="500" value="${v.new_per_day}"></label>
      <label class="field" style="margin-top:10px">Höchstens Fragen pro Sitzung<input type="number" id="max_reviews_per_session" min="10" max="2000" value="${v.max_reviews_per_session}"></label>
      <label class="field" style="margin-top:10px">Prüfungssimulation: Fragen<input type="number" id="exam_questions" min="5" max="200" value="${v.exam_questions}"></label>
      <label class="field" style="margin-top:10px">Prüfungssimulation: Minuten<input type="number" id="exam_minutes" min="5" max="300" value="${v.exam_minutes}"></label></div>
    <div class="card"><h3>Erinnerungen</h3>
      <label class="toggle"><input type="checkbox" id="notifications" ${v.notifications ? "checked" : ""}> Benachrichtigen, wenn Wiederholungen fällig sind</label>
      <label class="field" style="margin-top:10px">Tägliche Erinnerung um<input type="time" id="rtime" value="${time}"></label>
      <p class="muted small">Ab dieser Uhrzeit wirst du einmal am Tag an fällige Fragen erinnert. Bei geschlossenem Programm nur, wenn im Studiums-Manager unter Einstellungen „Auch erinnern, wenn das Programm geschlossen ist“ an ist.</p>
      <div class="row"><button class="btn small" id="testn">Test-Benachrichtigung</button></div></div>
    <div class="card"><h3>Darstellung</h3>
      <label class="field" ${PARAMS.get("embedded") === "1" ? "hidden" : ""}>Farbschema<select id="theme"><option value="auto">wie das System</option><option value="light">hell</option><option value="dark">dunkel</option></select></label>
      <label class="field" style="margin-top:10px">Schriftgröße im Code-Editor<input type="number" id="editor_font_size" min="10" max="24" value="${v.editor_font_size}"></label></div>
    </div>
    <div class="row" style="margin-top:16px"><button class="btn primary" id="save">Speichern</button></div>
    <p class="muted small" style="margin-top:24px">Lernfunktion ${esc(d.version)} · Fortschritt gespeichert in ${esc(d.data_dir)}</p></div>`;
  $("#theme").value = v.theme;
  $("#opensets").onclick = () => api("/api/open", { what: "sets" });
  $("#save").onclick = async () => {
    const [h, m] = $("#rtime").value.split(":").map(Number);
    const res = await api("/api/settings", { settings: {
      sets_dir: $("#sets_dir").value.trim(), new_per_day: +$("#new_per_day").value, max_reviews_per_session: +$("#max_reviews_per_session").value,
      exam_questions: +$("#exam_questions").value, exam_minutes: +$("#exam_minutes").value, notifications: $("#notifications").checked,
      reminder_hour: h || 0, reminder_minute: m || 0, theme: $("#theme").value, editor_font_size: +$("#editor_font_size").value } });
    state.settings = res.settings; applyTheme(); toast(res.message || "Gespeichert");
  };
  $("#testn").onclick = async () => { const r = await api("/api/notify/test", {}); toast(r.ok ? "Benachrichtigung gesendet" : "Konnte keine Benachrichtigung senden"); };
}

/* ---------- Hilfe ---------- */
async function renderHelp() {
  let tpl = "";
  try { tpl = (await api("/api/template")).content; } catch (e) { tpl = ""; }
  main.innerHTML = `<div class="page"><h1>Format &amp; Hilfe</h1>
    <div class="card"><h3>So lernst du mit Lernset</h3>${md(`- **Lernen** zeigt fällige Wiederholungen und neue Fragen. Nach jeder Antwort bewertest du dich: **Nochmal**, **Schwer**, **Gut** oder **Leicht** (Tasten 1–4). Lernset schlägt eine Bewertung vor.
- Je besser du eine Frage kannst, desto größer wird der Abstand bis zur nächsten Wiederholung (Spaced Repetition). Falsche Fragen kommen in derselben Sitzung wieder.
- **Prüfungstermin** im Lernset eintragen: Dann kommt jede Frage spätestens am Vortag noch einmal.
- **Prüfungssimulation**: Zeitlimit, Auswertung erst am Ende, verändert deinen Plan nicht.
- Code-Fragen: **Tab** rückt ein, Klammern schließen sich selbst, **⌘/** kommentiert, **⌘⏎** führt die Tests aus.
- Zahlen-Fragen verstehen Komma und Punkt, Vorsilben (m, k, µ, M) und \`1e-3\`.`)}</div>
    <div class="card" style="margin-top:14px"><h3>Das .LRNSET-Format</h3>${md(`Ein Lernset ist eine Textdatei im JSON-Format mit der Endung **.LRNSET**. Fragetypen: \`mc\` (Multiple Choice), \`text\` (Freitext mit Schlüsselwörtern), \`number\` (Rechenaufgabe mit Toleranz und Einheit) und \`code\` (Python, C, C++, Java, JavaScript und Bash mit automatischen Tests; VHDL, Verilog und Assembler mit Syntaxhervorhebung und Selbstbewertung). Die vollständige Beschreibung steht in **LRNSET_FORMAT.md** im Programmordner. Unten eine Vorlage mit allen Fragetypen.`)}
      <div class="row" style="margin:10px 0"><button class="btn small" id="copytpl">Vorlage kopieren</button><button class="btn small" id="openapp">Ordner mit LRNSET_FORMAT.md öffnen</button></div>
      <pre style="max-height:460px;overflow:auto"><code>${esc(tpl)}</code></pre></div></div>`;
  $("#copytpl").onclick = async () => { try { await navigator.clipboard.writeText(tpl); toast("Vorlage kopiert"); } catch (e) { toast("Kopieren nicht möglich"); } };
  $("#openapp").onclick = () => api("/api/open", { what: "app" });
}

/* ---------- Start ---------- */
(async () => {
  try {
    const d = await api("/api/settings");
    state.settings = d.settings;
  } catch (e) { state.settings = { theme: "auto", exam_questions: 20, exam_minutes: 30, editor_font_size: 14 }; }
  applyTheme();
  const startSet = PARAMS.get("set");
  go(startSet ? "set" : "library", startSet ? { setId: startSet } : {});
  // Der Studiums-Manager kann ein bestimmtes Lernset öffnen (z. B. aus der Modulseite).
  window.addEventListener("message", (e) => {
    if (e.origin !== location.origin || !e.data || typeof e.data !== "object") return;
    if (e.data.type === "lernen:open-set" && typeof e.data.setId === "string") go("set", { setId: e.data.setId });
    if (e.data.type === "lernen:theme") { PARAMS.set("theme", e.data.theme); applyTheme(); }
  });
})();
})();
