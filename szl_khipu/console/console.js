// SPDX-License-Identifier: Apache-2.0
// (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"use strict";

const $ = (id) => document.getElementById(id);
const state = { khipu: null, tests: {}, at: -1, run: null, said: {}, total: 0, asked: 0, painted: 0 };
const SEEN = "khipu-console-last-seen";

// ---------------------------------------------------------------- helpers

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k in node && k !== "list") node[k] = v; else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

// A failed request is an error with the server's own reason. It never turns into an empty result.
async function api(path, body) {
  const options = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    state.down = true;
    showHealth();
    throw Object.assign(new Error("The console server did not answer."), { offline: true });
  }
  if (state.down) { state.down = false; showHealth(); }
  let data = null;
  try { data = await response.json(); } catch { /* handled below */ }
  if (!response.ok) throw new Error(sentence(data && data.error ? data.error : `The server answered HTTP ${response.status}`));
  if (data === null) throw new Error("The server sent something that is not JSON.");
  return data;
}

function sentence(text) {
  const t = String(text).trim();
  return t.charAt(0).toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? "" : ".");
}

function say(node, text, bad = false) {
  node.textContent = text;
  node.classList.toggle("bad", bad);
  delete node.dataset.words;
}

// The words are read out when they change. The seconds are for the eye only, or a screen reader would never stop.
function progress(node, words, seconds) {
  if (node.dataset.words !== words) {
    say(node, words);
    node.dataset.words = words;
    node.append(el("span", { "aria-hidden": "true" }));
  }
  node.lastChild.textContent = ` (${Math.round(seconds)} s)`;
}

function showHealth() {
  const trouble = state.down ? "The console server is not answering." : state.broken || state.alarm;
  say($("health"), trouble || `Connected · ${plural(state.total, "entry", "entries")} on the record`, Boolean(trouble));
}

const number = (n) => Number(n).toLocaleString("en-US");
const small = (p) => (p < 0.0001 ? p.toExponential(1) : String(Number(p.toPrecision(2))));
const plural = (n, word, words = `${word}s`) => `${number(n)} ${n === 1 ? word : words}`;
const when = (utc) => new Date(utc).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const thinking = (s) => (s.think === false ? "thinking off" : s.think === true ? "thinking on" : s.think ? `thinking ${s.think}` : "");

// Browser storage can be switched off. Without it the page still works, but forgets between visits.
function recall(key) { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } }
function keep(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* see above */ } }

// ---------------------------------------------------------------- drawing

const STEP = 20, GAP = 16, KNOT = 9;
const fill = (rgb) => (rgb ? `color(srgb ${rgb.map((v) => v.toFixed(3)).join(" ")})` : "currentColor");

function knotMarks(knots, x, from, dir) {
  // Knots sit in order along the cord, with a wider space where the place value changes.
  const marks = [];
  let y = from, last = null;
  for (const [type, value, turns] of knots) {
    const place = type.startsWith("S") && value ? String(value).length : 1;
    if (last !== null) y += dir * (place === last ? KNOT : KNOT + 7);
    last = place;
    if (/^(L|LL|BL|SP)$/.test(type)) {
      const n = Math.max(2, Math.min(9, turns || value || 2)), h = 3 + n * 2.6;
      const top = dir > 0 ? y - 3 : y - h + 3;
      marks.push(svg("rect", { class: "knot", x: x - 4, y: top, width: 8, height: h, rx: 3 }));
      for (let i = 1; i < n; i++) marks.push(svg("line", { class: "turn", x1: x - 3.4, x2: x + 3.4, y1: top + (i * h) / n + 1, y2: top + (i * h) / n - 1 }));
      y += dir * (h - 6);
    } else if (type.startsWith("E")) {
      marks.push(svg("circle", { class: "knot", cx: x, cy: y - 2.4, r: 2.6 }), svg("circle", { class: "knot", cx: x, cy: y + 2.4, r: 2.6 }));
    } else {
      marks.push(svg("circle", { class: "knot", cx: x, cy: y, r: 3.6 }));
    }
  }
  return { marks, end: y };
}

