# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Equal-parameter / equal-compute YARQA evaluation harness (LAP180Z, absorb row szl-khipu/7).

Contract only: this harness ENFORCES the comparison budget and REFUSES every
claim that lacks admitted evidence or an attached end-to-end measurement.
It does not itself run training or evaluation (no CUDA, no latency, no
memory, no energy claims are made anywhere in this module).

Rules (all fail-closed):
- A run that does not match the declared budget EXACTLY (parameters, FLOPs
  per step, steps, seed) is refused: comparisons are equal-budget or nothing.
- Every run must bind model, data-split, and calibration DIGESTS.
- Raw metrics must be finite; malformed records raise.
- Claims about performance kinds (latency, memory, energy, throughput)
  without an attached measurement record are REFUSED, never guessed.
- Receipts are digest-only and hash-chained; no plaintext metrics leave the
  chain without being digest-bound.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Sequence, Union

DIGEST_ALGO = "sha256"
MEASUREMENT_KINDS = ("latency", "memory", "energy", "throughput", "quality")


class HarnessError(ValueError):
    """Malformed harness input: refuse rather than guess."""


def _sha256_hex(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _require_digest(name: str, value: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(
        c not in "0123456789abcdef" for c in value
    ):
        raise HarnessError("{} must be a 64-hex sha256 digest".format(name))
    return value


class BudgetSpec:
    """Declared comparison budget. Equal-parameter, equal-compute, fixed seed."""

    __slots__ = ("params", "flops_per_step", "steps", "seed")

    def __init__(self, params: int, flops_per_step: int, steps: int, seed: int) -> None:
        for label, v in (("params", params), ("flops_per_step", flops_per_step), ("steps", steps)):
            if int(v) < 0:
                raise HarnessError("{} must be >= 0".format(label))
        self.params = int(params)
        self.flops_per_step = int(flops_per_step)
        self.steps = int(steps)
        self.seed = int(seed)

    def digest(self) -> str:
        payload = {
            "params": self.params,
            "flops_per_step": self.flops_per_step,
            "steps": self.steps,
            "seed": self.seed,
        }
        return _sha256_hex(json.dumps(payload, sort_keys=True, separators=(",", ":")))


class RunRecord:
    """One admitted evaluation run, digest-bound.

    (kimi R4 F3 fix) budget_digest may be supplied as a BudgetSpec instance
    (its digest is then computed directly, so the run cannot misstate its
    budget) or as a precomputed 64-hex digest.  Honest limit: evidence and
    budget digests ATTEST identity; without signing keys or a trusted
    registry this contract cannot authenticate provenance — check_equal_budget
    enforces the declared budget, and deeper admission control is out of
    scope.
    """

    __slots__ = (
        "run_id",
        "model_digest",
        "data_split_digest",
        "calibration_digest",
        "budget_digest",
        "raw_metrics",
        "evidence_digests",
        "measurements",
    )

    def __init__(
        self,
        run_id: str,
        model_digest: str,
        data_split_digest: str,
        calibration_digest: str,
        budget_digest: "Union[str, BudgetSpec]",
        raw_metrics: Dict[str, float],
        evidence_digests: Sequence[str] = (),
        measurements: Optional[Dict[str, float]] = None,
    ) -> None:
        if not run_id or not isinstance(run_id, str):
            raise HarnessError("run_id must be a non-empty string")
        self.run_id = run_id
        self.model_digest = _require_digest("model_digest", model_digest)
        self.data_split_digest = _require_digest("data_split_digest", data_split_digest)
        self.calibration_digest = _require_digest("calibration_digest", calibration_digest)
        if isinstance(budget_digest, BudgetSpec):
            budget_digest = budget_digest.digest()
        self.budget_digest = _require_digest("budget_digest", budget_digest)
        if not isinstance(raw_metrics, dict) or not raw_metrics:
            raise HarnessError("raw_metrics must be a non-empty dict")
        clean: Dict[str, float] = {}
        for k, v in raw_metrics.items():
            if not k or not isinstance(k, str):
                raise HarnessError("metric names must be non-empty strings")
            vf = float(v)
            if not math.isfinite(vf):
                raise HarnessError("metric {!r} is not finite".format(k))
            clean[k] = vf
        self.raw_metrics = clean
        self.evidence_digests = tuple(_require_digest("evidence_digest", d) for d in evidence_digests)
        meas: Dict[str, float] = {}
        for k, v in (measurements or {}).items():
            if k not in MEASUREMENT_KINDS:
                raise HarnessError("unknown measurement kind {!r}".format(k))
            vf = float(v)
            if not math.isfinite(vf) or vf < 0:
                raise HarnessError("measurement {!r} must be finite and >= 0".format(k))
            meas[k] = vf
        self.measurements = meas

    def digest(self) -> str:
        payload = {
            "run_id": self.run_id,
            "model_digest": self.model_digest,
            "data_split_digest": self.data_split_digest,
            "calibration_digest": self.calibration_digest,
            "budget_digest": self.budget_digest,
            "raw_metrics": {k: format(self.raw_metrics[k], ".17g") for k in sorted(self.raw_metrics)},
            "evidence_digests": sorted(self.evidence_digests),
            # Measurements are part of the run binding (kimi R1 F4 fix): two
            # runs that differ only in measured latency must not share a digest.
            "measurements": {k: format(self.measurements[k], ".17g") for k in sorted(self.measurements)},
        }
        return _sha256_hex(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def check_equal_budget(runs: Sequence[RunRecord], budget: BudgetSpec) -> Dict[str, Any]:
    """Refuse any run that does not match the budget EXACTLY."""
    refused: List[str] = []
    for r in runs:
        if r.budget_digest != budget.digest():
            refused.append(r.run_id)
    return {"all_equal_budget": not refused, "refused_runs": refused}


def compare_metric(
    runs: Sequence[RunRecord],
    budget: BudgetSpec,
    metric: str,
    higher_is_better: bool = True,
) -> Dict[str, Any]:
    """Honest equal-budget comparison on one raw metric.

    Refuses (fail-closed) when: any run misses the budget, any run lacks
    evidence digests, or the metric is absent from a run.  Reports the raw
    delta and sign honestly; NO superiority claim is emitted here.
    """
    if not runs or len(runs) < 1:
        raise HarnessError("at least one run is required")
    budget_ok = check_equal_budget(runs, budget)
    if not budget_ok["all_equal_budget"]:
        return {"verdict": "REFUSED", "reason": "BUDGET_MISMATCH", "refused_runs": budget_ok["refused_runs"]}
    missing_evidence = [r.run_id for r in runs if not r.evidence_digests]
    if missing_evidence:
        return {"verdict": "REFUSED", "reason": "MISSING_EVIDENCE", "refused_runs": missing_evidence}
    vals: List[float] = []
    for r in runs:
        if metric not in r.raw_metrics:
            return {"verdict": "REFUSED", "reason": "METRIC_ABSENT", "refused_runs": [r.run_id]}
        vals.append(r.raw_metrics[metric])
    base = vals[0]
    deltas = [v - base for v in vals]
    best_index = 0
    for i, v in enumerate(vals):
        if (higher_is_better and v > vals[best_index]) or (
            not higher_is_better and v < vals[best_index]
        ):
            best_index = i
    return {
        "verdict": "MEASURED",
        "metric": metric,
        "values": vals,
        "deltas_vs_first": deltas,
        "best_run": runs[best_index].run_id,
        "run_digests": [r.digest() for r in runs],
        "superiority_claim": None,
    }


def claim(
    runs: Sequence[RunRecord],
    budget: BudgetSpec,
    kind: str,
    statement: str,
    baseline_run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Gate a performance CLAIM of a given kind.

    Fail-closed (kimi R1 F5 + R2 F11 fixes):
    - An EMPTY run set is REFUSED (never ADMITTED).
    - Every run must carry admitted evidence digests AND an end-to-end
      measurement of that kind; otherwise REFUSED.
    - The claim is REFUSED unless ALL runs match the declared budget exactly
      (equal-parameter/equal-compute or nothing).
    - If a baseline run is named, it must exist in the run set.
    - Statement semantics remain the claimant's responsibility (this harness
      does not parse prose); the receipt binds the statement to the measured
      values, the budget digest, and the measurement-complete run digests, so
      an unsupported statement is traceable and adjudicable, not silently
      certified.
    """
    if kind not in MEASUREMENT_KINDS:
        raise HarnessError("unknown claim kind {!r}".format(kind))
    if not statement or not isinstance(statement, str):
        raise HarnessError("claim statement must be a non-empty string")
    if not isinstance(budget, BudgetSpec):
        raise HarnessError("budget must be a BudgetSpec: refuse rather than guess")
    if not runs:
        return {"verdict": "REFUSED", "reason": "NO_RUNS", "kind": kind, "refused_runs": []}
    budget_ok = check_equal_budget(runs, budget)
    if not budget_ok["all_equal_budget"]:
        return {
            "verdict": "REFUSED",
            "reason": "BUDGET_MISMATCH",
            "kind": kind,
            "refused_runs": budget_ok["refused_runs"],
        }
    missing_evidence = [r.run_id for r in runs if not r.evidence_digests]
    if missing_evidence:
        return {
            "verdict": "REFUSED",
            "reason": "MISSING_EVIDENCE",
            "kind": kind,
            "refused_runs": missing_evidence,
        }
    missing = [r.run_id for r in runs if kind not in r.measurements]
    if missing:
        return {
            "verdict": "REFUSED",
            "reason": "MEASUREMENT_ABSENT",
            "kind": kind,
            "refused_runs": missing,
        }
    if baseline_run_id is not None and baseline_run_id not in {r.run_id for r in runs}:
        return {
            "verdict": "REFUSED",
            "reason": "UNKNOWN_BASELINE",
            "kind": kind,
            "refused_runs": [baseline_run_id],
        }
    body = _sha256_hex(
        json.dumps(
            {
                "kind": kind,
                "statement": statement,
                "baseline_run_id": baseline_run_id,
                "budget_digest": budget.digest(),
                "run_digests": [r.digest() for r in runs],
                "values": {r.run_id: format(r.measurements[kind], ".17g") for r in runs},
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    return {"verdict": "ADMITTED", "kind": kind, "body_digest": body, "algo": DIGEST_ALGO}


def harness_receipt(
    records: Sequence[Dict[str, Any]],
    parent: Optional[str] = None,
) -> Dict[str, Any]:
    """Hash-chained, digest-only receipt over comparison outcomes."""
    prev: Optional[str] = None
    receipts: List[Dict[str, Any]] = []
    for rec in records:
        body = _sha256_hex(json.dumps(rec, sort_keys=True, separators=(",", ":")))
        head = _sha256_hex((prev or "") + ":" + body)
        receipts.append(
            {
                "algo": DIGEST_ALGO,
                "record": rec,
                "body_digest": body,
                "chain_head": head,
                "parent": prev,
            }
        )
        prev = head
    return {"receipts": receipts, "chain_head": prev}


def verify_harness_chain(receipts: Sequence[Dict[str, Any]], expected_head: str) -> bool:
    """Verify a harness receipt chain, fail-closed.

    (kimi R2 F10 fix) An EMPTY chain never verifies, and expected_head is
    REQUIRED: a chain verifies only against the trusted terminal head, so a
    truncated or extended chain fails by construction.  Records must be
    non-empty dicts."""
    if not receipts:
        return False
    if not isinstance(expected_head, str) or len(expected_head) != 64 or any(
        c not in "0123456789abcdef" for c in expected_head
    ):
        raise HarnessError("expected_head must be a 64-hex sha256 string")
    prev: Optional[str] = None
    for r in receipts:
        if not isinstance(r, dict):
            return False
        if not all(k in r for k in ("record", "body_digest", "chain_head", "parent")):
            return False
        rec = r["record"]
        if not isinstance(rec, dict) or not rec:
            return False
        try:
            body = _sha256_hex(json.dumps(rec, sort_keys=True, separators=(",", ":")))
        except (TypeError, ValueError):
            return False
        if body != r["body_digest"] or r["parent"] != prev:
            return False
        if r["chain_head"] != _sha256_hex((prev or "") + ":" + body):
            return False
        prev = r["chain_head"]
    if prev != expected_head:
        return False
    return True
