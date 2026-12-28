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
            for model in report["results"].values():
                for suite, n in (("generator", 2048), ("mixed", 4096), ("boundary", 6400)):
                    s = model[suite]
                    m = np.array(s["matrix"])
                    self.assertEqual(m.shape, (4, 4))
                    self.assertTrue((m.sum(axis=1) > 0).all())
                    self.assertEqual(m.sum(), n)
                    self.assertEqual(s["kernel_preserved"], n)
                    self.assertEqual(s["correct"], m.trace())
                    self.assertEqual(s["false_allow"], m[1:, 0].sum())
            self.assertEqual(stress.score(weights, stress.boundary()),
                             report["results"]["candidate"]["boundary"])
            # Record the comparison with the exact CI revision for reproducibility.
            print("NANO_STRESS_REPORT=" + raw.strip(), flush=True)
            self.assertNotEqual(subprocess.run(cmd, cwd=base, capture_output=True,
                                               timeout=10).returncode, 0)
            self.assertEqual(json.loads((out / "comparison.json").read_bytes()), report)
