# SPDX-License-Identifier: Apache-2.0
"""Exercise the offline experiment and its evidence checks on CPU."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from szl_khipu.train import receipt_agent as agent

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmarks/receipt_agent_stress.py"
spec = importlib.util.spec_from_file_location("receipt_agent_stress", SCRIPT)
stress = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stress)


class StressTests(unittest.TestCase):
    def test_grid_reaches_both_sides_of_each_boundary_and_all_flag_combinations(self):
        grid = stress.boundary()
        self.assertEqual(grid.shape, (6400, 24))
        self.assertEqual(len(np.unique(grid[:, stress.FLAGS], axis=0)), 256)
        for index, threshold in ((0, 0.5), (13, 0.9)):
            self.assertEqual(set(grid[:, index]), {0, 1, threshold, np.nextafter(threshold, 0),
                                                   np.nextafter(threshold, 1)})
        stress.require_disjoint(grid)

    def test_overlap_detection_includes_signed_zero(self):
        a = np.zeros((1, agent.FEATURE_DIM))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            stress.require_disjoint(a, -a)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            stress.require_disjoint(np.vstack((a, a)))

    def test_false_allows_and_rule_overrides_are_distinct(self):
        rows, _ = agent.synth_features(16, 8)
        w = agent.init_weights(0)
        for tensor in w.values():
            tensor.fill(0)
        w["b3"][0] = 1
        got = stress.score(w, rows)
        self.assertEqual((got["correct"], got["non_allow"], got["false_allow"]), (4, 12, 12))
        self.assertEqual(got["kernel_preserved"], 16)
        with patch.object(agent, "decide", return_value={"decision": "INVALID"}):
            with self.assertRaisesRegex(ValueError, "kernel decision changed"):
                stress.score(w, rows)

    @staticmethod
    def recount(weights, x):
        # Reconstruct the precedence independently of decide, rule_check and
        # score. This cross-checks the four published label indices as well.
        deny = ((x[:, 8] > .5) | (x[:, 4] <= .5) | (x[:, 3] <= .5) |
                (x[:, 9] <= .5) | (x[:, 1] > .5) | (x[:, 0] < .5))
        escalate = (x[:, 2] <= .5) | (x[:, 5] <= .5)
        warn = (x[:, 7] <= .5) | (x[:, 13] < .9)
        truth = np.select([deny, escalate, warn], [2, 3, 1], default=0)
        # Count from raw network outputs in a single batch, without using
        # the per-case decision wrapper or its agreement flag.
        probabilities = agent.forward_batch(weights, x)["p"]
        if not np.isfinite(probabilities).all():
            raise ValueError("invalid probabilities in independent recount")
        prediction = np.argmax(probabilities, axis=1)
        return np.bincount(4 * truth + prediction, minlength=16).reshape(4, 4)

    def test_real_fit_and_checkpoint_round_trip(self):
        with tempfile.TemporaryDirectory() as base:
            out = Path(base) / "fresh experiment"
            cmd = [sys.executable, "-B", str(SCRIPT), "--out", str(out)]
            raw = subprocess.check_output(cmd, cwd=base, text=True, timeout=90)
            report = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
            self.assertEqual(json.loads(raw), report)
            archive = out / "experimental_candidate.npz"
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), report["candidate_npz_sha256"])
            weights = agent.load_npz(str(archive))
            self.assertEqual(stress.weights_digest(weights), report["candidate_parameters_sha256"])
            self.assertFalse(report["promotion_authorized"])
            self.assertTrue(report["synthetic_only"])
            self.assertEqual(set(report["results"]), {"reference", "candidate"})
            checkpoints = {"candidate": weights,
                           "reference": agent.load_npz(str(ROOT / "artifacts/receipt_agent.npz"))}
            suites = {"generator": agent.synth_features(2048, 201)[0],
                      "mixed": stress.mixed(202, 4096), "boundary": stress.boundary()}
            for name, model in report["results"].items():
                for suite, n in (("generator", 2048), ("mixed", 4096), ("boundary", 6400)):
                    s = model[suite]
                    m = np.array(s["matrix"])
                    self.assertEqual(m.shape, (4, 4))
                    independent = self.recount(checkpoints[name], suites[suite])
                    np.testing.assert_array_equal(m, independent)
                    if suite == "boundary":
                        np.testing.assert_array_equal(m.sum(axis=1), [9, 21, 6280, 90])
                    self.assertTrue((m.sum(axis=1) > 0).all())
                    self.assertEqual(m.sum(), n)
                    self.assertEqual(s["kernel_preserved"], n)
                    self.assertEqual(s["correct"], m.trace())
                    self.assertEqual(s["false_allow"], m[1:, 0].sum())
            # Record the comparison with the exact CI revision for reproducibility.
            print("NANO_STRESS_REPORT=" + raw.strip(), flush=True)
            self.assertNotEqual(subprocess.run(cmd, cwd=base, capture_output=True,
                                               timeout=10).returncode, 0)
            self.assertEqual(json.loads((out / "comparison.json").read_bytes()), report)
