# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Contract tests for the LAP180Z tiled-attention kernel contract (absorb row szl-khipu/7).

Shared by every consumer surface of the kernel contract (web, ASGI aliases,
and any LangChain/LangGraph/NeMo-style adapters consume the same contract;
this repo defines the contract, it does not ship those adapters).

Covers: tiled-vs-naive equivalence across masks/lengths/degenerate inputs at
a declared tolerance; deterministic shared golden vectors; the fail-closed
selective gate (missing evidence / stale calibration / unavailable backend /
OOD input -> ABSTAIN, never a bypass); the optional ONNX backend adapter's
fail-closed paths; and the equal-parameter/equal-compute YARQA harness's
refusal semantics.
"""

from __future__ import annotations

import math
import os
import sys
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from szl_khipu.kernels import golden_vectors as gv  # noqa: E402
from szl_khipu.kernels import tiled_attention as ta  # noqa: E402
from szl_khipu.kernels import yarqa_harness as yh  # noqa: E402
from szl_khipu.backends import onnx as ob  # noqa: E402


def _hex64(s: str) -> bool:
    return (
        isinstance(s, str)
        and len(s) == 64
        and all(c in "0123456789abcdef" for c in s)
    )


class GoldenVectorTests(unittest.TestCase):
    def test_suite_covers_lengths_masks_degenerates(self) -> None:
        suite = gv.golden_suite()
        names = [v.name for v in suite]
        self.assertIn("empty", names)
        self.assertIn("single", names)
        lens = {v.n for v in suite}
        self.assertEqual(lens, {0, 1, 5, 12})
        kinds = {v.mask_kind for v in suite}
        self.assertEqual(kinds, set(gv.MASK_KINDS))

    def test_determinism_same_digest(self) -> None:
        a = gv.GoldenVector("x", "seed-a", 6, 4, 4, "causal")
        b = gv.GoldenVector("x", "seed-a", 6, 4, 4, "causal")
        self.assertEqual(a.digest(), b.digest())

    def test_different_seed_different_digest(self) -> None:
        a = gv.GoldenVector("x", "seed-a", 6, 4, 4, "none")
        b = gv.GoldenVector("x", "seed-b", 6, 4, 4, "none")
        self.assertNotEqual(a.digest(), b.digest())

    def test_suite_digest_stable(self) -> None:
        self.assertEqual(gv.artifact_suite_digest(), gv.artifact_suite_digest())
        self.assertTrue(_hex64(gv.artifact_suite_digest()))
        suite = gv.golden_suite()
        self.assertEqual(ta.evidence_suite_digest(suite), ta.evidence_suite_digest(suite))
        self.assertNotEqual(gv.artifact_suite_digest(suite), ta.evidence_suite_digest(suite))

    def test_admitted_digests_match_suite(self) -> None:
        ad = gv.admitted_digests()
        suite = gv.golden_suite()
        self.assertEqual(set(ad.keys()), {v.name for v in suite})
        for v in suite:
            self.assertEqual(ad[v.name], v.digest())

    def test_unknown_mask_kind_fails_closed(self) -> None:
        with self.assertRaises(gv.GoldenVectorError):
            gv.GoldenVector("x", "s", 4, 4, 4, "bogus-mask")

    def test_bad_dims_fail_closed(self) -> None:
        with self.assertRaises(gv.GoldenVectorError):
            gv.GoldenVector("x", "s", 4, 0, 4, "none")
        with self.assertRaises(gv.GoldenVectorError):
            gv.GoldenVector("x", "s", -1, 4, 4, "none")

    def test_pad_len_out_of_range_fails_closed(self) -> None:
        with self.assertRaises(gv.GoldenVectorError):
            gv.GoldenVector("x", "s", 4, 4, 4, "pad", pad_len=5)

    def test_canonical_float_refuses_nonfinite(self) -> None:
        with self.assertRaises(gv.GoldenVectorError):
            gv._canonical_float(float("inf"))


class EquivalenceTests(unittest.TestCase):
    def _check(self, vec: gv.GoldenVector, br: int, bc: int, tol: float) -> None:
        tiled = ta.tiled_attention(vec.q, vec.k, vec.v, br=br, bc=bc, mask=vec.mask)
        naive = ta.naive_attention(vec.q, vec.k, vec.v, mask=vec.mask)
        eq = ta.equivalence(tiled, naive, tol)
        self.assertTrue(eq["equivalent"], msg="{} br={} bc={} diff={}".format(vec.name, br, bc, eq["max_abs_diff"]))
        self.assertEqual(tiled["masked_rows"], naive["masked_rows"])

    def test_equivalence_all_golden_vectors_default_tiles(self) -> None:
        for vec in gv.golden_suite():
            self._check(vec, 4, 4, ta.DEFAULT_TOLERANCE)

    def test_equivalence_unit_tiles(self) -> None:
        for vec in gv.golden_suite():
            if vec.n == 0:
                continue
            self._check(vec, 1, 1, ta.DEFAULT_TOLERANCE)

    def test_equivalence_tiles_larger_than_n(self) -> None:
        for vec in gv.golden_suite():
            self._check(vec, 64, 64, ta.DEFAULT_TOLERANCE)

    def test_equivalence_ragged_tiles(self) -> None:
        for vec in gv.golden_suite():
            if vec.n == 0:
                continue
            self._check(vec, 3, 7, 1e-9)

    def test_empty_sequence_defined(self) -> None:
        tiled = ta.tiled_attention([], [], [])
        naive = ta.naive_attention([], [], [])
        self.assertEqual(tiled["out"], [])
        self.assertEqual(naive["out"], [])
        self.assertTrue(ta.equivalence(tiled, naive)["equivalent"])

    def test_all_masked_row_zero_output_reported(self) -> None:
        vec = gv.GoldenVector("amr", "s-amr", 7, 4, 5, "all_masked_row")
        tiled = ta.tiled_attention(vec.q, vec.k, vec.v, mask=vec.mask)
        naive = ta.naive_attention(vec.q, vec.k, vec.v, mask=vec.mask)
        self.assertEqual(tiled["masked_rows"], [6])
        self.assertEqual(naive["masked_rows"], [6])
        self.assertTrue(all(x == 0.0 for x in tiled["out"][6]))
        self.assertTrue(all(math.isfinite(x) for row in tiled["out"] for x in row))

    def test_zero_v_row_finite(self) -> None:
        vec = gv.GoldenVector("zv", "s-zv", 7, 4, 5, "zero_v_row")
        tiled = ta.tiled_attention(vec.q, vec.k, vec.v, mask=vec.mask)
        self.assertTrue(all(math.isfinite(x) for row in tiled["out"] for x in row))
        self.assertEqual(tiled["masked_rows"], [])

    def test_hand_computed_single_row_exact(self) -> None:
        # 2 rows, hand-checkable closed form for row 0.
        q = [[1.0, 0.0], [0.0, 1.0]]
        k = [[1.0, 0.0], [0.0, 1.0]]
        v = [[1.0], [3.0]]
        scale = 1.0 / math.sqrt(2)
        s0 = scale * 1.0
        s1 = 0.0
        m = max(s0, s1)
        e0 = math.exp(s0 - m)
        e1 = math.exp(s1 - m)
        expected_row0 = (e0 * 1.0 + e1 * 3.0) / (e0 + e1)
        tiled = ta.tiled_attention(q, k, v, br=1, bc=1)
        naive = ta.naive_attention(q, k, v)
        self.assertAlmostEqual(tiled["out"][0][0], expected_row0, places=12)
        self.assertAlmostEqual(naive["out"][0][0], expected_row0, places=12)
        eq = ta.equivalence(tiled, naive, 1e-12)
        self.assertTrue(eq["equivalent"])

    def test_causal_mask_blocks_future_mass(self) -> None:
        n = 6
        vec = gv.GoldenVector("c", "s-c", n, 4, 4, "causal")
        tiled = ta.tiled_attention(vec.q, vec.k, vec.v, br=2, bc=3, mask=vec.mask)
        # Row 0 may attend only to key 0: output must equal V[0] exactly.
        self.assertAlmostEqual(tiled["out"][0][0], vec.v[0][0], places=12)

    def test_ragged_input_fails_closed(self) -> None:
        with self.assertRaises(ta.AttentionContractError):
            ta.tiled_attention([[1.0, 2.0], [1.0]], [[1.0, 0.0], [0.0, 1.0]], [[1.0], [2.0]])

    def test_length_mismatch_fails_closed(self) -> None:
        with self.assertRaises(ta.AttentionContractError):
            ta.naive_attention([[1.0]], [[1.0], [2.0]], [[1.0]])

    def test_nonfinite_input_fails_closed(self) -> None:
        with self.assertRaises(ta.AttentionContractError):
            ta.tiled_attention([[float("nan")]], [[1.0]], [[1.0]])

    def test_zero_tile_size_fails_closed(self) -> None:
        vec = gv.GoldenVector("t", "s-t", 3, 4, 4, "none")
        with self.assertRaises(ta.AttentionContractError):
            ta.tiled_attention(vec.q, vec.k, vec.v, br=0, bc=2)

    def test_equivalence_negative_tolerance_fails_closed(self) -> None:
        with self.assertRaises(ta.AttentionContractError):
            ta.equivalence({"out": [[1.0]]}, {"out": [[1.0]]}, -1e-9)

    def test_equivalence_detects_drift(self) -> None:
        eq = ta.equivalence({"out": [[1.0, 2.0]]}, {"out": [[1.0, 2.5]]}, 1e-9)
        self.assertFalse(eq["equivalent"])
        self.assertAlmostEqual(eq["max_abs_diff"], 0.5, places=12)


class DigestTests(unittest.TestCase):
    def test_input_digest_deterministic(self) -> None:
        vec = gv.GoldenVector("d", "s-d", 5, 4, 4, "none")
        d1 = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        d2 = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        self.assertEqual(d1, d2)
        self.assertTrue(_hex64(d1))

    def test_input_digest_changes_with_value(self) -> None:
        vec = gv.GoldenVector("d", "s-d", 5, 4, 4, "none")
        d1 = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        q2 = [list(row) for row in vec.q]
        q2[0][0] += 0.5
        d2 = ta.input_digest(q2, vec.k, vec.v, vec.mask)
        self.assertNotEqual(d1, d2)

    def test_receipt_is_digest_only_no_plaintext(self) -> None:
        vec = gv.GoldenVector("p", "s-p", 5, 4, 4, "none")
        dig = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        ev = ta.Evidence([dig])
        cal = ta.Calibration(ev.suite_digest, 10, tolerance=ta.DEFAULT_TOLERANCE, threshold=0.5)
        gate = ta.AttentionGate(ev, cal)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=15, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.EMIT)
        rec = ta.attention_receipt(res, dig, cal)
        import json as _json

        blob = _json.dumps(rec, sort_keys=True)
        for row in vec.q:
            for x in row:
                self.assertNotIn(format(x, ".17g"), blob)
        self.assertNotIn(str(vec.v), blob)

    def test_output_digest_stable(self) -> None:
        self.assertEqual(ta.output_digest([[1.0, 2.0]]), ta.output_digest([[1.0, 2.0]]))
        self.assertNotEqual(ta.output_digest([[1.0, 2.0]]), ta.output_digest([[1.0, 2.1]]))


class GateTests(unittest.TestCase):
    def _mk(self, vec_name: str = "n5d4-none", admitted: bool = True) -> tuple:
        vec = next(v for v in gv.golden_suite() if v.name == vec_name)
        dig = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        ev = ta.Evidence([dig] if admitted else ["f" * 64])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE, threshold=0.5)
        gate = ta.AttentionGate(ev, cal, max_staleness=50)
        return vec, dig, gate

    def test_emit_when_all_checks_pass(self) -> None:
        vec, dig, gate = self._mk()
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.EMIT)
        self.assertEqual(res["input_digest"], dig)
        self.assertTrue(_hex64(res["out_digest"]))

    def test_missing_evidence_abstains(self) -> None:
        vec, dig, gate = self._mk(admitted=False)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        self.assertEqual(res["reason"], ta.REASON_MISSING_EVIDENCE)

    def test_binding_mismatch_abstains(self) -> None:
        # F1 regression: the gate must recompute the digest of the ACTUAL
        # inputs; an admitted digest claimed over different q/k/v is a
        # binding failure and must ABSTAIN, never EMIT.
        vec_a, dig_a, gate = self._mk(vec_name="n5d4-none")
        vec_b = gv.GoldenVector("other", "seed-other", 5, 4, 4, "none")
        res = gate.decide(vec_b.q, vec_b.k, vec_b.v, mask=vec_b.mask, current_step=120, claimed_input_digest=dig_a)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        self.assertEqual(res["reason"], ta.REASON_MISSING_EVIDENCE)
        self.assertNotIn("out_digest", res)

    def test_gate_applies_admitted_mask(self) -> None:
        # F1 regression: the admitted vector's mask must flow through both
        # attention paths; calling without the mask changes the actual digest
        # and must ABSTAIN, and with the mask the causal bound holds.
        vec, dig, gate = self._mk(vec_name="n5d4-causal")
        res_no_mask = gate.decide(vec.q, vec.k, vec.v, mask=None, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res_no_mask["verdict"], ta.ABSTAIN)
        self.assertEqual(res_no_mask["reason"], ta.REASON_MISSING_EVIDENCE)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.EMIT)
        self.assertEqual(res["masked_rows"], [])
        # The EMIT must be the MASKED computation (causal bound, row 0 -> V[0]).
        tiled = ta.tiled_attention(vec.q, vec.k, vec.v, mask=vec.mask)
        self.assertEqual(res["out_digest"], ta.output_digest(tiled["out"]))
        unmasked = ta.tiled_attention(vec.q, vec.k, vec.v, mask=None)
        self.assertNotEqual(res["out_digest"], ta.output_digest(unmasked["out"]))

    def test_stale_calibration_abstains(self) -> None:
        vec, dig, gate = self._mk()
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=200, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        self.assertEqual(res["reason"], ta.REASON_STALE_CALIBRATION)

    def test_replayed_old_step_abstains(self) -> None:
        vec, dig, gate = self._mk()
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=50, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        self.assertEqual(res["reason"], ta.REASON_STALE_CALIBRATION)

    def test_ood_input_abstains(self) -> None:
        vec, dig, gate = self._mk()
        q2 = [list(row) for row in vec.q]
        q2[0][0] = 1e9  # beyond default max_abs bound
        # Admit the MODIFIED input's digest so only the OOD check can fire.
        d2 = ta.input_digest(q2, vec.k, vec.v, vec.mask)
        ev2 = ta.Evidence([d2])
        cal2 = ta.Calibration(ev2.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE, threshold=0.5)
        gate2 = ta.AttentionGate(ev2, cal2, max_staleness=50)
        res = gate2.decide(q2, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=d2)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        self.assertEqual(res["reason"], ta.REASON_OOD_INPUT)

    def test_backend_unavailable_abstains(self) -> None:
        vec, dig, _ = self._mk()
        ev = ta.Evidence([dig])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE, threshold=0.5)
        gate = ta.AttentionGate(ev, cal, max_staleness=50, backend_available=False)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        self.assertEqual(res["reason"], ta.REASON_BACKEND_UNAVAILABLE)

    def test_reason_precedence_missing_evidence_first(self) -> None:
        vec, dig, _ = self._mk(admitted=False)
        ev = ta.Evidence(["f" * 64])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE, threshold=0.5)
        gate = ta.AttentionGate(ev, cal, max_staleness=50, backend_available=False)
        q2 = [list(row) for row in vec.q]
        q2[0][0] = 1e9
        res = gate.decide(q2, vec.k, vec.v, mask=vec.mask, current_step=9999, claimed_input_digest=dig)
        self.assertEqual(res["reason"], ta.REASON_MISSING_EVIDENCE)
        self.assertIn(ta.REASON_OOD_INPUT, res["all_reasons"])

    def test_malformed_evidence_fails_closed(self) -> None:
        with self.assertRaises(ta.AttentionContractError):
            ta.Evidence(["short"])

    def test_malformed_calibration_fails_closed(self) -> None:
        with self.assertRaises(ta.AttentionContractError):
            ta.Calibration("xyz", 10)
        with self.assertRaises(ta.AttentionContractError):
            ta.Calibration("b" * 64, -1)
        with self.assertRaises(ta.AttentionContractError):
            ta.Calibration("b" * 64, 10, threshold=float("inf"))
        with self.assertRaises(ta.AttentionContractError):
            ta.Calibration("b" * 64, 10, tolerance=float("nan"))

    def test_calibration_digest_computed_and_tamper_detected(self) -> None:
        # F7 regression: the digest is computed over the canonical payload and
        # cannot be caller-injected; tampering a field breaks verify().
        ev = ta.Evidence(["5" * 64])
        cal = ta.Calibration(ev.suite_digest, 42, tolerance=1e-9, threshold=0.25)
        self.assertTrue(cal.verify())
        self.assertTrue(_hex64(cal.digest))
        cal2 = ta.Calibration(ev.suite_digest, 42, tolerance=1e-9, threshold=0.25)
        self.assertEqual(cal.digest, cal2.digest)
        cal2.threshold = 0.9  # tamper
        self.assertFalse(cal2.verify())

    def test_gate_refuses_unbound_calibration(self) -> None:
        # F7 regression: a calibration whose suite digest does not match the
        # admitted evidence suite must be refused at construction.
        vec, dig, _ = self._mk()
        ev = ta.Evidence([dig])
        wrong_cal = ta.Calibration("c" * 64, 100, tolerance=ta.DEFAULT_TOLERANCE)
        with self.assertRaises(ta.AttentionContractError):
            ta.AttentionGate(ev, wrong_cal)
        wrong_kernel = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE, kernel_id="other-kernel/v9")
        with self.assertRaises(ta.AttentionContractError):
            ta.AttentionGate(ev, wrong_kernel)

    def test_gate_self_check_failure_raises_not_bypass(self) -> None:
        vec, dig, _ = self._mk()
        # A zero calibrated tolerance cannot pass the tiled/naive self-check:
        # the gate must raise (fail-closed), never emit a bypassed verdict.
        ev = ta.Evidence([dig])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=0.0, threshold=0.5)
        gate = ta.AttentionGate(ev, cal, max_staleness=50)
        with self.assertRaises(ta.AttentionContractError):
            gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)

    def test_mask_coercion_refused(self) -> None:
        # F6 regression: truthy non-bool mask entries must be refused.
        vec = gv.GoldenVector("mc", "s-mc", 2, 4, 4, "none")
        with self.assertRaises(ta.AttentionContractError):
            ta.tiled_attention(vec.q, vec.k, vec.v, mask=[["false"], [True]])
        with self.assertRaises(ta.AttentionContractError):
            ta.naive_attention(vec.q, vec.k, vec.v, mask=[[1], [0]])

    def test_overflowing_scores_fail_closed(self) -> None:
        # F2 regression: overflowing dot products must raise, never emit NaN.
        big = 1e200
        q = [[big, 0.0]]
        k = [[big, 0.0], [0.0, big]]
        v = [[1.0], [2.0]]
        with self.assertRaises(ta.AttentionContractError):
            ta.tiled_attention(q, k, v)
        with self.assertRaises(ta.AttentionContractError):
            ta.naive_attention(q, k, v)

    def test_zero_scores_and_masked_tile_sequences_match_naive(self) -> None:
        # R3-F1 was REJECTED against source after empirical adjudication:
        # these are the auditor's exact claimed failure scenarios, pinned as
        # regressions. Zero-score rows, allowed-then-fully-masked tiles, and
        # causal masks must all match naive exactly.
        n, d, dv = 4, 3, 2
        q = [[0.0] * d for _ in range(n)]
        k = [[0.0] * d for _ in range(n)]
        v = [[float(i + j + 1) for j in range(dv)] for i in range(n)]
        tiled = ta.tiled_attention(q, k, v, br=2, bc=2)
        naive = ta.naive_attention(q, k, v)
        self.assertTrue(ta.equivalence(tiled, naive, 1e-12)["equivalent"])
        self.assertEqual(tiled["masked_rows"], [])
        self.assertEqual(tiled["out"], [[2.5, 3.5]] * n)
        self.assertEqual(naive["out"], [[2.5, 3.5]] * n)

        mask = [[True, True, False, False] for _ in range(n)]
        tiled2 = ta.tiled_attention(q, k, v, br=2, bc=2, mask=mask)
        naive2 = ta.naive_attention(q, k, v, mask=mask)
        self.assertTrue(ta.equivalence(tiled2, naive2, 1e-12)["equivalent"])
        self.assertEqual(tiled2["masked_rows"], [])
        self.assertEqual(tiled2["out"], [[1.5, 2.5]] * n)
        self.assertEqual(naive2["out"], [[1.5, 2.5]] * n)

        vec = next(x for x in gv.golden_suite() if x.name == "n5d4-causal")
        t3 = ta.tiled_attention(vec.q, vec.k, vec.v, br=2, bc=2, mask=vec.mask)
        n3 = ta.naive_attention(vec.q, vec.k, vec.v, mask=vec.mask)
        self.assertTrue(ta.equivalence(t3, n3)["equivalent"])

    def test_suite_digest_coherence(self) -> None:
        # R3-F2 regression: the canonical golden-suite digest and the
        # Evidence suite digest must be the SAME definition, so a gate
        # constructs from the canonical suite without refusal; and the
        # admitted table must hold INPUT digests so the gate EMITs for the
        # admitted vectors.
        suite = gv.golden_suite()
        admitted_inputs = ta.admitted_input_digests(suite)
        ev = ta.Evidence(list(admitted_inputs.values()))
        self.assertEqual(ev.suite_digest, ta.evidence_suite_digest(suite))
        cal = ta.Calibration(ta.evidence_suite_digest(suite), 100, tolerance=ta.DEFAULT_TOLERANCE)
        gate = ta.AttentionGate(ev, cal, max_staleness=50)  # must construct
        vec = next(x for x in suite if x.name == "n12d8-causal")
        dig = admitted_inputs[vec.name]
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.EMIT)


class ReceiptChainTests(unittest.TestCase):
    def _chain(self, n: int):
        vec = gv.GoldenVector("c", "s-c", 5, 4, 4, "none")
        dig = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        ev = ta.Evidence([dig])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE, threshold=0.5)
        receipts = []
        parent = None
        for i in range(n):
            gate = ta.AttentionGate(ev, cal, max_staleness=50)
            res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=100 + i, claimed_input_digest=dig)
            rec = ta.attention_receipt(res, dig, cal, parent=parent)
            receipts.append(rec)
            parent = rec["chain_head"]
        return receipts

    def test_chain_verifies(self) -> None:
        receipts = self._chain(3)
        self.assertTrue(ta.verify_receipt_chain(receipts, expected_head=receipts[-1]["chain_head"]))

    def test_tamper_breaks_chain(self) -> None:
        receipts = self._chain(3)
        import copy

        bad = copy.deepcopy(receipts)
        bad[1]["payload"]["verdict"] = "FAKE-EMIT"
        self.assertFalse(ta.verify_receipt_chain(bad, expected_head=receipts[-1]["chain_head"]))

    def test_reorder_breaks_chain(self) -> None:
        receipts = self._chain(3)
        self.assertFalse(
            ta.verify_receipt_chain([receipts[1], receipts[0], receipts[2]], expected_head=receipts[-1]["chain_head"])
        )

    def test_truncation_detected_by_expected_head(self) -> None:
        receipts = self._chain(3)
        self.assertFalse(ta.verify_receipt_chain(receipts[:2], expected_head=receipts[2]["chain_head"]))

    def test_empty_receipt_fails(self) -> None:
        ev = ta.Evidence(["a" * 64])
        cal = ta.Calibration(ev.suite_digest, 1)
        with self.assertRaises(ta.AttentionContractError):
            ta.attention_receipt({}, "a" * 64, cal)

    def test_abstain_receipt_carries_reason_and_requires_it(self) -> None:
        # R3-F3 regression: ABSTAIN receipts must state a reason; EMIT
        # receipts must bind their input digest; malformed combinations are
        # refused at receipt time.
        vec = gv.GoldenVector("ar", "s-ar", 5, 4, 4, "none")
        dig = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        ev = ta.Evidence(["f" * 64])  # nothing admitted
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE)
        gate = ta.AttentionGate(ev, cal, max_staleness=50)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120)
        self.assertEqual(res["verdict"], ta.ABSTAIN)
        rec = ta.attention_receipt(res, dig, cal)
        self.assertEqual(rec["payload"]["verdict"], ta.ABSTAIN)
        self.assertEqual(rec["payload"]["reason"], res["reason"])
        self.assertIsNone(rec["payload"]["out_digest"])
        # Fabricated ABSTAIN without a reason is refused.
        with self.assertRaises(ta.AttentionContractError):
            ta.attention_receipt({"verdict": "ABSTAIN", "reason": None}, dig, cal)
        # Fabricated EMIT without its bound input digest is refused.
        with self.assertRaises(ta.AttentionContractError):
            ta.attention_receipt({"verdict": "EMIT", "out_digest": "0" * 64}, dig, cal)
        # EMIT bound to a DIFFERENT input digest than receipted is refused.
        ev2 = ta.Evidence([dig])
        cal2 = ta.Calibration(ev2.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE)
        gate2 = ta.AttentionGate(ev2, cal2, max_staleness=50)
        res2 = gate2.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120)
        self.assertEqual(res2["verdict"], ta.EMIT)
        with self.assertRaises(ta.AttentionContractError):
            ta.attention_receipt(res2, "e" * 64, cal2)

    def test_verify_malformed_receipt_returns_false_not_raise(self) -> None:
        # R3-F3 regression: malformed records make verification FAIL, they
        # never escape as exceptions.
        self.assertFalse(ta.verify_receipt_chain([None], expected_head="0" * 64))
        self.assertFalse(ta.verify_receipt_chain(["nope"], expected_head="0" * 64))
        unserializable = {
            "body_digest": "0" * 64,
            "chain_head": "0" * 64,
            "payload": {
                "input_digest": "1" * 64,
                "calibration_digest": "1" * 64,
                "verdict": "EMIT",
                "reason": None,
                "out_digest": "1" * 64,
                "masked_rows": [],
                "parent": None,
                "extra": {1, 2, 3},
            },
        }
        self.assertFalse(ta.verify_receipt_chain([unserializable], expected_head="0" * 64))

    def test_abstain_chain_verifies(self) -> None:
        vec = gv.GoldenVector("ac", "s-ac", 5, 4, 4, "none")
        dig = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        ev = ta.Evidence(["f" * 64])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE)
        gate = ta.AttentionGate(ev, cal, max_staleness=50)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120)
        rec = ta.attention_receipt(res, dig, cal)
        self.assertTrue(ta.verify_receipt_chain([rec], expected_head=rec["chain_head"]))

    def test_receipt_refuses_tampered_calibration(self) -> None:
        # R4-F2 regression: a Calibration object whose fields were mutated
        # after construction (stale digest) must be refused at receipt time.
        vec = gv.GoldenVector("tc", "s-tc", 5, 4, 4, "none")
        dig = ta.input_digest(vec.q, vec.k, vec.v, vec.mask)
        ev = ta.Evidence([dig])
        cal = ta.Calibration(ev.suite_digest, 100, tolerance=ta.DEFAULT_TOLERANCE)
        gate = ta.AttentionGate(ev, cal, max_staleness=50)
        res = gate.decide(vec.q, vec.k, vec.v, mask=vec.mask, current_step=120, claimed_input_digest=dig)
        self.assertEqual(res["verdict"], ta.EMIT)
        rec = ta.attention_receipt(res, dig, cal)
        self.assertTrue(ta.verify_receipt_chain([rec], expected_head=rec["chain_head"]))
        cal.threshold = 0.99  # tamper after construction
        self.assertFalse(cal.verify())
        with self.assertRaises(ta.AttentionContractError):
            ta.attention_receipt(res, dig, cal)
        # And a chain whose calibration payload was edited fails verify.
        import copy

        bad = copy.deepcopy([rec])
        bad[0]["payload"]["calibration"]["threshold"] = "0.98999999999999999"
        self.assertFalse(ta.verify_receipt_chain(bad, expected_head=rec["chain_head"]))

    def test_run_record_accepts_budget_spec(self) -> None:
        # R4-F3 fix: a BudgetSpec instance binds the run's budget digest
        # directly, so the run cannot misstate its budget.
        b = yh.BudgetSpec(params=1000, flops_per_step=5000, steps=10, seed=7)
        r1 = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b, {"accuracy": 0.5},
            evidence_digests=["4" * 64],
        )
        self.assertEqual(r1.budget_digest, b.digest())
        check = yh.check_equal_budget([r1], b)
        self.assertTrue(check["all_equal_budget"])

    def test_empty_chain_never_verifies(self) -> None:
        # F3 regression: an absent chain must not verify.
        self.assertFalse(ta.verify_receipt_chain([], expected_head="0" * 64))

    def test_verification_requires_trusted_head(self) -> None:
        # F9 regression: expected_head is mandatory; a chain that verifies
        # against its own last head must fail against any other trusted head.
        receipts = self._chain(3)
        with self.assertRaises(TypeError):
            ta.verify_receipt_chain(receipts)
        self.assertFalse(ta.verify_receipt_chain(receipts, expected_head="e" * 64))

    def test_fabricated_semantically_invalid_chain_rejected(self) -> None:
        # F3 regression: a self-consistent hash chain with invalid semantics
        # must be rejected by verification, not just by hash mismatch.
        import copy
        import hashlib
        import json

        receipts = self._chain(2)

        def refabricate(mutator) -> list:
            chain = copy.deepcopy(receipts)
            mutator(chain[0]["payload"])
            prev = None
            for rec in chain:
                rec["payload"]["parent"] = prev
                body = hashlib.sha256(
                    json.dumps(rec["payload"], sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                rec["body_digest"] = body
                rec["chain_head"] = hashlib.sha256(
                    ((prev or "") + ":" + body).encode("utf-8")
                ).hexdigest()
                prev = rec["chain_head"]
            return chain

        def set_verdict_fake(p) -> None:
            p["verdict"] = "FAKE-EMIT"

        def set_emit_without_out(p) -> None:
            p["verdict"] = "EMIT"
            p["out_digest"] = None

        def set_abstain_with_out(p) -> None:
            p["verdict"] = "ABSTAIN"
            p["out_digest"] = "0" * 64

        def set_bad_input_digest(p) -> None:
            p["input_digest"] = "short"

        def set_bad_masked_rows(p) -> None:
            p["masked_rows"] = ["x"]

        for mutator in (
            set_verdict_fake,
            set_emit_without_out,
            set_abstain_with_out,
            set_bad_input_digest,
            set_bad_masked_rows,
        ):
            chain = refabricate(mutator)
            self.assertFalse(
                ta.verify_receipt_chain(chain, expected_head=chain[-1]["chain_head"]),
                msg="fabricated chain must fail for mutator {}".format(mutator.__name__),
            )


class OnnxBackendTests(unittest.TestCase):
    def test_load_backend_fail_closed_or_real(self) -> None:
        try:
            import onnxruntime  # type: ignore  # noqa: F401
            available = True
        except Exception:
            available = False
        if available:
            self.assertIsNotNone(ob.load_backend())
        else:
            with self.assertRaises(ob.BackendUnavailable):
                ob.load_backend()

    def test_empty_model_refused(self) -> None:
        with self.assertRaises(ob.InvalidModelError):
            ob.model_digest(model_bytes=b"")

    def test_model_digest_stable_hex(self) -> None:
        d1 = ob.model_digest(model_bytes=b"model-bytes")
        d2 = ob.model_digest(model_bytes=b"model-bytes")
        self.assertEqual(d1, d2)
        self.assertTrue(_hex64(d1))

    def test_no_bypass_without_model(self) -> None:
        # No model supplied: the adapter must refuse, never substitute the
        # pure-Python reference as a fake backend.
        with self.assertRaises((ob.InvalidModelError, ob.BackendUnavailable)):
            ob.OnnxAttentionBackend()

    def test_garbage_model_never_fake_success(self) -> None:
        # If onnxruntime is absent this raises BackendUnavailable; if present
        # it must reject the garbage model.  Never a silent success.
        with self.assertRaises((ob.InvalidModelError, ob.BackendUnavailable)):
            ob.OnnxAttentionBackend(model_bytes=b"not-an-onnx-model")

    def test_missing_feed_refused(self) -> None:
        # Constructing may fail first (no onnxruntime / no model); that is the
        # fail-closed path and is acceptable.  If construction succeeded, a
        # run with a missing feed must be refused.
        try:
            backend = ob.OnnxAttentionBackend(model_bytes=b"not-an-onnx-model")
        except (ob.InvalidModelError, ob.BackendUnavailable):
            self.skipTest("onnxruntime/model unavailable: fail-closed path verified")
            return
        with self.assertRaises(ob.InvalidModelError):
            backend.run_flat({}, [[0.0]])


class YarqaHarnessTests(unittest.TestCase):
    def _budget(self) -> yh.BudgetSpec:
        return yh.BudgetSpec(params=1000, flops_per_step=5000, steps=10, seed=7)

    def _run(self, run_id: str, acc: float, budget: yh.BudgetSpec, with_evidence: bool = True) -> yh.RunRecord:
        return yh.RunRecord(
            run_id=run_id,
            model_digest="1" * 64,
            data_split_digest="2" * 64,
            calibration_digest="3" * 64,
            budget_digest=budget.digest(),
            raw_metrics={"accuracy": acc},
            evidence_digests=["4" * 64] if with_evidence else [],
        )

    def test_budget_digest_deterministic(self) -> None:
        self.assertEqual(self._budget().digest(), self._budget().digest())

    def test_bad_budget_fails_closed(self) -> None:
        with self.assertRaises(yh.HarnessError):
            yh.BudgetSpec(params=-1, flops_per_step=1, steps=1, seed=1)

    def test_bad_run_record_fails_closed(self) -> None:
        b = self._budget()
        with self.assertRaises(yh.HarnessError):
            yh.RunRecord("r", "short", "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5})
        with self.assertRaises(yh.HarnessError):
            yh.RunRecord("r", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": float("nan")})
        with self.assertRaises(yh.HarnessError):
            yh.RunRecord("r", "1" * 64, "2" * 64, "3" * 64, b.digest(), {})

    def test_unknown_measurement_kind_fails_closed(self) -> None:
        b = self._budget()
        with self.assertRaises(yh.HarnessError):
            yh.RunRecord(
                "r", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
                measurements={"bogus": 1.0},
            )

    def test_equal_budget_enforced(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        other = yh.BudgetSpec(params=2000, flops_per_step=5000, steps=10, seed=7)
        r2 = self._run("r2", 0.6, other)
        check = yh.check_equal_budget([r1, r2], b)
        self.assertFalse(check["all_equal_budget"])
        self.assertEqual(check["refused_runs"], ["r2"])
        check_ok = yh.check_equal_budget([r1, self._run("r1b", 0.55, b)], b)
        self.assertTrue(check_ok["all_equal_budget"])

    def test_compare_refuses_budget_mismatch(self) -> None:
        b = self._budget()
        other = yh.BudgetSpec(params=999, flops_per_step=5000, steps=10, seed=7)
        r1 = self._run("r1", 0.5, b)
        r2 = self._run("r2", 0.6, other)
        res = yh.compare_metric([r1, r2], b, "accuracy")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "BUDGET_MISMATCH")

    def test_compare_refuses_missing_evidence(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b, with_evidence=False)
        r2 = self._run("r2", 0.6, b)
        res = yh.compare_metric([r1, r2], b, "accuracy")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "MISSING_EVIDENCE")

    def test_compare_refuses_absent_metric(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        res = yh.compare_metric([r1], b, "nonexistent")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "METRIC_ABSENT")

    def test_compare_measured_honest_no_superiority_claim(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        r2 = self._run("r2", 0.6, b)
        res = yh.compare_metric([r1, r2], b, "accuracy")
        self.assertEqual(res["verdict"], "MEASURED")
        self.assertEqual(res["best_run"], "r2")
        self.assertAlmostEqual(res["deltas_vs_first"][1], 0.1, places=12)
        self.assertIsNone(res["superiority_claim"])
        self.assertEqual(len(res["run_digests"]), 2)

    def test_claim_refused_without_measurement(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        res = yh.claim([r1], b, "latency", "2x faster")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "MEASUREMENT_ABSENT")

    def test_claim_refuses_empty_runs(self) -> None:
        # F5 regression: an empty run set must never ADMIT a claim.
        b = self._budget()
        res = yh.claim([], b, "latency", "2x faster")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "NO_RUNS")

    def test_claim_refuses_missing_evidence(self) -> None:
        # F5 regression: measurements without admitted evidence are refused.
        b = self._budget()
        r1 = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=[], measurements={"latency": 0.1},
        )
        res = yh.claim([r1], b, "latency", "measured")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "MISSING_EVIDENCE")

    def test_claim_refuses_unknown_baseline(self) -> None:
        b = self._budget()
        r1 = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=["4" * 64], measurements={"latency": 0.123},
        )
        res = yh.claim([r1], b, "latency", "faster than baseline", baseline_run_id="ghost")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "UNKNOWN_BASELINE")

    def test_measurements_bind_run_digest(self) -> None:
        # F4 regression: two runs identical except measurements must not
        # share a digest.
        b = self._budget()
        r1 = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=["4" * 64], measurements={"latency": 0.123},
        )
        r2 = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=["4" * 64], measurements={"latency": 0.456},
        )
        self.assertNotEqual(r1.digest(), r2.digest())

    def test_claim_admitted_with_measurement(self) -> None:
        b = self._budget()
        r1 = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=["4" * 64], measurements={"latency": 0.123},
        )
        res = yh.claim([r1], b, "latency", "measured end-to-end")
        self.assertEqual(res["verdict"], "ADMITTED")
        self.assertTrue(_hex64(res["body_digest"]))

    def test_unknown_claim_kind_fails_closed(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        with self.assertRaises(yh.HarnessError):
            yh.claim([r1], b, "vibes", "feels faster")

    def test_harness_chain_verifies_and_tamper_breaks(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        r2 = self._run("r2", 0.6, b)
        r1m = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=["4" * 64], measurements={"quality": 0.9},
        )
        rec1 = {"compare": yh.compare_metric([r1, r2], b, "accuracy")}
        rec2 = {"claim": yh.claim([r1m], b, "quality", "noninferior")}
        chain = yh.harness_receipt([rec1, rec2])
        self.assertTrue(yh.verify_harness_chain(chain["receipts"], chain["chain_head"]))
        bad = [dict(r) for r in chain["receipts"]]
        bad[0]["record"] = {"compare": {"verdict": "FAKE"}}
        self.assertFalse(yh.verify_harness_chain(bad, chain["chain_head"]))

    def test_harness_chain_empty_and_truncation_refused(self) -> None:
        # F10 regression: empty chains never verify; truncation fails against
        # the trusted terminal head.
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        r2 = self._run("r2", 0.6, b)
        rec1 = {"compare": yh.compare_metric([r1, r2], b, "accuracy")}
        chain = yh.harness_receipt([rec1])
        self.assertFalse(yh.verify_harness_chain([], "0" * 64))
        self.assertFalse(yh.verify_harness_chain(chain["receipts"], "e" * 64))
        with self.assertRaises(TypeError):
            yh.verify_harness_chain(chain["receipts"])

    def test_claim_refuses_unequal_budgets(self) -> None:
        # F11 regression: claims over runs that do not match the declared
        # budget exactly are refused.
        b = self._budget()
        other = yh.BudgetSpec(params=4242, flops_per_step=5000, steps=10, seed=7)
        r_ok = yh.RunRecord(
            "r1", "1" * 64, "2" * 64, "3" * 64, b.digest(), {"accuracy": 0.5},
            evidence_digests=["4" * 64], measurements={"latency": 0.1},
        )
        r_bad = yh.RunRecord(
            "r2", "1" * 64, "2" * 64, "3" * 64, other.digest(), {"accuracy": 0.6},
            evidence_digests=["4" * 64], measurements={"latency": 0.2},
        )
        res = yh.claim([r_ok, r_bad], b, "latency", "equal-budget comparison")
        self.assertEqual(res["verdict"], "REFUSED")
        self.assertEqual(res["reason"], "BUDGET_MISMATCH")
        self.assertEqual(res["refused_runs"], ["r2"])

    def test_run_digest_binds_all_inputs(self) -> None:
        b = self._budget()
        r1 = self._run("r1", 0.5, b)
        r2 = self._run("r1", 0.5001, b)
        self.assertNotEqual(r1.digest(), r2.digest())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
