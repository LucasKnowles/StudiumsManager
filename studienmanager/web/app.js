"use strict";
/* Studiums-Manager – Oberfläche (ohne Framework). Alle fremden Texte werden als Text gesetzt, nie als HTML. */

const TOKEN = document.querySelector('meta[name="app-token"]').content;
const $main = document.getElementById("main");
const $modal = document.getElementById("modal");
const $toast = document.getElementById("toast");
const $file = document.getElementById("file-input");

/* localStorage kann fehlen oder gesperrt sein (z. B. eingebettetes Fenster im privaten Modus).
   Dann gelten die Einstellungen nur bis zum Schließen, die Oberfläche läuft aber weiter. */
const store = {
  get(key) { try { return window.localStorage.getItem(key); } catch (e) { return null; } },
  set(key, value) { try { window.localStorage.setItem(key, value); } catch (e) { /* egal */ } },
};

const state = {
  page: "calendar",
  view: "week",
  cursor: startOfDay(new Date()),
  hidden: new Set(JSON.parse(store.get("hiddenCats") || "[]")),
  meta: null,
  events: [],
  errors: [],
  modules: [],
};

const WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
const REMINDER_CHOICES = [
  [0, "Zum Beginn"], [10, "10 Min."], [30, "30 Min."], [60, "1 Std."], [120, "2 Std."],
  [1440, "1 Tag"], [2880, "2 Tage"], [4320, "3 Tage"], [10080, "1 Woche"], [20160, "2 Wochen"],
];

