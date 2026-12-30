// SPDX-License-Identifier: Apache-2.0
// Evidence-graph contract (szl.evidence-graph/v1): validation, freshness, layout, table rows.
// Pure functions, no DOM and no network, so the same file runs in the page and under node --test.
// It renders what the graph states and nothing else: no value is derived, smoothed or filled in.

export const SCHEMA = "szl.evidence-graph/v1";
export const SCOPE = "PUBLIC_AGGREGATES_ONLY";
export const MAX_NODES = 5000;
export const MAX_EDGES = 20000;

const SLUG = /^[a-z][a-z0-9_]{0,31}$/;
const STATE = /^[A-Z][A-Z0-9_]{0,47}$/;
const STAMP = /^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ$/;
const NODE_KEYS = ["detail", "id", "kind", "label", "observed_at", "state"];
const EDGE_KEYS = ["kind", "source", "target"];
const TOP_KEYS = ["domain", "edges", "max_age_s", "nodes", "observed_at", "schema", "scope", "withheld"];

// How a state reads. Anything not listed is shown as "unclassified", never as good.
const TONES = {
  good: ["MEASURED", "VERIFIED", "ATTESTED", "ADMITTED", "PASS", "QUALIFIED", "BOUND", "SUPPORTED",
    "CURRENT", "RECORDED", "VARIANTS_SUPPORTED", "NUMERICAL_KERNEL"],
  review: ["ELIGIBLE_FOR_OWNER_REVIEW", "ACCEPTED", "REPORTED", "REFERENCE_PATH_ONLY"],
  hold: ["HOLD", "UNVERIFIED", "UNKNOWN", "MISSING", "NONE_DECLARED", "NOT_RUN", "UNAVAILABLE",
    "NOT_CLAIMED", "STALE", "PENDING", "NOT_QUALIFIED", "STALE_SOURCE", "UNRESOLVED", "NOT_REPRODUCIBLE",
    "UNAVAILABLE_NOT_OWNED_HERE", "NOT_A_NUMERICAL_KERNEL"],
  bad: ["FAIL", "MISMATCH", "BLOCKED", "FAILED", "REFUSED", "REFUSED_INVALID_EVIDENCE",
    "REFUSED_DIGEST_MISMATCH"],
};

function fail(code) {
  throw new Error(code);
}

function sameKeys(value, keys) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const own = Object.keys(value).sort();
  return own.length === keys.length && own.every((key, i) => key === keys[i]);
}

function text(value, limit) {
  return typeof value === "string" && value.length > 0 && value.length <= limit;
}

export function tone(state) {
  for (const [name, states] of Object.entries(TONES)) if (states.includes(state)) return name;
  return "unclassified";
}

export function validateGraph(graph) {
  if (!sameKeys(graph, TOP_KEYS)) fail("GRAPH_SHAPE");
  if (graph.schema !== SCHEMA) fail("GRAPH_SCHEMA");
  if (graph.scope !== SCOPE) fail("GRAPH_SCOPE");
  if (!SLUG.test(graph.domain)) fail("GRAPH_DOMAIN");
  if (typeof graph.observed_at !== "string" || !STAMP.test(graph.observed_at)
    || Number.isNaN(Date.parse(graph.observed_at))) fail("GRAPH_TIME");
  if (!Number.isInteger(graph.max_age_s) || graph.max_age_s < 60 || graph.max_age_s > 2678400) fail("GRAPH_MAX_AGE");
  if (graph.withheld === null || typeof graph.withheld !== "object" || Array.isArray(graph.withheld)
    || Object.values(graph.withheld).some((n) => !Number.isInteger(n) || n < 0)) fail("GRAPH_WITHHELD");
  if (!Array.isArray(graph.nodes) || graph.nodes.length > MAX_NODES) fail("GRAPH_NODES");
  if (!Array.isArray(graph.edges) || graph.edges.length > MAX_EDGES) fail("GRAPH_EDGES");
  const ids = new Set();
  for (const node of graph.nodes) {
    if (!sameKeys(node, NODE_KEYS)) fail("NODE_SHAPE");
    if (!text(node.id, 400) || ids.has(node.id)) fail("NODE_ID");
    if (!SLUG.test(node.kind) || !text(node.label, 200) || !STATE.test(node.state)) fail("NODE_FIELDS");
    if (node.observed_at !== null && (typeof node.observed_at !== "string" || !STAMP.test(node.observed_at))) fail("NODE_TIME");
    if (node.detail === null || typeof node.detail !== "object" || Array.isArray(node.detail)) fail("NODE_DETAIL");
    for (const [key, value] of Object.entries(node.detail)) {
      const ok = (typeof value === "string" && value.length <= 600) || Number.isSafeInteger(value);
      if (!SLUG.test(key) || !ok) fail("NODE_DETAIL");
    }
    ids.add(node.id);
  }
  const seen = new Set();
  for (const edge of graph.edges) {
    if (!sameKeys(edge, EDGE_KEYS)) fail("EDGE_SHAPE");
    if (!ids.has(edge.source) || !ids.has(edge.target) || edge.source === edge.target) fail("EDGE_ENDS");
    if (typeof edge.kind !== "string" || !STATE.test(edge.kind)) fail("EDGE_KIND");
    const key = edge.source + "\u0000" + edge.target + "\u0000" + edge.kind;
    if (seen.has(key)) fail("EDGE_DUPLICATE");
    seen.add(key);
  }
  layers(graph); // rejects cycles
  return graph;
}

