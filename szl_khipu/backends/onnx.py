# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Optional ONNX backend adapter for the tiled-attention contract (LAP180Z).

Fail-closed by construction:
- onnxruntime is imported LAZILY; if it is unavailable the adapter raises
  BackendUnavailable and the attention gate ABSTAINs.  Never a bypass, never
  a fake success, never a silent fallback to another backend.
- An ONNX model must be SUPPLIED (model bytes/path by the caller); the adapter
  refuses to fabricate a model or to substitute the pure-Python reference as
  if it were the ONNX backend.
- Outputs are compared to the pure-Python tiled reference at a DECLARED
  tolerance; receipts are digest-only and hash-chained.

Honest limits: no ONNX runtime model ships with this contract, so in
environments without onnxruntime (including the staging tree) the only
observable behavior is the fail-closed path.  No latency/memory claims.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Sequence

DIGEST_ALGO = "sha256"
DEFAULT_TOLERANCE = 1e-6


class BackendUnavailable(ImportError):
    """The optional ONNX backend is not installed: fail closed, do not bypass."""


class InvalidModelError(ValueError):
    """The supplied ONNX model is missing/malformed: refuse rather than guess."""


def _sha256_hex(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _np() -> Any:
    """onnxruntime feeds require numpy; absent numpy is fail-closed."""
    try:
        import numpy  # type: ignore
    except Exception as exc:
        raise BackendUnavailable("numpy is not available for onnx feeds: {}".format(exc)) from exc
    return numpy


def load_backend() -> Any:
    """Lazily import onnxruntime or raise BackendUnavailable (fail-closed)."""
    try:
        import onnxruntime  # type: ignore  # noqa: F401  (optional dependency)
    except Exception as exc:  # pragma: no cover - depends on environment
        raise BackendUnavailable("onnxruntime is not available: {}".format(exc)) from exc
    return onnxruntime


def model_digest(model_bytes: Optional[bytes] = None, model_path: Optional[str] = None) -> str:
    """sha256 over the model bytes; refuses empty/absent models."""
    data: Optional[bytes] = None
    if model_bytes is not None:
        data = bytes(model_bytes)
    elif model_path is not None:
        with open(model_path, "rb") as fh:
            data = fh.read()
    if not data:
        raise InvalidModelError("ONNX model is empty or missing: refuse")
    return hashlib.sha256(data).hexdigest()


class OnnxAttentionBackend:
    """Adapter around a caller-supplied ONNX attention session.

    The adapter never claims the ONNX path ran unless a session executed with
    the caller's model on the caller's inputs; every run emits a digest-only
    receipt chained to the previous one.
    """

    def __init__(self, model_bytes: Optional[bytes] = None, model_path: Optional[str] = None) -> None:
        self._model_digest = model_digest(model_bytes=model_bytes, model_path=model_path)
        ort = load_backend()
        source = model_bytes if model_bytes is not None else model_path
        try:
            if model_bytes is not None:
                self._session = ort.InferenceSession(
                    model_bytes, providers=["CPUExecutionProvider"]
                )
            else:
                self._session = ort.InferenceSession(
                    source, providers=["CPUExecutionProvider"]
                )
        except Exception as exc:
            raise InvalidModelError("onnxruntime rejected the model: {}".format(exc)) from exc
        self._input_names = [i.name for i in self._session.get_inputs()]
        self._chain_head: Optional[str] = None

    @property
    def model_digest(self) -> str:
        return self._model_digest

    def run_flat(
        self,
        input_name_rows: Dict[str, Sequence[Sequence[float]]],
        reference_out: Sequence[Sequence[float]],
        tolerance: float = DEFAULT_TOLERANCE,
    ) -> Dict[str, Any]:
        """Run the session on flat float32-ready inputs and compare with the
        pure-Python tiled reference at a declared tolerance.

        Fail-closed (kimi R4 F1 fix): only an EQUIVALENT run is receipted and
        chained; a drifting run raises InvalidModelError and never advances
        the chain head."""
        if tolerance < 0 or not math.isfinite(tolerance):
            raise InvalidModelError("tolerance must be finite and >= 0")
        feeds: Dict[str, Any] = {}
        for name in self._input_names:
            if name not in input_name_rows:
                raise InvalidModelError("missing feed for input {!r}".format(name))
            rows = input_name_rows[name]
            width = len(rows[0]) if rows else 0
            for row in rows:
                if len(row) != width:
                    raise InvalidModelError("ragged feed for input {!r}".format(name))
                for x in row:
                    if not math.isfinite(float(x)):
                        raise InvalidModelError("non-finite feed value")
            feeds[name] = _np().asarray(rows, dtype="float32")
        try:
            raw = self._session.run(None, feeds)
        except Exception as exc:
            raise InvalidModelError("session.run failed: {}".format(exc)) from exc
        got = raw[0] if raw else None
        got_rows = _to_rows(got)
        ref = [[float(x) for x in row] for row in reference_out]
        # F4 (kimi R3) guard: both the reference and the backend output must
        # be entirely finite before any equivalence receipt is possible.
        for label, rows in (("reference", ref), ("backend output", got_rows)):
            for row in rows:
                for x in row:
                    if not math.isfinite(x):
                        raise InvalidModelError(
                            "non-finite {} component: refuse rather than receipt".format(label)
                        )
        if len(got_rows) != len(ref):
            raise InvalidModelError("output row count drift vs reference")
        max_diff = 0.0
        for a, b in zip(got_rows, ref):
            if len(a) != len(b):
                raise InvalidModelError("output width drift vs reference")
            for x, y in zip(a, b):
                d = abs(float(x) - float(y))
                if not math.isfinite(d):
                    raise InvalidModelError("non-finite output difference")
                max_diff = max(max_diff, d)
        equivalent = max_diff <= tolerance
        if not equivalent:
            # (kimi R4 F1 fix) A drifting backend run must NOT be receipted
            # into the admissible chain and must NOT advance the chain head:
            # refuse, fail closed.
            raise InvalidModelError(
                "backend output drifts from reference: max_abs_diff={!r} > tolerance={!r}: refuse rather than receipt".format(
                    max_diff, tolerance
                )
            )
        # F12 binding: the receipt must be digest-bound to the exact feeds,
        # the reference output, and the backend output, so a genuine run
        # cannot be replayed or misattributed as evidence for other inputs.
        feeds_digest = _sha256_hex(
            json.dumps(
                {name: [[format(float(x), ".17g") for x in row] for row in input_name_rows[name]]
                 for name in sorted(input_name_rows)},
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        reference_digest = _sha256_hex(
            json.dumps([[format(x, ".17g") for x in row] for row in ref], separators=(",", ":"))
        )
        output_digest = _sha256_hex(
            json.dumps([[format(x, ".17g") for x in row] for row in got_rows], separators=(",", ":"))
        )
        body = _sha256_hex(
            json.dumps(
                {
                    "model_digest": self._model_digest,
                    "input_names": list(self._input_names),
                    "feeds_digest": feeds_digest,
                    "reference_digest": reference_digest,
                    "output_digest": output_digest,
                    "rows": len(got_rows),
                    "width": len(got_rows[0]) if got_rows else 0,
                    "equivalent": equivalent,
                    "max_abs_diff": max_diff,
                    "tolerance": tolerance,
                    "parent": self._chain_head,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        head = _sha256_hex((self._chain_head or "") + ":" + body)
        receipt = {
            "algo": DIGEST_ALGO,
            "backend": "onnxruntime",
            "model_digest": self._model_digest,
            "feeds_digest": feeds_digest,
            "reference_digest": reference_digest,
            "output_digest": output_digest,
            "equivalent": equivalent,
            "max_abs_diff": max_diff,
            "tolerance": tolerance,
            "body_digest": body,
            "chain_head": head,
            "parent": self._chain_head,
        }
        self._chain_head = head
        return {"receipt": receipt, "equivalent": True, "max_abs_diff": max_diff}


def _to_rows(obj: Any) -> List[List[float]]:
    """Convert a backend output to plain rows, fail-closed on ragged data."""
    np = _np()
    try:
        arr = np.asarray(obj, dtype="float64")
        if arr.ndim != 2:
            raise InvalidModelError("only rank-2 outputs are supported")
        return [[float(x) for x in row] for row in arr]
    except InvalidModelError:
        raise
    except Exception as exc:
        raise InvalidModelError("uninterpretable backend output: {}".format(exc)) from exc