/* ---------- Hilfen ---------- */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.setAttribute("style", v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, body) {
  const opts = { headers: { "X-App-Token": TOKEN } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Fehler ${res.status}`);
  return data;
}

let toastTimer;
function toast(msg, bad = false) {
  $toast.textContent = msg;
  $toast.className = "toast" + (bad ? " bad" : "");
  $toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($toast.hidden = true), bad ? 6000 : 3000);
}

function startOfDay(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
function addDays(d, n) { const x = new Date(d); x.setDate(x.getDate() + n); return x; }
function startOfWeek(d) { const x = startOfDay(d); return addDays(x, -((x.getDay() + 6) % 7)); }
function sameDay(a, b) { return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate(); }
function pad(n) { return String(n).padStart(2, "0"); }
function isoDate(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
function isoTime(d) { return `${pad(d.getHours())}:${pad(d.getMinutes())}`; }
function isoLocal(d) { return `${isoDate(d)}T${isoTime(d)}`; }
function parseLocal(s) {
  if (!s) return null;
  const [date, time] = s.split("T");
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm] = (time || "00:00").split(":").map(Number);
  return new Date(y, m - 1, d, hh, mm);
}
const fmtDayLong = new Intl.DateTimeFormat("de-DE", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const fmtDayShort = new Intl.DateTimeFormat("de-DE", { weekday: "short", day: "numeric", month: "short" });
const fmtMonth = new Intl.DateTimeFormat("de-DE", { month: "long", year: "numeric" });
const fmtDM = new Intl.DateTimeFormat("de-DE", { day: "numeric", month: "short" });

function catLabel(id) { return (state.meta.categories.find((c) => c.id === id) || {}).label || id; }
function weekNumber(d) {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - day);
  const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return Math.ceil(((t - y0) / 86400000 + 1) / 7);
}
function daysUntil(d) { return Math.round((startOfDay(d) - startOfDay(new Date())) / 86400000); }
function relDays(n) {
  if (n === 0) return "heute";
  if (n === 1) return "morgen";
  if (n === -1) return "gestern";
  return n > 0 ? `in ${n} Tagen` : `vor ${-n} Tagen`;
}
function timeRange(ev) {
  if (ev.all_day) return "ganztägig";
  const s = parseLocal(ev.start), e = parseLocal(ev.end);
  if (!e || +e === +s) return `${isoTime(s)} Uhr`;
  return sameDay(s, e) ? `${isoTime(s)}–${isoTime(e)}` : `${isoTime(s)} – ${fmtDayShort.format(e)} ${isoTime(e)}`;
}
function remLabel(min) {
  const c = REMINDER_CHOICES.find(([m]) => m === min);
  if (c) return c[1];
  if (min % 1440 === 0) return `${min / 1440} Tage`;
  if (min % 60 === 0) return `${min / 60} Std.`;
  return `${min} Min.`;
}

/* ---------- Navigation ---------- */
function setPage(page) {
  state.page = page;
  document.querySelectorAll(".nav[data-go]").forEach((b) => b.setAttribute("aria-current", b.dataset.go === page ? "page" : "false"));
  render();
}
document.querySelectorAll(".nav[data-go]").forEach((b) => b.addEventListener("click", () => { state.moduleId = null; setPage(b.dataset.go); }));

function applyTheme() {
  const t = state.meta.settings.theme;
  const dark = t === "dark" || (t === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const frame = document.getElementById("lernen-frame");
  if (frame?.getAttribute("src")) frame.contentWindow?.postMessage({ type: "lernen:theme", theme: document.documentElement.dataset.theme }, location.origin);
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => state.meta && applyTheme());

async function loadMeta() {
  state.meta = await api("/api/meta");
  applyTheme();
  document.getElementById("side-foot").textContent = `Version ${state.meta.version}`;
}

function render() {
  closeModal();
  const frame = document.getElementById("lernen-frame");
  frame.hidden = state.page !== "lernen";
  $main.hidden = state.page === "lernen";
  if (state.page === "lernen") return renderLernen();
  if (state.page === "calendar") return renderCalendar();
  if (state.page === "sources") return renderSources();
  if (state.page === "modules") return renderModules();
  if (state.page === "mail") return renderMail();
  if (state.page === "settings") return renderSettings();
}

/* ---------- Lernsets (eigene Seite im Rahmen, behält ihren Zustand) ---------- */
function renderLernen(setId) {
  const frame = document.getElementById("lernen-frame");
  const theme = document.documentElement.dataset.theme;
  if (!frame.getAttribute("src")) {
    const q = new URLSearchParams({ embedded: "1", theme });
    if (setId) q.set("set", setId);
    frame.src = `/lernen/?${q}`;
  } else {
    frame.contentWindow?.postMessage({ type: "lernen:theme", theme }, location.origin);
    if (setId) frame.contentWindow?.postMessage({ type: "lernen:open-set", setId }, location.origin);
  }
}
function openLernset(setId) {
  state.moduleId = null;
  state.page = "lernen";
  document.querySelectorAll(".nav[data-go]").forEach((b) => b.setAttribute("aria-current", b.dataset.go === "lernen" ? "page" : "false"));
  closeModal();
  document.getElementById("lernen-frame").hidden = false;
  $main.hidden = true;
  renderLernen(setId);
}

/* ---------- Kalender ---------- */
function visibleRange() {
  const c = state.cursor;
  if (state.view === "month") {
    const first = new Date(c.getFullYear(), c.getMonth(), 1);
    const start = startOfWeek(first);
    return [start, addDays(start, 42)];
  }
  if (state.view === "week") {
    const start = startOfWeek(c);
    return [start, addDays(start, 7)];
  }
  return [startOfDay(c), addDays(startOfDay(c), 56)];
}

function step(dir) {
  const c = state.cursor;
  if (state.view === "month") state.cursor = new Date(c.getFullYear(), c.getMonth() + dir, 1);
  else if (state.view === "week") state.cursor = addDays(c, 7 * dir);
  else state.cursor = addDays(c, 28 * dir);
  renderCalendar();
}

function title() {
  const [s, e] = visibleRange();
  if (state.view === "month") return fmtMonth.format(state.cursor);
  const last = addDays(e, -1);
  const span = s.getMonth() === last.getMonth()
    ? `${s.getDate()}.–${last.getDate()}. ${fmtMonth.format(s)}`
    : `${fmtDM.format(s)} – ${fmtDM.format(last)} ${last.getFullYear()}`;
  return state.view === "week" ? `KW ${weekNumber(s)} · ${span}` : span;
}

let calToken = 0;
async function renderCalendar() {
  const my = ++calToken;
  const [s, e] = visibleRange();
  const viewBox = h("div", { class: "view" }, h("p", { class: "empty" }, "Lade Termine …"));
  const agenda = h("aside", { class: "agenda", "aria-label": "Als Nächstes" });
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Ansicht" },
    [["month", "Monat"], ["week", "Woche"], ["list", "Liste"]].map(([v, l]) =>
      h("button", { "aria-pressed": String(state.view === v), onclick: () => { state.view = v; renderCalendar(); } }, l)));
  const filters = h("div", { class: "filters", role: "group", "aria-label": "Kategorien ein- und ausblenden" },
    state.meta.categories.map((c) => h("button", {
      class: `chip cat-${c.id}`, "aria-pressed": String(!state.hidden.has(c.id)),
      onclick: () => {
        state.hidden.has(c.id) ? state.hidden.delete(c.id) : state.hidden.add(c.id);
        store.set("hiddenCats", JSON.stringify([...state.hidden]));
        renderCalendar();
      },
    }, h("span", { class: "dot" }), c.label)));
  const warn = h("div");
  $main.replaceChildren(h("div", { class: "cal" },
    h("section", { class: "cal-main" },
      h("div", { class: "toolbar" },
        h("button", { class: "btn", onclick: () => { state.cursor = startOfDay(new Date()); renderCalendar(); }, title: "Heute (T)" }, "Heute"),
        h("button", { class: "btn icon", onclick: () => step(-1), "aria-label": "Zurück", title: "Zurück (←)" }, "‹"),
        h("button", { class: "btn icon", onclick: () => step(1), "aria-label": "Weiter", title: "Weiter (→)" }, "›"),
        h("h1", {}, title()),
        h("div", { class: "grow" }),
        seg,
        h("button", { class: "btn primary", onclick: () => editEvent(null), title: "Neuer Termin (N)" }, "+ Termin")),
      filters, warn, viewBox),
    agenda));

  try {
    const res = await api(`/api/events?start=${isoDate(s)}&end=${isoDate(e)}`);
    if (my !== calToken) return;
    state.events = res.events;
    state.errors = res.errors;
  } catch (err) {
    viewBox.replaceChildren(h("p", { class: "empty error" }, err.message));
    return;
  }
  if (state.errors.length) {
    warn.replaceChildren(h("div", { class: "warnbar" },
      state.errors.map((x) => `„${x.source}“ konnte nicht gelesen werden: ${x.error}`).join(" · ")));
  }
  const evs = state.events.filter((ev) => !state.hidden.has(ev.category));
  const node = state.view === "month" ? monthView(evs, s) : state.view === "week" ? weekView(evs, s) : listView(evs, s);
  viewBox.replaceChildren(node);
  if (state.view === "week") scrollWeek(viewBox);
  renderAgenda(agenda);
  if (!state.events.length && !state.meta._hasSources) maybeOnboarding(viewBox);
}

async function maybeOnboarding(viewBox) {
  const { sources } = await api("/api/sources");
  state.meta._hasSources = sources.length > 0;
  if (sources.length) return;
  viewBox.prepend(h("div", { class: "card", style: "margin:12px" },
    h("h3", {}, "Noch keine Termine"),
    h("p", { class: "muted", style: "margin:0 0 10px" },
      "Verbinde deinen LSF-Stundenplan und deinen Moodle-Kalender, dann erscheinen Lehrveranstaltungen und Abgaben automatisch. Klausuren kannst du zusätzlich von Hand eintragen."),
    h("div", { class: "row" },
      h("button", { class: "btn primary", onclick: () => setPage("sources") }, "Kalender verbinden"),
      h("button", { class: "btn", onclick: () => editEvent(null, { category: "klausur" }) }, "Klausur eintragen"))));
}

function evButtonAttrs(ev, cls) {
  return {
    class: `${cls} cat-${ev.category}` + (ev.done ? " done" : ""),
    title: `${ev.done ? "✓ " : ""}${ev.title}\n${timeRange(ev)}${ev.location ? " · " + ev.location : ""}\n${catLabel(ev.category)}${ev.module ? " · " + ev.module : ""}`,
    onclick: (e) => { e.stopPropagation(); showEvent(ev); },
  };
}

function eventsOnDay(evs, day) {
  const d0 = startOfDay(day), d1 = addDays(d0, 1);
  return evs.filter((ev) => {
    const s = parseLocal(ev.start);
    let e = parseLocal(ev.end) || s;
    if (+e === +s) return s >= d0 && s < d1;
    return s < d1 && e > d0;
  });
}

function monthView(evs, start) {
  const showWe = state.meta.settings.show_weekends;
  const cols = showWe ? 7 : 5;
  const today = new Date();
  const head = h("div", { class: "month-head", style: `--cols:${cols}` }, WEEKDAYS.slice(0, cols).map((d) => h("div", {}, d)));
  const grid = h("div", { class: "month-grid", style: `--cols:${cols}` });
  for (let i = 0; i < 42; i++) {
    const day = addDays(start, i);
    if (!showWe && i % 7 >= 5) continue;
    const list = eventsOnDay(evs, day);
    const max = 4;
    const cell = h("div", {
      class: "mday" + (day.getMonth() !== state.cursor.getMonth() ? " other" : "") + (sameDay(day, today) ? " today" : ""),
      ondblclick: () => editEvent(null, { date: isoDate(day) }),
    },
      h("button", { class: "mnum", title: "Woche anzeigen", onclick: () => { state.cursor = day; state.view = "week"; renderCalendar(); } }, day.getDate()),
      list.slice(0, list.length > max ? max - 1 : max).map((ev) => {
        const strong = ev.category === "klausur" || ev.category === "abgabe";
        return h("button", evButtonAttrs(ev, "mev" + (ev.all_day ? " allday" : "") + (strong ? " strong" : "")),
          ev.all_day ? null : h("span", { class: "dot" }),
          ev.all_day ? null : h("span", { class: "t" }, isoTime(parseLocal(ev.start))),
          h("span", {}, ev.title));
      }),
      list.length > max ? h("button", { class: "mmore", onclick: () => { state.cursor = day; state.view = "week"; renderCalendar(); } },
        `+${list.length - max + 1} weitere`) : null);
    grid.append(cell);
  }
  return h("div", { style: "display:flex;flex-direction:column;flex:1;min-height:0" }, head, grid);
}

const HOUR_PX = 48;
function weekView(evs, start) {
  const showWe = state.meta.settings.show_weekends;
  const days = [...Array(showWe ? 7 : 5)].map((_, i) => addDays(start, i));
  const cols = days.length;
  let h0 = state.meta.settings.week_start_hour, h1 = state.meta.settings.week_end_hour;
  for (const ev of evs) {
    if (ev.all_day) continue;
    const s = parseLocal(ev.start), e = parseLocal(ev.end) || s;
    if (sameDay(s, e) || +e === +s) { h0 = Math.min(h0, s.getHours()); h1 = Math.max(h1, Math.ceil(e.getHours() + e.getMinutes() / 60 + (+e === +s ? 0.5 : 0))); }
  }
  h0 = Math.max(0, h0); h1 = Math.min(24, Math.max(h1, h0 + 1));
  const today = new Date();
  const style = `--cols:${cols};--hh:${HOUR_PX}px`;

  const head = h("div", { class: "wk-head", style },
    h("div"), days.map((d) => h("div", { class: "d" + (sameDay(d, today) ? " today" : "") }, WEEKDAYS[(d.getDay() + 6) % 7], h("b", {}, d.getDate()))));
  const allday = h("div", { class: "wk-allday", style },
    h("div", { class: "lbl" }, "ganzt."),
    days.map((d) => h("div", { class: "c", ondblclick: () => editEvent(null, { date: isoDate(d), all_day: true }) },
      eventsOnDay(evs, d).filter((ev) => ev.all_day || !sameDay(parseLocal(ev.start), parseLocal(ev.end) || parseLocal(ev.start)))
        .map((ev) => h("button", evButtonAttrs(ev, "mev allday strong"), h("span", {}, ev.title))))));

  const hours = h("div", { class: "wk-hours" }, [...Array(h1 - h0)].map((_, i) => h("div", {}, i === 0 ? "" : `${h0 + i}:00`)));
  const grid = h("div", { class: "wk-grid", style }, hours);
  days.forEach((d) => {
    const col = h("div", {
      class: "wk-col" + (sameDay(d, today) ? " today" : ""), style: `height:${(h1 - h0) * HOUR_PX}px`,
      ondblclick: (e) => {
        if (e.target !== col) return;
        const mins = Math.floor((e.offsetY / HOUR_PX) * 2) * 30 + h0 * 60;
        const s = new Date(d); s.setHours(0, mins, 0, 0);
        editEvent(null, { start: isoLocal(s), end: isoLocal(new Date(+s + 90 * 60000)) });
      },
    });
    const timed = eventsOnDay(evs, d).filter((ev) => !ev.all_day && sameDay(parseLocal(ev.start), parseLocal(ev.end) || parseLocal(ev.start)));
    layoutColumns(timed).forEach(({ ev, col: c, cols: n }) => {
      const s = parseLocal(ev.start), e = parseLocal(ev.end) || s;
      const point = +e === +s;
      const total = (h1 - h0) * HOUR_PX;
      let top = ((s.getHours() - h0) * 60 + s.getMinutes()) / 60 * HOUR_PX;
      if (point) top = Math.min(top, total - 26);
      const height = point ? 24 : Math.max(22, (e - s) / 3600000 * HOUR_PX - 2);
      const btn = h("button", { ...evButtonAttrs(ev, "wev" + (point ? " point" : "")),
        style: `top:${top}px;height:${height}px;left:calc(${(c / n) * 100}% + 2px);width:calc(${100 / n}% - 4px)` },
        h("b", {}, point ? `${isoTime(s)} ${ev.title}` : ev.title),
        point ? null : h("div", { class: "meta" }, `${isoTime(s)}–${isoTime(e)}${ev.location ? " · " + ev.location : ""}`));
      col.append(btn);
    });
    if (sameDay(d, today)) {
      const mins = (today.getHours() - h0) * 60 + today.getMinutes();
      if (mins >= 0 && mins <= (h1 - h0) * 60) col.append(h("div", { class: "now-line", style: `top:${mins / 60 * HOUR_PX}px` }));
    }
    grid.append(col);
  });
  const body = h("div", { class: "wk-body", dataset: { h0: String(h0) } }, grid);
  return h("div", { class: "week" }, head, allday, body);
}

function scrollWeek(viewBox) {
  const body = viewBox.querySelector(".wk-body");
  if (!body) return;
  const sbw = body.offsetWidth - body.clientWidth;
  viewBox.querySelectorAll(".wk-head,.wk-allday").forEach((el) => el.style.setProperty("--sbw", sbw + "px"));
  const h0 = Number(body.dataset.h0);
  body.scrollTop = Math.max(0, 8 - h0) * HOUR_PX; // der Vormittag ist sichtbar
}

function layoutColumns(evs) {
  const items = evs.map((ev) => {
    const s = +parseLocal(ev.start); let e = +(parseLocal(ev.end) || s);
    if (e - s < 30 * 60000) e = s + 30 * 60000; // kurze Termine brauchen Platz
    return { ev, s, e };
  }).sort((a, b) => a.s - b.s || b.e - a.e);
  const out = [];
  let cluster = [], colsEnd = [], clusterEnd = -Infinity;
  const flush = () => { cluster.forEach((it) => out.push({ ev: it.ev, col: it.col, cols: colsEnd.length })); cluster = []; colsEnd = []; };
  for (const it of items) {
    if (it.s >= clusterEnd) { flush(); clusterEnd = -Infinity; }
    let c = colsEnd.findIndex((end) => end <= it.s);
    if (c === -1) { c = colsEnd.length; colsEnd.push(it.e); } else colsEnd[c] = it.e;
    it.col = c; cluster.push(it); clusterEnd = Math.max(clusterEnd, it.e);
  }
  flush();
  return out;
}

function listView(evs, start) {
  const today = new Date();
  const days = [];
  for (let i = 0; i < 56; i++) {
    const d = addDays(start, i);
    const list = eventsOnDay(evs, d);
    if (list.length) days.push([d, list]);
  }
  if (!days.length) return h("p", { class: "empty" }, "In den nächsten acht Wochen stehen keine Termine an.");
  return h("div", { class: "list" }, days.map(([d, list]) => h("div", { class: "lday" + (sameDay(d, today) ? " today" : "") },
    h("div", { class: "date" }, fmtDM.format(d), h("small", {}, `${new Intl.DateTimeFormat("de-DE", { weekday: "long" }).format(d)} · ${relDays(daysUntil(d))}`)),
    h("div", {}, list.map((ev) => h("button", evButtonAttrs(ev, "lev"),
      h("span", { class: "t" }, timeRange(ev)),
      h("span", { class: "dot" }),
      h("span", {}, h("b", {}, ev.title), " ", h("span", { class: "meta" },
        [catLabel(ev.category), ev.location].filter(Boolean).join(" · ")))))))));
}

async function renderAgenda(box) {
  let up;
  try { up = await api("/api/upcoming"); } catch { return; }
  const item = (ev, showDays) => {
    const d = parseLocal(ev.start);
    const n = daysUntil(d);
    return h("button", { class: `aitem cat-${ev.category}` + (n <= 3 ? " soon" : ""), onclick: () => showEvent(ev) },
      h("div", { class: "when" }, showDays ? (n <= 0 ? "Heute" : n) : isoTime(d), h("small", {}, showDays ? (n <= 0 ? "" : n === 1 ? "Tag" : "Tage") : "Uhr")),
      h("div", { class: "what" }, h("b", {}, ev.title),
        h("span", {}, `${fmtDayShort.format(d)}${ev.all_day ? "" : ", " + isoTime(d) + " Uhr"}${ev.location ? " · " + ev.location : ""}`)));
  };
  const todayTimed = up.today.filter((e) => !e.all_day);
  box.replaceChildren(...[
    h("h2", {}, "Heute"),
    todayTimed.length ? todayTimed.map((e) => item(e, false)) : h("p", { class: "muted small" }, "Keine Termine mehr heute."),
    h("h2", {}, "Nächste Klausuren"),
    up.exams.length ? up.exams.map((e) => item(e, true)) : h("p", { class: "muted small" }, "Keine Klausuren in den nächsten 60 Tagen eingetragen."),
    h("h2", {}, "Nächste Abgaben"),
    up.deadlines.length ? up.deadlines.map((e) => item(e, true)) : h("p", { class: "muted small" }, "Keine Abgaben in den nächsten 60 Tagen."),
  ].flat());
}

/* ---------- Dialoge ---------- */
let lastFocus = null;
function openModal(content) {
  lastFocus = document.activeElement;
  const dlg = h("div", { class: "dialog", role: "dialog", "aria-modal": "true" }, content);
  $modal.replaceChildren(dlg);
  $modal.hidden = false;
  const f = dlg.querySelector("input,select,textarea,button.primary,button");
  if (f) f.focus();
  return dlg;
}
function closeModal() {
  if ($modal.hidden) return;
  $modal.hidden = true;
  $modal.replaceChildren();
  if (lastFocus && document.contains(lastFocus)) lastFocus.focus();
}
$modal.addEventListener("mousedown", (e) => { if (e.target === $modal) closeModal(); });

function reminderPicker(selected, name) {
  return h("div", { class: "remset" }, REMINDER_CHOICES.map(([m, l]) =>
    h("label", {}, h("input", { type: "checkbox", name, value: String(m), checked: selected.includes(m) }), l)));
}
function readReminders(root, name) {
  return [...root.querySelectorAll(`input[name="${name}"]:checked`)].map((i) => Number(i.value));
}

function showEvent(ev) {
  const s = parseLocal(ev.start), e = parseLocal(ev.end);
  let when;
  if (ev.all_day) {
    const last = addDays(e || s, -1);
    when = sameDay(s, last) || last < s ? fmtDayLong.format(s) : `${fmtDayLong.format(s)} – ${fmtDayLong.format(last)}`;
  } else when = `${fmtDayLong.format(s)}, ${timeRange(ev)}`;
  const defaults = state.meta.settings.reminders[ev.category] || [];
  const rems = ev.reminders ?? defaults;
  const n = daysUntil(s);
  if (ev.assignment) return showAssignment(ev);

  const kv = h("dl", { class: "kv" },
    h("dt", {}, "Wann"), h("dd", {}, `${when} (${relDays(n)})`),
    ev.location ? [h("dt", {}, "Ort"), h("dd", {}, ev.location)] : null,
    ev.module ? [h("dt", {}, "Modul"), h("dd", {}, ev.module)] : null,
    h("dt", {}, "Quelle"), h("dd", {}, ev.source_name + (ev.recurring ? " · wiederkehrend" : "")),
    h("dt", {}, "Erinnerung"), h("dd", {}, rems.length ? rems.map(remLabel).join(", ") + " vorher" : "keine"),
    ev.description ? [h("dt", {}, "Notiz"), h("dd", {}, ev.description)] : null,
    ev.url && /^https:\/\//i.test(ev.url) ? [h("dt", {}, "Link"), h("dd", {}, h("a", { href: ev.url, target: "_blank", rel: "noopener" }, ev.url))] : null);

  if (ev.editable) {
    openModal([
      h("div", { class: `row cat-${ev.category}` }, h("span", { class: "dot" }), h("span", { class: "muted" }, catLabel(ev.category))),
      h("h2", {}, ev.title), kv,
      h("div", { class: "actions" },
        h("button", { class: "btn danger left", onclick: async () => {
          await api("/api/event/delete", { id: ev.uid });
          toast(ev.recurring ? "Terminserie gelöscht." : "Termin gelöscht.");
          renderCalendar();
        } }, ev.recurring ? "Serie löschen" : "Löschen"),
        h("button", { class: "btn", onclick: closeModal }, "Schließen"),
        h("button", { class: "btn primary", onclick: () => editEvent(ev) }, "Bearbeiten")),
    ]);
    return;
  }

  // Importierter Termin: Kategorie, Modul und Erinnerung lassen sich für die ganze Serie anpassen
  const catSel = h("select", {}, state.meta.categories.map((c) => h("option", { value: c.id, selected: c.id === ev.category }, c.label)));
  const modIn = h("input", { type: "text", value: ev.module || "", list: "modlist" });
  const useOwn = h("input", { type: "checkbox", checked: ev.reminders !== null && ev.reminders !== undefined });
  const picker = reminderPicker(rems, "rem");
  const pickWrap = h("div", { hidden: !useOwn.checked }, picker);
  useOwn.addEventListener("change", () => (pickWrap.hidden = !useOwn.checked));
  const dlg = openModal([
    h("div", { class: `row cat-${ev.category}` }, h("span", { class: "dot" }), h("span", { class: "muted" }, catLabel(ev.category))),
    h("h2", {}, ev.title), kv,
    h("details", {},
      h("summary", { class: "muted", style: "cursor:pointer" }, ev.recurring ? "Anpassen (gilt für alle Termine dieser Serie)" : "Anpassen"),
      h("div", { class: "stack", style: "margin-top:10px" },
        h("div", { class: "grid2" }, h("label", { class: "field" }, "Kategorie", catSel), h("label", { class: "field" }, "Modul", modIn)),
        h("label", { class: "check" }, useOwn, "Eigene Erinnerungen statt Standard der Kategorie"),
        pickWrap,
        h("datalist", { id: "modlist" }, state.modules.map((m) => h("option", { value: m }))))),
    h("div", { class: "actions" },
      h("button", { class: "btn danger left", title: "Wird bei jedem Abruf weiter ausgeblendet. Rückgängig unter Kalender-Quellen.",
        onclick: async () => {
          await api("/api/override", { source_id: ev.source_id, uid: ev.uid, hidden: 1 });
          toast(ev.recurring ? "Serie ausgeblendet." : "Termin ausgeblendet.");
          renderCalendar();
        } }, ev.recurring ? "Serie ausblenden" : "Ausblenden"),
      h("button", { class: "btn", onclick: closeModal }, "Schließen"),
      h("button", { class: "btn primary", onclick: async () => {
        await api("/api/override", {
          source_id: ev.source_id, uid: ev.uid, category: catSel.value, module: modIn.value.trim() || null,
          reminders: useOwn.checked ? readReminders(dlg, "rem") : null,
        });
        toast("Gespeichert.");
        renderCalendar();
      } }, "Speichern")),
  ]);
  loadModules();
}

async function loadModules() {
  try { state.modules = (await api("/api/modules")).modules; } catch { /* egal */ }
}

function editEvent(ev, preset = {}) {
  const isNew = !ev;
  const base = ev ? {
    title: ev.title, category: ev.category, module: ev.module, location: ev.location, description: ev.description,
    all_day: ev.all_day, start: ev.series_start, end: ev.series_end, repeat: ev.repeat, repeat_until: ev.repeat_until,
    reminders: ev.reminders,
  } : {};
  const cat = preset.category || base.category || "klausur";
  let start = base.start || preset.start;
  let end = base.end || preset.end;
  const allDay = base.all_day ?? !!preset.all_day;
  if (!start) {
    const d = preset.date ? parseLocal(preset.date) : addDays(startOfDay(new Date()), 1);
    d.setHours(10, 0);
    start = isoLocal(d); end = isoLocal(new Date(+d + 120 * 60000));
  }
  const sD = parseLocal(start), eD = parseLocal(end || start);
  const eDay = allDay ? addDays(eD, -1) : eD; // ganztägig: Ende exklusiv → letzter Tag

  const f = {
    title: h("input", { type: "text", value: base.title || "", placeholder: cat === "klausur" ? "z. B. Klausur Digitaltechnik 2" : "Titel", required: true }),
    category: h("select", {}, state.meta.categories.map((c) => h("option", { value: c.id, selected: c.id === cat }, c.label))),
    module: h("input", { type: "text", value: base.module || "", list: "modlist2", placeholder: "optional" }),
    allDay: h("input", { type: "checkbox", checked: allDay }),
    date: h("input", { type: "date", value: isoDate(sD) }),
    startT: h("input", { type: "time", value: isoTime(sD), step: 300 }),
    endDate: h("input", { type: "date", value: isoDate(eDay < sD ? sD : eDay) }),
    endT: h("input", { type: "time", value: isoTime(eD), step: 300 }),
    repeat: h("select", {}, [["", "Keine"], ["weekly", "Jede Woche"], ["biweekly", "Alle 2 Wochen"]].map(([v, l]) =>
      h("option", { value: v, selected: (base.repeat || "") === v }, l))),
    until: h("input", { type: "date", value: base.repeat_until || "" }),
    location: h("input", { type: "text", value: base.location || "", placeholder: "z. B. WH C 601" }),
    description: h("textarea", { placeholder: "Notizen, erlaubte Hilfsmittel, Themen …" }, base.description || ""),
    ownRem: h("input", { type: "checkbox", checked: base.reminders !== null && base.reminders !== undefined }),
  };
  const remDefaults = () => state.meta.settings.reminders[f.category.value] || [];
  const remBox = h("div", {});
  const remHint = h("span", { class: "hint" });
  const drawRem = () => {
    remBox.replaceChildren(f.ownRem.checked ? reminderPicker(base.reminders ?? remDefaults(), "erem") : "");
    const d = remDefaults();
    remHint.textContent = `Standard für ${catLabel(f.category.value)}: ${d.length ? d.map(remLabel).join(", ") + " vorher" : "keine Erinnerung"}`;
  };
  f.ownRem.addEventListener("change", drawRem);
  f.category.addEventListener("change", drawRem);
  const timeRow = h("div", { class: "grid3" },
    h("label", { class: "field" }, "Datum", f.date),
    h("label", { class: "field" }, "Beginn", f.startT),
    h("label", { class: "field" }, "Ende", f.endT));
  const dayRow = h("div", { class: "grid2" },
    h("label", { class: "field" }, "Von", f.date),
    h("label", { class: "field" }, "Bis", f.endDate));
  const whenBox = h("div", {});
  const drawWhen = () => {
    // dasselbe Datumsfeld wandert zwischen beiden Zeilen
    if (f.allDay.checked) { dayRow.firstChild.append(f.date); whenBox.replaceChildren(dayRow); }
    else { timeRow.firstChild.append(f.date); whenBox.replaceChildren(timeRow); }
  };
  f.allDay.addEventListener("change", drawWhen);
  f.date.addEventListener("change", () => { if (f.endDate.value < f.date.value) f.endDate.value = f.date.value; });
  f.startT.addEventListener("change", () => {
    // Dauer beibehalten, wenn der Beginn verschoben wird
    const [sh, sm] = f.startT.value.split(":").map(Number);
    if (f.endT.value <= f.startT.value) f.endT.value = `${pad(Math.min(23, sh + 2))}:${pad(sm)}`;
  });
  const untilWrap = h("label", { class: "field" }, "Wiederholen bis", f.until);
  const drawRepeat = () => (untilWrap.style.visibility = f.repeat.value ? "visible" : "hidden");
  f.repeat.addEventListener("change", drawRepeat);
  const err = h("p", { class: "error small", role: "alert" });

  const save = async () => {
    err.textContent = "";
    const data = {
      id: ev ? ev.uid : undefined, title: f.title.value, category: f.category.value, module: f.module.value.trim(),
      location: f.location.value.trim(), description: f.description.value, all_day: f.allDay.checked,
      repeat: f.repeat.value, repeat_until: f.repeat.value ? f.until.value : "",
      reminders: f.ownRem.checked ? readReminders(remBox, "erem") : null,
    };
    if (!f.date.value) { err.textContent = "Bitte ein Datum wählen."; return; }
    if (f.allDay.checked) {
      data.start = f.date.value;
      data.end = isoDate(addDays(parseLocal(f.endDate.value || f.date.value), 1));
    } else {
      data.start = `${f.date.value}T${f.startT.value || "00:00"}`;
      data.end = `${f.date.value}T${f.endT.value || f.startT.value || "00:00"}`;
    }
    try {
      await api("/api/event/save", { event: data });
      toast(isNew ? "Termin eingetragen." : "Termin gespeichert.");
      state.cursor = startOfDay(parseLocal(data.start));
      renderCalendar();
    } catch (e) { err.textContent = e.message; }
  };

  const dlg = openModal([
    h("h2", {}, isNew ? "Neuer Termin" : "Termin bearbeiten"),
    ev && ev.recurring ? h("p", { class: "hint" }, "Änderungen gelten für die ganze Serie.") : null,
    h("form", { class: "stack", style: "margin-top:12px", onsubmit: (e) => { e.preventDefault(); save(); } },
      h("label", { class: "field" }, "Titel", f.title),
      h("div", { class: "grid2" }, h("label", { class: "field" }, "Kategorie", f.category), h("label", { class: "field" }, "Modul", f.module)),
      h("label", { class: "check" }, f.allDay, "Ganztägig"),
      whenBox,
      h("div", { class: "grid2" }, h("label", { class: "field" }, "Wiederholung", f.repeat), untilWrap),
      h("label", { class: "field" }, "Ort", f.location),
      h("label", { class: "field" }, "Notizen", f.description),
      h("div", {}, h("label", { class: "check" }, f.ownRem, "Eigene Erinnerungen"), h("div", {}, remHint)),
      remBox,
      h("datalist", { id: "modlist2" }, state.modules.map((m) => h("option", { value: m }))),
      err,
      h("div", { class: "actions" },
        h("button", { type: "button", class: "btn", onclick: closeModal }, "Abbrechen"),
        h("button", { type: "submit", class: "btn primary" }, isNew ? "Eintragen" : "Speichern"))),
  ]);
  drawWhen(); drawRepeat(); drawRem();
  f.title.focus();
  if (!state.modules.length) loadModules().then(() => {
    const dl = dlg.querySelector("#modlist2");
    if (dl) dl.replaceChildren(...state.modules.map((m) => h("option", { value: m })));
  });
}

/* ---------- Abgaben im Kalender ---------- */
const STATUS_LABEL = { offen: "Offen", entwurf: "Entwurf", "überfällig": "Überfällig", abgegeben: "Abgegeben", bewertet: "Bewertet", erledigt: "Erledigt" };
function statusChip(st) { return h("span", { class: `st st-${st}` }, STATUS_LABEL[st] || st); }
function safeLink(url, text) {
  return url && /^https:\/\//i.test(url) ? h("a", { href: url, target: "_blank", rel: "noopener" }, text) : null;
}
async function setDone(id, done) {
  await api("/api/assignment/done", { id, done });
}

function showAssignment(ev) {
  const s = parseLocal(ev.start);
  const done = ev.done;
  openModal([
    h("div", { class: "row cat-abgabe" }, h("span", { class: "dot" }), h("span", { class: "muted" }, "Abgabe aus Moodle"), statusChip(ev.status)),
    h("h2", {}, ev.title),
    h("dl", { class: "kv" },
      h("dt", {}, "Fällig"), h("dd", {}, `${fmtDayLong.format(s)}, ${isoTime(s)} Uhr (${relDays(daysUntil(s))})`),
      ev.module ? [h("dt", {}, "Modul"), h("dd", {}, ev.module)] : null,
      h("dt", {}, "Erinnerung"), h("dd", {}, done ? "keine, schon erledigt" : (state.meta.settings.reminders.abgabe || []).map(remLabel).join(", ") + " vorher")),
    h("div", { class: "actions" },
      h("button", { class: "btn left", onclick: async () => {
        await setDone(ev.uid, done ? 0 : 1);
        toast(done ? "Wieder als offen markiert." : "Als erledigt markiert.");
        renderCalendar();
      } }, done ? "Als offen markieren" : "Als erledigt markieren"),
      ev.module_id ? h("button", { class: "btn", onclick: () => { state.moduleId = ev.module_id; setPage("modules"); } }, "Zum Modul") : null,
      ev.url ? h("button", { class: "btn primary", onclick: () => window.open(ev.url, "_blank", "noopener") }, "In Moodle öffnen") : null),
  ]);
}

/* ---------- Module ---------- */
function dueText(ts) {
  if (!ts) return ["ohne Frist", ""];
  const d = new Date(ts * 1000);
  return [fmtDM.format(d), `${isoTime(d)} · ${relDays(daysUntil(d))}`];
}

async function renderModules() {
  if (state.moduleId) return renderModule(state.moduleId);
  $main.replaceChildren(h("div", { class: "scroll" }, h("div", { class: "page" }, h("p", { class: "muted" }, "Lade Module …"))));
  let data;
  try { data = await api("/api/modules/overview"); } catch (e) { toast(e.message, true); return; }
  const m = data.moodle;
  const page = h("div", { class: "page stack" });
  $main.replaceChildren(h("div", { class: "scroll" }, page));

  if (!m.connected) {
    page.append(h("h1", {}, "Module & Abgaben"), moodleConnectCard(m));
    return;
  }
  const syncBtn = h("button", { class: "btn", onclick: async () => {
    syncBtn.disabled = true; syncBtn.textContent = "Rufe ab …";
    try { const r = await api("/api/moodle/sync", {}); toast(r.message, !r.ok); } catch (e) { toast(e.message, true); }
    renderModules();
  } }, "Jetzt abrufen");
  page.append(h("div", { class: "spread" },
    h("div", {}, h("h1", { style: "margin:0" }, "Module & Abgaben"),
      h("div", { class: "small muted" }, `Moodle: ${m.fullname || m.username} · zuletzt abgerufen ${ago(m.last_sync)}`)),
    h("div", { class: "row" }, syncBtn, h("button", { class: "btn ghost", onclick: () => confirmMoodleDisconnect() }, "Trennen"))));
  if (m.last_error) page.append(h("div", { class: "warnbar" }, m.last_error));

  // offene Abgaben
  const openCard = h("div", { class: "card" }, h("h2", {}, `Offene Abgaben (${data.open.length})`));
  if (!data.open.length) openCard.append(h("p", { class: "muted", style: "margin:0" }, "Alles abgegeben. 🎉"));
  data.open.forEach((a) => {
    const [d1, d2] = dueText(a.due);
    openCard.append(h("div", { class: "open-row" },
      h("div", { class: "due" + (a.status === "überfällig" ? " error" : "") }, d1, h("small", {}, d2)),
      h("div", {}, h("b", {}, a.name), h("div", { class: "small muted" }, a.module_name)),
      h("div", { class: "row" }, statusChip(a.status),
        h("button", { class: "btn", title: "Als erledigt markieren", onclick: async () => { await setDone(a.id, 1); toast("Als erledigt markiert."); renderModules(); } }, "✓"),
        a.url ? h("button", { class: "btn", onclick: () => window.open(a.url, "_blank", "noopener") }, "Moodle") : null)));
  });
  page.append(openCard);

  const current = data.modules.filter((x) => x.current);
  const past = data.modules.filter((x) => !x.current);
  page.append(h("h2", { style: "margin-top:18px" }, `Aktuelle Module (${current.length})`));
  page.append(current.length ? h("div", { class: "mgrid" }, current.map(moduleCard))
    : h("p", { class: "muted" }, "Keine aktuellen Kurse erkannt. Unter „Frühere Module“ kannst du Kurse als aktuell markieren."));
  if (past.length) {
    const groups = {};
    past.forEach((x) => (groups[x.semester || "Ohne Semester"] ||= []).push(x));
    page.append(h("details", { style: "margin-top:12px" },
      h("summary", { style: "cursor:pointer;font-weight:700" }, `Frühere Module (${past.length})`),
      Object.entries(groups).map(([sem, list]) => h("div", { style: "margin-top:12px" },
        h("h3", { class: "muted" }, sem), h("div", { class: "mgrid" }, list.map(moduleCard))))));
  }
}

function moduleCard(mod) {
  const pct = mod.count_total ? Math.round((mod.count_done / mod.count_total) * 100) : 0;
  const nd = mod.next_due;
  return h("button", { class: "mcard", onclick: () => { state.moduleId = mod.id; renderModules(); } },
    h("div", { class: "spread" }, h("span", { class: "small muted" }, [mod.shortname, mod.semester].filter(Boolean).join(" · ")),
      mod.count_overdue ? h("span", { class: "st st-überfällig" }, `${mod.count_overdue} überfällig`) : null),
    h("h3", {}, mod.name),
    mod.teachers.length ? h("div", { class: "small muted" }, mod.teachers.filter((t) => t.role === "Lehrende").map((t) => t.name).join(", ") || mod.teachers[0].name) : null,
    mod.count_total ? [h("div", { class: "progress", "aria-hidden": "true" }, h("span", { style: `width:${pct}%` })),
      h("div", { class: "small" }, `${mod.count_done} von ${mod.count_total} Abgaben erledigt`)] : h("div", { class: "small muted" }, "Keine Moodle-Aufgaben"),
    nd ? h("div", { class: "small" }, "Nächste: ", h("b", {}, nd.name), ` · ${dueText(nd.due).join(", ")}`) : null);
}

async function renderModule(id) {
  let data;
  try { data = await api(`/api/module?id=${encodeURIComponent(id)}`); }
  catch (e) { state.moduleId = null; toast(e.message, true); return renderModules(); }
  const mod = data.module;
  const note = h("textarea", { placeholder: "Eigene Notizen: Prüfungsform, Zulassung, Sprechzeiten …", style: "min-height:110px" }, mod.note || "");
  note.addEventListener("change", async () => { await api("/api/module/update", { id: mod.id, note: note.value }); toast("Notiz gespeichert."); });
  const curSel = h("select", { style: "width:auto", onchange: async () => {
    const v = curSel.value; await api("/api/module/update", { id: mod.id, hidden: v === "auto" ? null : v === "hide" });
    toast("Gespeichert.");
  } }, [["auto", "automatisch (nach Semester)"], ["show", "immer bei aktuellen Modulen"], ["hide", "bei früheren Modulen"]].map(([v, l]) =>
    h("option", { value: v, selected: (mod.hidden === null ? "auto" : mod.hidden ? "hide" : "show") === v }, l)));

  const rows = data.assignments.map((a) => {
    const [d1, d2] = dueText(a.due);
    const done = ["abgegeben", "bewertet", "erledigt"].includes(a.status);
    return h("tr", {},
      h("td", {}, h("b", {}, a.name), a.intro ? h("div", { class: "small muted", style: "white-space:pre-wrap;max-height:4.5em;overflow:hidden" }, a.intro) : null),
      h("td", { style: "white-space:nowrap" }, d1, h("div", { class: "small muted" }, d2)),
      h("td", {}, statusChip(a.status), a.grade ? h("div", { class: "small" }, `Note: ${a.grade}`) : null,
        a.manual_done !== null ? h("div", { class: "small muted" }, "von Hand gesetzt") : null),
      h("td", { style: "text-align:right;white-space:nowrap" },
        a.manual_done !== null
          ? h("button", { class: "btn ghost small", title: "Wieder den Stand aus Moodle verwenden", onclick: async () => { await setDone(a.id, null); renderModule(id); } }, "Moodle-Stand")
          : h("button", { class: "btn ghost small", onclick: async () => { await setDone(a.id, done ? 0 : 1); renderModule(id); } }, done ? "Offen" : "✓ Erledigt"),
        safeLink(a.url, "Moodle")));
  });

  $main.replaceChildren(h("div", { class: "scroll" }, h("div", { class: "page stack" },
    h("button", { class: "back", onclick: () => { state.moduleId = null; renderModules(); } }, "‹ Alle Module"),
    h("div", { class: "spread" },
      h("div", {}, h("div", { class: "small muted" }, [mod.shortname, mod.semester].filter(Boolean).join(" · ")), h("h1", { style: "margin:0" }, mod.name)),
      mod.url ? h("button", { class: "btn", onclick: () => window.open(mod.url, "_blank", "noopener") }, "Kurs in Moodle") : null),
    h("div", { class: "grid2" },
      h("div", { class: "card stack" }, h("h2", {}, "Lehrende"),
        mod.teachers.length ? mod.teachers.map((t) => h("div", { class: "teacher" }, h("b", {}, t.name),
          t.email ? h("a", { href: `mailto:${t.email}` }, t.email) : h("span", { class: "small muted" }, "E-Mail in Moodle nicht sichtbar"),
          t.role !== "Lehrende" ? h("span", { class: "small muted" }, t.role) : null))
          : h("p", { class: "muted", style: "margin:0" }, "Keine Lehrenden gefunden (nur bei aktuellen Kursen abgerufen).")),
      h("div", { class: "card stack" }, h("h2", {}, "Notizen"), note,
        h("div", { class: "row small" }, h("span", { class: "muted" }, "Anzeigen"), curSel))),
    h("div", { class: "card" }, h("h2", {}, `Abgaben (${data.assignments.length})`),
      data.assignments.length ? h("table", { class: "atable" },
        h("thead", {}, h("tr", {}, h("th", {}, "Aufgabe"), h("th", {}, "Fällig"), h("th", {}, "Status"), h("th", {}))), h("tbody", {}, rows))
        : h("p", { class: "muted", style: "margin:0" }, mod.current ? "In diesem Kurs gibt es keine Moodle-Aufgaben." : "Aufgaben werden nur für aktuelle Module abgerufen.")),
    h("div", { class: "card" }, h("h2", {}, "Nächste Termine"),
      data.events.length ? h("div", {}, data.events.slice(0, 12).map((ev) => h("button", evButtonAttrs(ev, "lev"),
        h("span", { class: "t" }, fmtDayShort.format(parseLocal(ev.start))), h("span", { class: "dot" }),
        h("span", {}, h("b", {}, ev.title), " ", h("span", { class: "meta" }, [timeRange(ev), ev.location].filter(Boolean).join(" · "))))))
        : h("p", { class: "muted", style: "margin:0" }, "Keine Termine mit diesem Modulnamen im Kalender gefunden.")),
    h("div", { class: "card" }, h("h2", {}, "Lernsets"),
      (data.lernsets || []).length ? h("div", {}, data.lernsets.map((s) => h("button", { class: "lset", onclick: () => openLernset(s.id) },
        h("span", { style: "flex:1;min-width:0" }, h("b", {}, s.title), h("div", { class: "small muted" },
          [s.due ? `${s.due} fällig` : "nichts fällig", s.new ? `${s.new} neu` : "", `${s.total} Fragen`].filter(Boolean).join(" · "))),
        h("span", { class: "bar", title: `Wissensstand ${s.knowledge} %` }, h("i", { style: `width:${s.knowledge}%` })),
        h("span", { class: "small muted", style: "width:3.5em;text-align:right" }, `${s.knowledge} %`))))
        : h("p", { class: "muted", style: "margin:0" }, "Kein passendes Lernset gefunden. Lernsets werden über den Titel (oder das Modulkürzel in Klammern) zugeordnet.")))));
}

function moodleConnectCard(m) {
  const site = h("input", { type: "url", value: m.site });
  const user = h("input", { type: "text", autocomplete: "username", placeholder: "HTW-Benutzername (s0…)" });
  const pass = h("input", { type: "password", autocomplete: "current-password" });
  const token = h("input", { type: "text", placeholder: "Schlüssel aus Moodle (32 Zeichen)" });
  const err = h("p", { class: "error small", role: "alert" });
  const btn = h("button", { class: "btn primary", type: "submit" }, "Mit Moodle verbinden");
  const submit = async (useToken) => {
    err.textContent = ""; btn.disabled = true; btn.textContent = "Verbinde und rufe ab …";
    try {
      const r = await api("/api/moodle/connect", useToken ? { site: site.value, token: token.value } : { site: site.value, username: user.value, password: pass.value });
      pass.value = "";
      toast(r.message || "Verbunden.", !r.ok);
      renderModules();
    } catch (e) { err.textContent = e.message; btn.disabled = false; btn.textContent = "Mit Moodle verbinden"; }
  };
  return h("div", { class: "card stack" },
    h("h2", {}, "Mit Moodle verbinden"),
    h("p", { class: "muted", style: "margin:0" }, "Der Studiums-Manager holt sich deine Kurse, Aufgaben, den Abgabestatus und die Lehrenden über dieselbe Schnittstelle wie die offizielle Moodle-App. Das läuft danach automatisch, ohne KI."),
    h("form", { class: "stack", onsubmit: (e) => { e.preventDefault(); submit(false); } },
      h("label", { class: "field" }, "Moodle-Adresse", site),
      h("div", { class: "grid2" }, h("label", { class: "field" }, "Benutzername", user), h("label", { class: "field" }, "Passwort", pass)),
      h("p", { class: "hint", style: "margin:0" }, "Dein Passwort wird nur einmal an Moodle geschickt und nicht gespeichert. Gespeichert wird nur der Zugangsschlüssel, den Moodle zurückgibt, in einer privaten Datei auf diesem Rechner."),
      err, h("div", {}, btn)),
    h("details", {}, h("summary", { class: "muted", style: "cursor:pointer" }, "Anmeldung klappt nicht? Schlüssel von Hand eintragen"),
      h("div", { class: "stack", style: "margin-top:10px" },
        h("p", { class: "hint", style: "margin:0" }, "Wenn du die Moodle-App schon einmal benutzt hast: In Moodle oben rechts auf dein Profil → Einstellungen → Sicherheitsschlüssel. Kopiere den Schlüssel beim Dienst „Moodle mobile web service“."),
        h("label", { class: "field" }, "Schlüssel", token),
        h("div", {}, h("button", { class: "btn", type: "button", onclick: () => submit(true) }, "Mit Schlüssel verbinden")))));
}

function confirmMoodleDisconnect() {
  const forget = h("input", { type: "checkbox" });
  openModal([
    h("h2", {}, "Moodle trennen?"),
    h("p", { class: "muted" }, "Der Zugangsschlüssel wird von diesem Rechner gelöscht. Danach werden keine Abgaben mehr abgerufen."),
    h("label", { class: "check" }, forget, "Auch die abgerufenen Module, Aufgaben und Notizen löschen"),
    h("div", { class: "actions" },
      h("button", { class: "btn", onclick: closeModal }, "Abbrechen"),
      h("button", { class: "btn primary", style: "background:var(--bad);border-color:var(--bad)", onclick: async () => {
        await api("/api/moodle/disconnect", { forget: forget.checked }); toast("Moodle getrennt."); renderModules();
      } }, "Trennen")),
  ]);
}

/* ---------- E-Mail ---------- */
const mailState = { folder: "INBOX", folders: null, list: [], hasMore: false, q: "", unseen: false, current: null, showHtml: true };
const fmtTime = new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit" });
const fmtShortDate = new Intl.DateTimeFormat("de-DE", { day: "2-digit", month: "2-digit", year: "2-digit" });
function mailDate(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  if (sameDay(d, new Date())) return fmtTime.format(d);
  if (daysUntil(d) > -7) return new Intl.DateTimeFormat("de-DE", { weekday: "short" }).format(d) + " " + fmtTime.format(d);
  return fmtShortDate.format(d);
}

async function refreshMailBadge(value) {
  const b = document.getElementById("mail-badge");
  try {
    const n = value ?? (await api("/api/mail/state")).unread;
    b.textContent = n > 99 ? "99+" : String(n);
    b.hidden = !n;
  } catch { b.hidden = true; }
}

async function renderMail() {
  let st;
  try { st = await api("/api/mail/state"); } catch (e) { toast(e.message, true); return; }
  if (!st.connected) {
    $main.replaceChildren(h("div", { class: "scroll" }, h("div", { class: "page stack" }, h("h1", {}, "E-Mail"), mailConnectCard(st))));
    return;
  }
  mailState.st = st;
  const folders = h("nav", { class: "mfolders", "aria-label": "Ordner" }, h("p", { class: "muted small", style: "padding:6px 10px" }, "Lade Ordner …"));
  const search = h("input", { type: "text", placeholder: "Suchen (Betreff, Absender)", value: mailState.q });
  let timer;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { mailState.q = search.value; loadMailList(); }, 400); });
  const unseen = h("input", { type: "checkbox", checked: mailState.unseen, onchange: () => { mailState.unseen = unseen.checked; loadMailList(); } });
  const items = h("div", { class: "mlist-items", role: "list" });
  const reader = h("section", { class: "reader", "aria-label": "Mail" }, h("p", { class: "empty" }, "Wähle links eine Mail aus."));
  mailState.$items = items; mailState.$reader = reader; mailState.$folders = folders;
  $main.replaceChildren(h("div", { class: "mailwrap" },
    folders,
    h("section", { class: "mlist" },
      h("div", { class: "mlist-tools" },
        h("div", { class: "row" },
          h("button", { class: "btn primary", onclick: () => composeMail() }, "+ Neue Mail"),
          h("button", { class: "btn icon", title: "Aktualisieren", "aria-label": "Aktualisieren", onclick: () => loadMailList() }, "↻"),
          st.webmail && /^https:\/\//.test(st.webmail) ? h("button", { class: "btn ghost", onclick: () => window.open(st.webmail, "_blank", "noopener") }, "Webmail") : null),
        search,
        h("div", { class: "spread small" }, h("label", { class: "check" }, unseen, "Nur ungelesene"),
          h("span", { class: "muted" }, st.address))),
      items),
    reader));
  if (st.last_error) toast(st.last_error, true);
  loadFolders();
  loadMailList();
}

async function loadFolders() {
  try {
    if (!mailState.folders) mailState.folders = (await api("/api/mail/folders")).folders;
  } catch (e) { mailState.$folders.replaceChildren(h("p", { class: "error small", style: "padding:6px 10px" }, e.message)); return; }
  mailState.$folders.replaceChildren(...mailState.folders.map((f) => h("button", {
    class: "mfolder", "aria-current": String(f.id === mailState.folder), title: f.path,
    onclick: () => { mailState.folder = f.id; mailState.current = null; loadFolders(); loadMailList();
      mailState.$reader.replaceChildren(h("p", { class: "empty" }, "Wähle links eine Mail aus.")); },
  }, f.name)));
}

let mailListToken = 0;
async function loadMailList(append = false) {
  const my = ++mailListToken;
  const items = mailState.$items;
  if (!append) items.replaceChildren(h("p", { class: "empty" }, "Lade Mails …"));
  const before = append && mailState.list.length ? mailState.list[mailState.list.length - 1].uid : "";
  let res;
  try {
    res = await api(`/api/mail/list?folder=${encodeURIComponent(mailState.folder)}&q=${encodeURIComponent(mailState.q)}&unseen=${mailState.unseen ? 1 : 0}&before=${before}`);
  } catch (e) { items.replaceChildren(h("p", { class: "empty error" }, e.message)); return; }
  if (my !== mailListToken) return;
  mailState.list = append ? mailState.list.concat(res.messages) : res.messages;
  mailState.hasMore = res.has_more;
  drawMailList();
  if (mailState.folder === "INBOX") refreshMailBadge();
}

function drawMailList() {
  const items = mailState.$items;
  if (!mailState.list.length) { items.replaceChildren(h("p", { class: "empty" }, mailState.q ? "Nichts gefunden." : "Keine Mails.")); return; }
  items.replaceChildren(...[...mailState.list.map((m) => h("button", {
    class: "mitem" + (m.seen ? "" : " unread"), role: "listitem",
    "aria-current": String(mailState.current && mailState.current.uid === m.uid),
    onclick: () => openMail(m),
  },
    h("div", { class: "l1" }, h("span", { class: "from" }, m.from_name), h("span", { class: "date" }, mailDate(m.date))),
    h("div", { class: "subj" }, (m.has_attachments ? "📎 " : "") + m.subject),
    (m.module || m.from_teacher) ? h("div", { class: "tags" },
      m.from_teacher ? h("span", { class: "tag teach" }, "Lehrende") : null,
      m.module ? h("span", { class: "tag mod" }, m.module.name) : null) : null)),
    mailState.hasMore ? h("div", { style: "padding:12px;text-align:center" }, h("button", { class: "btn", onclick: () => loadMailList(true) }, "Ältere laden")) : null].filter(Boolean));
}

function mailFrame(htmlBody) {
  // Abgeschottet: keine Skripte, kein Nachladen aus dem Netz, Links öffnen nicht im Programmfenster.
  const doc = `<!DOCTYPE html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"><base target="_blank"><style>body{font:15px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1b1d21;margin:18px 22px;overflow-wrap:anywhere}img{max-width:100%}</style></head><body>${htmlBody}</body></html>`;
  return h("iframe", { sandbox: "", srcdoc: doc, title: "Inhalt der Mail", referrerpolicy: "no-referrer" });
}

async function openMail(m) {
  mailState.current = m;
  drawMailList();
  const reader = mailState.$reader;
  reader.replaceChildren(h("p", { class: "empty" }, "Lade Mail …"));
  let msg;
  try { msg = await api(`/api/mail/message?folder=${encodeURIComponent(mailState.folder)}&uid=${m.uid}`); }
  catch (e) { reader.replaceChildren(h("p", { class: "empty error" }, e.message)); return; }
  if (mailState.current !== m) return;
  if (!m.seen) { m.seen = true; drawMailList(); refreshMailBadge(); }
  const body = h("div", { class: "reader-body" });
  const drawBody = () => body.replaceChildren(msg.html && mailState.showHtml ? mailFrame(msg.html) : h("pre", {}, msg.text || "(kein Text)"));
  drawBody();
  const toggle = msg.html ? h("button", { class: "btn ghost small", onclick: () => { mailState.showHtml = !mailState.showHtml; toggle.textContent = mailState.showHtml ? "Nur Text" : "Formatiert"; drawBody(); } }, mailState.showHtml ? "Nur Text" : "Formatiert") : null;
  const d = msg.date ? new Date(msg.date * 1000) : null;
  reader.replaceChildren(
    h("div", { class: "reader-head" },
      h("h2", {}, msg.subject),
      h("div", { class: "spread" },
        h("div", {}, h("b", {}, msg.from_name), " ", h("span", { class: "muted small" }, `<${msg.from}>`),
          msg.from_teacher ? [" ", h("span", { class: "tag teach" }, "Lehrende")] : null,
          msg.module ? [" ", h("button", { class: "tag mod", style: "border:none;cursor:pointer", onclick: () => { state.moduleId = msg.module.id; setPage("modules"); } }, msg.module.name)] : null,
          h("div", { class: "small muted" }, `an ${msg.to.join(", ")}${msg.cc.length ? " · cc " + msg.cc.join(", ") : ""}`)),
        h("div", { class: "small muted" }, d ? `${fmtDayShort.format(d)} ${fmtTime.format(d)}` : "")),
      h("div", { class: "row", style: "margin-top:10px" },
        h("button", { class: "btn", onclick: () => composeMail(msg, false) }, "Antworten"),
        msg.to.length + msg.cc.length > 1 ? h("button", { class: "btn", onclick: () => composeMail(msg, true) }, "Allen antworten") : null,
        h("button", { class: "btn ghost", onclick: async () => {
          const r = await api("/api/mail/flag", { folder: mailState.folder, uid: m.uid, seen: false });
          m.seen = false; drawMailList(); refreshMailBadge(r.unread); toast("Als ungelesen markiert.");
        } }, "Ungelesen"),
        toggle),
      msg.attachments.length ? h("div", { class: "atts" }, msg.attachments.map((a) => h("button", { class: "btn small", title: "In Downloads speichern", onclick: async () => {
        try {
          const r = await api("/api/mail/attachment", { folder: mailState.folder, uid: m.uid, index: a.index });
          toast(`Gespeichert: ${r.path.split(/[\\/]/).pop()} (Downloads)`);
          await api("/api/mail/reveal", { path: r.path });
        } catch (e) { toast(e.message, true); }
      } }, `📎 ${a.filename} (${Math.max(1, Math.round(a.size / 1024))} KB)`))) : null),
    body);
}

function quote(msg) {
  const d = msg.date ? new Date(msg.date * 1000) : null;
  const head = `Am ${d ? fmtDayShort.format(d) + " um " + fmtTime.format(d) : "?"} schrieb ${msg.from_name}:`;
  return "\n\n" + head + "\n" + (msg.text || "").split("\n").map((l) => "> " + l).join("\n");
}

function composeMail(orig = null, all = false) {
  const me = (mailState.st && mailState.st.address || "").toLowerCase();
  let to = "", cc = "", subject = "", body = "";
  if (orig) {
    to = orig.reply_to || orig.from;
    if (all) cc = [...orig.to, ...orig.cc].filter((a) => a && a.toLowerCase() !== me && a !== to).join(", ");
    subject = /^(re|aw):/i.test(orig.subject) ? orig.subject : `Re: ${orig.subject}`;
    body = quote(orig);
  }
  const f = {
    to: h("input", { type: "text", value: to, placeholder: "name@htw-berlin.de, …" }),
    cc: h("input", { type: "text", value: cc }),
    subject: h("input", { type: "text", value: subject }),
    body: h("textarea", { style: "min-height:260px;font-family:inherit" }, body),
  };
  const err = h("p", { class: "error small", role: "alert" });
  const sendBtn = h("button", { class: "btn primary", type: "submit" }, "Senden");
  const split = (v) => v.split(/[,;]/).map((x) => x.trim()).filter(Boolean);
  openModal([
    h("h2", {}, orig ? "Antworten" : "Neue Mail"),
    h("p", { class: "hint" }, `Von ${mailState.st ? mailState.st.address : ""}`),
    h("form", { class: "stack", onsubmit: async (e) => {
      e.preventDefault(); err.textContent = ""; sendBtn.disabled = true; sendBtn.textContent = "Sende …";
      try {
        const r = await api("/api/mail/send", { to: split(f.to.value), cc: split(f.cc.value), subject: f.subject.value, body: f.body.value,
          reply_to: orig ? { message_id: orig.message_id, references: orig.references, uid: orig.uid, folder: orig.folder } : null });
        closeModal(); toast(r.saved_to_sent ? "Gesendet." : "Gesendet (nicht im Ordner „Gesendet“ abgelegt).");
      } catch (e2) { err.textContent = e2.message; sendBtn.disabled = false; sendBtn.textContent = "Senden"; }
    } },
      h("label", { class: "field" }, "An", f.to),
      h("label", { class: "field" }, "Cc", f.cc),
      h("label", { class: "field" }, "Betreff", f.subject),
      f.body, err,
      h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: closeModal }, "Verwerfen"), sendBtn)),
  ]);
  (orig ? f.body : f.to).focus();
  if (orig) f.body.setSelectionRange(0, 0);
}

