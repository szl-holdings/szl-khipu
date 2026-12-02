# SPDX-License-Identifier: Apache-2.0
"""Bounded offline verification of public kit bytes, not training admission."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
from pathlib import Path

DATASET = "SZLHOLDINGS/khipu-structure-sft-v3"
REVISION = "f90a6d9d5bac23ead623e00f69af161faf85bdb3"
MAX_BYTES = 65536
PINS = {
    "job.sh": "1a09abbeeb4368bd340b2ae8164400aa2d14159d3412c0e43c2ec733dfaf8087",
    "requirements.txt": "40328ab37343982e8ffbf2243b0a8f0266281012506d115482a139336aaa76f9",
    "train_structure_lora.py": "28948a0c4e6cf3792acb949138f337c23fc2655e5f9eebf8036e7ab1a736a0e1",
    "eval_structure.py": "4632b983a9b270692edde34147aed09edceed28fccab1faa6e3eb144a693dfba",
}


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _regular_digest(path: Path) -> str:
    info = path.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("NOT_REGULAR")
    if info.st_size > MAX_BYTES:
        raise ValueError("BYTE_BUDGET")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not os.path.samestat(info, before):
            raise ValueError("FILE_CHANGED")
        raw = stream.read(MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
    if len(raw) > MAX_BYTES:
        raise ValueError("BYTE_BUDGET")
    if (
        len(raw) != before.st_size
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise ValueError("FILE_CHANGED")
    return hashlib.sha256(raw).hexdigest()


def verify(root: Path) -> dict:
    """Inspect an operator-controlled, non-concurrently-mutated snapshot."""
    states = {}
    try:
        for directory in (root, root / "kit"):
            info = directory.lstat()
            if _linked(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError("NOT_DIRECTORY")
    except (OSError, ValueError):
        states = dict.fromkeys(PINS, "ROOT_UNAVAILABLE")
    else:
        for name, expected in PINS.items():
            try:
                states[name] = (
                    "MATCH"
                    if _regular_digest(root / "kit" / name) == expected
                    else "DIGEST_MISMATCH"
                )
            except ValueError as exc:
                states[name] = str(exc)
            except OSError:
                states[name] = "UNAVAILABLE"
    return {
        "schema": "szl.khipu.training-kit-byte-check/v1",
        "dataset": DATASET,
        "dataset_revision": REVISION,
        "file_states": states,
        "all_pinned_bytes_match": bool(states)
        and all(value == "MATCH" for value in states.values()),
        "trainer_source_authority": "UNVERIFIED",
        "dependency_lock_admission": "HOLD",
        "checkpoint_resume_admission": "HOLD",
        "training_authorized": False,
        "provider_writes_authorized": False,
        "status": "HOLD",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="materialized pinned dataset root")
    result = verify(parser.parse_args().snapshot)
    print(json.dumps(result, sort_keys=True))
    return 3 if result["all_pinned_bytes_match"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
