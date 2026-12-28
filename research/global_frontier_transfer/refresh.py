# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Reference sketches for the 2026-12-28 refresh. MODELED; see README.md for prior art."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import NamedTuple

Record = Mapping[str, object]
Log = tuple[Record, ...]


def digest(value: object) -> str:
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha3_256(body.encode("ascii")).hexdigest()


# --- 11. Evidence-before-effect outbox (prior art: Janus) -------------------


def propose(log: Log, effect_id: str, effect: object) -> Log:
    return (
        *log,
        {"kind": "proposal", "effect_id": effect_id, "digest": digest(effect)},
    )


def decide(log: Log, effect_id: str, proposal_digest: str, allow: bool) -> Log:
    return (
        *log,
        {
            "kind": "verdict",
            "effect_id": effect_id,
            "digest": proposal_digest,
            "allow": allow,
        },
    )


def released(log: Log) -> frozenset[str]:
    """Effects already released. A pure fold, so a restarted worker agrees."""
    return frozenset(str(r["effect_id"]) for r in log if r["kind"] == "release")


def release(log: Log, effect_id: str, effect: object) -> tuple[Log, bool]:
    """Release only an effect whose own digest was proposed, then allowed.

    The approval is bound to the proposal digest and not to the effect id, so
    an approval for one payload cannot release a different payload.
    """
    wanted = digest(effect)
    proposed = allowed = False
    for record in log:
        if record["effect_id"] != effect_id or record.get("digest") != wanted:
            continue
        if record["kind"] == "proposal":
            proposed = True
        elif record["kind"] == "verdict" and proposed:
            # The latest verdict for this digest wins, so a later deny revokes.
            allowed = record["allow"] is True
    if not allowed or effect_id in released(log):
        return log, False
    return (*log, {"kind": "release", "effect_id": effect_id, "digest": wanted}), True


# --- 12. Offline re-derivation of an admit verdict (prior art: Janus) -------

RULE_VERSION = "gm-admit/1"
ADMIT_THRESHOLD = 0.80


def geometric_mean(weights: Sequence[float], scores: Sequence[float]) -> float:
    if len(weights) != len(scores) or not weights or min(weights) <= 0:
        raise ValueError("ADMIT_INPUT_INVALID")
    if min(scores) <= 0:
        return 0.0
    total = sum(weights)
    return math.exp(
        sum(w * math.log(x) for w, x in zip(weights, scores, strict=True)) / total
    )


def admit(weights: Sequence[float], scores: Sequence[float]) -> bool:
    return min(scores) > 0 and geometric_mean(weights, scores) >= ADMIT_THRESHOLD


def rederive(record: Record) -> str:
    """Recompute a recorded verdict from its recorded inputs only.

    Returns MATCH, MISMATCH, or UNAVAILABLE for a record admitted under a rule
    version this code does not implement. It never re-judges such a record.
    """
    if record.get("rule_version") != RULE_VERSION:
        return "UNAVAILABLE"
    try:
        fresh = admit(record["weights"], record["scores"])  # type: ignore[arg-type]
    except (KeyError, TypeError, ValueError):
        return "MISMATCH"
    return "MATCH" if record.get("admit") is fresh else "MISMATCH"


# --- 13. Effective independent votes (prior art: Nine Judges, Kish) ---------


def phi(a: Sequence[int], b: Sequence[int]) -> float | None:
    """Phi coefficient of two binary error vectors; None when either is constant."""
    if len(a) != len(b) or not a or (set(a) | set(b)) - {0, 1}:
        raise ValueError("ERROR_VECTOR_INVALID")
    n11 = sum(1 for x, y in zip(a, b, strict=True) if x and y)
    n1_, n_1 = sum(a), sum(b)
    n0_, n_0 = len(a) - n1_, len(b) - n_1
    denominator = n1_ * n0_ * n_1 * n_0
    if denominator == 0:
        return None
    return (n11 * len(a) - n1_ * n_1) / math.sqrt(denominator)


def effective_votes(errors: Sequence[Sequence[int]]) -> float | None:
    """k / (1 + (k - 1) * mean pairwise phi). None means UNAVAILABLE, not zero."""
    k = len(errors)
    if k < 2:
        return None
    pairs = [phi(errors[i], errors[j]) for i in range(k) for j in range(i + 1, k)]
    if any(p is None for p in pairs):
        return None
    spread = 1 + (k - 1) * sum(pairs) / len(pairs)  # type: ignore[arg-type]
    return k / spread if spread > 0 else None


# --- 14. Confirmation-streak escalation (prior art: NVIDIA Switchyard) ------


class Streak(NamedTuple):
    count: int = 0
    category: str | None = None
    latched: bool = False


class Vote(NamedTuple):
    escalate: bool
    category: str
    new_evidence: bool


def step(
    state: Streak, vote: Vote | None, *, confirmations: int = 2, session: bool = True
) -> tuple[Streak, str]:
    """Advance one turn and return which tier serves it: "weak" or "strong".

    The vote only chooses who answers. It is never an admit.
    """
    if confirmations < 1:
        raise ValueError("CONFIRMATIONS_INVALID")
    if not session:
        state = Streak()
    if state.latched:
        return state, "strong"
    if vote is None:  # judge error or timeout: stay where we are
        return state, "weak"
    if vote.escalate and vote.new_evidence:
        count = state.count + 1 if vote.category == state.category else 1
        state = Streak(count, vote.category, count >= confirmations)
    else:
        state = Streak()
    return state, "strong" if state.latched else "weak"