function mailConnectCard(st) {
  const user = h("input", { type: "text", autocomplete: "username", placeholder: "HTW-Benutzername (s0…)" });
  const pass = h("input", { type: "password", autocomplete: "current-password" });
  const addr = h("input", { type: "text", placeholder: "vorname.nachname@htw-berlin.de (optional)" });
  const name = h("input", { type: "text", placeholder: "Dein Name als Absender (optional)" });
  const err = h("p", { class: "error small", role: "alert" });
  const btn = h("button", { class: "btn primary", type: "submit" }, "Verbinden");
  return h("div", { class: "card stack" },
    h("h2", {}, "HTW-Postfach verbinden"),
    h("p", { class: "muted", style: "margin:0" }, `Der Studiums-Manager liest dein Postfach direkt vom Mailserver (${st.host}, IMAP), dasselbe wie im Webmail. Mails von deinen Lehrenden werden dem passenden Modul zugeordnet, und bei neuen Mails bekommst du eine Mitteilung.`),
    h("form", { class: "stack", onsubmit: async (e) => {
      e.preventDefault(); err.textContent = ""; btn.disabled = true; btn.textContent = "Verbinde …";
      try {
        await api("/api/mail/connect", { user: user.value, password: pass.value, address: addr.value, name: name.value });
        pass.value = ""; toast("Postfach verbunden."); mailState.folders = null; renderMail();
      } catch (e2) { err.textContent = e2.message; btn.disabled = false; btn.textContent = "Verbinden"; }
    } },
      h("div", { class: "grid2" }, h("label", { class: "field" }, "Benutzername", user), h("label", { class: "field" }, "Passwort", pass)),
      h("div", { class: "grid2" }, h("label", { class: "field" }, "Absender-Adresse", addr), h("label", { class: "field" }, "Name", name)),
      h("p", { class: "hint", style: "margin:0" }, "Für den Mailabruf braucht das Programm dein Passwort dauerhaft. Es liegt im Schlüsselbund deines Betriebssystems (macOS: Schlüsselbundverwaltung), nicht im Programmordner und nie auf GitHub."),
      err, h("div", {}, btn)));
}

