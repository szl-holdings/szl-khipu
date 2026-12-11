# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Tiled online-softmax attention reference with a fail-closed selective gate (LAP180Z).

Absorb row szl-khipu/7 MATH, implemented verbatim:

    m_new = max(m, rowmax(S))
    l_new = exp(m - m_new) * l + rowsum(exp(S - m_new))
    O_new = (l * exp(m - m_new) * O + exp(S - m_new) @ V) / l_new

with S = scale * Q @ K^T per tile, and Q/K/V consumed from shared golden
vectors (szl_khipu/kernels/golden_vectors.py).  A naive reference implements
the same math in one pass; equivalence is measured at a DECLARED tolerance.

Selective prediction is fail-closed: unsupported backend, stale calibration,
out-of-distribution input, or missing evidence must yield ABSTAIN or an
error, never a bypass.

Honest limits (do not overread):
- Pure-stdlib float64 reference.  The numpy-normative implementation stays in
  szl_khipu/receipt_attn.py on main; this module is NOT a speedup, CUDA,
  latency, memory, or energy claim (no end-to-end measurement was made).
- Receipts are digest-only (sha256); no signing keys exist in this contract,
  so receipts are digest-bound, not signature-bound.
- Zero intra-package imports (stdlib only): imports identically in CI and in
  bare staging trees via Python 3 namespace packages.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

DIGEST_ALGO = "sha256"
DEFAULT_TOLERANCE = 1e-9
DEFAULT_MAX_ABS = 1e6
DEFAULT_MAX_STALENESS = 1000

ABSTAIN = "ABSTAIN"
EMIT = "EMIT"

REASON_MISSING_EVIDENCE = "MISSING_EVIDENCE"
REASON_STALE_CALIBRATION = "STALE_CALIBRATION"
REASON_OOD_INPUT = "OOD_INPUT"
REASON_BACKEND_UNAVAILABLE = "BACKEND_UNAVAILABLE"

# Ordered fail-closed reason precedence (first hit wins).
REASON_ORDER = (
    REASON_MISSING_EVIDENCE,
    REASON_STALE_CALIBRATION,
    REASON_BACKEND_UNAVAILABLE,
    REASON_OOD_INPUT,
)


class AttentionContractError(ValueError):
    """Malformed contract input: refuse rather than guess."""


