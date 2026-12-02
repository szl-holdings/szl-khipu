# SPDX-License-Identifier: Apache-2.0
"""Kit byte identity must never grant training or provider authority."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.okr_structure_sft import verify_training_kit as kit


class TrainingKitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "kit").mkdir()
        self.pins = {}
        for name in kit.PINS:
            data = ("fixture:" + name).encode()
            (self.root / "kit" / name).write_bytes(data)
            self.pins[name] = hashlib.sha256(data).hexdigest()
        self.patch = patch.object(kit, "PINS", self.pins)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_match_is_not_admission(self):
        result = kit.verify(self.root)
        self.assertTrue(result["all_pinned_bytes_match"])
        self.assertEqual(result["status"], "HOLD")
        self.assertIs(result["training_authorized"], False)
        self.assertIs(result["provider_writes_authorized"], False)
        self.assertEqual(result["trainer_source_authority"], "UNVERIFIED")

    def test_mutated(self):
        (self.root / "kit" / "job.sh").write_bytes(b"changed")
        result = kit.verify(self.root)
        self.assertFalse(result["all_pinned_bytes_match"])
        self.assertEqual(result["file_states"]["job.sh"], "DIGEST_MISMATCH")

    def test_missing(self):
        (self.root / "kit" / "job.sh").unlink()
        self.assertEqual(kit.verify(self.root)["file_states"]["job.sh"], "UNAVAILABLE")

    def test_oversize(self):
        (self.root / "kit" / "job.sh").write_bytes(b"x" * (kit.MAX_BYTES + 1))
        self.assertEqual(kit.verify(self.root)["file_states"]["job.sh"], "BYTE_BUDGET")

    def test_nonregular(self):
        path = self.root / "kit" / "job.sh"
        path.unlink()
        path.mkdir()
        self.assertEqual(kit.verify(self.root)["file_states"]["job.sh"], "NOT_REGULAR")

    def test_symlink(self):
        path = self.root / "kit" / "job.sh"
        target = self.root / "target"
        target.write_bytes(path.read_bytes())
        path.unlink()
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest("symlinks unavailable on this platform")
        self.assertEqual(kit.verify(self.root)["file_states"]["job.sh"], "NOT_REGULAR")

    def test_linked_parent(self):
        real = self.root / "real"
        (self.root / "kit").rename(real)
        try:
            (self.root / "kit").symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks unavailable on this platform")
        result = kit.verify(self.root)
        self.assertFalse(result["all_pinned_bytes_match"])
        self.assertEqual(set(result["file_states"].values()), {"ROOT_UNAVAILABLE"})

    def test_cli_nonzero_on_mismatch(self):
        result = subprocess.run(
            [sys.executable, "-I", str(Path(kit.__file__).resolve()), str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIs(json.loads(result.stdout)["training_authorized"], False)


if __name__ == "__main__":
    unittest.main()
