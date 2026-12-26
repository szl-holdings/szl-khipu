// SPDX-License-Identifier: Apache-2.0
// Exercise the exact Space inference paint callback in isolation; no network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(require("node:path").join(__dirname, "../space/index.html"), "utf8");
const start = html.indexOf('    $id("run-infer").onclick');
const end = html.indexOf("    render();", start);
assert(start >= 0 && end > start);
let paint;
const element = {};
const ctx = {$id: () => element, run: (_key, _id, _call, callback) => { paint = callback; }};
vm.runInNewContext(html.slice(start, end), ctx);
element.onclick();
const digest = "a".repeat(64);
const el = {textContent:"", setAttribute: (key, value) => { assert.equal(key, "role"); assert.equal(value, "status"); }};
function render(weights) { el.textContent = ""; return paint({decision:"ABSTAIN", hallucinated:0, weights}, el); }
assert.equal(render(undefined), false);
assert.equal(render({source:"artifacts/tiny_khipu.npz",mode:"qualified",sha256:digest,artifact_identity_verified:false}), false);
assert.equal(render({source:"<script>x</script>",mode:"reference",sha256:digest}), false);
assert.equal(render({source:"artifacts/tiny_khipu.npz",mode:"qualified",sha256:digest,artifact_identity_verified:true,manifest_sha256:"b".repeat(64)}), undefined);
assert.match(el.textContent,/ARTIFACT BYTES VERIFIED \(not eval-qualified\).*sha256:aaaaaaaaaaaa/);
assert.equal(render({source:"artifacts/tiny_khipu.npz",mode:"reference",sha256:digest}), undefined);
assert.match(el.textContent,/REFERENCE \/ UNQUALIFIED/);
assert.equal(render({source:"built-on-request (committed archive absent)",mode:"demo",artifact_identity_verified:false}), undefined);
assert.match(el.textContent,/DEMO \/ BUILT ON REQUEST/);
console.log("6 Space inference paint cases passed");