/* ---------- Quellen ---------- */
function maskUrl(u) {
  if (!u) return "";
  return u.replace(/(authtoken|token|key|userid|user)=([^&]+)/gi, (_, k, v) => `${k}=${v.slice(0, 3)}…`);
}
function ago(ts) {
  if (!ts) return "nie";
  const m = Math.round((Date.now() / 1000 - ts) / 60);
  if (m < 1) return "gerade eben";
  if (m < 60) return `vor ${m} Min.`;
  if (m < 1440) return `vor ${Math.round(m / 60)} Std.`;
  return `vor ${Math.round(m / 1440)} Tagen`;
}
function readFile(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsText(file); });
}

async function renderSources() {
  const { sources } = await api("/api/sources");
  state.meta._hasSources = sources.length > 0;
  const catOptions = (sel) => state.meta.categories.map((c) => h("option", { value: c.id, selected: c.id === sel }, c.label));

  const list = sources.length ? sources.map((src) => {
    const catSel = h("select", { style: "width:auto", onchange: async () => { await api("/api/source/update", { id: src.id, default_category: catSel.value }); toast("Gespeichert."); } }, catOptions(src.default_category));
    const enabled = h("input", { type: "checkbox", checked: !!src.enabled, onchange: async () => { await api("/api/source/update", { id: src.id, enabled: enabled.checked }); toast(enabled.checked ? "Eingeblendet." : "Ausgeblendet."); } });
    const syncBtn = h("button", { class: "btn", onclick: async () => {
      syncBtn.disabled = true; syncBtn.textContent = "Rufe ab …";
      try {
        if (src.kind === "url") { const r = await api("/api/source/sync", { id: src.id }); toast(r.message, !r.ok); }
        else {
          const text = await pickFile(); if (!text) return;
          await api("/api/source/update", { id: src.id, ics: text }); toast("Datei ersetzt.");
        }
      } catch (e) { toast(e.message, true); }
      renderSources();
    } }, src.kind === "url" ? "Jetzt abrufen" : "Datei ersetzen");
    return h("div", { class: "card src" },
      h("div", { class: "bar", style: `background:${src.color || "var(--muted)"}` }),
      h("div", { class: "stack" },
        h("div", {}, h("h3", { style: "margin:0" }, src.name),
          h("div", { class: "url", title: src.kind === "url" ? "Der Link wird gekürzt angezeigt, weil er einen persönlichen Schlüssel enthält." : "" },
            src.kind === "url" ? maskUrl(src.url) : "importierte .ics-Datei")),
        h("div", { class: "small muted" }, `${src.event_count || 0} Einträge · zuletzt abgerufen ${ago(src.last_sync)}`),
        src.last_error ? h("div", { class: "small error" }, src.last_error) : null,
        h("div", { class: "row small" }, h("span", { class: "muted" }, "Termine ohne erkennbare Art gelten als"), catSel,
          h("label", { class: "check" }, enabled, "im Kalender zeigen"))),
      h("div", { class: "row" }, syncBtn,
        h("button", { class: "btn danger", onclick: () => confirmDelete(src) }, "Entfernen")));
  }) : [h("p", { class: "muted" }, "Noch keine Kalender verbunden.")];

  const urlIn = h("input", { type: "url", placeholder: "https://… oder webcal://…" });
  const nameIn = h("input", { type: "text", placeholder: "z. B. LSF Stundenplan" });
  const defSel = h("select", {}, catOptions("vorlesung"));
  const err = h("p", { class: "error small", role: "alert" });
  const addBtn = h("button", { class: "btn primary", type: "submit" }, "Verbinden");
  const fileDrop = h("div", { class: "drop" }, "Oder eine .ics-Datei hierher ziehen  ",
    h("button", { class: "btn", type: "button", onclick: async () => { const t = await pickFile(); if (t) addFromFile(t); } }, "Datei wählen …"));
  const addFromFile = async (text, fname) => {
    err.textContent = "";
    try {
      await api("/api/source/add", { name: nameIn.value || (fname || "Importierter Kalender").replace(/\.ics$/i, ""), ics: text, default_category: defSel.value });
      toast("Kalender importiert."); renderSources();
    } catch (e) { err.textContent = e.message; }
  };
  fileDrop.addEventListener("dragover", (e) => { e.preventDefault(); fileDrop.classList.add("over"); });
  fileDrop.addEventListener("dragleave", () => fileDrop.classList.remove("over"));
  fileDrop.addEventListener("drop", async (e) => {
    e.preventDefault(); fileDrop.classList.remove("over");
    const file = e.dataTransfer.files[0]; if (file) addFromFile(await readFile(file), file.name);
  });
  const form = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault(); err.textContent = "";
    if (!urlIn.value.trim()) { err.textContent = "Bitte den Link einfügen."; return; }
    addBtn.disabled = true; addBtn.textContent = "Rufe ab …";
    try {
      const r = await api("/api/source/add", { name: nameIn.value, url: urlIn.value, default_category: defSel.value });
      toast(`„${r.source.name}“ verbunden: ${r.source.event_count} Einträge.`); renderSources();
    } catch (e2) { err.textContent = e2.message; addBtn.disabled = false; addBtn.textContent = "Verbinden"; }
  } },
    h("label", { class: "field" }, "Kalender-Link", urlIn),
    h("div", { class: "grid2" }, h("label", { class: "field" }, "Name", nameIn), h("label", { class: "field" }, "Termine ohne erkennbare Art gelten als", defSel)),
    err, h("div", { class: "row" }, addBtn), fileDrop);

  const preset = (name, cat) => { nameIn.value = name; defSel.value = cat; urlIn.focus(); };
  $main.replaceChildren(h("div", { class: "scroll" }, h("div", { class: "page stack" },
    h("div", { class: "spread" }, h("h1", {}, "Kalender-Quellen"),
      sources.some((s) => s.kind === "url") ? h("button", { class: "btn", onclick: async () => {
        const r = await api("/api/source/sync", {}); const bad = r.results.filter((x) => !x.ok);
        toast(bad.length ? `${bad.length} Quelle(n) mit Fehler.` : "Alle Kalender aktualisiert.", bad.length > 0); renderSources();
      } }, "Alle abrufen") : null),
    h("p", { class: "muted" }, "Abonnierte Kalender werden automatisch abgerufen (Einstellungen → Abruf). Die Links enthalten einen persönlichen Schlüssel und bleiben nur auf diesem Rechner gespeichert."),
    ...list,
    h("div", { class: "card stack" }, h("h2", {}, "Kalender hinzufügen"),
      h("div", { class: "grid2 howto" },
        h("div", {}, h("b", {}, "LSF (Lehrveranstaltungen)"),
          h("ol", {}, h("li", {}, "Im LSF anmelden und deinen Stundenplan öffnen."), h("li", {}, "Über oder unter dem Wochenplan nach „iCalendar Export“ bzw. „iCal“ suchen. Ist es ein Link: Rechtsklick → Link kopieren und unten einfügen."), h("li", {}, "Ist es nur ein Download: die .ics-Datei unten hineinziehen. Bei Änderungen dann neu importieren.")),
          h("button", { class: "btn", type: "button", onclick: () => preset("LSF Stundenplan", "vorlesung") }, "Für LSF ausfüllen"),
          " ", h("a", { href: "https://lsf.htw-berlin.de/", target: "_blank", rel: "noopener" }, "LSF öffnen")),
        h("div", {}, h("b", {}, "Moodle (Abgaben und Termine)"),
          h("ol", {}, h("li", {}, "In Moodle den Kalender öffnen → „Kalender importieren oder exportieren“ → „Kalender exportieren“."), h("li", {}, "„Alle Termine“ und „Letzte und nächste 60 Tage“ wählen, dann „Kalender-URL abfragen“."), h("li", {}, "Angezeigte URL kopieren und unten einfügen.")),
          h("button", { class: "btn", type: "button", onclick: () => preset("Moodle", "abgabe") }, "Für Moodle ausfüllen"),
          " ", h("a", { href: "https://moodle.htw-berlin.de/calendar/export.php", target: "_blank", rel: "noopener" }, "Moodle-Export öffnen"))),
      form))));
}

