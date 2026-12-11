# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Shared golden vectors for the tiled-attention kernel contract (LAP180Z, absorb row szl-khipu/7).

Deterministic, stdlib-only, digest-bound. Every consumer (pure-Python tiled
reference, naive reference, optional ONNX backend adapter, contract tests)
must consume the SAME vectors so equivalence is measured on identical inputs.

Fail-closed rules:
- Unknown mask kind, non-positive dims, or a non-finite seed value raises.
- Digests are sha256 over canonical JSON with 17-significant-digit floats.
- No plaintext leaves this module in receipts; callers receipt digests only.

This module intentionally has ZERO intra-package imports (stdlib only) so it
imports identically in CI and in bare staging trees (Python 3 namespace
packages).  NumPy semantics remain normative in szl_khipu/receipt_attn.py on
main; this module mirrors float64 semantics in pure Python.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Sequence

MASK_KINDS = ("none", "causal", "pad", "all_masked_row", "zero_v_row")
DIGEST_ALGO = "sha256"


class GoldenVectorError(ValueError):
    """Raised when a golden vector is malformed or a request is invalid."""


def _sha256_hex(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _canonical_float(x: float) -> str:
    if not math.isfinite(x):
        raise GoldenVectorError("golden vectors must be finite (got {!r})".format(x))
    return format(float(x), ".17g")


def _drbg_floats(seed: str, count: int) -> List[float]:
    """Deterministic float64 stream in [-1.0, 1.0) from a seed, via SHA-256 CTR DRBG."""
    if count < 0:
        raise GoldenVectorError("count must be >= 0")
    out: List[float] = []
    counter = 0
    while len(out) < count:
        block = hashlib.sha256(("lap180z-golden:" + seed + ":" + str(counter)).encode("utf-8")).digest()
        for i in range(0, 32, 8):
            if len(out) >= count:
                break
            word = int.from_bytes(block[i : i + 8], "big") & ((1 << 53) - 1)
            out.append((word / float(1 << 53)) * 2.0 - 1.0)
        counter += 1
    return out


class GoldenVector:
    """One deterministic attention input: Q, K, V plus a named mask."""

    __slots__ = ("name", "seed", "n", "d", "dv", "mask_kind", "pad_len", "q", "k", "v", "mask")

    def __init__(
        self,
        name: str,
        seed: str,
        n: int,
        d: int,
        dv: int,
        mask_kind: str = "none",
        pad_len: int = 0,
    ) -> None:
        if not name or not isinstance(name, str):
            raise GoldenVectorError("golden vector name must be a non-empty string")
        if not isinstance(seed, str) or not seed:
            raise GoldenVectorError("golden vector seed must be a non-empty string")
        if n < 0 or d <= 0 or dv <= 0:
            raise GoldenVectorError("require n >= 0, d > 0, dv > 0")
        if mask_kind not in MASK_KINDS:
            raise GoldenVectorError("unknown mask kind {!r}".format(mask_kind))
        if mask_kind == "pad" and (pad_len < 0 or pad_len > n):
            raise GoldenVectorError("pad_len must be in [0, n] for pad masks")
        self.name = name
        self.seed = seed
        self.n = n
        self.d = d
        self.dv = dv
        self.mask_kind = mask_kind
        self.pad_len = pad_len

        if n == 0:
            self.q: List[List[float]] = []
            self.k = []
            self.v = []
            self.mask: List[List[bool]] = []
            return

        qf = _drbg_floats(seed + ":q", n * d)
        kf = _drbg_floats(seed + ":k", n * d)
        vf = _drbg_floats(seed + ":v", n * dv)
        self.q = [qf[i * d : (i + 1) * d] for i in range(n)]
        self.k = [kf[i * d : (i + 1) * d] for i in range(n)]
        self.v = [vf[i * dv : (i + 1) * dv] for i in range(n)]
        if mask_kind == "none":
            self.mask = [[True] * n for _ in range(n)]
        elif mask_kind == "causal":
            self.mask = [[j <= i for j in range(n)] for i in range(n)]
        elif mask_kind == "pad":
            allowed = n - pad_len
            self.mask = [[j < allowed for j in range(n)] for i in range(n)]
        elif mask_kind == "all_masked_row":
            self.mask = [[True] * n for _ in range(n)]
            if n > 0:
                self.mask[n - 1] = [False] * n
        elif mask_kind == "zero_v_row":
            # No attention mask, but the last V row is all zeros: a degenerate
            # VALUE degeneracy rather than a score degeneracy.
            self.mask = [[True] * n for _ in range(n)]
            if n > 0:
                self.v[n - 1] = [0.0] * dv
        else:  # pragma: no cover - guarded above
            raise GoldenVectorError("unreachable mask kind")

    def canonical_payload(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "seed": self.seed,
            "n": self.n,
            "d": self.d,
            "dv": self.dv,
            "mask_kind": self.mask_kind,
            "pad_len": self.pad_len,
            "q": [[_canonical_float(x) for x in row] for row in self.q],
            "k": [[_canonical_float(x) for x in row] for row in self.k],
            "v": [[_canonical_float(x) for x in row] for row in self.v],
            "mask": [[bool(b) for b in row] for row in self.mask],
        }

    def digest(self) -> str:
        return _sha256_hex(
            json.dumps(self.canonical_payload(), sort_keys=True, separators=(",", ":"))
        )

    def mask_digest(self) -> str:
        return _sha256_hex(
            json.dumps(
                {"name": self.name, "mask_kind": self.mask_kind, "mask": self.mask},
                sort_keys=True,
                separators=(",", ":"),
            )
        )


def golden_suite() -> List[GoldenVector]:
    """Canonical shared suite: lengths, dims, masks, degenerate inputs.

    Covers n in {0, 1, 5, 12} (n=0 = empty sequence degenerate), d in {4, 8},
    every mask kind, and the two degenerate value cases.
    """
    suite: List[GoldenVector] = []
    specs = [
        ("empty", "lap180z-empty", 0, 4, 4, "none", 0),
        ("single", "lap180z-single", 1, 4, 4, "none", 0),
        ("n5d4-none", "lap180z-n5d4", 5, 4, 4, "none", 0),
        ("n5d4-causal", "lap180z-n5d4", 5, 4, 4, "causal", 0),
        ("n5d4-pad2", "lap180z-n5d4", 5, 4, 4, "pad", 2),
        ("n12d8-none", "lap180z-n12d8", 12, 8, 8, "none", 0),
        ("n12d8-causal", "lap180z-n12d8", 12, 8, 8, "causal", 0),
        ("n12d8-pad5", "lap180z-n12d8", 12, 8, 8, "pad", 5),
        ("n12d4-allmasked-row", "lap180z-n12d4", 12, 4, 6, "all_masked_row", 0),
        ("n12d4-zerov-row", "lap180z-n12d4z", 12, 4, 6, "zero_v_row", 0),
    ]
    for name, seed, n, d, dv, mk, pl in specs:
        suite.append(GoldenVector(name, seed, n, d, dv, mk, pl))
    return suite


def artifact_suite_digest(suite: Optional[Sequence[GoldenVector]] = None) -> str:
    """ARTIFACT-level suite digest: sha256 over the sorted member (vector
    payload) digests.

    (kimi R3 F2 fix) This is the digest of the golden VECTOR ARTIFACTS
    (name/seed/payload included).  It is NOT the gate's evidence-suite
    digest: the attention gate binds to INPUT digests, whose canonical
    suite digest is szl_khipu.kernels.tiled_attention.evidence_suite_digest.
    Keeping the two names distinct prevents the round-3 coherence confusion.
    """
    if suite is None:
        suite = golden_suite()
    digests = sorted(v.digest() for v in suite)
    return _sha256_hex(json.dumps(digests, separators=(",", ":")))


def admitted_digests(suite: Optional[Sequence[GoldenVector]] = None) -> Dict[str, str]:
    """Map vector name -> digest; used as the gate's evidence admission table."""
    if suite is None:
        suite = golden_suite()
    return {v.name: v.digest() for v in suite}