def _sha256_hex(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_hex64(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def _require_rank2(name: str, m: Sequence[Sequence[float]], d: Optional[int] = None) -> List[List[float]]:
    rows: List[List[float]] = []
    for i, row in enumerate(m):
        if not isinstance(row, Sequence):
            raise AttentionContractError("{} row {} is not a sequence".format(name, i))
        vals = [float(x) for x in row]
        for x in vals:
            if not math.isfinite(x):
                raise AttentionContractError("{} contains a non-finite value".format(name))
        if d is not None and len(vals) != d:
            raise AttentionContractError(
                "{} row {} has width {}, expected {}".format(name, i, len(vals), d)
            )
        rows.append(vals)
    return rows


def _validate_qkv(
    q: Sequence[Sequence[float]],
    k: Sequence[Sequence[float]],
    v: Sequence[Sequence[float]],
) -> Tuple[List[List[float]], List[List[float]], List[List[float]], int, int, int]:
    ql = _require_rank2("Q", q)
    kl = _require_rank2("K", k)
    vl = _require_rank2("V", v)
    n = len(ql)
    if len(kl) != n or len(vl) != n:
        raise AttentionContractError("Q, K, V must share sequence length")
    if n == 0:
        return ql, kl, vl, 0, 0, 0
    d = len(ql[0])
    dv = len(vl[0])
    if d == 0 or dv == 0:
        raise AttentionContractError("head dim and value dim must be > 0")
    ql = _require_rank2("Q", q, d)
    kl = _require_rank2("K", k, d)
    vl = _require_rank2("V", v, dv)
    return ql, kl, vl, n, d, dv


def _validate_mask(mask: Optional[Sequence[Sequence[bool]]], n: int) -> List[List[bool]]:
    if n == 0:
        return []
    if mask is None:
        return [[True] * n for _ in range(n)]
    rows: List[List[bool]] = []
    for i, row in enumerate(mask):
        if len(row) != n:
            raise AttentionContractError("mask row {} has width {}, expected {}".format(i, len(row), n))
        for x in row:
            # Strict Boolean protocol: truthy coercion (e.g. "false" -> True)
            # would silently change attention semantics.  Refuse instead.
            if not isinstance(x, bool):
                raise AttentionContractError(
                    "mask entry {!r} at row {} is not a bool: refuse rather than coerce".format(x, i)
                )
        rows.append([bool(x) for x in row])
    if len(rows) != n:
        raise AttentionContractError("mask must have n rows, got {}".format(len(rows)))
    return rows


def naive_attention(
    q: Sequence[Sequence[float]],
    k: Sequence[Sequence[float]],
    v: Sequence[Sequence[float]],
    mask: Optional[Sequence[Sequence[bool]]] = None,
) -> Dict[str, Any]:
    """Standard scaled-dot-product attention with mask. Same degenerate-row
    semantics as the tiled path: a fully-masked row emits zeros and is
    reported in masked_rows."""
    ql, kl, vl, n, d, dv = _validate_qkv(q, k, v)
    mk = _validate_mask(mask, n)
    if n == 0:
        return {"out": [], "masked_rows": [], "row_sums": []}
    scale = 1.0 / math.sqrt(d)
    out: List[List[float]] = []
    masked_rows: List[int] = []
    row_sums: List[float] = []
    for i in range(n):
        scores = [scale * sum(ql[i][t] * kl[j][t] for t in range(d)) for j in range(n)]
        allowed = [j for j in range(n) if mk[i][j]]
        for j in allowed:
            if not math.isfinite(scores[j]):
                # Overflowing dot products must fail closed, never emit NaN.
                raise AttentionContractError(
                    "non-finite score at row {} key {}: refuse rather than emit".format(i, j)
                )
        if not allowed:
            out.append([0.0] * dv)
            masked_rows.append(i)
            row_sums.append(0.0)
            continue
        m = max(scores[j] for j in allowed)
        e = [math.exp(scores[j] - m) if mk[i][j] else 0.0 for j in range(n)]
        z = sum(e)
        if not math.isfinite(z) or z <= 0.0:
            raise AttentionContractError("non-finite or empty normalizer at row {}: refuse".format(i))
        probs = [x / z for x in e]
        out.append([sum(probs[j] * vl[j][t] for j in allowed) for t in range(dv)])
        row_sums.append(z)
    for row in out:
        for x in row:
            if not math.isfinite(x):
                raise AttentionContractError("non-finite output element: refuse rather than emit")
    return {"out": out, "masked_rows": masked_rows, "row_sums": row_sums}


def tiled_attention(
    q: Sequence[Sequence[float]],
    k: Sequence[Sequence[float]],
    v: Sequence[Sequence[float]],
    br: int = 4,
    bc: int = 4,
    mask: Optional[Sequence[Sequence[bool]]] = None,
) -> Dict[str, Any]:
    """Tiled online-softmax attention implementing the absorbed recurrence.

    Per query row i and per K/V tile [j0, j1):
        S      = scale * Q[i] . K[j]^T  (masked entries -> -inf)
        m_new  = max(m, rowmax(S))
        l_new  = exp(m - m_new) * l + rowsum(exp(S - m_new))
        O_new  = (l * exp(m - m_new) * O + exp(S - m_new) @ V) / l_new
    A fully-masked row yields zeros (l stays 0) and is reported honestly.
    """
    ql, kl, vl, n, d, dv = _validate_qkv(q, k, v)
    mk = _validate_mask(mask, n)
    if br < 1 or bc < 1:
        raise AttentionContractError("tile sizes br, bc must be >= 1")
    if n == 0:
        return {"out": [], "masked_rows": [], "tile_counts": 0}
    scale = 1.0 / math.sqrt(d)
    out: List[List[float]] = []
    masked_rows: List[int] = []
    tile_visits = 0
    for i in range(n):
        m = -math.inf
        ell = 0.0
        acc = [0.0] * dv
        j0 = 0
        while j0 < n:
            j1 = min(n, j0 + bc)
            tile_visits += 1
            s_tile: List[float] = []
            for j in range(j0, j1):
                if mk[i][j]:
                    s = scale * sum(ql[i][t] * kl[j][t] for t in range(d))
                    if not math.isfinite(s):
                        # Overflowing dot products must fail closed, never emit NaN.
                        raise AttentionContractError(
                            "non-finite score at row {} key {}: refuse rather than emit".format(i, j)
                        )
                    s_tile.append(s)
                else:
                    s_tile.append(-math.inf)
            finite = [s for s in s_tile if s != -math.inf]
            if finite:
                m_new = max(finite) if m == -math.inf else max(m, max(finite))
            else:
                m_new = m
            # F8 guard: every online-softmax intermediate must be finite.
            if m_new != -math.inf and not math.isfinite(m_new):
                raise AttentionContractError(
                    "non-finite running max at row {}: refuse rather than emit".format(i)
                )
            alpha = 0.0 if m == -math.inf else math.exp(m - m_new)
            if not math.isfinite(alpha):
                raise AttentionContractError(
                    "non-finite rescale factor at row {}: refuse rather than emit".format(i)
                )
            p_tile = [0.0 if s == -math.inf else math.exp(s - m_new) for s in s_tile]
            for p in p_tile:
                if not math.isfinite(p):
                    raise AttentionContractError(
                        "non-finite tile probability at row {}: refuse rather than emit".format(i)
                    )
            alpha_ell = alpha * ell
            if not math.isfinite(alpha_ell):
                raise AttentionContractError(
                    "non-finite rescaled normalizer at row {}: refuse rather than emit".format(i)
                )
            l_new = alpha_ell + sum(p_tile)
            if not math.isfinite(l_new):
                raise AttentionContractError(
                    "non-finite normalizer at row {}: refuse rather than emit".format(i)
                )
            if m_new != -math.inf and l_new <= 0.0:
                # Allowed keys exist but the normalizer collapsed: refuse,
                # never silently emit zeros for a reachable row.
                raise AttentionContractError(
                    "empty normalizer for a reachable row at {}: refuse rather than emit".format(i)
                )
            for t in range(dv):
                num = alpha_ell * acc[t]
                for idx, j in enumerate(range(j0, j1)):
                    num += p_tile[idx] * vl[j][t]
                if not math.isfinite(num):
                    raise AttentionContractError(
                        "non-finite accumulator at row {}: refuse rather than emit".format(i)
                    )
                acc[t] = num / l_new if l_new > 0.0 else 0.0
            m = m_new
            ell = l_new
            j0 = j1
        if ell == 0.0:
            out.append([0.0] * dv)
            masked_rows.append(i)
        else:
            out.append(list(acc))
    for row in out:
        for x in row:
            if not math.isfinite(x):
                raise AttentionContractError("non-finite output element: refuse rather than emit")
    return {"out": out, "masked_rows": masked_rows, "tile_counts": tile_visits}


def equivalence(
    tiled: Dict[str, Any],
    naive: Dict[str, Any],
    tolerance: float = DEFAULT_TOLERANCE,
) -> Dict[str, Any]:
    """Compare tiled vs naive at a DECLARED tolerance. Fail-closed on shape drift."""
    if tolerance < 0 or not math.isfinite(tolerance):
        raise AttentionContractError("tolerance must be finite and >= 0")
    to = tiled.get("out")
    no = naive.get("out")
    if not isinstance(to, list) or not isinstance(no, list) or len(to) != len(no):
        raise AttentionContractError("tiled/naive outputs must be lists of equal length")
    max_diff = 0.0
    for i, (a, b) in enumerate(zip(to, no)):
        if len(a) != len(b):
            raise AttentionContractError("row {} width drift".format(i))
        for x, y in zip(a, b):
            diff = abs(float(x) - float(y))
            if not math.isfinite(diff):
                raise AttentionContractError("non-finite difference at row {}".format(i))
            if diff > max_diff:
                max_diff = diff
    return {
        "equivalent": max_diff <= tolerance,
        "max_abs_diff": max_diff,
        "tolerance": tolerance,
    }


def input_digest(
    q: Sequence[Sequence[float]],
    k: Sequence[Sequence[float]],
    v: Sequence[Sequence[float]],
    mask: Optional[Sequence[Sequence[bool]]] = None,
) -> str:
    ql, kl, vl, n, d, dv = _validate_qkv(q, k, v)
    mk = _validate_mask(mask, n)
    payload = {
        "n": n,
        "d": d,
        "dv": dv,
        "q": [[format(float(x), ".17g") for x in row] for row in ql],
        "k": [[format(float(x), ".17g") for x in row] for row in kl],
        "v": [[format(float(x), ".17g") for x in row] for row in vl],
        "mask": mk,
    }
    return _sha256_hex(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def output_digest(out: Sequence[Sequence[float]]) -> str:
    payload = [[format(float(x), ".17g") for x in row] for row in out]
    return _sha256_hex(json.dumps(payload, separators=(",", ":")))


def admitted_input_digests(vectors: Sequence[Any]) -> Dict[str, str]:
    """Map vector name -> INPUT digest for a sequence of golden vectors.

    (kimi R3 F2 fix, end-to-end coherence) The gate binds to INPUT digests
    (input_digest(q, k, v, mask)); a golden vector's own .digest() covers its
    full payload (name/seed included) and is the evidence ARTIFACT digest,
    not the gate input digest.  Admit the values this helper returns and the
    gate will EMIT for exactly those vectors.
    """
    out: Dict[str, str] = {}
    for v in vectors:
        out[v.name] = input_digest(v.q, v.k, v.v, v.mask)
    return out


def evidence_suite_digest(vectors: Sequence[Any]) -> str:
    """CANONICAL evidence-suite digest: sha256 over the sorted INPUT digests
    of the given golden vectors.  This is the digest a Calibration must
    carry to bind to an Evidence admitting exactly those vectors' inputs
    (it equals Evidence(admitted_input_digests(v).values()).suite_digest)."""
    admitted = admitted_input_digests(vectors)
    return _sha256_hex(json.dumps(sorted(set(admitted.values())), separators=(",", ":")))


class Calibration:
    """Digest-bound calibration record (kimi R2 F7 fix).

    The digest is COMPUTED by the constructor over the canonical calibration
    payload (kernel identity, admitted-evidence suite digest, tolerance,
    threshold, as-of step); it cannot be caller-injected, so a receipt's
    calibration_digest always attests to a concrete, verifiable payload, and
    the gate can refuse any calibration that does not match the admitted
    evidence suite or the kernel identity.
    """

    __slots__ = ("kernel_id", "suite_digest", "tolerance", "as_of_step", "threshold", "digest")

    KERNEL_ID = "szl_khipu.kernels.tiled_attention/v1"

    def __init__(
        self,
        suite_digest: str,
        as_of_step: int,
        tolerance: float = DEFAULT_TOLERANCE,
        threshold: float = 0.0,
        kernel_id: str = KERNEL_ID,
    ) -> None:
        if not _is_hex64(suite_digest):
            raise AttentionContractError("suite_digest must be a 64-hex sha256 string")
        if int(as_of_step) < 0:
            raise AttentionContractError("as_of_step must be >= 0")
        tol = float(tolerance)
        if not math.isfinite(tol) or tol < 0:
            raise AttentionContractError("tolerance must be finite and >= 0")
        thr = float(threshold)
        if not math.isfinite(thr) or thr < 0:
            raise AttentionContractError("threshold must be finite and >= 0")
        if not kernel_id or not isinstance(kernel_id, str):
            raise AttentionContractError("kernel_id must be a non-empty string")
        self.kernel_id = kernel_id
        self.suite_digest = suite_digest
        self.tolerance = tol
        self.as_of_step = int(as_of_step)
        self.threshold = thr
        self.digest = _sha256_hex(
            json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        )

    def payload(self) -> Dict[str, Any]:
        return {
            "kernel_id": self.kernel_id,
            "suite_digest": self.suite_digest,
            "tolerance": format(self.tolerance, ".17g"),
            "threshold": format(self.threshold, ".17g"),
            "as_of_step": self.as_of_step,
        }

    def verify(self) -> bool:
        """Recompute the digest from the stored payload (tamper detection)."""
        return (
            self.digest
            == _sha256_hex(json.dumps(self.payload(), sort_keys=True, separators=(",", ":")))
        )


class Evidence:
    """Admitted evidence: golden-vector digests the gate will accept."""

    __slots__ = ("admitted", "_suite_digest")

    def __init__(self, admitted: Sequence[str]) -> None:
        seen: Dict[str, None] = {}
        for d in admitted:
            if not _is_hex64(d):
                raise AttentionContractError("evidence digests must be 64-hex sha256 strings")
            seen[d] = None
        self.admitted = frozenset(seen)
        self._suite_digest = _sha256_hex(json.dumps(sorted(self.admitted), separators=(",", ":")))

    @property
    def suite_digest(self) -> str:
        """Digest over the admitted evidence set; binds calibration to it."""
        return self._suite_digest


class Bounds:
    """Input distribution bounds for OOD detection."""

    __slots__ = ("max_abs",)

    def __init__(self, max_abs: float = DEFAULT_MAX_ABS) -> None:
        ma = float(max_abs)
        if not math.isfinite(ma) or ma <= 0:
            raise AttentionContractError("max_abs must be finite and > 0")
        self.max_abs = ma


def _qkv_within_bounds(
    q: Sequence[Sequence[float]],
    k: Sequence[Sequence[float]],
    v: Sequence[Sequence[float]],
    bounds: Bounds,
) -> bool:
    for m in (q, k, v):
        for row in m:
            for x in row:
                xf = float(x)
                if not math.isfinite(xf) or abs(xf) > bounds.max_abs:
                    return False
    return True


class AttentionGate:
    """Fail-closed emit-or-abstain gate for the tiled kernel.

    Ordering: MISSING_EVIDENCE > STALE_CALIBRATION > BACKEND_UNAVAILABLE >
    OOD_INPUT, then claim binding.  Malformed records raise (refuse, never
    guess).  The gate NEVER emits a bypass: any unadmitted input digests, stale
    calibration, unavailable backend, or out-of-bounds input yields ABSTAIN.
    """

    def __init__(
        self,
        evidence: Evidence,
        calibration: Calibration,
        bounds: Optional[Bounds] = None,
        max_staleness: int = DEFAULT_MAX_STALENESS,
        backend_available: bool = True,
    ) -> None:
        if int(max_staleness) < 0:
            raise AttentionContractError("max_staleness must be >= 0")
        # F7 binding: the calibration must be digest-bound to THIS evidence
        # suite and to this kernel identity.  Refuse construction otherwise.
        if calibration.suite_digest != evidence.suite_digest:
            raise AttentionContractError(
                "calibration suite_digest does not match the admitted evidence suite: refuse"
            )
        if calibration.kernel_id != Calibration.KERNEL_ID:
            raise AttentionContractError(
                "calibration kernel_id {!r} does not match the kernel contract {!r}: refuse".format(
                    calibration.kernel_id, Calibration.KERNEL_ID
                )
            )
        if not calibration.verify():
            raise AttentionContractError("calibration digest does not verify: refuse")
        self.evidence = evidence
        self.calibration = calibration
        self.bounds = bounds if bounds is not None else Bounds()
        self.max_staleness = int(max_staleness)
        self.backend_available = bool(backend_available)

    def decide(
        self,
        q: Sequence[Sequence[float]],
        k: Sequence[Sequence[float]],
        v: Sequence[Sequence[float]],
        mask: Optional[Sequence[Sequence[bool]]] = None,
        current_step: int = 0,
        claimed_input_digest: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fail-closed emit-or-abstain decision for the EXACT inputs given.

        Binding (kimi R1 F1 fix): the digest of the actual q/k/v/mask is
        recomputed internally; an admitted digest passed by the caller that
        does not match the actual inputs is a binding failure (ABSTAIN), and
        the attention paths always see the same mask the digest was computed
        over.  A caller can never evaluate inputs other than the ones the
        evidence admits.
        """
        # Also validates q/k/v/mask shapes and finiteness (fail-closed).
        actual_digest = input_digest(q, k, v, mask)
        reasons: List[str] = []
        if actual_digest not in self.evidence.admitted:
            reasons.append(REASON_MISSING_EVIDENCE)
        if claimed_input_digest is not None and claimed_input_digest != actual_digest:
            reasons.append(REASON_MISSING_EVIDENCE)
        if current_step < self.calibration.as_of_step:
            reasons.append(REASON_STALE_CALIBRATION)
        if current_step - self.calibration.as_of_step > self.max_staleness:
            reasons.append(REASON_STALE_CALIBRATION)
        if not self.backend_available:
            reasons.append(REASON_BACKEND_UNAVAILABLE)
        if not _qkv_within_bounds(q, k, v, self.bounds):
            reasons.append(REASON_OOD_INPUT)
        if reasons:
            first = next(r for r in REASON_ORDER if r in reasons)
            return {"verdict": ABSTAIN, "reason": first, "all_reasons": sorted(set(reasons))}
        # F7 binding: the comparison tolerance is the CALIBRATED tolerance,
        # not a caller-chosen value.
        tolerance = self.calibration.tolerance
        tiled = tiled_attention(q, k, v, mask=mask)
        naive = naive_attention(q, k, v, mask=mask)
        eq = equivalence(tiled, naive, tolerance)
        if not eq["equivalent"]:
            # Self-check failure is a hard error, not a silent bypass.
            raise AttentionContractError(
                "tiled/naive self-check failed: max_abs_diff={!r} > tol={!r}".format(
                    eq["max_abs_diff"], tolerance
                )
            )
        return {
            "verdict": EMIT,
            "reason": None,
            "input_digest": actual_digest,
            "out_digest": output_digest(tiled["out"]),
            "masked_rows": list(tiled["masked_rows"]),
            "max_abs_diff": eq["max_abs_diff"],
            "tolerance": tolerance,
        }


def attention_receipt(
    gate_result: Dict[str, Any],
    input_digest_value: str,
    calibration: Calibration,
    parent: Optional[str] = None,
) -> Dict[str, Any]:
    """Digest-only receipt for one gate decision.  Hash-chained via parent.

    (kimi R3 F3 fix) Structurally validated before receipting: the verdict
    must be EMIT or ABSTAIN; an EMIT must carry a 64-hex out_digest and its
    bound input digest must equal the receipted input digest; an ABSTAIN
    must carry no out_digest and must state a reason.  Contains NO plaintext
    Q/K/V values: only digests.  Without signing keys, receipts are
    digest-bound (honest limit), not signature-bound.
    """
    if not isinstance(gate_result, dict) or "verdict" not in gate_result:
        raise AttentionContractError("gate result must be a dict carrying a verdict")
    verdict = gate_result["verdict"]
    if verdict not in (EMIT, ABSTAIN):
        raise AttentionContractError("gate result verdict must be EMIT or ABSTAIN")
    if not _is_hex64(input_digest_value):
        raise AttentionContractError("input_digest_value must be a 64-hex sha256 string")
    out_digest = gate_result.get("out_digest")
    reason = gate_result.get("reason")
    if verdict == EMIT:
        if not _is_hex64(out_digest):
            raise AttentionContractError("EMIT gate result must carry a 64-hex out_digest")
        bound = gate_result.get("input_digest")
        if not _is_hex64(bound) or bound != input_digest_value:
            raise AttentionContractError(
                "EMIT gate result must carry its bound input digest equal to the receipted input digest: refuse"
            )
        if reason is not None:
            raise AttentionContractError("EMIT gate result must not carry a reason")
    else:
        if out_digest is not None:
            raise AttentionContractError("ABSTAIN gate result must not carry an out_digest")
        if not reason or not isinstance(reason, str):
            raise AttentionContractError("ABSTAIN gate result must state a reason")
    masked = gate_result.get("masked_rows")
    if masked is None:
        masked = []
    if not isinstance(masked, list) or any(
        (not isinstance(i, int)) or isinstance(i, bool) or i < 0 for i in masked
    ):
        raise AttentionContractError("masked_rows must be a list of non-negative ints")
    # (kimi R4 F2 fix) the calibration must verify at receipt time (a
    # field-tampered Calibration object is refused), and its canonical,
    # digest-verifiable payload is bound INTO the receipt so the chain
    # verifier can recompute the calibration binding offline.
    if not calibration.verify():
        raise AttentionContractError("calibration digest does not verify: refuse to receipt")
    payload = {
        "input_digest": input_digest_value,
        "calibration_digest": calibration.digest,
        "calibration": calibration.payload(),
        "verdict": verdict,
        "reason": reason,
        "out_digest": out_digest,
        "masked_rows": masked,
        "parent": parent,
    }
    body = _sha256_hex(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    return {
        "algo": DIGEST_ALGO,
        "body_digest": body,
        "chain_head": _sha256_hex((parent or "") + ":" + body),
        "payload": payload,
    }


def verify_receipt_chain(receipts: Sequence[Dict[str, Any]], expected_head: str) -> bool:
    """Verify a receipt chain: structural AND semantic, fail-closed.

    Structural: parent linkage + body digests + chain heads.
    Semantic (kimi R1 F3 fix): digest fields must be 64-hex, the verdict must
    be EMIT or ABSTAIN, an EMIT must carry a 64-hex out_digest, an ABSTAIN
    must carry none, masked_rows must be a list of non-negative ints, and an
    EMPTY chain never verifies.

    expected_head is REQUIRED (kimi R2 F9 fix): a chain verifies only
    against the trusted terminal head, so truncated or extended chains fail
    by construction.

    Honest limit: sha256 chaining provides integrity against tamper/reorder/
    truncation relative to a trusted expected_head; it is NOT a signature and
    does not by itself authenticate the issuer (no signing keys exist in
    this contract)."""
    if not receipts:
        return False
    if not _is_hex64(expected_head):
        raise AttentionContractError("expected_head must be a 64-hex sha256 string")
    prev: Optional[str] = None
    for r in receipts:
        if not isinstance(r, dict):
            return False
        for field in ("body_digest", "chain_head", "payload"):
            if field not in r:
                return False
        p = r["payload"]
        if not isinstance(p, dict):
            return False
        if not _is_hex64(p.get("input_digest")) or not _is_hex64(p.get("calibration_digest")):
            return False
        verdict = p.get("verdict")
        if verdict not in (EMIT, ABSTAIN):
            return False
        out_digest = p.get("out_digest")
        if verdict == EMIT and not _is_hex64(out_digest):
            return False
        if verdict == ABSTAIN and out_digest is not None:
            return False
        reason = p.get("reason")
        if verdict == EMIT and reason is not None:
            return False
        if verdict == ABSTAIN and (not reason or not isinstance(reason, str)):
            return False
        masked = p.get("masked_rows")
        if not isinstance(masked, list) or any(
            (not isinstance(i, int)) or isinstance(i, bool) or i < 0 for i in masked
        ):
            return False
        # (kimi R4 F2 fix) the calibration payload is bound INTO the chain:
        # validate its shape and recompute its digest against the receipted
        # calibration_digest, so a forged or stale calibration cannot verify.
        cal = p.get("calibration")
        if not isinstance(cal, dict):
            return False
        for field in ("kernel_id", "suite_digest", "tolerance", "threshold", "as_of_step"):
            if field not in cal:
                return False
        if cal.get("kernel_id") != Calibration.KERNEL_ID:
            return False
        if not _is_hex64(cal.get("suite_digest")):
            return False
        if not isinstance(cal.get("as_of_step"), int) or isinstance(cal.get("as_of_step"), bool) or cal.get("as_of_step") < 0:
            return False
        try:
            cal_digest = _sha256_hex(json.dumps(cal, sort_keys=True, separators=(",", ":")))
        except (TypeError, ValueError):
            return False
        if cal_digest != p.get("calibration_digest"):
            return False
        try:
            body = _sha256_hex(json.dumps(p, sort_keys=True, separators=(",", ":")))
        except (TypeError, ValueError):
            return False
        if body != r["body_digest"]:
            return False
        if p.get("parent") != prev:
            return False
        try:
            head_ok = r["chain_head"] == _sha256_hex((prev or "") + ":" + body)
        except (TypeError, ValueError):
            return False
        if not head_ok:
            return False
        prev = r["chain_head"]
    if prev != expected_head:
        return False
    return True