// One drawing routine for museum khipus and for this console's own receipts.
function draw(cords, { knots, label }) {
  const kids = new Map(), roots = [];
  cords.forEach((c, i) => {
    const row = { c, i };
    if (c.parent) (kids.get(c.parent) || kids.set(c.parent, []).get(c.parent)).push(row);
    else roots.push(row);
  });
  const order = (a, b) => a.c.ordinal - b.c.ordinal || a.i - b.i;
  roots.sort((a, b) => (a.c.primary || 0) - (b.c.primary || 0) || order(a, b));
  const reach = (c, up) => Math.max(up ? 40 : 46, Math.min(up ? 96 : 210, (c.length || 28) * (up ? 1.8 : 4)));
  // Leave room above the main cord for the longest top cord, its number and its side cords.
  const rise = (c) => Math.max(24 + Math.max(reach(c, true), knots ? 34 - knotMarks(c.knots, 0, 0, -1).end : 0),
    ...(kids.get(c.label) || []).map((side) => 12 + rise(side.c)));
  const main = Math.max(18, ...cords.filter((c) => c.role === "top").map(rise));
  const parts = [], place = [];
  let x = 24, key = null, low = main + 60;

  const put = (row, x0, y0, up) => {
    const { c, i } = row, dir = up ? -1 : 1, mine = x;
    const run = knots ? knotMarks(c.knots, mine, y0 + dir * 22, dir) : { marks: [], end: y0 };
    const size = reach(c, up);
    const y1 = up ? Math.min(y0 - size, run.end - 12) : Math.max(y0 + size, run.end + 14);
    const path = x0 === mine ? `M${mine} ${y0}V${y1}` : `M${x0} ${y0}Q${mine} ${y0} ${mine} ${y0 + 14}V${y1}`;
    const g = svg("g", { "data-i": i }, svg("path", { class: "edge", d: path }));
    const strand = svg("path", { class: c.rgb || c.colour === undefined ? "strand" : "strand bare", d: path });
    if (c.rgb || c.colour === undefined) strand.style.stroke = fill(c.rgb);
    g.append(strand, ...run.marks);
    if (c.broken) g.append(svg("path", { class: "torn", d: `M${mine - 5} ${y1 + 3}l3.3 4 3.4-4 3.3 4` }));
    if (knots) {
      const text = svg("text", { x: mine, y: up ? y1 - 6 : y1 + 20 });
      text.textContent = c.value === null ? "?" : String(c.value);
      g.append(text);
    }
    g.append(svg("rect", { class: "hit", x: mine - STEP / 2, y: Math.min(y0, y1) - 8, width: STEP, height: Math.abs(y1 - y0) + 30 }));
    parts.push(g);
    place[i] = { g, x: mine };
    low = Math.max(low, y1);
    x += STEP + (knots ? 7 * Math.max(0, String(c.value ?? "").length - 2) : 0);
    for (const side of (kids.get(c.label) || []).sort(order)) put(side, mine, y0 + dir * 12, up);
  };

  for (const row of roots) {
    const next = row.c.role === "pendant" ? `g${row.c.group}` : `${row.c.role}${row.i}`;
    if (key !== null && next !== key) x += GAP;
    key = next;
    put(row, x, main, row.c.role === "top");
  }
  const width = x + 4, height = low + 30;
  const image = svg("svg", { class: "drawn", width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label },
    svg("line", { class: "main-cord", x1: 10, x2: width - 10, y1: main, y2: main }), ...parts);
  return { image, place };
}

// ---------------------------------------------------------------- the khipu

const ROLE = { pendant: "hanging cord", top: "top cord", marker: "marker cord", subsidiary: "side cord", orphan: "loose cord" };

function describe(c) {
  const bits = [`Cord ${c.label}`, c.parent ? `side cord of ${c.parent}` : ROLE[c.role] + (c.group ? ` in group ${c.group}` : "")];
  bits.push(c.colour ? `colour ${c.colour}` : "colour not recorded");
  if ($("peek").checked) bits.push(c.value === null ? "number unknown" : `number ${number(c.value)}`);
  if (c.broken) bits.push("broken or cut, so knots may be missing");
  return sentence(bits.join(" · "));
}

function select(i, scroll) {
  if (!state.place || !state.place[i]) return;
  state.place.forEach((p) => p && p.g.classList.remove("on"));
  state.place[i].g.classList.add("on");
  state.at = i;
  say($("cord"), describe(state.khipu.cords[i]));
  if (scroll) $("stage").scrollTo({ left: state.place[i].x - $("stage").clientWidth / 2 });
}

function paint() {
  const k = state.khipu, peek = $("peek").checked;
  const { image, place } = draw(k.cords, { knots: peek, label: `${k.id}: ${plural(k.cords.length, "cord")} in ${plural(k.groups, "group")}` });
  state.place = place;
  state.walk = place.map((p, i) => [p ? p.x : 0, i]).sort((a, b) => a[0] - b[0]).map((p) => p[1]);
  $("stage").replaceChildren(image);
  if (state.at >= 0) select(state.at, false); else say($("cord"), "Select a cord to read it.");
}

