// SPDX-License-Identifier: Apache-2.0
// Kernel qualification graph page. Reads one same-origin graph.json and shows it three ways:
// a 3D view, a 2D view and a table. Fails closed: no graph, a stale graph or an invalid
// graph is stated as such. Nothing is animated on a timer and nothing is simulated.
import { validateGraph, freshness, layout, tableRows, neighbours, detailText, tone } from "./evidence-graph.mjs";
import { kernelOf, caseRows, AXIS } from "./numeric-view.mjs";

const FEED = "./graph.json";
const SVG = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
const state = { graph: null, mode: "2d", selected: null, three: null };

function el(tag, attrs = {}, textContent = null, ns = null) {
  const node = ns ? document.createElementNS(ns, tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (textContent !== null) node.textContent = textContent;
  return node;
}

function announce(kind, message) {
  const status = $("status");
  status.replaceChildren(el("span", { class: "pill " + kind }, message));
}

function unavailable(code, message) {
  announce("hold", "UNAVAILABLE");
  $("stage").hidden = true;
  $("table-wrap").hidden = true;
  $("numeric").hidden = true;
  $("empty").hidden = false;
  $("empty-text").textContent = message;
  $("empty-code").textContent = code;
}

async function load() {
  let response;
  try {
    response = await fetch(FEED, { credentials: "same-origin", cache: "no-store" });
  } catch {
    return unavailable("FEED_UNREACHABLE", "The qualification graph could not be read. Nothing is shown in its place.");
  }
  if (response.status === 404) {
    return unavailable("NO_GRAPH_PUBLISHED", "No qualification graph has been published for this kernel Space yet.");
  }
  if (!response.ok) return unavailable("FEED_HTTP_" + response.status, "The qualification graph could not be read.");
  let graph;
  try {
    graph = validateGraph(await response.json());
  } catch (error) {
    return unavailable(error instanceof Error ? error.message : "GRAPH_INVALID",
      "The published graph does not match the evidence-graph contract, so it is not shown.");
  }
  state.graph = graph;
  const fresh = freshness(graph, Date.now());
  announce(fresh === "FRESH" ? "good" : "hold",
    fresh === "FRESH" ? "FRESH" : fresh === "STALE" ? "STALE" : "CLOCK MISMATCH");
  $("observed").textContent = "Observed " + graph.observed_at + " · valid for "
    + Math.round(graph.max_age_s / 3600) + " h · " + graph.nodes.length + " nodes, " + graph.edges.length + " links";
  const withheld = Object.entries(graph.withheld).filter(([, n]) => n > 0)
    .map(([key, n]) => n + " " + key.replace(/_/g, " "));
  $("withheld").textContent = withheld.length ? "Not shown here: " + withheld.join("; ") + "." : "";
  renderTable();
  render2D();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!reduced && webglAvailable()) await setMode("3d");
  else setMode("2d");
}

function select(id, focusPanel = false) {
  state.selected = id;
  const graph = state.graph;
  const node = graph.nodes.find((item) => item.id === id);
  const panel = $("detail");
  panel.replaceChildren();
  if (!node) return;
  panel.append(el("h2", {}, node.label));
  const list = el("dl");
  const add = (term, value) => { list.append(el("dt", {}, term), el("dd", {}, String(value))); };
  add("Kind", node.kind);
  add("State", node.state);
  add("Observed", node.observed_at === null ? "not observed" : node.observed_at);
  add("Identifier", node.id);
  for (const key of Object.keys(node.detail).sort()) add(key.replace(/_/g, " "), node.detail[key]);
  panel.append(list);
  const links = neighbours(graph, id);
  for (const [title, rows] of [["Comes from", links.from], ["Leads to", links.to]]) {
    if (!rows.length) continue;
    panel.append(el("h3", {}, title));
    const ul = el("ul");
    for (const row of rows) {
      const target = graph.nodes.find((item) => item.id === row.id);
      const button = el("button", { type: "button", class: "link" }, target.label + " (" + target.kind + ", " + row.kind.toLowerCase().replace(/_/g, " ") + ")");
      button.addEventListener("click", () => select(row.id, true));
      const li = el("li");
      li.append(button);
      ul.append(li);
    }
    panel.append(ul);
  }
  for (const item of document.querySelectorAll("[data-node]")) {
    item.toggleAttribute("data-selected", item.getAttribute("data-node") === id);
  }
  if (state.three) state.three.highlight(id);
  renderNumeric(id);
  if (focusPanel) panel.focus();
}

