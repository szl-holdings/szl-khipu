# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Promotion tests for the 2026-12-28 refresh sketches. Offline, seeded, CPU."""

import random

import pytest

from research.global_frontier_transfer import refresh as r

# --- 11. Evidence-before-effect outbox --------------------------------------

PLAN = [(f"e{i}", {"pay": 100 + i}) for i in range(5)]


def _run(log: r.Log, plan=PLAN) -> tuple[r.Log, list[str]]:
    """Drive every step to release, skipping records the log already holds."""
    out: list[str] = []
    for effect_id, effect in plan:
        d = r.digest(effect)
        kinds = {x["kind"] for x in log if x["effect_id"] == effect_id}
        if "proposal" not in kinds:
            log = r.propose(log, effect_id, effect)
        if "verdict" not in kinds:
            log = r.decide(log, effect_id, d, True)
        log, ok = r.release(log, effect_id, effect)
        if ok:
            out.append(effect_id)
    return log, out


def test_no_release_without_a_prior_allow_for_the_same_digest():
    effect = {"pay": 100}
    d = r.digest(effect)
    assert r.release((), "e", effect) == ((), False)
    proposed = r.propose((), "e", effect)
    assert r.release(proposed, "e", effect)[1] is False
    assert r.release(r.decide(proposed, "e", d, False), "e", effect)[1] is False
    # A verdict recorded before the proposal is not evidence for it.
    early = r.propose(r.decide((), "e", d, True), "e", effect)
    assert r.release(early, "e", effect)[1] is False


def test_approval_for_one_payload_never_releases_another():
    log = r.decide(r.propose((), "e", {"pay": 100}), "e", r.digest({"pay": 100}), True)
    assert r.release(log, "e", {"pay": 9000}) == (log, False)
    assert r.release(log, "other", {"pay": 100}) == (log, False)
    assert r.release(log, "e", {"pay": 100})[1] is True


def test_release_happens_at_most_once_and_a_later_deny_revokes():
    effect = {"pay": 100}
    d = r.digest(effect)
    log = r.decide(r.propose((), "e", effect), "e", d, True)
    assert r.release(r.decide(log, "e", d, False), "e", effect)[1] is False
    log, first = r.release(log, "e", effect)
    assert first is True and r.release(log, "e", effect) == (log, False)


def test_resume_after_a_kill_at_any_index_matches_the_uninterrupted_run():
    full, order = _run(())
    assert order == [e for e, _ in PLAN]
    for cut in range(len(full) + 1):
        resumed, _ = _run(full[:cut])
        assert r.digest(resumed) == r.digest(full)
        assert sorted(r.released(resumed)) == sorted(order)
        assert sum(1 for x in resumed if x["kind"] == "release") == len(PLAN)


# --- 12. Offline re-derivation ----------------------------------------------

HIDDEN_WEAK = (0.95, 0.95, 0.95, 0.40)
EQUAL = (1.0, 1.0, 1.0, 1.0)


def _record(scores, weights=EQUAL, **extra):
    base = {
        "rule_version": r.RULE_VERSION,
        "weights": list(weights),
        "scores": list(scores),
        "admit": r.admit(weights, scores),
    }
    return {**base, **extra}


def test_pinned_hidden_weak_vector_is_not_admitted():
    assert round(r.geometric_mean(EQUAL, HIDDEN_WEAK), 4) == 0.7653
    assert round(sum(HIDDEN_WEAK) / 4, 4) == 0.8125
    assert r.admit(EQUAL, HIDDEN_WEAK) is False
    assert r.admit(EQUAL, (0.9, 0.9, 0.9, 0.9)) is True
    assert r.admit(EQUAL, (1.0, 1.0, 1.0, 0.0)) is False
    assert r.geometric_mean((1.0, 3.0), (0.5, 0.5)) == pytest.approx(0.5)


