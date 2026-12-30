# SPDX-License-Identifier: Apache-2.0
"""Kernel qualification: references, real kernel runs, evidence gates, graph and page."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest.mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kernel_qualification import __main__ as cli  # noqa: E402
from kernel_qualification import benchmarks, contracts, graph, qualify, reference  # noqa: E402
from kernel_qualification import support_matrix as sm  # noqa: E402
from kernel_qualification import vectors  # noqa: E402
import szl_khipu.maskmod as maskmod  # noqa: E402
import szl_khipu.receipt_attn as receipt_attn  # noqa: E402

COMMIT = "a" * 40
T0 = "2026-12-29T12:00:00Z"
PAGE = ROOT / "kernel_qualification" / "page"
OWNED = [c["kernel"] for c in contracts.CONTRACTS if c["class"] == "NUMERICAL_KERNEL"]


def run(kernel, **kwargs):
    """Qualify one kernel with the commit binding treated as matching."""
    with unittest.mock.patch.object(qualify, "commit_binding", return_value="MATCHES_COMMIT"):
        return qualify.qualify(contracts.by_kernel(kernel), root=ROOT, source_commit=COMMIT,
                               observed_at=T0, **kwargs)


def built_variant(name="yarqa_attn", dirty=False, commit=COMMIT):
    files = {"__init__.py": b"code", "_ops.abi3.so": b"binary"}
    evidence = {"id": "x", "name": name, "version": 1, "license": "Apache-2.0",
                "backend": {"type": "cuda"},
                "digest": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
                "provenance": {"kernel": {"commit": commit, "dirty": dirty}}}
    return evidence, files


class ReferenceTests(unittest.TestCase):
    """The references are checked against values worked out by hand, not against the kernels."""

    def test_hand_computed_values(self):
        out, probs = reference.attention([[0.0], [0.0]], [[1.0], [5.0]], [[2.0], [4.0]])
        self.assertEqual(probs, [[0.5, 0.5], [0.5, 0.5]])
        self.assertEqual(out, [[3.0], [3.0]])
        out, probs = reference.masked_attention([[0.0]] * 3, [[1.0]] * 3, [[3.0], [6.0], [9.0]], "causal")
        self.assertEqual([row[0] for row in out], [3.0, 4.5, 6.0])
        self.assertEqual(probs[0], [1.0, 0.0, 0.0])
        self.assertEqual(reference.canal_sizes(7, 3), [3, 2, 2])
        self.assertAlmostEqual(reference.rms_norm([3.0, 4.0], eps=0.0)[0], 3 / math.sqrt(12.5), places=15)
        self.assertEqual(reference.layer_norm([1.0, 3.0], eps=0.0), [-1.0, 1.0])
        self.assertAlmostEqual(reference.weighted_geometric_mean([0.25, 1.0], [0.5, 0.5]), 0.5, places=15)
        with self.assertRaises(reference.ReferenceError_):
            reference.gather([1, 2], [-1])

    def test_reference_does_not_import_the_code_under_test(self):
        text = (ROOT / "kernel_qualification/reference.py").read_text(encoding="utf-8")
        imports = [line for line in text.splitlines() if line.startswith(("import ", "from "))]
        self.assertEqual(imports, ["from __future__ import annotations", "import math"])

    def test_vectors_are_deterministic(self):
        self.assertEqual(vectors.suite_digest(), vectors.suite_digest())
        self.assertTrue(all(0.0 < v <= 1.0 for v in vectors.unit_interval("x", 50)))


class ContractTests(unittest.TestCase):
    def test_contracts_cover_the_inventory_and_record_owner_conflicts(self):
        self.assertEqual(contracts.check_inventory(ROOT), [])
        conflicts = contracts.owner_conflicts(ROOT)
        self.assertTrue(conflicts)
        self.assertTrue(all(c["status"] == "UNRESOLVED" for c in conflicts.values()))

    def test_every_tolerance_is_declared_before_the_run(self):
        for contract in contracts.CONTRACTS:
            for op in contract["operations"]:
                self.assertEqual(set(op["tolerance"]), {"abs", "rel"})
                self.assertTrue(all(0.0 <= v <= 1e-9 for v in op["tolerance"].values()))


class CorrectnessTests(unittest.TestCase):
    def test_every_owned_kernel_meets_its_contract(self):
        for kernel in OWNED:
            with self.subTest(kernel=kernel):
                record = run(kernel)
                bad = [(op["op"], c["case"], c["reason"], c["max_abs_error"])
                       for op in record["operations"] for c in op["cases"] if c["status"] != "PASS"]
                bad += [(op["op"], u["case"], u["observed"])
                        for op in record["operations"] for u in op["unsupported"] if u["status"] != "PASS"]
                self.assertEqual(bad, [])
                self.assertEqual(record["states"], {
                    "numerical_correctness": "PASS", "compatibility": "UNAVAILABLE",
                    "performance": "UNAVAILABLE", "deployment": "NOT_QUALIFIED"})
                self.assertEqual(record["artifact"]["identity"], "UNAVAILABLE")

    def test_a_wrong_kernel_fails_and_the_failure_is_recorded(self):
        real = receipt_attn.naive_attn

        def off_by_a_little(Q, K, V):
            result = real(Q, K, V)
            return result._replace(out=result.out + 1e-6)

        def crashes(Q, K, V):
            raise RuntimeError("boom")

        def wrong_shape(Q, K, V):
            result = real(Q, K, V)
            return result._replace(out=result.out[:-1])

        for fake, reason in ((off_by_a_little, "OUTSIDE_TOLERANCE"), (crashes, "RAISED:RuntimeError"),
                             (wrong_shape, "SHAPE_MISMATCH")):
            with self.subTest(reason=reason), unittest.mock.patch.object(receipt_attn, "naive_attn", fake):
                record = run("szl-receipt-attn")
                op = next(o for o in record["operations"] if o["op"] == "naive_attn")
                self.assertEqual(op["status"], "FAIL")
                self.assertIn(reason, {c["reason"] for c in op["cases"]})
                self.assertEqual(record["states"]["numerical_correctness"], "FAIL")
                self.assertIn("Fix the failing", record["next_action"])

    def test_compare_refuses_shape_and_non_finite_differences(self):
        tol = {"abs": 1.0, "rel": 0.0}
        self.assertEqual(qualify.compare([1.0, 2.0], [1.0], tol)["reason"], "SHAPE_MISMATCH")
        self.assertEqual(qualify.compare([[1.0], [1.0]], [[1.0], [1.0, 1.0]], tol)["reason"], "SHAPE_MISMATCH")
        self.assertEqual(qualify.compare([float("nan")], [1.0], tol)["reason"], "NON_FINITE")
        ragged, square = [[1.0, 2.0], [3.0], [4.0, 5.0, 6.0]], [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
        self.assertEqual(qualify.compare(ragged, square, tol)["reason"], "SHAPE_MISMATCH")

    def test_a_tiny_geometric_mean_is_checked_relatively(self):
        op = contracts.by_kernel("szl-lambda-gate")["operations"][0]
        self.assertEqual(qualify.compare(1e-100, 2e-100, op["tolerance"])["status"], "FAIL")

    def test_an_imported_copy_is_not_accepted_as_the_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "szl_khipu").mkdir()
            for name in ("maskmod.py", "receipt_attn.py"):
                shutil.copy(ROOT / "szl_khipu" / name, Path(tmp) / "szl_khipu" / name)
            with unittest.mock.patch.object(qualify, "commit_binding", return_value="MATCHES_COMMIT"), \
                    self.assertRaises(qualify.QualificationError):
                qualify.qualify(contracts.by_kernel("szl-maskmod"), root=tmp, source_commit=COMMIT,
                                observed_at=T0)

    def test_source_bytes_are_bound_to_the_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                   "-c", "commit.gpgsign=false"]
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (Path(tmp) / "k.py").write_bytes(b"x = 1\n")
            subprocess.run([*git, "add", "k.py"], check=True)
            subprocess.run([*git, "commit", "-qm", "t"], check=True)
            head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True,
                                  text=True).stdout.strip()
            self.assertEqual(qualify.commit_binding(tmp, head, "k.py", b"x = 1\n"), "MATCHES_COMMIT")
            self.assertEqual(qualify.commit_binding(tmp, head, "k.py", b"x = 2\n"), "DIFFERS_FROM_COMMIT")
            self.assertEqual(qualify.commit_binding(tmp, "0" * 40, "k.py", b"x = 1\n"), "UNVERIFIED")
        with unittest.mock.patch.object(qualify, "commit_binding", return_value="DIFFERS_FROM_COMMIT"), \
                self.assertRaises(qualify.QualificationError):
            qualify.qualify(contracts.by_kernel("szl-block-kv"), root=ROOT, source_commit=COMMIT,
                            observed_at=T0)

    def test_helper_files_are_hashed_with_the_kernel(self):
        self.assertIs(maskmod.softmax_rows, receipt_attn.softmax_rows)
        source = run("szl-maskmod")["source"]
        expected = hashlib.sha256((ROOT / "szl_khipu/receipt_attn.py").read_bytes()).hexdigest()
        self.assertEqual(source["helpers_sha256"], {"szl_khipu/receipt_attn.py": expected})

    def test_kernels_not_owned_here_are_never_run(self):
        for contract in contracts.CONTRACTS:
            if contract["class"] == "NUMERICAL_KERNEL":
                continue
            record = run(contract["kernel"])
            self.assertEqual(record["states"]["numerical_correctness"], "NOT_RUN")
            self.assertEqual(record["operations"], [])


class SupportMatrixTests(unittest.TestCase):
    NAME = "torch210-cu130-x86_64-linux"

    def test_only_verified_build_evidence_is_supported(self):
        evidence, files = built_variant()
        good = sm.assess_variant(self.NAME, evidence, files, "yarqa-attn")
        self.assertEqual(good["state"], "SUPPORTED")
        changed = dict(files, **{"_ops.abi3.so": b"other"})
        cases = [
            ("UNAVAILABLE", self.NAME, None, None),
            ("REFUSED_INVALID_EVIDENCE", "yarqa-gpu", evidence, files),
            ("REFUSED_INVALID_EVIDENCE", "torch210-cpu-x86_64-linux", evidence, files),
            ("REFUSED_INVALID_EVIDENCE", self.NAME, evidence, None),
            ("REFUSED_INVALID_EVIDENCE", self.NAME, built_variant("other")[0], files),
            ("REFUSED_DIGEST_MISMATCH", self.NAME, evidence, changed),
            ("REFUSED_DIGEST_MISMATCH", self.NAME, evidence, {"__init__.py": b"code"}),
            ("NOT_REPRODUCIBLE", self.NAME, built_variant(dirty=True)[0], files),
            ("NOT_REPRODUCIBLE", self.NAME, built_variant(commit="main")[0], files),
            ("NOT_REPRODUCIBLE", self.NAME, {k: v for k, v in evidence.items() if k != "provenance"}, files),
        ]
        for state, name, ev, data in cases:
            with self.subTest(state=state, name=name):
                self.assertEqual(sm.assess_variant(name, ev, data, "yarqa-attn")["state"], state)

    def test_a_cpu_run_never_stands_in_for_a_gpu_build(self):
        result = sm.matrix("yarqa-attn", [self.NAME], reference_environment=qualify.environment())
        self.assertEqual(result["state"], "REFERENCE_PATH_ONLY")
        self.assertEqual(result["variants"][0]["state"], "UNAVAILABLE")
        self.assertIsNone(result["artifact"])
        with self.assertRaises(ValueError):
            sm.matrix("yarqa-attn", [], evidence={self.NAME: {}})

    def test_energy_is_measured_or_unavailable_and_never_clamped(self):
        good = {"samples_joules": [2.0, 1.0, 3.0], "method": "counter", "device": "cpu",
                "observed_at": T0, "source_file_sha256": "b" * 64}
        self.assertEqual(sm.energy_state()["state"], "UNAVAILABLE")
        self.assertEqual(sm.energy_state(good)["median_joules"], "2.0")
        for bad in ([-1.0, 2.0], [0.0], [], [float("inf")]):
            self.assertEqual(sm.energy_state(dict(good, samples_joules=bad))["state"], "REFUSED")
        for field in ("method", "device", "observed_at"):
            self.assertEqual(sm.energy_state(dict(good, **{field: None}))["state"], "REFUSED")


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.receipt = json.loads((ROOT / "benchmarks/results/yarqa-cpu-20261211.json").read_text(encoding="utf-8"))
        self.sources = cli.current_sources(ROOT, [self.receipt])

    def reseal(self, receipt):
        body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
        text = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return dict(body, receipt_sha256=hashlib.sha256(text.encode()).hexdigest())

    def test_retained_receipt_becomes_points_with_its_own_hardware(self):
        result = benchmarks.points(self.receipt, self.sources)
        self.assertEqual(result["source_binding"], "CURRENT")
        self.assertEqual(result["kernel"], "yarqa-attn")
        self.assertTrue(result["points"])
        self.assertEqual(benchmarks.summary("yarqa-attn", [result])["state"], "MEASURED")
        self.assertEqual(benchmarks.summary("szl-maskmod", [result])["state"], "UNAVAILABLE")

    def test_changed_source_makes_the_receipt_stale(self):
        result = benchmarks.points(self.receipt, dict(self.sources, **{"szl_khipu/yarqa.py": "0" * 64}))
        self.assertEqual(result["source_binding"], "STALE_SOURCE")
        self.assertEqual(benchmarks.summary("yarqa-attn", [result])["state"], "STALE_SOURCE")

    def test_unusable_receipts_are_refused(self):
        def edit(change):
            receipt = copy.deepcopy(self.receipt)
            change(receipt)
            return receipt

        def first(receipt):
            return next(iter(receipt["cases"][0]["methods"].values()))

        cases = [
            ("RECEIPT_DIGEST_MISMATCH", edit(lambda r: r.update(observed_at="x"))),
            ("DIRTY_WORKTREE", self.reseal(edit(lambda r: r.update(tracked_worktree_dirty=True)))),
            ("NOT_A_MEASUREMENT", self.reseal(edit(lambda r: r.update(observation="MODELED")))),
            ("RAW_SAMPLES_MISSING", self.reseal(edit(lambda r: first(r).pop("samples_us")))),
            ("RAW_SAMPLES_INVALID", self.reseal(edit(lambda r: first(r)["samples_us"].append(1.0)))),
            ("TIMED_AN_INCORRECT_RESULT",
             self.reseal(edit(lambda r: first(r).update(correctness_parity_pass=False)))),
            ("CASE_INCOMPLETE", self.reseal(edit(lambda r: r["cases"][0].pop("sequence")))),
            ("WARMUP_OR_SAMPLE_COUNT_MISSING", self.reseal(edit(lambda r: r["protocol"].pop("warmup")))),
        ]
        for code, receipt in cases:
            with self.subTest(code=code), self.assertRaises(benchmarks.BenchmarkError) as ctx:
                benchmarks.points(receipt, self.sources)
            self.assertEqual(str(ctx.exception), code)


class GraphAndPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with unittest.mock.patch.object(qualify, "commit_binding", return_value="MATCHES_COMMIT"):
            cls.records, cls.built = cli.evidence(ROOT, source_commit=COMMIT, observed_at=T0)

    def node_js(self):
        node = shutil.which("node")
        if node is None and not os.environ.get("CI"):
            self.skipTest("Node.js is not installed")
        self.assertIsNotNone(node, "Node.js is required in CI for the page contract")
        return node

    def test_graph_states_only_what_was_measured(self):
        by_id = {n["id"]: n for n in self.built["nodes"]}
        self.assertEqual(sum(n["kind"] == "kernel" for n in by_id.values()), len(contracts.CONTRACTS))
        self.assertEqual(by_id["benchmark:szl-maskmod"]["state"], "UNAVAILABLE")
        self.assertEqual({n["state"] for n in by_id.values() if n["kind"] == "energy"}, {"UNAVAILABLE"})
        self.assertFalse(any(n["kind"] == "variant" and n["state"] == "SUPPORTED" for n in by_id.values()))
        for kernel in OWNED:
            self.assertEqual(by_id[f"state:{kernel}#compatibility"]["state"], "REFERENCE_PATH_ONLY")
            self.assertEqual(by_id[f"state:{kernel}#deployment"]["state"], "NOT_QUALIFIED")

    def test_graph_is_deterministic_and_refuses_orphan_evidence(self):
        again = graph.build(self.records, observed_at=T0)
        self.assertEqual(graph.canonical_bytes(again),
                         graph.canonical_bytes(graph.build(self.records, observed_at=T0)))
        with self.assertRaises(graph.GraphError):
            graph.build([], observed_at=T0, performances={"yarqa-attn": {"receipts": []}})
        with self.assertRaises(graph.GraphError):
            graph.build([{"schema": "other"}], observed_at=T0)

    def test_page_contract_and_real_graph(self):
        node = self.node_js()
        result = subprocess.run([node, "--test", "tests/kernel_qualification.test.mjs"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        script = ("import { readFileSync } from 'node:fs';"
                  f"import {{ validateGraph }} from {json.dumps((PAGE / 'evidence-graph.mjs').as_uri())};"
                  f"import {{ caseRows }} from {json.dumps((PAGE / 'numeric-view.mjs').as_uri())};"
                  "const g = validateGraph(JSON.parse(readFileSync(process.argv[1], 'utf8')));"
                  "console.log(JSON.stringify([g.nodes.length, caseRows(g, 'kernel:yarqa-attn').length]));")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "graph.json"
            path.write_bytes(graph.canonical_bytes(self.built))
            result = subprocess.run([node, "--input-type=module", "-e", script, str(path)],
                                    capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        yarqa = next(r for r in self.records if r["kernel"] == "yarqa-attn")
        cases = sum(len(op["cases"]) for op in yarqa["operations"])
        self.assertEqual(json.loads(result.stdout), [len(self.built["nodes"]), cases])

    def test_command_builds_the_folder_in_normal_and_optimized_python(self):
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=False).stdout.strip() or COMMIT
        outputs = []
        with tempfile.TemporaryDirectory() as tmp:
            for index, flags in enumerate(([], ["-O"], ["-OO"])):
                out = Path(tmp) / str(index)
                result = subprocess.run([sys.executable, *flags, "-m", "kernel_qualification", "--commit",
                                         head, "--observed-at", T0, "--out", str(out)], cwd=ROOT,
                                        capture_output=True, text=True, timeout=300, check=False)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue((out / "index.html").is_file())
                self.assertEqual(len(list((out / "records").glob("*.json"))), len(contracts.CONTRACTS))
                outputs.append((out / "graph.json").read_bytes())
        self.assertEqual(len(set(outputs)), 1)


class OverrideTests(unittest.TestCase):
    def test_an_overridden_tolerance_is_visible_in_the_record(self):
        record = run("szl-governed-norm", tolerance={"abs": 1.0, "rel": 0.0})
        self.assertIs(record["tolerance_overridden"], True)
        self.assertEqual(record["states"]["numerical_correctness"], "NOT_RUN")
        self.assertIsInstance(np.__version__, str)
        self.assertEqual(record["environment"]["numpy"], np.__version__)


if __name__ == "__main__":
    unittest.main()