function renderTable() {
  const body = $("rows");
  body.replaceChildren();
  for (const row of tableRows(state.graph)) {
    const tr = el("tr", { "data-node": row.id });
    const button = el("button", { type: "button", class: "link" }, row.label);
    button.addEventListener("click", () => select(row.id, true));
    const th = el("th", { scope: "row" });
    th.append(button);
    const stateCell = el("td");
    stateCell.append(el("span", { class: "pill " + row.tone }, row.state));
    tr.append(th, el("td", {}, row.kind), stateCell, el("td", {}, row.observed_at), el("td", {}, row.detail));
    body.append(tr);
  }
  $("table-wrap").hidden = false;
}

function render2D() {
  const graph = state.graph;
  const positions = layout(graph);
  const width = 1200;
  const height = Math.max(420, 46 * Math.max(...countPerLayer(positions)));
  const svg = $("flat");
  svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  svg.replaceChildren();
  const at = (id) => {
    const p = positions.get(id);
    return { x: 90 + p.x * (width - 300), y: 20 + p.y * (height - 40) };
  };
  for (const edge of graph.edges) {
    const a = at(edge.source);
    const b = at(edge.target);
    svg.append(el("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "edge" }, null, SVG));
  }
  for (const node of graph.nodes) {
    const p = at(node.id);
    const group = el("g", {
      class: "node " + tone(node.state), tabindex: "0", role: "button", "data-node": node.id,
      "aria-label": node.label + ", " + node.kind + ", state " + node.state + (detailText(node) ? ". " + detailText(node) : ""),
    }, null, SVG);
    group.append(el("circle", { cx: p.x, cy: p.y, r: 9 }, null, SVG));
    group.append(el("text", { x: p.x + 15, y: p.y + 4 }, node.label.length > 28 ? node.label.slice(0, 27) + "…" : node.label, SVG));
    group.addEventListener("click", () => select(node.id));
    group.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(node.id, true); }
    });
    svg.append(group);
  }
}

// Domain view: each correctness case of the selected kernel, its measured error and its
// declared tolerance on one logarithmic axis. Only values present in the graph are drawn.
function renderNumeric(id) {
  const section = $("numeric");
  const kernel = kernelOf(state.graph, id);
  const rows = kernel ? caseRows(state.graph, kernel) : [];
  section.hidden = rows.length === 0;
  if (!rows.length) return;
  const label = state.graph.nodes.find((item) => item.id === kernel).label;
  const measured = rows.filter((row) => row.error !== null).length;
  $("numeric-note").textContent = label + ": " + rows.length + " cases, " + measured + " with a measured error, "
    + (rows.length - measured) + " not measured. Logarithmic axis from " + AXIS.floor.toExponential(0) + " to "
    + AXIS.ceiling.toExponential(0) + "; an error of exactly zero is drawn at the left edge.";
  const body = $("numeric-rows");
  body.replaceChildren();
  const svg = $("numeric-chart");
  const width = 1000;
  const rowHeight = 14;
  const height = 40 + rows.length * rowHeight;
  svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  svg.replaceChildren();
  const x = (position) => 20 + position * (width - 40);
  for (let decade = Math.log10(AXIS.floor); decade <= Math.log10(AXIS.ceiling); decade += 3) {
    const px = x((decade - Math.log10(AXIS.floor)) / (Math.log10(AXIS.ceiling) - Math.log10(AXIS.floor)));
    svg.append(el("line", { x1: px, y1: 18, x2: px, y2: height - 4, class: "edge" }, null, SVG));
    svg.append(el("text", { x: px, y: 12, "text-anchor": "middle", class: "tick" }, "1e" + decade, SVG));
  }
  rows.forEach((row, index) => {
    const y = 26 + index * rowHeight;
    if (row.tolerancePosition !== null) {
      svg.append(el("line", { x1: x(row.tolerancePosition), y1: y - 5, x2: x(row.tolerancePosition), y2: y + 5, class: "tolerance" }, null, SVG));
    }
    if (row.errorPosition !== null) {
      svg.append(el("circle", { cx: x(row.errorPosition), cy: y, r: 4, class: "point " + tone(row.state) }, null, SVG));
    }
    const tr = el("tr");
    const stateCell = el("td");
    stateCell.append(el("span", { class: "pill " + tone(row.state) }, row.state));
    tr.append(el("th", { scope: "row" }, row.label), el("td", {}, row.operation), stateCell,
      el("td", {}, row.errorText), el("td", {}, row.toleranceText), el("td", {}, row.relativeText));
    body.append(tr);
  });
}

