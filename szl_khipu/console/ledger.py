# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Append-only, hash-chained record of every frozen rule and every result.

Each entry is also tied into a small khipu. One group of cords carries its digest and, for a result,
another carries its counts: found and not found, or right, wrong and blank. Each group's top cord must
equal its sum. okr_khipu, the engine that reads the museum khipus, reads these too. The knots are a
view a person can add up by hand. They are tied from the entry itself, so they cannot show that the
entry is right; the hash chain is what catches an edit.
Unsigned: a digest shows that a record changed, not who wrote it. Tamper-evident, not tamper-proof.

Top cords that equal the sum of pendant cords were first described by L. Leland Locke (1912).
Most historical khipus do not work this way.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows. A second writer is still caught before each write.
    fcntl = None

from szl_khipu import okr_khipu as okr
from szl_khipu.chain import ZERO, canon_strict, sha256_hex

SCHEMA = "szl.khipu_console_ledger/v1"
KINDS = ("freeze", "look", "show", "blind", "ask", "suggest")
FIELDS = ("schema", "seq", "prev", "utc", "kind", "body", "sha256")
MAX_LINE = 1_000_000


class LedgerHold(RuntimeError):
    """The stored record does not verify, or cannot take an entry. Nothing is written until a person looks."""


def digest(entry: dict) -> str:
    return sha256_hex(canon_strict({k: entry[k] for k in FIELDS if k != "sha256"}))


def _knots(value: int) -> list[dict]:
    """Inka base-ten knots: singles for tens and up; a figure-eight for 1 and a long knot for 2-9 in the units."""
    if not 0 <= value <= 9_999_999:
        raise LedgerHold("a receipt cord holds 0 to 9,999,999")
    knots, digits = [], str(value)
    for place, digit in zip(range(len(digits) - 1, -1, -1), map(int, digits)):
        if place:
            knots += [{"type": "S", "value": 10 ** place, "turns": None}] * digit
        elif digit:
            knots.append({"type": "E" if digit == 1 else "L", "value": digit, "turns": digit if digit > 1 else None})
    return [dict(k, pos=float(i), cl_ord=1) for i, k in enumerate(knots)]


def _groups(entry: dict) -> list[tuple[str, list[tuple[str, int]]]]:
    """Groups of cords whose total means something: (what the top cord says, [(cord, number), ...])."""
    body, kind, groups = entry["body"], entry["kind"], []
    if kind == "look":
        r = body["result"]
        groups.append(("places tested", [("found", r["observed"]), ("not found", r["places"] - r["observed"])]))
    elif kind == "blind":
        scored = [s[side] for s in body["seats"] if s["state"] == "answered" for side in ("real", "twin")]
        groups.append(("answers scored", [(name, sum(row[key] for row in scored))
                                          for name, key in (("right", "exact"), ("wrong", "wrong"), ("left blank", "blank"))]))
    groups.append(("digest total", [(f"digest {i + 1}", int(entry["sha256"][4 * i:4 * i + 4], 16) % 10_000) for i in range(4)]))
    return groups


def knot_receipt(entry: dict) -> dict:
    """The entry as a khipu record that okr_khipu can read."""
    cords, labels = [], {}
    for group, (total, items) in enumerate(_groups(entry), 1):
        for name, value in items + [(total, sum(v for _, v in items))]:
            top, n = name == total, len(cords) + 1
            cords.append({"id": n, "parent": 0, "parent_kind": "primary", "level": 1, "attach": "U" if top else "V",
                          "cluster": 10 * group + top, "cluster_ord": 1, "ordinal": n, "attach_pos": float(n),
                          "length": 30.0, "term": "K", "group_class": "T" if top else "", "color": "W", "knots": _knots(value)})
            labels[n] = name
    return {"id": entry["seq"] + 1, "okr_num": f"receipt {entry['seq']}", "primaries": [{"id": 0, "length": 30.0}],
            "cords": cords, "labels": labels}


def check_knots(khipu: dict) -> bool:
    """True when each top cord equals the sum of the group before it, read back from the knots."""
    running, tops = 0, 0
    for cord in khipu["cords"]:
        value = okr.cord_value(cord)["value"]
        if okr.cord_role(cord) == "top":
            if value != running:
                return False
            running, tops = 0, tops + 1
        else:
            running += value
    okr.find_relations(khipu)  # the engine must accept the record as a well-formed khipu
    return tops > 0 and running == 0