export function freshness(graph, nowMs) {
  const observed = Date.parse(graph.observed_at);
  if (!Number.isFinite(nowMs) || observed > nowMs + 300000) return "CLOCK_MISMATCH";
  return nowMs - observed <= graph.max_age_s * 1000 ? "FRESH" : "STALE";
}

// Longest-path layering: every edge points from a lower layer to a higher one.
export function layers(graph) {
  const out = new Map(graph.nodes.map((node) => [node.id, 0]));
  const incoming = new Map(graph.nodes.map((node) => [node.id, 0]));
  const next = new Map(graph.nodes.map((node) => [node.id, []]));
  for (const edge of graph.edges) {
    incoming.set(edge.target, incoming.get(edge.target) + 1);
    next.get(edge.source).push(edge.target);
  }
  const queue = graph.nodes.filter((node) => incoming.get(node.id) === 0).map((node) => node.id);
  let visited = 0;
  while (queue.length) {
    const id = queue.shift();
    visited += 1;
    for (const target of next.get(id)) {
      out.set(target, Math.max(out.get(target), out.get(id) + 1));
      incoming.set(target, incoming.get(target) - 1);
      if (incoming.get(target) === 0) queue.push(target);
    }
  }
  if (visited !== graph.nodes.length) fail("GRAPH_CYCLE");
  return out;
}

// Deterministic positions in a unit box: x by layer, y by order inside the layer, z by kind.
export function layout(graph) {
  const layerOf = layers(graph);
  const depth = Math.max(0, ...layerOf.values());
  const columns = new Map();
  for (const node of [...graph.nodes].sort((a, b) => (a.kind + a.id < b.kind + b.id ? -1 : 1))) {
    const layer = layerOf.get(node.id);
    if (!columns.has(layer)) columns.set(layer, []);
    columns.get(layer).push(node);
  }
  const kinds = [...new Set(graph.nodes.map((node) => node.kind))].sort();
  const positions = new Map();
  for (const [layer, nodes] of columns) {
    nodes.forEach((node, index) => {
      positions.set(node.id, {
        layer,
        x: depth === 0 ? 0.5 : layer / depth,
        y: (index + 1) / (nodes.length + 1),
        z: kinds.length < 2 ? 0.5 : kinds.indexOf(node.kind) / (kinds.length - 1),
      });
    });
  }
  return positions;
}

export function detailText(node) {
  return Object.keys(node.detail).sort().map((key) => key.replace(/_/g, " ") + ": " + node.detail[key]).join("; ");
}

// Every node as a table row: the complete non-visual equivalent of the graph.
export function tableRows(graph) {
  const layerOf = layers(graph);
  return [...graph.nodes]
    .sort((a, b) => layerOf.get(a.id) - layerOf.get(b.id) || (a.kind + a.id < b.kind + b.id ? -1 : 1))
    .map((node) => ({
      id: node.id,
      kind: node.kind,
      label: node.label,
      state: node.state,
      tone: tone(node.state),
      observed_at: node.observed_at === null ? "not observed" : node.observed_at,
      detail: detailText(node),
    }));
}

export function neighbours(graph, id) {
  const from = graph.edges.filter((edge) => edge.target === id).map((edge) => ({ id: edge.source, kind: edge.kind }));
  const to = graph.edges.filter((edge) => edge.source === id).map((edge) => ({ id: edge.target, kind: edge.kind }));
  return { from, to };
}