// The server holds the numbers back until someone asks, and asking goes on the record. Unticking does not take it off again.
async function peek() {
  try {
    if ($("peek").checked && !state.khipu.numbers) {
      await api("/api/show", { khipu: state.khipu.id });
      await Promise.all([openKhipu(state.khipu.id), refresh()]);
    } else paint();
  } catch (error) {
    $("peek").checked = false;
    say($("cord"), error.message, true);
  }
}

// The last khipu asked for wins, whatever order the answers come in. A button pressed while one is opening waits for it, and does
// nothing if it cannot be opened. Once the page has said so, the khipu still on screen can be used again.
let opening = Promise.resolve(true), failed = null, turn = 0;
function openKhipu(id) { return (opening = load(id, ++turn)); }
const ready = () => opening === failed || opening;

async function load(id, mine) {
  try {
    const k = await api(`/api/khipu?id=${encodeURIComponent(id)}`);
    if (mine !== turn) return opening;
    if (!state.khipu || state.khipu.id !== k.id) {
      state.at = -1;
      state.said = {};
      $("peek").checked = false;
      $("colour").replaceChildren(...k.colours.map(([code, n]) => el("option", { value: code, textContent: `${code} (${plural(n, "hanging cord")})` })));
      if (!state.run) say($("rule-note"), "");
      $("stage").scrollLeft = 0;
    }
    state.khipu = k;
    $("pick").value = k.id;
    if (!location.hash) history.replaceState(null, "", `#${k.id}`); else if (location.hash !== `#${k.id}`) location.hash = k.id;
    $("khipu-title").textContent = k.name && k.name !== k.id ? `${k.id} (${k.name})` : k.id;
    const bare = k.cords.filter((c) => !c.rgb).length;
    $("khipu-facts").textContent = [k.museum, k.provenance && k.provenance.toLowerCase() !== "unknown" ? `from ${k.provenance}` : "place of origin not recorded",
      plural(k.cords.length, "cord"), bare && `${number(bare)} of unknown colour, drawn striped`].filter(Boolean).join(" · ");
    paint();
    paintRules();
    paintIdeas();
    paintBlind();
    blindHint();
    return true;
  } catch (error) {
    if (mine !== turn) return opening;
    failed = opening;
    if (state.khipu) $("pick").value = state.khipu.id;
    say($("cord"), error.message, true);
    return false;
  }
}

// ---------------------------------------------------------------- freeze, then look

const VERDICT = {
  HOLDS_UP: ["✓", "Holds up"],
  COULD_BE_LUCK: ["✕", "Could be luck"],
  NOT_FOUND: ["✕", "Not found here"],
  NOT_TESTABLE: ["–", "Cannot be tested on this khipu"],
};

function reading(r) {
  const q = r.result, bar = `to hold up it must be ${small(r.verdict.bar)} or less`;
  if (!q.places) return "This khipu has nothing to test the rule on.";
  const count = `True for ${number(q.observed)} of ${plural(q.places, ...state.tests[r.test].unit)}`;
  if (r.verdict.verdict === "NOT_TESTABLE") return `${count}, but this khipu is too small to tell. Even the highest count possible comes up too often by chance (p = ${small(q.least)}; ${bar}).`;
  return `${count}. Chance alone gives about ${Number(q.expected.toPrecision(2))}. p = ${small(q.p)}; ${bar}.`;
}

const ruleName = (test, params) => state.tests[test].title + (params.colour ? `: ${params.colour}` : "");