def test_every_honest_record_rederives_and_every_tampered_one_is_reported():
    rng = random.Random(20261228)
    for _ in range(200):
        scores = [round(rng.uniform(0.3, 1.0), 3) for _ in range(4)]
        weights = [round(rng.uniform(0.5, 2.0), 3) for _ in range(4)]
        record = _record(scores, weights)
        assert r.rederive(record) == "MATCH"
        assert r.rederive({**record, "admit": not record["admit"]}) == "MISMATCH"
    admitted = _record((0.9, 0.9, 0.9, 0.9))
    assert r.rederive({**admitted, "scores": list(HIDDEN_WEAK)}) == "MISMATCH"
    assert r.rederive({**admitted, "weights": [1.0, 1.0]}) == "MISMATCH"
    assert (
        r.rederive({k: v for k, v in admitted.items() if k != "scores"}) == "MISMATCH"
    )


def test_a_record_under_another_rule_version_is_never_rejudged():
    record = _record(HIDDEN_WEAK, rule_version="gm-admit/2", admit=True)
    assert r.rederive(record) == "UNAVAILABLE"


# --- 13. Effective independent votes ----------------------------------------


def test_identical_judges_are_worth_one_vote():
    same = [1, 1, 0, 0, 1, 0]
    assert r.effective_votes([same] * 9) == pytest.approx(1.0)
    assert r.effective_votes([same, same]) == pytest.approx(1.0)


def test_uncorrelated_judges_keep_all_their_votes():
    a, b, c = [1, 1, 0, 0], [1, 0, 1, 0], [1, 0, 0, 1]
    assert r.phi(a, b) == r.phi(a, c) == r.phi(b, c) == 0
    assert r.effective_votes([a, b, c]) == pytest.approx(3.0)


def test_hand_computed_three_judge_case():
    a, c = [1, 1, 0, 0], [1, 0, 1, 0]
    # phi(a,a)=1, phi(a,c)=0 twice: mean 1/3, so 3 / (1 + 2/3) = 1.8
    assert r.effective_votes([a, a, c]) == pytest.approx(1.8)


def test_a_constant_judge_or_a_lone_judge_is_unavailable_not_a_number():
    assert r.effective_votes([[0, 0, 0, 0], [1, 0, 1, 0]]) is None
    assert r.effective_votes([[1, 0, 1, 0]]) is None
    assert r.effective_votes([[1, 0], [0, 1]]) is None  # perfectly opposed pair
    with pytest.raises(ValueError):
        r.phi([1, 2], [0, 1])
    with pytest.raises(ValueError):
        r.phi([1, 0], [1])


# --- 14. Confirmation-streak escalation -------------------------------------

UP = r.Vote(True, "tool_error", True)
STALE = r.Vote(True, "tool_error", False)
OTHER = r.Vote(True, "wrong_answer", True)
DOWN = r.Vote(False, "tool_error", True)


def _tiers(votes, **kwargs):
    state, tiers = r.Streak(), []
    for vote in votes:
        state, tier = r.step(state, vote, **kwargs)
        tiers.append(tier)
    return tiers


def test_pinned_vote_sequence_gives_a_pinned_tier_sequence():
    votes = [UP, DOWN, UP, OTHER, STALE, UP, None, UP, DOWN]
    assert _tiers(votes) == ["weak"] * 7 + ["strong", "strong"]
    assert _tiers(votes) == _tiers(votes)


def test_judge_error_never_changes_tier_or_streak():
    state, _ = r.step(r.Streak(), UP)
    assert r.step(state, None) == (state, "weak")
    latched, _ = r.step(state, UP)
    assert r.step(latched, None) == (latched, "strong")


def test_stale_evidence_or_a_decline_resets_and_a_new_category_restarts():
    one, _ = r.step(r.Streak(), UP)
    assert r.step(one, STALE)[0] == r.Streak()
    assert r.step(one, DOWN)[0] == r.Streak()
    assert r.step(one, OTHER)[0] == r.Streak(1, "wrong_answer", False)


def test_no_latch_without_a_session():
    assert _tiers([UP] * 6, session=False) == ["weak"] * 6
    assert _tiers([UP], confirmations=1) == ["strong"]
    with pytest.raises(ValueError):
        r.step(r.Streak(), UP, confirmations=0)