function countPerLayer(positions) {
  const counts = new Map();
  for (const p of positions.values()) counts.set(p.layer, (counts.get(p.layer) || 0) + 1);
  return [...counts.values()];
}

function webglAvailable() {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2") || canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

async function setMode(mode) {
  if (mode === "3d" && !state.three) {
    try {
      state.three = await make3D();
    } catch {
      $("mode-note").textContent = "3D view unavailable in this browser. Showing the 2D view.";
      mode = "2d";
    }
  }
  state.mode = mode;
  $("gl").hidden = mode !== "3d";
  $("flat").hidden = mode !== "2d";
  $("modeBtn").textContent = mode === "3d" ? "Show 2D view" : "Show 3D view";
  $("modeBtn").setAttribute("aria-pressed", String(mode === "3d"));
  if (mode === "3d") { state.three.resize(); state.three.highlight(state.selected); }
}

async function make3D() {
  const THREE = await import("three");
  const canvas = $("gl");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 2, 0.1, 100);
  camera.position.set(0, 0, 3.2);
  const world = new THREE.Group();
  scene.add(world);
  const positions = layout(state.graph);
  const point = (id) => {
    const p = positions.get(id);
    return new THREE.Vector3((p.x - 0.5) * 3, (0.5 - p.y) * 1.8, (p.z - 0.5) * 1.2);
  };
  const css = getComputedStyle(document.documentElement);
  const colour = (name) => new THREE.Color(css.getPropertyValue("--tone-" + name).trim());
  const segments = [];
  for (const edge of state.graph.edges) segments.push(point(edge.source), point(edge.target));
  world.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(segments),
    new THREE.LineBasicMaterial({ color: colour("edge"), transparent: true, opacity: 0.55 })));
  const sphere = new THREE.SphereGeometry(0.035, 16, 12);
  const meshes = new Map();
  for (const node of state.graph.nodes) {
    const mesh = new THREE.Mesh(sphere, new THREE.MeshBasicMaterial({ color: colour(tone(node.state)) }));
    mesh.position.copy(point(node.id));
    mesh.userData.id = node.id;
    world.add(mesh);
    meshes.set(node.id, mesh);
  }
  const draw = () => renderer.render(scene, camera);
  const resize = () => {
    const box = canvas.parentElement.getBoundingClientRect();
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.setSize(box.width, Math.max(360, box.width * 0.5), false);
    camera.aspect = box.width / Math.max(360, box.width * 0.5);
    camera.updateProjectionMatrix();
    draw();
  };
  let drag = null;
  canvas.addEventListener("pointerdown", (event) => { drag = { x: event.clientX, y: event.clientY, moved: false }; canvas.setPointerCapture(event.pointerId); });
  canvas.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    world.rotation.y += dx * 0.006;
    world.rotation.x = Math.max(-1.2, Math.min(1.2, world.rotation.x + dy * 0.006));
    drag.x = event.clientX;
    drag.y = event.clientY;
    draw();
  });
  canvas.addEventListener("pointerup", (event) => {
    const moved = drag && drag.moved;
    drag = null;
    if (moved) return;
    const box = canvas.getBoundingClientRect();
    const pointer = new THREE.Vector2(((event.clientX - box.left) / box.width) * 2 - 1, -((event.clientY - box.top) / box.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects([...meshes.values()])[0];
    if (hit) select(hit.object.userData.id);
  });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    camera.position.z = Math.max(1.4, Math.min(7, camera.position.z + event.deltaY * 0.002));
    draw();
  }, { passive: false });
  addEventListener("resize", resize);
  return {
    resize,
    highlight(id) {
      for (const [key, mesh] of meshes) mesh.scale.setScalar(key === id ? 2.2 : 1);
      draw();
    },
  };
}

$("modeBtn").addEventListener("click", () => { if (state.graph) setMode(state.mode === "3d" ? "2d" : "3d"); });
load();
