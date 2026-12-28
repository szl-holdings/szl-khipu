// SPDX-License-Identifier: Apache-2.0
// (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"use strict";

const $ = (id) => document.getElementById(id);
const state = { khipu: null, tests: {}, cords: [], at: -1, run: null };
const SEEN = "khipu-console-last-seen", SHOWN = "khipu-console-numbers-shown";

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
    throw new Error("The console server did not answer.");
  }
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
}

const number = (n) => Number(n).toLocaleString("en-US");
const small = (p) => (p < 0.0001 ? p.toExponential(1) : String(Number(p.toPrecision(2))));
const plural = (n, word) => `${number(n)} ${word}${n === 1 ? "" : "s"}`;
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
  // Leave room above the main cord for the longest top cord and its number.
  const rise = (c) => Math.max(Math.min(96, (c.length || 28) * 1.8), knots ? 34 - knotMarks(c.knots, 0, 0, -1).end : 0) + 24;
  const main = Math.max(18, ...cords.filter((c) => c.role === "top").map(rise));
  const parts = [], place = [];
  let x = 24, key = null, low = main + 60;

  const put = (row, x0, y0, up) => {
    const { c, i } = row, dir = up ? -1 : 1, mine = x;
    const run = knots ? knotMarks(c.knots, mine, y0 + dir * 22, dir) : { marks: [], end: y0 };
    const size = Math.max(up ? 40 : 46, Math.min(up ? 96 : 210, (c.length || 28) * (up ? 1.8 : 4)));
    const y1 = up ? Math.min(y0 - size, run.end - 12) : Math.max(y0 + size, run.end + 14);
    const path = x0 === mine ? `M${mine} ${y0}V${y1}` : `M${x0} ${y0}Q${mine} ${y0} ${mine} ${y0 + 14}V${y1}`;
    const g = svg("g", { "data-i": i }, svg("path", { class: "edge", d: path }));
    const strand = svg("path", { class: "strand", d: path });
    strand.style.stroke = fill(c.rgb);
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

const shown = new Set(recall(SHOWN) || []);

function paint() {
  const k = state.khipu, peek = $("peek").checked;
  // Unticking the box does not unsee the numbers.
  if (peek) { shown.add(k.id); keep(SHOWN, [...shown]); }
  const { image, place } = draw(k.cords, { knots: peek, label: `${k.id}: ${plural(k.cords.length, "cord")} in ${plural(k.groups, "group")}` });
  state.place = place;
  state.walk = place.map((p, i) => [p ? p.x : 0, i]).sort((a, b) => a[0] - b[0]).map((p) => p[1]);
  $("stage").replaceChildren(image);
  if (state.at >= 0) select(state.at, false); else say($("cord"), "Select a cord to read it.");
}

async function open(id) {
  try {
    const k = await api(`/api/khipu?id=${encodeURIComponent(id)}`);
    if (!state.khipu || state.khipu.id !== k.id) {
      state.at = -1;
      $("peek").checked = false;
      $("ideas").hidden = true;
      $("blind-result").replaceChildren();
      say($("rule-note"), "");
      $("stage").scrollLeft = 0;
    }
    state.khipu = k;
    $("pick").value = k.id;
    history.replaceState(null, "", `#${k.id}`);
    $("khipu-title").textContent = k.name && k.name !== k.id ? `${k.id} (${k.name})` : k.id;
    $("khipu-facts").textContent = [k.museum, k.provenance && k.provenance.toLowerCase() !== "unknown" ? `from ${k.provenance}` : "place of origin not recorded",
      plural(k.cords.length, "cord")].filter(Boolean).join(" · ");
    $("colour").replaceChildren(...k.colours.map(([code, n]) => el("option", { value: code, textContent: `${code} (${plural(n, "cord")})` })));
    paint();
    paintRules();
    blindHint();
  } catch (error) {
    say($("cord"), error.message, true);
  }
}

// ---------------------------------------------------------------- freeze, then look

const VERDICT = {
  HOLDS_UP: ["✓", "Holds up"],
  NO_BETTER_THAN_CHANCE: ["✕", "No better than chance"],
  NOT_TESTABLE: ["–", "Cannot be tested on this khipu"],
};

const ruleName = (test, params) => state.tests[test].title + (params.colour ? `: ${params.colour}` : "");

function paintRules() {
  const k = state.khipu, frozen = new Set(k.rules.map((r) => r.test + JSON.stringify(r.params)));
  const chosen = new FormData($("rule-form")).get("test");
  const boxes = Object.entries(state.tests).map(([id, t]) => {
    const done = !t.param && frozen.has(`${id}{}`);
    return el("label", { className: "choice" },
      el("input", { type: "radio", name: "test", value: id, disabled: done, checked: chosen === id && !done }),
      el("span", { textContent: done ? `${t.title} (frozen below)` : t.title }));
  });
  $("tests").replaceChildren($("tests").querySelector("legend"), ...boxes);
  explain();
  $("frozen-title").hidden = !k.rules.length;
  $("frozen").replaceChildren(...[...k.rules].reverse().map((r) => {
    const item = el("li", {}, el("p", { className: "title", textContent: ruleName(r.test, r.params) }));
    if (r.result) {
      const [mark, word] = VERDICT[r.verdict.verdict], q = r.result;
      item.append(el("p", { className: "verdict", textContent: word, "data-mark": mark }));
      item.append(el("p", { className: "muted", textContent: q.places
        ? `Found in ${number(q.observed)} of ${plural(q.places, "place")}. Chance alone gives about ${Number(q.expected.toPrecision(2))}. p = ${small(q.p)}; to hold up it must be ${small(r.verdict.bar)} or less.`
        : "This khipu has no place where the rule could apply." }));
    } else {
      const button = el("button", { className: "btn btn-secondary", type: "button", textContent: "Show the result" });
      button.addEventListener("click", () => look(r.id, button));
      item.append(button);
    }
    item.append(el("p", { className: "muted", textContent: `Frozen ${when(r.utc)} by ${r.by === "person" ? "a person" : `a person, on ${r.by}'s suggestion`}${r.peeked ? " · numbers already seen" : ""}` }));
    return item;
  }));
}

function explain() {
  const id = new FormData($("rule-form")).get("test"), t = state.tests[id];
  $("colour-field").hidden = !(t && t.param);
  $("how").textContent = t ? `${t.how} To measure chance: ${t.null.charAt(0).toLowerCase()}${t.null.slice(1)}` : "Choose a rule. Trying more of them does not make a lucky pass more likely: every rule has its own small share of a 5% allowance.";
}

async function freeze(test, params, by = "person") {
  try {
    const r = await api("/api/freeze", { khipu: state.khipu.id, test, params, peeked: shown.has(state.khipu.id), by });
    say($("rule-note"), r.already ? "That rule was already frozen here." : `Frozen as entry ${r.seq}. Now you can look.`);
    await Promise.all([open(state.khipu.id), refresh()]);
  } catch (error) {
    say($("rule-note"), error.message, true);
  }
}

async function look(id, button) {
  button.disabled = true;
  button.textContent = "Counting…";
  try {
    await api("/api/look", { id });
    say($("rule-note"), "");
  } catch (error) {
    say($("rule-note"), error.message, true);
  }
  await Promise.all([open(state.khipu.id), refresh()]);
}

// ---------------------------------------------------------------- model runs

async function follow(job, note) {
  state.run = job.id;
  setBusy(true);
  try {
    while (job.state === "running") {
      const seats = Object.entries(job.seats).filter(([, s]) => s !== "waiting" || job.kind === "blind").map(([name, s]) => `${name}: ${s}`).join(" · ");
      say(note, `${seats} (${Math.round(job.seconds)} s)`);
      await new Promise((resolve) => setTimeout(resolve, 1000));
      job = await api(`/api/run?id=${job.id}`);
    }
    if (job.state !== "done") throw new Error(sentence(job.why || "The run failed"));
    if (note !== $("blind-note")) say(note, "");
    return (await refresh()).entries.find((e) => e.sha256 === job.entry);
  } finally {
    state.run = null;
    blindHint();
  }
}

const testable = () => state.index.filter((k) => k.blind);
const canTest = () => testable().some((k) => k.id === state.khipu.id);

function setBusy(busy) {
  $("blind").disabled = busy || !state.models || !canTest();
  $("suggest").disabled = busy || !state.models;
}

// Say what a blind test would do here before anyone presses the button.
function blindHint(left) {
  if (left !== undefined) state.left = left;
  $("other").hidden = !state.models || canTest();
  setBusy(Boolean(state.run));
  if (state.run) return;
  if (!state.models) say($("blind-note"), "No model is set up on this console.");
  else if (!canTest()) say($("blind-note"), `This khipu has too little room for sums, so a blind test would show nothing. ${number(testable().length)} of the ${number(state.index.length)} khipus can be tested.`);
  else say($("blind-note"), `Sends this khipu's public cord data to ${state.models.map((s) => `${s.seat} (${[s.where, thinking(s)].filter(Boolean).join(", ")})`).join(" and ")}. It can take a few minutes. ${plural(state.left ?? 0, "model call")} left today.`);
}

async function blindTest() {
  const id = state.khipu.id;
  $("blind-result").replaceChildren();
  try {
    const entry = await follow(await api("/api/blind", { khipu: id }), $("blind-note"));
    if (state.khipu.id !== id) return;
    const b = entry.body, key = b.sealed, cell = (s) => `${s.exact} right, ${s.wrong} wrong, ${s.blank} blank`;
    $("blind-result").replaceChildren(
      el("p", { textContent: `Hidden: ${key.hidden.map((c, i) => `${c} (${number(key.answers.real[i] / key.factor)})`).join(", ")}. The models saw every number multiplied by ${key.factor}, so a number remembered from the published khipu would be wrong.` }),
      el("div", { className: "scroll" }, el("table", { className: "table" },
        el("thead", {}, el("tr", {}, ...["", "Real khipu", "Scrambled copy"].map((h) => el("th", { scope: "col", textContent: h })))),
        el("tbody", {}, ...b.seats.map((s) => el("tr", {}, el("th", { scope: "row", textContent: s.seat }),
          ...(s.state === "answered" ? [el("td", { textContent: cell(s.real) }), el("td", { textContent: cell(s.twin) })]
            : [el("td", { colSpan: 2, className: "bad", textContent: `Failed: ${s.why}. Not counted.` })])))))));
  } catch (error) {
    say($("blind-note"), error.message, true);  // after follow()'s own hint, so the reason stays on screen
  }
}

async function suggest() {
  const id = state.khipu.id;
  try {
    const entry = await follow(await api("/api/suggest", { khipu: id }), $("rule-note"));
    if (state.khipu.id !== id) return;
    const s = entry.body;
    $("ideas").hidden = false;
    $("ideas").replaceChildren(...(s.rules.length ? s.rules.map((r) => {
      const button = el("button", { className: "btn btn-secondary", type: "button", textContent: "Freeze this rule" });
      button.addEventListener("click", () => { button.disabled = true; freeze(r.test, r.params, s.proposer); });
      return el("li", {}, el("p", { className: "title", textContent: ruleName(r.test, r.params) }),
        el("p", { textContent: `${s.proposer}: ${sentence(r.why)}` }),
        el("p", { textContent: r.doubt ? `${s.skeptic} objects: ${sentence(r.doubt)}` : s.skeptic ? `${s.skeptic} gave no objection (${s.skeptic_state}).` : "No second model checked this." }), button);
    }) : [el("li", { textContent: `${s.proposer} named no rule that can be tested here.` })]));
  } catch (error) {
    say($("rule-note"), error.message, true);
  }
}

// ---------------------------------------------------------------- scoreboard and record

function paintScore(data) {
  const share = (hits, total) => (total ? `${number(hits)} of ${number(total)} (${Math.round((100 * hits) / total)}%)` : "–");
  if (!data.seats.length) {
    $("score").replaceChildren(el("p", { textContent: "No blind test has been run yet." }));
    return;
  }
  $("score-lead").textContent = "Totals from every blind test on this console. Wrong guesses count both copies; a number left blank is not a wrong guess. The last column is the chance of a lead this large if each khipu's real and scrambled copies were swapped at random. It is a running tally, so treat it as a guide.";
  $("score").replaceChildren(el("table", { className: "table" },
    el("thead", {}, el("tr", {}, ...["Contestant", "Khipus", "Right on real", "Right on scrambled", "Wrong guesses", "Chance of this lead"].map((h) => el("th", { scope: "col", textContent: h })))),
    el("tbody", {}, ...data.seats.map((s) => el("tr", {},
      el("th", { scope: "row", textContent: [s.seat, thinking(s)].filter(Boolean).join(", ") }),
      el("td", { textContent: `${s.khipus}${s.runs > s.khipus ? ` in ${s.runs} tests` : ""}${s.failed ? ` (${s.failed} failed)` : ""}` }),
      el("td", { textContent: share(s.real_exact, s.real_total) }),
      el("td", { textContent: share(s.twin_exact, s.twin_total) }),
      el("td", { textContent: share(s.real_wrong + s.twin_wrong, s.real_total + s.twin_total) }),
      el("td", { textContent: s.p === null ? "–" : small(s.p) }))))));
}

const told = (e) => {
  const b = e.body;
  if (e.kind === "freeze") return b.what === "rule" ? `Froze a rule on ${b.khipu}: ${ruleName(b.test, b.params)}` : `Sealed a blind test on ${b.khipu}`;
  if (e.kind === "look") return `Result on ${b.khipu}: ${VERDICT[b.verdict.verdict][1].toLowerCase()} (${ruleName(b.test, b.params)})`;
  if (e.kind === "blind") return `Blind test finished on ${b.khipu}`;
  return `${b.proposer} suggested ${plural(b.rules.length, "rule")} for ${b.khipu}`;
};

function paintRecord(data) {
  $("record").replaceChildren(...data.entries.map((e) => {
    const cords = e.knots.map((k, i) => ({ ...k, label: `r${i}`, ordinal: i, length: 14, rgb: null }));
    const words = e.knots.map((k) => `${k.name} ${number(k.value)}`).join(", ");
    return el("li", {}, el("p", {}, el("strong", { textContent: told(e) })),
      el("p", { className: "muted", textContent: `Entry ${e.seq} · ${when(e.utc)}` }),
      draw(cords, { knots: true, label: `Receipt khipu: ${words}` }).image,
      el("details", {}, el("summary", { textContent: "What the cords say" }), el("p", { textContent: sentence(words) }),
        el("p", { className: "digest", textContent: e.sha256 })));
  }));
  $("luck").textContent = data.rules_tested
    ? `${plural(data.rules_tested, "rule")} tested so far, ${number(data.rules_held)} held up. Luck alone would give at most ${Number(data.rules_by_luck.toPrecision(2))} passes.` : "";
  if (data.unfinished) $("record").prepend(el("li", {}, el("p", { className: "bad", textContent: `${plural(data.unfinished, "blind test")} sealed but never finished. The server stopped during the run.` })));
}

// This browser is an outside witness: it keeps the newest entry it has seen, so a record that is later cut short or rewritten is caught here.
async function witness(data) {
  const seen = recall(SEEN);
  if (seen && Number.isInteger(seen.seq)) {
    const now = data.entries.find((e) => e.seq === seen.seq) || (seen.seq < data.total ? await api(`/api/entry?seq=${seen.seq}`) : null);
    if (!now) return `This browser saw entry ${seen.seq}, but the record now stops at ${data.total - 1}. Entries have been removed.`;
    if (now.sha256 !== seen.sha256) return `Entry ${seen.seq} is not the one this browser saw. The record has been rewritten.`;
  }
  if (data.total) keep(SEEN, { seq: data.total - 1, sha256: data.head });
  return null;
}

async function refresh() {
  const [record, score] = await Promise.all([api("/api/record"), api("/api/scoreboard")]);
  paintRecord(record);
  paintScore(score);
  state.alarm = await witness(record);
  blindHint(Math.max(0, score.daily_calls - score.calls_today));
  say($("health"), state.alarm || `Connected · ${number(record.total)} ${record.total === 1 ? "entry" : "entries"} on the record`, Boolean(state.alarm));
  return record;
}

async function verify() {
  say($("verify-note"), "Checking every entry…");
  try {
    const v = await api("/api/verify");
    await refresh();
    if (state.alarm) say($("verify-note"), state.alarm, true);
    else if (v.ok) say($("verify-note"), `All ${plural(v.entries, "entry").replace("entrys", "entries")} follow from the one before, and every receipt adds up.`);
    else say($("verify-note"), v.first_bad === null ? sentence(v.why) : `Entry ${v.first_bad} fails: ${v.why}. Entries before it are sound.`, true);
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

  $("pick").addEventListener("change", () => open($("pick").value.trim().toUpperCase()));
  $("peek").addEventListener("change", paint);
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
  $("suggest").addEventListener("click", suggest);
  $("blind").addEventListener("click", blindTest);
  $("other").addEventListener("click", () => { const pool = testable(); open(pool[Math.floor(Math.random() * pool.length)].id); });
  $("verify").addEventListener("click", verify);

  try {
    const [index, tests, ready] = await Promise.all([api("/api/khipus"), api("/api/tests"), api("/readyz")]);
    state.tests = tests.tests;
    state.models = ready.seats.length ? ready.seats : null;
    state.index = index.khipus;
    $("khipus").replaceChildren(...index.khipus.map((k) => el("option", { value: k.id, label: [k.name, plural(k.cords, "cord"), k.museum].filter(Boolean).join(" · ") })));
    $("source").textContent = `Data: Open Khipu Repository, ${number(index.corpus.khipus)} khipus, ${index.corpus.doi}. ${index.corpus.license}.`;
    await open(location.hash.slice(1) || "KH0405");
    await refresh();
  } catch (error) {
    say($("health"), error.message, true);
  }
}

start();