def verify_entries(entries) -> dict:
    """Recompute the chain. Names the first entry that does not follow from the one before it."""
    prev, count = ZERO, 0
    for i, entry in enumerate(entries):
        why = None
        if not isinstance(entry, dict) or set(entry) != set(FIELDS):
            why = "fields are missing or extra"
        elif entry["schema"] != SCHEMA or entry["kind"] not in KINDS or not isinstance(entry["body"], dict):
            why = "not a ledger entry"
        elif entry["seq"] != i:
            why = f"expected entry {i}, found {entry['seq']}"
        elif entry["prev"] != prev:
            why = "does not follow the entry before it"
        else:
            try:
                if digest(entry) != entry["sha256"]:
                    why = "contents do not match the digest"
                elif not check_knots(knot_receipt(entry)):
                    why = "knots do not add up"
            except (KeyError, TypeError, ValueError, LedgerHold):
                why = "contents cannot be checked"
        if why:
            return {"ok": False, "entries": count, "first_bad": i, "why": why, "head": prev}
        prev, count = entry["sha256"], count + 1
    return {"ok": True, "entries": count, "first_bad": None, "why": None, "head": prev}


def _stamp(stat) -> tuple[int, ...]:
    """Differs after any change to the file, even one that puts the old size and date back."""
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def claim(folder: Path):
    """Keep the folder for this process. The system lets go when the process ends, however it ends."""
    if fcntl is None:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    handle = open(folder / "ledger.lock", "a")  # noqa: SIM115 - held open on purpose
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise LedgerHold(f"another console is already using {folder}") from None
    return handle


class Ledger:
    """One JSONL file, one writer process. Verified in full when opened."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._entries = self._load()
        self._stamp = _stamp(os.stat(self.path)) if self.path.exists() else None
        state = verify_entries(self._entries)
        if not state["ok"]:
            raise LedgerHold(f"{self.path.name}: entry {state['first_bad']} {state['why']}")

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        entries = []
        raw = self.path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            raise LedgerHold(f"{self.path.name}: the last line is cut short")
        for n, line in enumerate(raw.split(b"\n")[:-1], 1):
            try:
                entry = json.loads(line)
                same = canon_strict(entry).encode() == line
            except (TypeError, ValueError, RecursionError):
                raise LedgerHold(f"{self.path.name}: line {n} is not JSON") from None
            if not same:  # such as a false field written in front of the real one, which a reader would see first
                raise LedgerHold(f"{self.path.name}: line {n} is not written the way this console writes it")
            entries.append(entry)
        return entries

    def append(self, kind: str, body: dict) -> dict:
        if kind not in KINDS:
            raise LedgerHold(f"unknown entry kind {kind!r}")
        with self._lock:
            entry = {"schema": SCHEMA, "seq": len(self._entries),
                     "prev": self._entries[-1]["sha256"] if self._entries else ZERO,
                     "utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind, "body": body}
            entry["sha256"] = digest(entry)
            if not check_knots(knot_receipt(entry)):
                raise LedgerHold("receipt knots do not add up")
            line = (canon_strict(entry) + "\n").encode("ascii")
            if len(line) > MAX_LINE:
                raise LedgerHold("entry is too large")
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                before = os.fstat(fd)
                if _stamp(before) != self._stamp and self._load() != self._entries:
                    raise LedgerHold("the stored record is not the one this server wrote")
                try:
                    if os.write(fd, line) != len(line):
                        raise LedgerHold("the disk did not take the whole entry")
                    os.fsync(fd)
                except (LedgerHold, OSError):
                    os.ftruncate(fd, before.st_size)  # half an entry would make the whole record unreadable
                    raise
                self._stamp = _stamp(os.fstat(fd))
            finally:
                os.close(fd)
            # Memory follows the disk, never the other way round.
            self._entries.append(json.loads(line))
            return self._entries[-1]

    def entries(self) -> list[dict]:
        with self._lock:
            return list(self._entries)

    def head(self) -> str:
        entries = self.entries()
        return entries[-1]["sha256"] if entries else ZERO

    def get(self, sha256: str) -> dict | None:
        return next((e for e in self.entries() if e["sha256"] == sha256), None)

    def verify(self) -> dict:
        """Re-read the file, so an edit made behind this process is caught too."""
        with self._lock:
            try:
                stored = self._load()
            except LedgerHold as exc:
                return {"ok": False, "entries": 0, "first_bad": None, "why": str(exc), "head": None}
            state = verify_entries(stored)
            if state["ok"] and stored != self._entries:
                return dict(state, ok=False, why="the file differs from what this server wrote")
            return state