function pickFile() {
  return new Promise((resolve) => {
    $file.value = "";
    $file.onchange = async () => resolve($file.files[0] ? await readFile($file.files[0]) : null);
    $file.click();
  });
}

function confirmDelete(src) {
  openModal([
    h("h2", {}, `„${src.name}“ entfernen?`),
    h("p", { class: "muted" }, "Die Termine dieser Quelle verschwinden aus dem Kalender. Deine eigenen Termine bleiben erhalten."),
    h("div", { class: "actions" },
      h("button", { class: "btn", onclick: closeModal }, "Abbrechen"),
      h("button", { class: "btn primary", style: "background:var(--bad);border-color:var(--bad)", onclick: async () => {
        await api("/api/source/delete", { id: src.id }); toast("Quelle entfernt."); renderSources();
      } }, "Entfernen")),
  ]);
}

/* ---------- Einstellungen ---------- */
async function renderSettings() {
  await loadMeta();
  const s = state.meta.settings;
  const save = async (changes, msg = "Gespeichert.") => {
    try { const r = await api("/api/settings", { settings: changes }); state.meta.settings = r.settings; applyTheme(); toast(msg); }
    catch (e) { toast(e.message, true); }
  };
  const notif = h("input", { type: "checkbox", checked: s.notifications, onchange: () => save({ notifications: notif.checked }) });
  const bg = h("input", { type: "checkbox", checked: state.meta.background, onchange: async () => {
    const r = await api("/api/background", { enabled: bg.checked }); toast(r.message, !r.ok); bg.checked = r.installed;
  } });
  const remRows = state.meta.categories.map((c) => {
    const box = h("div", {}, reminderPicker(s.reminders[c.id] || [], `r-${c.id}`));
    box.addEventListener("change", () => save({ reminders: { ...state.meta.settings.reminders, [c.id]: readReminders(box, `r-${c.id}`) } }));
    return h("div", { class: `stack cat-${c.id}`, style: "padding:8px 0;border-top:1px solid var(--line-soft)" },
      h("div", { class: "row" }, h("span", { class: "dot" }), h("b", {}, c.label)), box);
  });
  const sel = (key, opts) => h("select", { style: "width:auto", onchange: (e) => save({ [key]: isNaN(Number(e.target.value)) ? e.target.value : Number(e.target.value) }) },
    opts.map(([v, l]) => h("option", { value: String(v), selected: String(s[key]) === String(v) }, l)));
  const hours = (from, to) => [...Array(to - from + 1)].map((_, i) => [from + i, `${from + i}:00`]);
  const we = h("input", { type: "checkbox", checked: s.show_weekends, onchange: () => save({ show_weekends: we.checked }) });
  const mailBox = h("div", {});
  api("/api/mail/state").then((ms) => {
    if (!ms.connected) { mailBox.replaceChildren(h("p", { class: "hint", style: "margin:0" }, "Kein Postfach verbunden. Das geht unter „E-Mail“.")); return; }
    const a = h("input", { type: "text", value: ms.address }), n = h("input", { type: "text", value: ms.name });
    mailBox.replaceChildren(h("div", { class: "stack" },
      h("p", { class: "hint", style: "margin:0" }, `Verbunden als ${ms.user} · Passwort ${ms.password_in === "keyring" ? "im Schlüsselbund" : "in einer privaten Datei im Datenordner"}`),
      h("div", { class: "grid2" }, h("label", { class: "field" }, "Absender-Adresse", a), h("label", { class: "field" }, "Name", n)),
      h("div", { class: "row" },
        h("button", { class: "btn", onclick: async () => { try { await api("/api/mail/profile", { address: a.value, name: n.value }); toast("Gespeichert."); } catch (e) { toast(e.message, true); } } }, "Speichern"),
        h("button", { class: "btn danger", onclick: async () => { await api("/api/mail/disconnect", {}); mailState.folders = null; toast("Postfach getrennt, Passwort gelöscht."); refreshMailBadge(0); renderSettings(); } }, "Postfach trennen"))));
  }).catch(() => {});
  const mic = h("input", { type: "checkbox", checked: s.moodle_in_calendar, onchange: () => save({ moodle_in_calendar: mic.checked }) });

  $main.replaceChildren(h("div", { class: "scroll" }, h("div", { class: "page stack" },
    h("h1", {}, "Einstellungen"),
    h("div", { class: "card stack" }, h("h2", {}, "Benachrichtigungen"),
      h("div", {}, h("label", { class: "check" }, notif, "Erinnerungen als Systembenachrichtigung schicken")),
      h("div", {}, h("label", { class: "check" }, bg, "Auch erinnern, wenn das Programm geschlossen ist")),
      h("p", { class: "hint" }, {
        darwin: "Läuft als LaunchAgent alle 5 Minuten. Beim ersten Mal fragt macOS eventuell, ob „Skripteditor“ Mitteilungen senden darf.",
        win32: "Läuft über die Windows-Aufgabenplanung alle 5 Minuten.",
      }[state.meta.platform] || "Läuft als systemd-User-Timer alle 5 Minuten."),
      h("div", {}, h("button", { class: "btn", onclick: async () => { const r = await api("/api/notify/test", {}); toast(r.ok ? "Testbenachrichtigung verschickt." : "Benachrichtigung konnte nicht angezeigt werden.", !r.ok); } }, "Test-Benachrichtigung"))),
    h("div", { class: "card" }, h("h2", {}, "Standard-Erinnerungen je Kategorie"),
      h("p", { class: "hint" }, "Wie lange vorher du erinnert wirst. Einzelne Termine kannst du abweichend einstellen. Ganztägige Termine zählen ab 8 Uhr morgens."),
      remRows),
    h("div", { class: "card stack" }, h("h2", {}, "Kalender"),
      h("div", { class: "row" }, h("span", {}, "Kalender-Abos abrufen"), sel("sync_hours", [[1, "jede Stunde"], [3, "alle 3 Stunden"], [6, "alle 6 Stunden"], [12, "alle 12 Stunden"], [24, "täglich"], [0, "nur von Hand"]])),
      h("div", { class: "row" }, h("span", {}, "Wochenansicht von"), sel("week_start_hour", hours(0, 12)), h("span", {}, "bis"), sel("week_end_hour", hours(13, 24))),
      h("div", { class: "row" }, h("span", {}, "Beim Start zeigen"), sel("default_view", [["week", "Woche"], ["month", "Monat"], ["list", "Liste"]])),
      h("label", { class: "check" }, we, "Wochenenden anzeigen"),
      h("label", { class: "check" }, mic, "Abgaben aus der Moodle-Verbindung im Kalender zeigen"),
      h("div", { class: "row" }, h("span", {}, "Darstellung"), sel("theme", [["auto", "wie das System"], ["light", "hell"], ["dark", "dunkel"]]))),
    h("div", { class: "card stack" }, h("h2", {}, "E-Mail"),
      h("div", { class: "row" }, h("span", {}, "Bei neuen Mails benachrichtigen"), sel("mail_notify", [["all", "bei allen"], ["important", "nur von Lehrenden und zu Modulen"], ["off", "nie"]])),
      mailBox),
    h("div", { class: "card stack" }, h("h2", {}, "Daten"),
      h("p", { class: "hint" }, "Termine, Kalender-Links und Einstellungen liegen nur auf diesem Rechner, nicht im Programmordner und nicht auf GitHub:"),
      h("code", {}, state.meta.data_dir),
      h("div", {}, h("button", { class: "btn", onclick: () => api("/api/open-data", {}) }, "Ordner öffnen"))))));
}

