# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Training receipts say nothing they cannot back; verify() binds position and, on request, the end."""

from __future__ import annotations

import json
import os
import stat
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from szl_khipu.chain import (
    ZERO,
    UnifiedReceiptChain,
    receipt_digest,
    sha256_hex,
    verify_receipt,
    write_training_receipt,
)


def _chain(n: int = 4) -> UnifiedReceiptChain:
    c = UnifiedReceiptChain()
    for i in range(n):
        c.emit("k", "op", {"i": i})
    return c


def _reseal(c: UnifiedReceiptChain, seqs: list) -> None:
    """Rewrite seq and recompute every link and digest, as an editor of the chain could."""
    prev = ZERO
    for rec, seq in zip(c._receipts, seqs, strict=True):
        rec.seq = seq
        rec.prev = prev
        rec.digest = receipt_digest(rec)
        prev = rec.digest


class TrainingReceiptTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "r.json"

    def assertRefused(self, payload: dict) -> None:
        with self.assertRaises((ValueError, TypeError)):
            write_training_receipt(str(self.path), payload)
        self.assertEqual(list(self.dir.iterdir()), [], "a refused receipt left a file behind")

    def test_refuses_what_is_not_json(self) -> None:
        for payload in (
            {"loss": float("nan")},
            {"loss": float("inf")},
            {"loss": np.float64("-inf")},
            {"metrics": {"loss": [0.1, float("nan")]}},
            {1: "a"},
            {"metrics": {True: "a"}},
            {"x": object()},
        ):
            with self.subTest(payload=repr(payload)):
                self.assertRefused(payload)

    def test_proven_trust_is_exactly_false(self) -> None:
        for value in (True, 1, 1.0, "true", "false", 0, None, "", [], np.bool_(True)):
            with self.subTest(value=repr(value)):
                self.assertRefused({"proven_trust": value})

    def test_refuses_contradictory_energy(self) -> None:
        for payload in (
            {"energy_j": 12.5},
            {"energy_j": 0},
            {"energy_j": False},
            {"energy_j": 12.5, "energy_status": "MEASURED"},
            {"energy_status": "MEASURED"},
            {"energy_status": "LIVE"},
            {"energy_status": None},
            {"energy_status": True},
            {"honesty": "MEASURED"},
            {"honesty": " measured "},
            {"honesty": "MEASURED", "energy_j": None, "energy_status": "UNAVAILABLE"},
            {"honesty": {"loss": "MEASURED", "energy_j": "MEASURED"}},
        ):
            with self.subTest(payload=payload):
                self.assertRefused(payload)

    def test_keeps_values_that_do_not_contradict(self) -> None:
        for payload in (
            {},
            {"loss": None},
            {"loss": 0.25, "honesty": "REPORTED"},
            {"honesty": "UNAVAILABLE"},
            {"honesty": "SYNTHETIC - fixture run"},
            {"honesty": {"loss": "MEASURED", "energy_j": "UNAVAILABLE"}},
            {"energy_status": "UNKNOWN"},
            {"proven_trust": False, "energy_j": None, "energy_status": "UNAVAILABLE"},
        ):
            with self.subTest(payload=payload):
                digest = write_training_receipt(str(self.path), payload)
                text = self.path.read_text(encoding="utf-8")
                self.assertEqual(digest, sha256_hex(text))
                data = json.loads(text, parse_constant=self.fail)
                self.assertEqual({k: data[k] for k in payload}, payload)
                self.assertIs(data["proven_trust"], False)
                self.assertIsNone(data["energy_j"])

    def test_committed_receipt_round_trips_byte_for_byte(self) -> None:
        committed = (ROOT / "artifacts" / "TRAINING_RECEIPT.json").read_text(encoding="utf-8")
        write_training_receipt(str(self.path), json.loads(committed))
        self.assertEqual(self.path.read_text(encoding="utf-8").strip(), committed.strip())

    def test_interrupted_write_keeps_the_previous_receipt(self) -> None:
        write_training_receipt(str(self.path), {"steps": 1})
        before = self.path.read_bytes()
        # The disk fills, or the process dies, before the new bytes are complete.
        for name in ("fsync", "replace"):
            with self.subTest(fails_at=name), mock.patch.object(os, name, side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    write_training_receipt(str(self.path), {"steps": 2})
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual([p.name for p in self.dir.iterdir()], ["r.json"])

    @unittest.skipUnless(os.name == "posix", "POSIX modes and symlinks")
    def test_replacing_keeps_file_mode_and_symlink(self) -> None:
        write_training_receipt(str(self.path), {"steps": 1})
        plain = self.dir / "plain"
        plain.write_text("x")
        self.assertEqual(self.path.stat().st_mode, plain.stat().st_mode)
        self.path.chmod(0o600)
        link = self.dir / "latest.json"
        link.symlink_to("r.json")
        write_training_receipt(str(link), {"steps": 2})
        self.assertTrue(link.is_symlink())
        self.assertEqual(json.loads(self.path.read_text())["steps"], 2)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)


