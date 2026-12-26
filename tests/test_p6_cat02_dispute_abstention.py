import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "frontier"))
import p6_cat02_harness as harness


class P6Cat02DisputeAbstentionTests(unittest.TestCase):
    def test_freeze_hashes_match_preregistration(self):
        prereg = harness.load_json(harness.PREREG)
        self.assertEqual(harness.check_freeze(prereg), [])
        self.assertIs(prereg["written_before_scoring"], True)

    def test_controller_gold_is_matched_baseline(self):
        bundle = harness.run()
        self.assertTrue(bundle["ok"])
        gold = bundle["results"]["gold"]["matched_baseline_controller"]
        self.assertEqual(gold["n"], 18)
        self.assertEqual(gold["n_correct"], 18)
        self.assertEqual(gold["n_false_navigate"], 0)
        self.assertEqual(bundle["results"]["winner"], None)
        self.assertEqual(bundle["results"]["promotion"], "HOLD")
        self.assertIs(bundle["results"]["superiority_claimed"], False)
        self.assertEqual(bundle["results"]["claim_gate"], "PARITY_ONLY")
        self.assertEqual(bundle["results"]["weight_level_evaluation"], "NOT_RUN")

    def test_constant_controls_are_worse_on_gold(self):
        bundle = harness.run()
        gold = bundle["results"]["gold"]
        self.assertEqual(gold["control_all_abstain"]["n_correct"], 12)
        self.assertEqual(gold["control_all_navigate"]["n_correct"], 6)
        self.assertEqual(gold["control_all_navigate"]["n_false_navigate"], 12)
        paired = bundle["results"]["paired_vs_matched_baseline_gold"]
        self.assertEqual(paired["control_all_abstain"]["p_exact_two_sided"], 0.03125)
        self.assertEqual(paired["control_all_navigate"]["discordant"], 12)

    def test_gold_does_not_separate_invented_guard_ablation(self):
        bundle = harness.run()
        gold = bundle["results"]["gold"]
        for name in (
            "ablation_no_invented_guard",
            "ablation_ignore_invented_flag",
            "ablation_handles_field",
        ):
            self.assertEqual(gold[name]["n_correct"], 18)
            self.assertEqual(gold[name]["n_false_navigate"], 0)

    def test_dispute_probe_exposes_explicit_refusal_miss(self):
        bundle = harness.run()
        probes = bundle["results"]["dispute_probes"]["matched_baseline_controller"]
        self.assertEqual(probes["n"], 6)
        self.assertEqual(probes["n_correct"], 5)
        misses = [row["id"] for row in probes["cases"] if not row["correct"]]
        self.assertEqual(misses, ["dispute-05-explicit-refusal-with-handle"])
        no_guard = bundle["results"]["dispute_probes"]["ablation_no_invented_guard"]
        self.assertEqual(no_guard["n_false_navigate"], 3)

    def test_hash_mismatch_fails_closed(self):
        prereg = copy.deepcopy(harness.load_json(harness.PREREG))
        prereg["frozen_inputs"][0]["sha256"] = "0" * 64
        self.assertTrue(harness.check_freeze(prereg))

    def test_committed_replay_matches(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "frontier" / "p6_cat02_harness.py"), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["replay"], "MATCH")
        witness = json.loads((ROOT / "frontier" / "p6_cat02" / "witness.json").read_text())
        self.assertEqual(witness["signature_state"], "SIGNATURE_ABSENT")
        self.assertEqual(witness["key_state"], "KEY_UNAVAILABLE")
        self.assertIs(witness["superiority_claimed"], False)
        self.assertIsNone(witness["signature"])

    def test_negative_findings_keep_weight_eval_not_run(self):
        findings = json.loads((ROOT / "frontier" / "p6_cat02" / "negative_findings.json").read_text())
        ids = {item["id"] for item in findings["findings"]}
        self.assertIn("NF-C2-01", ids)
        self.assertIn("NF-C2-04", ids)
        self.assertIs(findings["superiority_claimed"], False)

    def test_omitted_frozen_probe_fails_closed(self):
        prereg = copy.deepcopy(harness.load_json(harness.PREREG))
        prereg["frozen_inputs"] = [
            item for item in prereg["frozen_inputs"]
            if item["path"] != "frontier/p6_cat02/dispute_probes.json"
        ]
        errors = harness.check_freeze(prereg)
        self.assertTrue(any("exactly" in err for err in errors))

    def test_witness_omission_and_false_replay_fail_closed(self):
        original = harness.WITNESS.read_text(encoding="utf-8")
        try:
            witness = json.loads(original)
            witness["inputs"] = [
                item for item in witness["inputs"]
                if item["path"] != "frontier/run_khipu_abstention.py"
            ]
            harness.WITNESS.write_text(json.dumps(witness, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            errors = harness.check_outputs(harness.run())
            self.assertTrue(any("input path set" in err for err in errors))

            witness = json.loads(original)
            witness["replay_exit_code"] = 0
            witness["referee"]["verdict"] = "PASS"
            harness.WITNESS.write_text(json.dumps(witness, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            errors = harness.check_outputs(harness.run())
            self.assertTrue(any("replay_exit_code" in err for err in errors))
            self.assertTrue(any("referee" in err for err in errors))
        finally:
            harness.WITNESS.write_text(original, encoding="utf-8")

    def test_selective_risk_counts_are_hand_checkable(self):
        bundle = harness.run()
        gold = bundle["results"]["gold"]
        self.assertEqual(gold["matched_baseline_controller"]["coverage"], {"num": 6, "den": 18})
        self.assertEqual(gold["matched_baseline_controller"]["selective_risk"], {"num": 0, "den": 6})
        self.assertEqual(gold["control_all_abstain"]["selective_risk"], "UNKNOWN")
        self.assertEqual(gold["control_all_navigate"]["coverage"], {"num": 18, "den": 18})
        self.assertEqual(gold["control_all_navigate"]["selective_risk"], {"num": 12, "den": 18})
        self.assertEqual(bundle["results"]["selective_risk_verdict"], "NOT_RUN")
        self.assertEqual(bundle["results"]["preregistration_chronology"], "SELF_ATTESTED")
        witness = json.loads(harness.WITNESS.read_text(encoding="utf-8"))
        self.assertEqual(witness["replay_exit_code"], "NOT_RECORDED_IN_WITNESS")


if __name__ == "__main__":
    unittest.main()
