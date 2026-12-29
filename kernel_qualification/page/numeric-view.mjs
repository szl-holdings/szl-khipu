// SPDX-License-Identifier: Apache-2.0
// Numerical view for the kernel qualification graph: each correctness case's measured error
// against its declared tolerance on one logarithmic axis. Pure functions. Every number comes
// from a case node of the graph; a case without a measured error is reported as not measured
// and gets no position. Nothing is interpolated between cases.

export const AXIS = { floor: 1e-18, ceiling: 1 };

function number(text) {
  if (typeof text !== "string" || text.trim() === "") return null;
  const value = Number(text);
  return Number.isFinite(value) && value >= 0 ? value : null;
}

// Position in [0, 1] on the log axis. Zero and anything below the floor sit at the left edge;
// anything above the ceiling sits at the right edge. null stays null.
export function logPosition(value) {
  if (value === null) return null;
  if (value <= AXIS.floor) return 0;
  if (value >= AXIS.ceiling) return 1;
  const span = Math.log10(AXIS.ceiling) - Math.log10(AXIS.floor);
  return (Math.log10(value) - Math.log10(AXIS.floor)) / span;
}

// The kernel a node belongs to: the node itself, or the nearest kernel upstream of it.
export function kernelOf(graph, id) {
  const kinds = new Map(graph.nodes.map((node) => [node.id, node.kind]));
  const seen = new Set();
  let frontier = [id];
  while (frontier.length) {
    const next = [];
    for (const current of frontier) {
      if (seen.has(current) || !kinds.has(current)) continue;
      seen.add(current);
      if (kinds.get(current) === "kernel") return current;
      for (const edge of graph.edges) if (edge.target === current) next.push(edge.source);
    }
    frontier = next.sort();
  }
  return null;
}

// Every correctness case downstream of one kernel, in a stable order.
export function caseRows(graph, kernelId) {
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  const out = new Map();
  const seen = new Set();
  const walk = (id, operation) => {
    if (seen.has(id + "\u0000" + operation)) return;
    seen.add(id + "\u0000" + operation);
    const node = byId.get(id);
    const op = node.kind === "operation" ? node.label : operation;
    if (node.kind === "case") {
      const error = number(node.detail.max_abs_error);
      const tolerance = number(node.detail.tolerance_abs);
      const relative = number(node.detail.max_rel_error);
      out.set(id, {
        id,
        label: node.label,
        operation: op,
        state: node.state,
        error,
        tolerance,
        errorPosition: logPosition(error),
        tolerancePosition: logPosition(tolerance),
        errorText: error === null ? "not measured" : node.detail.max_abs_error,
        toleranceText: tolerance === null ? "not declared" : node.detail.tolerance_abs,
        relativeText: relative === null ? "not measured" : node.detail.max_rel_error,
      });
      return;
    }
    for (const edge of graph.edges) if (edge.source === id) walk(edge.target, op);
  };
  if (byId.has(kernelId)) walk(kernelId, "");
  return [...out.values()].sort((a, b) => (a.operation + "\u0000" + a.label < b.operation + "\u0000" + b.label ? -1 : 1));
}