/* ---------- Tastatur ---------- */
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$modal.hidden) { closeModal(); return; }
  if (state.page !== "calendar" || !$modal.hidden) return;
  if (e.target.closest("input,select,textarea") || e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key.toLowerCase();
  if (e.key === "ArrowLeft") step(-1);
  else if (e.key === "ArrowRight") step(1);
  else if (k === "t") { state.cursor = startOfDay(new Date()); renderCalendar(); }
  else if (k === "m" || k === "w" || k === "l") { state.view = { m: "month", w: "week", l: "list" }[k]; renderCalendar(); }
  else if (k === "n") editEvent(null);
  else return;
  e.preventDefault();
});

/* ---------- Start ---------- */
(async function init() {
  try {
    await loadMeta();
  } catch (e) {
    $main.replaceChildren(h("p", { class: "pad error" }, `Programm konnte nicht starten: ${e.message}`));
    return;
  }
  state.view = state.meta.settings.default_view || "week";
  let start = decodeURIComponent(location.hash.slice(1));
  if (start.startsWith("mod=")) { state.moduleId = start.slice(4); start = "modules"; }
  setPage(["calendar", "modules", "mail", "lernen", "sources", "settings"].includes(start) ? start : "calendar");
  loadModules();
  refreshMailBadge();
  setInterval(refreshMailBadge, 2 * 60 * 1000);
  // Kalender jede Minute neu zeichnen (Jetzt-Linie, Seitenleiste), aber nicht während ein Dialog offen ist
  setInterval(() => { if (state.page === "calendar" && $modal.hidden) renderCalendar(); }, 5 * 60 * 1000);
})();
