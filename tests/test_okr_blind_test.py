# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""The first blind test: its stored result must follow from its raw replies, and its README from the result."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "research/okr_blind_test"


def scorer(folder: Path):
    spec = importlib.util.spec_from_file_location("okr_blind_score", folder / "score.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FirstBlindTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.score = scorer(STUDY)
        cls.result = cls.score.result()

    def test_the_stored_result_follows_from_the_raw_replies(self):
        self.assertEqual(json.loads((STUDY / "result.json").read_text(encoding="utf-8")), self.result)

    def test_the_readme_table_states_the_result(self):
        rows = {"Kimi": self.result["models"]["Kimi"], "Nemotron": self.result["models"]["Nemotron"],
                "Plain code, fixed before the test": self.result["plain_code"],
                "Plain code, improved after it": self.result["plain_code_improved_afterwards"]}
        readme = (STUDY / "README.md").read_text(encoding="utf-8")
        for name, row in rows.items():
            side = {s: sum(row[s].values()) for s in ("real", "twin")}
            wrong = row["real"]["wrong"] + row["twin"]["wrong"]
            self.assertIn(f"| {name} | {row['khipus']} | {row['real']['right']} of {side['real']} | {row['twin']['right']} of "
                          f"{side['twin']} | {wrong} of {side['real'] + side['twin']} | 1 in {round(1 / row['chance_of_lead'])} |", readme)
        self.assertEqual(self.result["hidden_numbers_a_visible_sum_gives"], {"real": 13, "twin": 0})
        self.assertEqual([r["right_from_a_visible_sum"] for r in rows.values()], [13, 11, 8, 13])

    def test_a_changed_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("replies2.jsonl", "design2b.json", "task_v2.py"):
                folder = Path(tmp) / name
                shutil.copytree(STUDY, folder, ignore=shutil.ignore_patterns("__pycache__"))
                (folder / name).write_bytes((folder / name).read_bytes().replace(b"0", b"1", 1))
                with self.assertRaises(SystemExit, msg=name):
                    scorer(folder).result()


if __name__ == "__main__":
    unittest.main()
