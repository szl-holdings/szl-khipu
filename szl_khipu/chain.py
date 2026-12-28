# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""UnifiedReceiptChain — SHA-256 silhouette of the metal SHA3-256 kernel.

Browser / this package uses SHA-256. Production metal kernels use SHA3-256.
Same receipt shape, different digest alg — labeled, not faked.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import threading
import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np

ZERO: str = "0" * 64

DIGEST_NOTE: str = (
    "This package / browser silhouette uses SHA-256. "
    "Production metal kernels use SHA3-256. "
    "Same receipt shape, different digest alg — labeled, not faked."
)


def canon(obj: Any) -> str:
    """Sorted-key JSON with no spaces. Deterministic across nested dicts."""
    return _canon(obj)


def canon_strict(obj: Any) -> str:
    """canon() for receipts: refuses NaN/inf, non-str keys and unsupported types.

    Lenient canon() maps those onto strings, so distinct payloads would share a digest.
    Supported inputs give the same bytes as canon().
    """
    return _canon(obj, strict=True)


def _canon(value: Any, strict: bool = False) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (np.bool_,)):
        return "true" if bool(value) else "false"
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return json.dumps(int(value))
    if isinstance(value, (float, np.floating)):
        f = float(value)
        if not math.isfinite(f):
            if strict:
                raise ValueError("non-finite float refused in receipt")
            return json.dumps(str(f), ensure_ascii=True)
        return json.dumps(f)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    if isinstance(value, np.ndarray):
        return _canon(value.tolist(), strict)
    if isinstance(value, dict):
        if strict:
            for k in value:
                if not isinstance(k, str):
                    raise TypeError(
                        f"non-str key of type {type(k).__name__} refused in receipt"
                    )
        items = {str(k): v for k, v in value.items()}
        keys = sorted(items)
        inner = ",".join(
            f"{json.dumps(k, ensure_ascii=True)}:{_canon(items[k], strict)}" for k in keys
        )
        return "{" + inner + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_canon(v, strict) for v in value) + "]"
    if is_dataclass(value) and not isinstance(value, type):
        return _canon(asdict(value), strict)
    if isinstance(value, Mapping):
        return _canon(dict(value), strict)
    if strict:
        raise TypeError(f"unsupported type {type(value).__name__} refused in receipt")
    return json.dumps(str(value), ensure_ascii=True)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Receipt:
    seq: int
    op: str
    kernel: str
    payload: dict[str, Any]
    digest: str
    prev: str
    alg: str = "SHA-256"
    note: str = DIGEST_NOTE


def _body(rec: Receipt) -> dict[str, Any]:
    return {
        "seq": rec.seq,
        "op": rec.op,
        "kernel": rec.kernel,
        "payload": rec.payload,
        "prev": rec.prev,
        "alg": rec.alg,
        "note": rec.note,
    }


def receipt_digest(rec: Receipt) -> str:
    """Raises ValueError/TypeError on payloads canon_strict refuses."""
    return sha256_hex(canon_strict(_body(rec)))


class UnifiedReceiptChain:
    """Append-only receipt chain. Fail-closed on any break.

    emit() refuses NaN/inf, non-str dict keys and unsupported types before a
    receipt is appended (see canon_strict).
    """

    def __init__(self) -> None:
        self._receipts: list[Receipt] = []
        # One chain is shared by ThreadingHTTPServer handlers; unserialized appends fork prev/seq.
        self._lock = threading.Lock()

    # Locks cannot be copied or pickled, and gr.State deep-copies its initial
    # value; snapshot under the lock and give each copy its own lock.
    def __getstate__(self) -> dict[str, Any]:
        with self._lock:
            return {"_receipts": deepcopy(self._receipts)}

    def __setstate__(self, state: dict[str, Any]) -> None:
        self._receipts = state["_receipts"]
        self._lock = threading.Lock()

    def __deepcopy__(self, memo: dict[int, Any]) -> "UnifiedReceiptChain":
        clone = UnifiedReceiptChain.__new__(UnifiedReceiptChain)
        memo[id(self)] = clone
        clone.__setstate__(self.__getstate__())
        return clone

    @property
    def receipts(self) -> list[Receipt]:
        with self._lock:
            return list(self._receipts)

    @property
    def head(self) -> str:
        with self._lock:
            return self._receipts[-1].digest if self._receipts else ZERO

    def emit(self, kernel: str, op: str, attrs: Mapping[str, Any] | None = None) -> Receipt:
        payload = deepcopy(dict(attrs or {}))
        with self._lock:
            rec = Receipt(
                seq=len(self._receipts),
                op=str(op),
                kernel=str(kernel),
                payload=payload,
                digest="",
                prev=self._receipts[-1].digest if self._receipts else ZERO,
                alg="SHA-256",
                note=DIGEST_NOTE,
            )
            rec.digest = receipt_digest(rec)
            self._receipts.append(rec)
            return rec

    def verify(
        self, *, expected_head: str | None = None, expected_depth: int | None = None
    ) -> tuple[bool, int, int]:
        """Return (ok, depth, break_index). break_index is -1 when ok.

        Each receipt must carry its own integer position as seq, link to the one
        before it and match its digest.

        The chain alone cannot show that its newest receipts were removed: what is
        left is a valid shorter chain. The digests are unkeyed, so it cannot show a
        full rewrite either. A caller that kept the head and/or depth somewhere else
        can pass them; the chain must then end exactly there. A depth mismatch is
        reported at the first missing or extra position, a head mismatch at the last
        receipt. None means "no expectation", not "expected to be empty".
        """
        if expected_depth is not None and (type(expected_depth) is not int or expected_depth < 0):
            raise ValueError("expected_depth must be a non-negative integer")
        with self._lock:
            snap = list(self._receipts)
        prev = ZERO
        depth = len(snap)
        for i, rec in enumerate(snap):
            # type(), not isinstance: True == 1 but is not a position.
            if type(rec.seq) is not int or rec.seq != i:
                return False, depth, i
            if rec.prev != prev:
                return False, depth, i
            if rec.alg != "SHA-256":
                return False, depth, i
            try:
                digest = receipt_digest(rec)
            except (ValueError, TypeError):
                return False, depth, i
            if digest != rec.digest:
                return False, depth, i
            prev = rec.digest
        if expected_depth is not None and depth != expected_depth:
            return False, depth, min(depth, expected_depth)
        if expected_head is not None and prev != expected_head:
            return False, depth, max(depth - 1, 0)
        return True, depth, -1

    def reset(self) -> None:
        with self._lock:
            self._receipts.clear()


