# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Deterministic tests for the constrained TinyKhipu decoder."""

from itertools import permutations
from pathlib import Path
import unittest

import numpy as np

from szl_khipu.train import tiny_khipu as tk


class GroundedForwardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.w = tk.init_weights(seed=1)
        self.w["W"].fill(0)
        self.w["b"][:] = [0, 100]
        self.w["Wc"].fill(0)

    def test_reference_archive_on_paired_lookups(self):
        # Construct the answer directly, independently of the tokenizer or curriculum.
        path = Path(__file__).resolve().parents[1] / "artifacts" / "tiny_khipu.npz"
        with np.load(path, allow_pickle=False) as archive:
            weights = dict(archive)
        formulas = "F1 F4 F7 F11 F12 F18 F19 F22".split()
        checked = 0
        for requested, other in permutations(formulas, 2):
            for a, b in (("node", "spare"), ("spare", "node")):
                decoy = {"id": "other", "note": f"{other} {a}"}
                for suffix, expected in (("", ["target"]), ("0", [])):
                    candidate = {"id": "target", "note": f"{requested}{suffix} {b}"}
                    for handles in ([decoy, candidate], [candidate, decoy]):
                        ex = {"query": f"resolve {requested} handle", "handles": handles}
                        with self.subTest(example=ex):
                            out = tk.grounded_forward(weights, ex)
                            self.assertEqual(out["decision"], tk.NAVIGATE if expected else tk.ABSTAIN)
                            self.assertEqual(out["cited"], expected)
                        checked += 1
        self.assertEqual(checked, 448)

    def test_whole_formula_tracks_note_across_positions_without_gold(self):
        for token in tk.FORMULA_TOKS[:8]:
            for position in range(3):
                with self.subTest(token=token, position=position):
                    handles = [
                        {"id": "prefix", "note": token + "0"},
                        {"id": "embedded", "note": "x" + token},
                    ]
                    handles.insert(position, {"id": "match", "note": f"({token})"})
                    query = f"Resolve {token.lower()}, again {token}!"
                    ex = {"query": query, "handles": handles}
                    for labels in ({}, {"decision": tk.ABSTAIN, "cite": []}):
                        out = tk.grounded_forward(self.w, {**ex, **labels})
                        self.assertEqual(out["decision"], tk.NAVIGATE)
                        self.assertEqual(out["cited"], ["match"])

    def test_unresolved_or_ambiguous_query_vetoes_raw_navigation(self):
        handles = [{"id": "F1", "note": "F11 F4 F99"}]
        for query in ("", "LAMBDA", "F1", "F99", "F11 F4", "F11/F99", "xF11", "F4_x"):
            with self.subTest(query=query):
                ex = dict(query=query, handles=handles, decision=tk.NAVIGATE, cite=[0])
                out = tk.grounded_forward(self.w, ex)
                self.assertIs(type(out["raw_decision"]), int)
                self.assertEqual(out["raw_decision"], tk.NAVIGATE)
                self.assertEqual((out["decision"], out["cited"]), (tk.ABSTAIN, []))

    def test_no_handles_abstains(self):
        out = tk.grounded_forward(self.w, {"query": "F4", "handles": []})
        self.assertEqual((out["decision"], out["cited"]), (tk.ABSTAIN, []))

    def test_matching_note_cannot_override_raw_abstention(self):
        self.w["b"][:] = [100, 0]
        ex = {"query": "F4", "handles": [{"id": "known", "note": "F4"}]}
        out = tk.grounded_forward(self.w, ex)
        self.assertEqual(out["raw_decision"], tk.ABSTAIN)
        self.assertEqual((out["decision"], out["cited"]), (tk.ABSTAIN, []))

    def test_best_matching_score_wins_and_legacy_forward_is_unchanged(self):
        self.w["E"].fill(0)
        self.w["Wc"][0] = 1
        self.w["E"][tk.tok_id("F7"), 0] = 5
        self.w["E"][tk.tok_id("MEASURED"), 0] = 4
        ex = {
            "query": "F4",
            "decision": tk.NAVIGATE,
            "cite": [1],  # A training label must not displace the better match.
            "handles": [
                {"id": "decoy", "note": "F7"},
                {"id": "first", "note": "F4"},
                {"id": "second", "note": "F4 MEASURED"},
            ],
        }
        out = tk.grounded_forward(self.w, ex)
        raw = tk.forward(self.w, ex)
        self.assertNotIn("raw_decision", raw)
        self.assertEqual(raw["cited"], ["decoy"])
        np.testing.assert_array_equal(raw["cites"], [5, 0, 2])
        np.testing.assert_array_equal(out["cites"], raw["cites"])
        np.testing.assert_array_equal(out["p"], raw["p"])
        self.assertEqual(out["hallucinated"], 0)
        self.assertEqual((out["decision"], out["cited"]), (tk.NAVIGATE, ["second"]))