class ChainPositionTests(unittest.TestCase):
    def test_seq_must_be_the_integer_position(self) -> None:
        for seqs, at in (
            ([0, 1, 1, 2], 2),
            ([0, 5, 3, -1], 1),
            ([1, 2, 3, 4], 0),
            ([False, 1, 2, 3], 0),
            ([0, True, 2, 3], 1),
            ([0, 1, 2.0, 3], 2),
            ([0, 1, 2, "3"], 3),
        ):
            with self.subTest(seqs=seqs):
                c = _chain()
                _reseal(c, seqs)
                self.assertEqual(c.verify(), (False, 4, at))

    def test_resealing_the_true_positions_still_verifies(self) -> None:
        c = _chain()
        _reseal(c, [0, 1, 2, 3])
        self.assertEqual(c.verify(), (True, 4, -1))

    def test_dropped_tail_needs_an_expectation(self) -> None:
        c = _chain()
        head = c.head
        self.assertEqual(c.verify(expected_head=head, expected_depth=4), (True, 4, -1))
        del c._receipts[2:]
        # Nothing inside the shortened chain is wrong.
        self.assertEqual(c.verify(), (True, 2, -1))
        self.assertEqual(c.verify(expected_depth=4), (False, 2, 2))
        self.assertEqual(c.verify(expected_head=head), (False, 2, 1))
        self.assertEqual(c.verify(expected_head=head, expected_depth=4), (False, 2, 2))
        self.assertEqual(c.verify(expected_head=c.head, expected_depth=2), (True, 2, -1))

    def test_extra_and_rewritten_receipts_miss_the_expectation(self) -> None:
        c = _chain()
        self.assertEqual(c.verify(expected_depth=3), (False, 4, 3))
        head = c.head
        c._receipts[1].payload["i"] = 99
        _reseal(c, [0, 1, 2, 3])
        self.assertEqual(c.verify(), (True, 4, -1))
        self.assertEqual(c.verify(expected_head=head, expected_depth=4), (False, 4, 3))

    def test_empty_chain_expectations(self) -> None:
        c = UnifiedReceiptChain()
        self.assertEqual(c.verify(expected_head=ZERO, expected_depth=0), (True, 0, -1))
        self.assertEqual(c.verify(expected_head="a" * 64), (False, 0, 0))
        self.assertEqual(c.verify(expected_depth=1), (False, 0, 0))

    def test_a_break_inside_the_chain_is_reported_first(self) -> None:
        c = _chain()
        c._receipts[1].payload["i"] = 99
        self.assertEqual(c.verify(expected_depth=9), (False, 4, 1))

    def test_malformed_expected_depth_is_not_a_pass(self) -> None:
        c = _chain(1)
        for depth in (True, 1.0, "1", -1):
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                c.verify(expected_depth=depth)

    def test_verify_receipt_forwards_the_expectation(self) -> None:
        c = _chain()
        self.assertEqual(verify_receipt(c), {"ok": True, "depth": 4, "break_index": -1})
        self.assertEqual(
            verify_receipt(c, expected_head=c.head, expected_depth=5),
            {"ok": False, "depth": 4, "break_index": 4},
        )


if __name__ == "__main__":
    unittest.main()
