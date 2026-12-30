// SPDX-License-Identifier: Apache-2.0
// Contract tests for the kernel qualification page. Run by tests/test_kernel_qualification.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { SCHEMA, SCOPE, validateGraph, tone } from "../kernel_qualification/page/evidence-graph.mjs";
import { AXIS, logPosition, kernelOf, caseRows } from "../kernel_qualification/page/numeric-view.mjs";

const DIR = new URL("../kernel_qualification/page/", import.meta.url);
const T = "2026-12-29T12:00:00Z";
const node = (id, kind, state, detail = {}) => ({ id, kind, label: id, state, observed_at: T, detail });
const graph = () => validateGraph({
  schema: SCHEMA, scope: SCOPE, domain: "kernel", observed_at: T, max_age_s: 86400, withheld: {},
  nodes: [
    node("k", "kernel", "NUMERICAL_KERNEL"), node("s", "source", "MEASURED"), node("op", "operation", "FAIL"),
    node("a", "case", "PASS", { max_abs_error: "0.0", tolerance_abs: "1e-09", max_rel_error: "0.0" }),
    node("b", "case", "FAIL", { tolerance_abs: "1e-09", reason: "RAISED:ValueError" }),
    node("other", "kernel", "UNAVAILABLE_NOT_OWNED_HERE"),
  ],
  edges: [
    { source: "k", target: "s", kind: "HAS_SOURCE" }, { source: "s", target: "op", kind: "IMPLEMENTS" },
    { source: "op", target: "a", kind: "CHECKED_BY" }, { source: "op", target: "b", kind: "CHECKED_BY" },
  ],
});

test("positions come from recorded numbers only", () => {
  assert.equal(logPosition(null), null);
  assert.equal(logPosition(0), 0);
  assert.equal(logPosition(AXIS.ceiling), 1);
  assert.ok(Math.abs(logPosition(1e-9) - 0.5) < 1e-12);
});

test("a case without a measured error gets no position", () => {
  const rows = caseRows(graph(), "k");
  assert.deepEqual(rows.map((r) => r.id), ["a", "b"]);
  assert.equal(rows[0].errorPosition, 0);
  assert.equal(rows[1].errorPosition, null);
  assert.equal(rows[1].errorText, "not measured");
  assert.deepEqual(caseRows(graph(), "other"), []);
});

test("a node resolves to its own kernel", () => {
  assert.equal(kernelOf(graph(), "a"), "k");
  assert.equal(kernelOf(graph(), "other"), "other");
  assert.equal(kernelOf(graph(), "missing"), null);
});

test("unsupported, disputed and failed states never read as good", () => {
  for (const state of ["UNAVAILABLE", "NOT_QUALIFIED", "STALE_SOURCE", "UNRESOLVED", "NOT_REPRODUCIBLE", "UNVERIFIED"]) {
    assert.equal(tone(state), "hold", state);
  }
  for (const state of ["FAIL", "REFUSED_DIGEST_MISMATCH", "REFUSED_INVALID_EVIDENCE"]) assert.equal(tone(state), "bad", state);
  assert.equal(tone("REFERENCE_PATH_ONLY"), "review");
  assert.equal(tone("SOMETHING_NEW"), "unclassified");
});

test("the page fails closed and has a 2D and table equivalent", () => {
  const html = readFileSync(new URL("index.html", DIR), "utf8");
  const app = readFileSync(new URL("app.mjs", DIR), "utf8");
  for (const marker of ['id="flat"', 'id="rows"', 'id="numeric-rows"', 'aria-live="polite"', "<noscript>"]) assert.ok(html.includes(marker), marker);
  for (const marker of ["NO_GRAPH_PUBLISHED", "FEED_UNREACHABLE", "prefers-reduced-motion", 'import("three")']) assert.ok(app.includes(marker), marker);
  for (const banned of ["Math.random", "setInterval", "innerHTML"]) assert.ok(!app.includes(banned), banned);
  const ids = new Set([...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));
  for (const [, id] of app.matchAll(/\$\("([^"]+)"\)/g)) assert.ok(ids.has(id), "page lacks #" + id);
});