_GLOBAL = UnifiedReceiptChain()
ReceiptChain = UnifiedReceiptChain


def mint_receipt(
    subject: str = "khipu",
    metrics: Mapping[str, Any] | None = None,
    prev: Any = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Mint onto the process-global chain. prev is accepted and ignored (chain owns prev)."""
    del prev
    payload: dict[str, Any] = {"metrics": dict(metrics or {}), **kwargs}
    rec = _GLOBAL.emit(str(subject), "mint", payload)
    return {
        "subject": subject,
        "metrics": payload["metrics"],
        "digest": rec.digest,
        "sha256": rec.digest,
        "seq": rec.seq,
        "prev": rec.prev,
        "alg": rec.alg,
        "proven_trust": False,
        "energy_status": "UNAVAILABLE",
    }


def verify_receipt(
    chain: UnifiedReceiptChain | None = None,
    *,
    expected_head: str | None = None,
    expected_depth: int | None = None,
) -> dict[str, Any]:
    """verify() as a dict. Pass a kept head/depth to detect removed newest receipts."""
    c = chain if chain is not None else _GLOBAL
    ok, depth, break_index = c.verify(expected_head=expected_head, expected_depth=expected_depth)
    return {"ok": ok, "depth": depth, "break_index": break_index}


def chain_depth(chain: UnifiedReceiptChain | None = None) -> int:
    c = chain if chain is not None else _GLOBAL
    return len(c.receipts)


def _write_atomic(path: str, raw: bytes) -> None:
    """Replace path in one step, so a crash leaves the old file or the new one, never half."""
    target = Path(os.path.realpath(path))  # keep a symlink; replace what it points to
    temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if target.exists():
            shutil.copymode(target, temp)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def write_training_receipt(path: str, payload: Mapping[str, Any]) -> str:
    """Write a training receipt as strict JSON and return the SHA-256 of its text.

    Refused, with nothing written: whatever canon_strict refuses (NaN/inf, non-str
    keys, unsupported types), any proven_trust other than false, and energy fields
    that contradict each other. This package has no energy meter, so energy_j is
    always null: energy_status cannot claim a reading, and a receipt-wide honesty of
    "MEASURED" would cover the missing energy too. Label measured fields one by one
    instead, e.g. {"honesty": {"loss": "MEASURED", "energy_j": "UNAVAILABLE"}}.
    """
    body = dict(payload)
    body.setdefault("proven_trust", False)
    body.setdefault("energy_j", None)
    body.setdefault("energy_status", "UNAVAILABLE")
    body.setdefault("honesty", "REPORTED")
    if body["proven_trust"] is not False:
        raise ValueError("refusing proven_trust other than false")
    if body["energy_j"] is not None:
        raise ValueError("refusing to fabricate joules")
    if body["energy_status"] not in ("UNAVAILABLE", "UNKNOWN"):
        raise ValueError("energy_status must be UNAVAILABLE or UNKNOWN while energy_j is null")
    honesty = body["honesty"]
    energy_label = honesty.get("energy_j") if isinstance(honesty, Mapping) else honesty
    if isinstance(energy_label, str) and energy_label.strip().upper() == "MEASURED":
        raise ValueError("refusing honesty MEASURED while energy_j is null; label fields one by one")
    canon_strict(body)
    text = json.dumps(body, indent=2, sort_keys=True, allow_nan=False) + "\n"
    _write_atomic(path, text.encode("utf-8"))
    return sha256_hex(text)
