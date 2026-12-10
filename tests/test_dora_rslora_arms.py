"""Tests for the deterministic local-only F7 ablation sweep."""

import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "frontier"))
import f7_ablation_sweep as f7  # noqa: E402


class F7AblationSweepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.receipt = f7.run_f7_ablation_sweep()
        cls.rerun = f7.run_f7_ablation_sweep()

    @staticmethod
    def canonical(value):
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")

    def arms_with(self, index, field, value):
        arms = copy.deepcopy(self.receipt["config"]["arms"])
        arms[index][field] = value
        return arms

    def test_determinism_double_run_digest_and_bytes(self):
        self.assertEqual(self.receipt, self.rerun)
        self.assertEqual(
            self.canonical(self.receipt), self.canonical(self.rerun)
        )
        self.assertEqual(
            self.receipt["receipt_sha256"], self.rerun["receipt_sha256"]
        )
        self.assertEqual(
            self.receipt["receipt_sha256"],
            f7.receipt_digest(self.receipt),
        )

    def test_fail_closed_rejections(self):
        unknown_arm = copy.deepcopy(self.receipt["config"]["arms"])
        unknown_arm[0]["dropout"] = 0.1
        cases = (
            ("negative_seed", {"seed": -1}, "INVALID_SEED"),
            ("boolean_seed", {"seed": True}, "INVALID_SEED"),
            (
                "zero_rank",
                {"arms": self.arms_with(0, "rank", 0)},
                "INVALID_RANK",
            ),
            (
                "boolean_rank",
                {"arms": self.arms_with(0, "rank", True)},
                "INVALID_RANK",
            ),
            (
                "negative_alpha",
                {"arms": self.arms_with(1, "alpha", -1.0)},
                "INVALID_ALPHA",
            ),
            (
                "nan_alpha",
                {"arms": self.arms_with(1, "alpha", float("nan"))},
                "INVALID_ALPHA",
            ),
            (
                "unknown_top_level",
                {"unknown_field": 1},
                "UNKNOWN_CONFIG_FIELD",
            ),
            (
                "unknown_arm_level",
                {"arms": unknown_arm},
                "UNKNOWN_ARM_FIELD",
            ),
            (
                "bad_learning_rate",
                {"learning_rate": 0.0},
                "INVALID_LEARNING_RATE",
            ),
            (
                "bad_threshold",
                {"abstain_threshold": 1.0},
                "INVALID_ABSTAIN_THRESHOLD",
            ),
        )
        for name, config, reason in cases:
            with self.subTest(name=name):
                with self.assertRaises(f7.F7AblationError) as caught:
                    f7.run_f7_ablation_sweep(config)
                self.assertEqual(caught.exception.reason, reason)

    def test_per_arm_delta_log_presence(self):
        arms = self.receipt["arms"]
        baseline = next(
            arm for arm in arms if arm["arm_id"] == "lora_baseline"
        )
        baseline_f1 = baseline["abstain_f1"]
        for arm in arms:
            with self.subTest(arm=arm["arm_id"]):
                self.assertIn("abstain_f1", arm)
                self.assertIn(
                    "delta_abstain_f1_vs_lora_baseline", arm
                )
                self.assertGreaterEqual(arm["abstain_f1"], 0.0)
                self.assertLessEqual(arm["abstain_f1"], 1.0)
                self.assertTrue(arm["merged_evaluation"])
                expected = arm["abstain_f1"] - baseline_f1
                if arm["arm_id"] == "lora_baseline":
                    expected = 0.0
                self.assertEqual(
                    arm["delta_abstain_f1_vs_lora_baseline"], expected
                )

    def test_honesty_fields_and_source_binding(self):
        receipt = self.receipt
        self.assertEqual(receipt["schema_id"], "szl.f7-ablation-sweep/v1")
        self.assertEqual(receipt["observation"], "LOCAL_MEASUREMENT")
        self.assertEqual(
            receipt["integrity"], "SHA256_ONLY_NOT_A_SIGNATURE"
        )
        self.assertEqual(receipt["promotion"], "HOLD")
        self.assertIsNone(receipt["winner"])
        self.assertIsNone(receipt["speedup_claim"])
        self.assertIsNone(receipt["energy"])
        self.assertIsNone(receipt["flagship_checkpoint"])
        self.assertIsNone(receipt["production_claim"])
        self.assertTrue(receipt["synthetic_data"])
        self.assertTrue(receipt["local_only"])
        self.assertFalse(receipt["gpu_used"])
        self.assertFalse(receipt["network_access"])
        self.assertEqual(receipt["hub_calls"], 0)
        self.assertEqual(receipt["evaluation"]["mode"], "MERGED")
        self.assertFalse(receipt["evaluation"]["unmerged_evaluation"])
        expected_source = hashlib.sha256(
            Path(f7.__file__).read_bytes()
        ).hexdigest()
        self.assertEqual(
            receipt["source_binding"]["sha256"], expected_source
        )

    def test_digest_covers_every_field_and_nested_measurements(self):
        original = self.receipt["receipt_sha256"]
        for field in self.receipt:
            if field == "receipt_sha256":
                continue
            with self.subTest(field=field):
                changed = copy.deepcopy(self.receipt)
                changed[field] = {"digest_coverage_flip": field}
                self.assertNotEqual(f7.receipt_digest(changed), original)

        changed_arm = copy.deepcopy(self.receipt)
        changed_arm["arms"][1]["abstain_f1"] = "flipped"
        self.assertNotEqual(f7.receipt_digest(changed_arm), original)

        changed_task = copy.deepcopy(self.receipt)
        changed_task["task"]["train_examples"] += 1
        self.assertNotEqual(f7.receipt_digest(changed_task), original)

    def test_arm_completeness_and_rank_null_logging(self):
        arms = {arm["arm_id"]: arm for arm in self.receipt["arms"]}
        expected = {
            "lora_baseline": ("lora", 64),
            "rslora_r64": ("rslora", 64),
            "dora_r64": ("dora", 64),
            "lora_r256_rank_inflation": ("lora", 256),
        }
        self.assertEqual(set(arms), set(expected))
        for arm_id, (adapter, rank) in expected.items():
            self.assertEqual(arms[arm_id]["adapter"], adapter)
            self.assertEqual(arms[arm_id]["rank"], rank)
            self.assertEqual(arms[arm_id]["alpha"], 16.0)

        rank_result = self.receipt["rank_inflation_observation"]
        self.assertIsNotNone(rank_result)
        self.assertEqual(rank_result["reference_rank"], 64)
        self.assertEqual(rank_result["inflated_rank"], 256)
        self.assertEqual(
            rank_result["delta_abstain_f1"],
            arms["lora_r256_rank_inflation"][
                "delta_abstain_f1_vs_lora_baseline"
            ],
        )


if __name__ == "__main__":
    unittest.main()