function paintRules() {
  const k = state.khipu, frozen = new Set(k.rules.map((r) => r.test + JSON.stringify(r.params)));
  const chosen = new FormData($("rule-form")).get("test");
  const boxes = Object.entries(state.tests).map(([id, t]) => {
    const why = t.param ? !k.colours.length && "no colours recorded on hanging cords" : frozen.has(`${id}{}`) && "frozen below";
    return el("label", { className: "choice" },
      el("input", { type: "radio", name: "test", value: id, disabled: Boolean(why), checked: chosen === id && !why }),
      el("span", { textContent: why ? `${t.title} (${why})` : t.title }));
  });
  $("tests").replaceChildren($("tests").querySelector("legend"), ...boxes);
  explain();
  $("frozen-title").hidden = !k.rules.length;
  $("frozen").replaceChildren(...[...k.rules].reverse().map((r) => {
    const item = el("li", { id: `rule-${r.seq}`, tabIndex: -1 }, el("p", { className: "title", textContent: ruleName(r.test, r.params) }));
    if (r.result) {
      const [mark, word] = VERDICT[r.verdict.verdict];
      item.append(el("p", { className: "verdict", textContent: word, "data-mark": mark }), el("p", { className: "muted", textContent: reading(r) }));
    } else {
      const button = el("button", { className: "btn btn-secondary", type: "button", textContent: "Show the result" });
      button.addEventListener("click", () => look(r, button));
      item.append(button);
    }
    const seen = state.tests[r.test].in_view ? "with the colours in view" : r.numbers_shown ? "after the numbers were shown here" : "before any numbers were shown here";
    item.append(el("p", { className: "muted", textContent: `Frozen ${when(r.utc)} by a person${r.by === "person" ? "" : `, on ${r.by}'s suggestion`}, ${seen}` }));
    return item;
  }));
}

function explain() {
  const id = new FormData($("rule-form")).get("test"), t = state.tests[id];
  $("colour-field").hidden = !(t && t.param);
  $("how").textContent = t ? `${t.how} To measure chance: ${t.null.charAt(0).toLowerCase()}${t.null.slice(1)}${t.in_view ? " The drawing already shows the colours; the small share allows for that." : ""}` : "Choose a rule. However many you try on one khipu, the chance of a lucky pass stays at 5% or less: every rule has its own small share of that allowance.";
}

// The list is drawn again after every change, so put the keyboard back where the reader was.
function returnTo(seq) {
  const item = $(`rule-${seq}`);
  if (item) (item.querySelector("button") || item).focus();
}

async function freeze(test, params, by = "person", khipu = null) {
  if (!(await ready())) return say($("rule-note"), "That khipu could not be opened, so nothing was frozen.", true);
  if (khipu && khipu !== state.khipu.id) return;
  try {
    const r = await api("/api/freeze", { khipu: state.khipu.id, test, params, by });
    await Promise.all([openKhipu(state.khipu.id), refresh()]);
    say($("rule-note"), r.already ? "That rule was already frozen here." : `Frozen as entry ${r.seq}. Now you can look.`);
    returnTo(r.seq);
  } catch (error) {
    say($("rule-note"), error.message, true);
  }
}

async function look(rule, button) {
  const id = state.khipu.id;
  button.disabled = true;
  button.textContent = "Counting…";
  try {
    const r = await api("/api/look", { id: rule.id });
    await Promise.all([state.khipu.id === id ? openKhipu(id) : null, refresh()]);
    if (state.khipu.id !== id) return;
    say($("rule-note"), `Result: ${VERDICT[r.verdict.verdict][1].toLowerCase()}.`);
    returnTo(rule.seq);
  } catch (error) {
    button.disabled = false;
    button.textContent = "Show the result";
    if (state.khipu.id === id) say($("rule-note"), error.message, true);
  }
}

// ---------------------------------------------------------------- model runs

// Follow one run to its end. The run lives on the server, so a dropped connection or a closed page does not stop it.
async function follow(job) {
  const { khipu, kind } = job, note = noteOf(kind);
  let lost = 0;
  state.run = job;
  try {
    blindHint();
    while (job.state === "running") {
      const seats = Object.entries(job.seats).filter(([, s]) => s !== "waiting" || kind === "blind").map(([name, s]) => `${name}: ${s}`).join(" · ");
      progress(note, lost ? "The console is not answering. The run goes on there. Still trying." : `${khipu} · ${seats}`, lost || job.seconds);
      await new Promise((resolve) => setTimeout(resolve, 1000));
      try {
        job = await api(`/api/run?id=${job.id}`);
        lost = 0;
      } catch (error) {
        if (!error.offline || ++lost > 300) throw error;
      }
    }
  } finally {
    state.run = null;
  }
  const here = state.khipu.id === khipu;
  await Promise.all([here ? openKhipu(khipu) : null, refresh()]);
  if (job.state !== "done") throw new Error(sentence(job.why || "The run failed"));
  if (here) { state.said = job.said; paintBlind(); paintIdeas(); }
  if (kind === "blind") blindHint(here ? "Finished." : `The test on ${khipu} has finished.`);
  else say(note, here ? "The models have answered. Their ideas are below." : `The ideas for ${khipu} are ready.`);
}

const noteOf = (kind) => $(kind === "blind" ? "blind-note" : "rule-note");

function runFailed(kind, error) {
  blindHint();
  say(noteOf(kind), error.message, true);  // after the hint, so the reason stays on screen
}

async function ask(kind) {
  if (state.run) return;
  const note = noteOf(kind);
  if (!(await ready())) return say(note, "That khipu could not be opened, so no model was asked.", true);
  $("blind").disabled = $("suggest").disabled = true;
  try {
    const body = { khipu: state.khipu.id };
    await follow(await (kind === "blind" ? api("/api/blind", body) : api("/api/suggest", body)));
  } catch (error) {
    runFailed(kind, error);
  }
}

const testable = () => state.index.filter((k) => k.blind);
const canTest = () => testable().some((k) => k.id === state.khipu.id);

// Say what a blind test would do here before anyone presses the button.
function blindHint(news = "") {
  const busy = Boolean(state.run);
  $("blind").disabled = busy || !state.models || !canTest();
  $("suggest").disabled = busy || !state.models;
  $("other").hidden = !state.models || canTest();
  if (busy && state.run.kind === "blind") return;
  const hint = !state.models ? "No model is set up on this console."
    : !canTest() ? `A blind test would show nothing here: this khipu has too little room for sums, or too many equal numbers. ${number(testable().length)} of the ${number(state.index.length)} khipus can be tested.`
      : `Sends public cord data from this khipu, without its name, to ${state.models.map((s) => `${s.seat} (${[s.where, thinking(s)].filter(Boolean).join(", ")})`).join(" and ")}. It can take a few minutes. ${plural(state.left ?? 0, "model call")} left today.`;
  say($("blind-note"), `${news} ${hint}`.trim());
}

function paintBlind() {
  const entry = state.khipu.blind;
  if (!entry) { $("blind-result").replaceChildren(); return; }
  const b = entry.body, key = b.sealed, all = state.khipu.cords.length, cell = (s) => `${s.exact} right, ${s.wrong} wrong, ${s.blank} blank`;
  const failed = (s) => `Failed: ${sentence(s.why)}${state.said[s.seat] ? ` It said: ${sentence(state.said[s.seat])}` : ""} Not counted.`;
  $("blind-result").replaceChildren(
    el("h3", { textContent: `Latest blind test here, ${when(entry.utc)}` }),
    el("p", { textContent: `Hidden: ${key.hidden.map((c, i) => `${c} (${number(key.answers.real[i] / key.factor)})`).join(", ")}. ${b.cords < all ? `The models saw ${b.cords} of its ${number(all)} cords. ` : ""}They saw every number multiplied by ${key.factor}, so a number remembered from the published khipu would be wrong.` }),
    el("div", { className: "scroll" }, el("table", { className: "table" },
      el("thead", {}, el("tr", {}, ...["Contestant", "Real khipu", "Scrambled copy"].map((h) => el("th", { scope: "col", textContent: h })))),
      el("tbody", {}, ...b.seats.map((s) => el("tr", {}, el("th", { scope: "row", textContent: s.seat }),
        ...(s.state === "answered" ? [el("td", { textContent: cell(s.real) }), el("td", { textContent: cell(s.twin) })]
          : [el("td", { colSpan: 2, className: "bad", textContent: failed(s) })])))))));
}

function paintIdeas() {
  const entry = state.khipu.ideas, frozen = new Set(state.khipu.rules.map((r) => r.test + JSON.stringify(r.params)));
  $("ideas").hidden = !entry;
  if (!entry) return;
  const s = entry.body, said = state.said[s.proposer];
  const none = s.why ? `${s.proposer} gave no usable answer: ${sentence(s.why)}${said ? ` It said: ${sentence(said)}` : ""}`
    : s.dropped ? `${s.proposer} named ${plural(s.dropped, "rule")}, but only ones already frozen here or not usable on this khipu.` : `${s.proposer} named no rule.`;
  $("ideas").replaceChildren(...(s.rules.length ? s.rules.map((r) => {
    const done = frozen.has(r.test + JSON.stringify(r.params));
    const button = el("button", { className: "btn btn-secondary", type: "button", disabled: done, textContent: done ? "Frozen below" : "Freeze this rule" });
    button.addEventListener("click", () => { button.disabled = true; freeze(r.test, r.params, s.proposer, entry.body.khipu); });
    return el("li", {}, el("p", { className: "title", textContent: ruleName(r.test, r.params) }),
      el("p", { textContent: `${s.proposer}: ${sentence(r.why)}` }),
      el("p", { textContent: r.doubt ? `${s.skeptic} objects: ${sentence(r.doubt)}` : s.skeptic_why ? `${s.skeptic} did not check this: ${sentence(s.skeptic_why)}`
        : s.skeptic ? `${s.skeptic} gave no objection.` : "No second model checked this." }), button);
  }) : [el("li", { textContent: none })]));
}

// ---------------------------------------------------------------- scoreboard and record

function paintScore(data) {
  const share = (hits, total) => (total ? `${number(hits)} of ${number(total)} (${Math.round((100 * hits) / total)}%)` : "–");
  if (!data.seats.length) {
    $("score").replaceChildren(el("p", { textContent: "No blind test has been run yet." }));
    return;
  }
  $("score-lead").textContent = "Totals from every blind test on this console. A model has to beat plain code on the same tests to add anything. Wrong guesses count both copies; a number left blank is not a wrong guess. The last column is the chance of a lead this large if each khipu's real and scrambled copies were swapped at random. It is a running tally, so treat it as a guide.";
  const versions = new Set(data.seats.map((s) => s.task)).size > 1;
  $("score").replaceChildren(el("table", { className: "table" },
    el("thead", {}, el("tr", {}, ...["Contestant", "Khipus", "Right on real", "Plain code, same tests", "Right on scrambled", "Wrong guesses", "Chance of this lead"].map((h) => el("th", { scope: "col", textContent: h })))),
    el("tbody", {}, ...data.seats.map((s) => el("tr", {},
      el("th", { scope: "row", textContent: [s.seat, thinking(s)].filter(Boolean).join(", ") }, el("span", { className: "model", textContent: s.model + (versions ? ` on ${s.task}` : "") })),
      el("td", { textContent: `${s.khipus}${s.runs > s.khipus ? ` in ${s.runs} tests` : ""}${s.failed ? ` (${s.failed} failed)` : ""}` }),
      el("td", { textContent: share(s.real_exact, s.real_total) }),
      el("td", { textContent: s.seat === data.baseline ? "–" : share(s.code_exact, s.real_total) }),
      el("td", { textContent: share(s.twin_exact, s.twin_total) }),
      el("td", { textContent: share(s.real_wrong + s.twin_wrong, s.real_total + s.twin_total) }),
      el("td", { textContent: s.p === null ? "–" : small(s.p) }))))));
}

// The planned test of every khipu that can be tested. The server gives no score before all are done.
function paintStudy(s) {
  $("study").hidden = !s;
  if (!s) return;
  $("study-bar").hidden = s.finished;
  $("study-bar").max = s.khipus;
  $("study-bar").value = s.done;
  if (!s.finished) {
    $("study-lead").textContent = `${s.done} of ${s.khipus} khipus are done. Kimi and Nemotron get each one real and scrambled. The rules were published before the first call. No score is worked out before the last one, so nobody can stop at a good moment.`;
    $("study-note").textContent = `Started ${when(s.record.started)}. Last entry ${when(s.record.last)}.${s.waiting ? ` It is waiting: ${sentence(s.waiting)} It tries again by itself.` : ""}`;
    $("study-result").replaceChildren();
    return;
  }
  const names = Object.keys(s.main);
  const first = s.main[names[0]];
  $("study-lead").textContent = `Done. The result rests on ${first.khipus} khipus with ${number(first.hidden)} hidden numbers. The other ${s.khipus - first.khipus} were in the first test and do not count here. One visible sum gives ${number(first.findable.real)} of the hidden numbers on the real khipus and ${number(first.findable.twin)} on the scrambled copies.`;
  const share = (n) => `${number(n)} (${Math.round((100 * n) / first.hidden)}%)`;
  const row = (name, line, a, b) => el("tr", {}, el("th", { scope: "row", textContent: name }),
    ...[share(line.real.right), share(line.twin.right), share(line.real.wrong), share(line.twin.wrong), a, b].map((text) => el("td", { textContent: text })));
  const answer = (r) => `${r.answer} (chance ${r.chance < 0.0001 ? "under 0.01%" : `${Number((100 * r.chance).toPrecision(2))}%`})`;
  $("study-result").replaceChildren(el("table", { className: "table" },
    el("thead", {}, el("tr", {}, ...["Contestant", "Right on real", "Right on scrambled", "Wrong on real", "Wrong on scrambled", "More right on the real khipus?", "Right minus wrong, next to plain code"].map((h) => el("th", { scope: "col", textContent: h })))),
    el("tbody", {}, ...names.map((name) => {
      const { model, failed, real_against_scrambled: sums, net_score_against_plain_code: net, against_silence: silence } = s.main[name];
      // Plain code loses points by guessing wrong, so a model that says nothing can beat it.
      const empty = net.answer === "better than plain code" && silence.answer === "not shown" ? ", but no better than leaving every number blank" : "";
      return row(name + (failed ? `, no answer on ${plural(failed, "khipu")}` : ""), model, sentence(answer(sums)), `${number(net.model)} against ${number(net.plain_code)}: ${answer(net)}${empty}.`);
    }), row("Plain code", first.plain_code, "–", "–"))));
  $("study-note").textContent = `An answer counts as shown when its chance is ${100 * s.bar}% or less. Finished ${when(s.record.last)}.`;
}

async function study() {
  try {
    paintStudy((await api("/api/study")).study);
    say($("study-trouble"), "");
  } catch (error) {
    if (error.offline) return;
    $("study").hidden = false;
    say($("study-trouble"), error.message, true);
  }
}

const told = (e) => {
  const b = e.body;
  if (e.kind === "freeze") return b.what === "rule" ? `Froze a rule on ${b.khipu}: ${ruleName(b.test, b.params)}` : `Sealed a blind test on ${b.khipu}`;
  if (e.kind === "look") return `Result on ${b.khipu}: ${VERDICT[b.verdict.verdict][1].toLowerCase()} (${ruleName(b.test, b.params)})`;
  if (e.kind === "blind") return `Blind test finished on ${b.khipu}`;
  if (e.kind === "show") return `Showed the numbers of ${b.khipu}`;
  if (e.kind === "ask") return `Asked ${b.seats.map((s) => s.seat).join(" and ")} what to test on ${b.khipu}`;
  return b.why ? `${b.proposer} gave no usable answer for ${b.khipu}` : `${b.proposer} suggested ${plural(b.rules.length, "rule")} for ${b.khipu}`;
};

// Entries come newest first, a page at a time.
function receipts(entries) {
  state.oldest = entries.length ? entries[entries.length - 1].seq : 0;
  $("older").hidden = !state.oldest;
  return entries.map((e) => {
    const cords = e.knots.map((k, i) => ({ ...k, label: `r${i}`, ordinal: i, length: 14, rgb: null }));
    const words = e.knots.map((k) => `${k.name} ${number(k.value)}`).join(", ");
    return el("li", {}, el("p", {}, el("strong", { textContent: told(e) })),
      el("p", { className: "muted", textContent: `Entry ${e.seq} · ${when(e.utc)}` }),
      draw(cords, { knots: true, label: `Receipt khipu: ${words}` }).image,
      el("details", {}, el("summary", { textContent: "What the cords say" }), el("p", { textContent: sentence(words) }),
        el("p", { className: "digest", textContent: e.sha256 })));
  });
}

async function older() {
  const before = state.oldest;
  try {
    const { entries } = await api(`/api/record?before=${before}`);
    // A second press, or a list drawn again meanwhile, has moved the end of the list. These entries would leave a gap or appear twice.
    if (before === state.oldest) $("record").append(...receipts(entries));
  } catch (error) {
    say($("verify-note"), error.message, true);
  }
}

function paintRecord(data) {
  $("record").replaceChildren(...receipts(data.entries));
  $("luck").textContent = data.rules_tested
    ? `${plural(data.rules_tested, "rule")} tested so far, ${number(data.rules_held)} held up. On average, luck alone would give no more than ${Number(data.rules_by_luck.toPrecision(2))}. That counts the whole 5% for a khipu once its numbers were shown here. Colour rules picked by eye can add to it.` : "";
  if (data.unfinished) $("record").prepend(el("li", {}, el("p", { className: "bad", textContent: `${plural(data.unfinished, "blind test")} sealed but never finished. The server stopped during the run.` })));
}

// This browser is an outside witness: it keeps the newest entry it has seen, so a record that is later cut short or rewritten is caught here.
// `seen` is read before the record is asked for, because another tab may see newer entries while the answer is on its way.
async function witness(data, seen) {
  if (seen && Number.isInteger(seen.seq)) {
    const now = data.entries.find((e) => e.seq === seen.seq) || (seen.seq < data.total ? await api(`/api/entry?seq=${seen.seq}`) : null);
    if (!now) return `This browser saw entry ${seen.seq}, but the record now holds only ${plural(data.total, "entry", "entries")}. Entries were removed, or this is another record.`;
    if (now.sha256 !== seen.sha256) return `Entry ${seen.seq} is not the one this browser saw. The record has been rewritten.`;
  }
  const newest = recall(SEEN);
  if (data.total && !(newest && newest.seq >= data.total)) keep(SEEN, { seq: data.total - 1, sha256: data.head });
  return null;
}

// Only a person can say that another record is meant to be here, such as after a move to a new folder.
async function accept() {
  keep(SEEN, null);
  await verify();
  $("verify").focus();
}

async function refresh() {
  const seen = recall(SEEN), mine = ++state.asked;
  const [record, score] = await Promise.all([api("/api/record"), api("/api/scoreboard")]);
  if (mine < state.painted) return record;  // a newer answer is already on screen
  state.painted = mine;
  state.total = record.total;
  paintRecord(record);
  paintScore(score);
  state.alarm = await witness(record, seen);
  $("accept").hidden = !state.alarm;
  state.left = Math.max(0, score.daily_calls - score.calls_today);
  blindHint();
  showHealth();
  return record;
}

// Ask the server to read its stored record again. A damaged one is named in the health line until it is sound.
async function check() {
  const v = await api("/api/verify");
  state.broken = v.ok ? null : v.first_bad === null ? `The stored record is damaged: ${sentence(v.why)}` : `The stored record breaks at entry ${v.first_bad}: ${v.why}. That entry or an earlier one was changed.`;
  showHealth();
  return v;
}

async function verify() {
  say($("verify-note"), "Checking every entry…");
  try {
    const v = await check();
    await refresh();
    const trouble = state.broken || state.alarm;
    say($("verify-note"), trouble || `All ${plural(v.entries, "entry", "entries")} follow from the one before, and every receipt adds up.`, Boolean(trouble));
  } catch (error) {
    say($("verify-note"), error.message, true);
  }
}

// ---------------------------------------------------------------- start

async function start() {
  const light = window.matchMedia("(prefers-color-scheme: light)");
  const surface = () => { if (light.matches) document.documentElement.dataset.surface = "light"; else delete document.documentElement.dataset.surface; };
  light.addEventListener("change", surface);
  surface();

  $("pick").addEventListener("change", () => openKhipu($("pick").value.trim().toUpperCase()));
  // Links such as "Skip to the khipu" use the hash too, so only a khipu's own number counts.
  const linked = () => (/^#KH\d+$/.test(location.hash) ? location.hash.slice(1) : null);
  window.addEventListener("hashchange", () => { const id = linked(); if (id && state.khipu && id !== state.khipu.id) openKhipu(id); });
  $("peek").addEventListener("change", peek);
  $("stage").addEventListener("click", (event) => { const g = event.target.closest("[data-i]"); if (g) select(Number(g.dataset.i), false); });
  $("stage").addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step || !state.walk) return;
    event.preventDefault();
    const now = state.walk.indexOf(state.at);
    select(state.walk[Math.max(0, Math.min(state.walk.length - 1, now < 0 ? 0 : now + step))], true);
  });
  $("rule-form").addEventListener("change", explain);
  $("rule-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const test = new FormData($("rule-form")).get("test");
    if (!test) say($("rule-note"), "Choose a rule first.", true);
    else freeze(test, state.tests[test].param ? { colour: $("colour").value } : {});
  });
  $("suggest").addEventListener("click", () => ask("suggest"));
  $("blind").addEventListener("click", () => ask("blind"));
  $("other").addEventListener("click", () => { const pool = testable(); openKhipu(pool[Math.floor(Math.random() * pool.length)].id); });
  $("verify").addEventListener("click", verify);
  $("older").addEventListener("click", older);
  $("accept").addEventListener("click", accept);
  // "Connected" has to stay true on a page left open. A page that could not load starts again once the server answers.
  let unloaded = false;
  const ping = () => { if (!document.hidden) api("/healthz").then(() => (unloaded ? location.reload() : study())).catch(() => {}); };
  setInterval(ping, 30000);
  document.addEventListener("visibilitychange", ping);

  try {
    const [index, tests] = await Promise.all([api("/api/khipus"), api("/api/tests")]);
    state.tests = tests.tests;
    state.models = index.seats.length ? index.seats : null;
    state.index = index.khipus;
    $("khipus").replaceChildren(...index.khipus.map((k) => el("option", { value: k.id, label: [k.name, plural(k.cords, "cord"), k.museum].filter(Boolean).join(" · ") })));
    $("source").textContent = `Data: Open Khipu Repository, ${number(index.corpus.khipus)} khipus, ${index.corpus.doi}. ${index.corpus.license}.`;
    if (linked() && !(await openKhipu(linked()))) {
      const why = $("cord").textContent;
      history.replaceState(null, "", location.pathname);
      await openKhipu("KH0405");
      say($("cord"), why, true);
    } else if (!state.khipu) await openKhipu("KH0405");
    const { run } = await refresh();
    await check();
    study();
    if (run) await follow(run).catch((error) => runFailed(run.kind, error));
  } catch (error) {
    unloaded = true;
    if (!state.down) say($("health"), error.message, true);
  }
}

start();
