# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Tests a person can freeze before looking, each with its own chance level.

A rule is one test on one khipu. The caller freezes it first; the seed for the shuffles comes
from the frozen record's digest, so nobody can pick a lucky seed.

Each khipu has a 5% allowance for lucky passes, shared out in advance over every rule that could
be tested on it. A rule holds up only if its p-value fits inside its own share. The shares never
change, so trying more rules, in any order, or choosing one after seeing the numbers, cannot push
the chance of a lucky pass on that khipu above 5%. Across many khipus luck still adds up; the
record keeps count of how many passes luck alone would give.
"""
from __future__ import annotations

import random
import re
from itertools import groupby
from math import comb

from szl_khipu import okr_khipu as okr

ALPHA = 0.05
TRIALS = 1999
COLOUR_RE = re.compile(r"[A-Za-z0-9:\-#()/%+?. ]{1,40}")

TESTS = {
    "top_sum": {
        "title": "A top cord adds up the group beside it",
        "how": "Counts top cords whose number equals the total of one to three whole neighbouring groups.",
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R2",
    },
    "branch_sum": {
        "title": "A cord adds up its own side cords",
        "how": "Counts cords whose number equals the total of all the side cords tied to them.",
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R1",
    },
    "far_sum": {
        "title": "A cord adds up a whole group somewhere else",
        "how": "Counts cords (10 or more) whose number equals the total of a different whole group.",
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R3",
    },
    "end_sum": {
        "title": "The first or last cord of a group adds up the rest",
        "how": "Counts groups of three or more whose first or last cord equals the total of the others.",
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R4",
    },
    "colour_first": {
        "title": "Groups start with one chosen colour",
        "how": "Counts groups of two or more whose first cord has the colour you chose.",
        "null": "The same cord colours dealt out at random over the same places (exact hypergeometric chance).",
        "param": "colour",
    },
    "colour_repeat": {
        "title": "Neighbouring groups repeat the same colour order",
        "how": "Counts neighbouring groups of equal size with the same colours in the same order (at least two colours).",
        "null": "Each group keeps its own cords, but their order inside the group is shuffled.",
    },
    "largest_first": {
        "title": "Groups start with their largest number",
        "how": "Counts groups of three or more whose first cord holds the group's single largest number.",
        "null": "Each group keeps its own numbers, in random order (exact chance: one over the group's size).",
    },
}


class BenchHold(ValueError):
    """Fail-closed refusal: this rule cannot be frozen or tested as given."""


def pendant_groups(khipu) -> list[list[dict]]:
    """Pendant cords in order, split where the recorded cluster changes, per primary cord."""
    cords = [c for c in khipu["cords"] if okr.cord_role(c) == "pendant" and c["parent_kind"] != "cord"]
    cords.sort(key=lambda c: (c["parent_kind"] != "primary", c.get("parent") or 0, c["ordinal"], c["id"]))
    return [list(g) for _, g in groupby(cords, key=lambda c: (c["parent_kind"], c.get("parent"), c.get("cluster")))]


def colours(khipu) -> set[str]:
    return {c["color"] for g in pendant_groups(khipu) for c in g if c.get("color")}


def check_rule(khipu, test, params) -> dict:
    """Validate a rule and return its canonical params."""
    if test not in TESTS:
        raise BenchHold(f"unknown test {str(test)[:40]!r}")
    if not isinstance(params, dict):
        raise BenchHold("params must be an object")
    want = {TESTS[test]["param"]} if TESTS[test].get("param") else set()
    if set(params) != want:
        raise BenchHold(f"{test} takes {sorted(want) or 'no'} params")
    if test == "colour_first":
        colour = params["colour"]
        if not isinstance(colour, str) or not COLOUR_RE.fullmatch(colour):
            raise BenchHold("colour must be a recorded colour code")
        if colour not in colours(khipu):
            raise BenchHold(f"no pendant cord on {khipu['okr_num']} has colour {colour!r}")
    return dict(params)


def _upper_tail(probabilities, observed) -> float:
    """P(count >= observed) for independent yes/no chances, exactly."""
    dist = [1.0]
    for p in probabilities:
        dist = [(dist[i] if i < len(dist) else 0.0) * (1 - p) + (dist[i - 1] * p if i else 0.0)
                for i in range(len(dist) + 1)]
    return min(1.0, sum(dist[observed:]))


def _colour_first(khipu, colour):
    groups = [g for g in pendant_groups(khipu) if len(g) >= 2]
    cords = [c for g in groups for c in g]
    n, k, places = len(cords), sum(c.get("color") == colour for c in cords), len(groups)
    observed = sum(g[0].get("color") == colour for g in groups)
    # A khipu that is nearly all one colour cannot fail this test, so it cannot pass it either.
    if not places or k in (0, n):
        return places if 0 < k < n else 0, observed, None, 1.0
    total = comb(n, places)
    p = sum(comb(k, x) * comb(n - k, places - x) for x in range(observed, min(k, places) + 1)) / total
    return places, observed, places * k / n, min(1.0, p)


def _colour_repeat(khipu, trials, seed):
    colours = [[c.get("color") or "?" for c in g] for g in pendant_groups(khipu)]
    pairs = [(i, i + 1) for i in range(len(colours) - 1)
             if len(colours[i]) == len(colours[i + 1]) >= 2 and len(set(colours[i])) >= 2 and len(set(colours[i + 1])) >= 2]
    observed = sum(colours[a] == colours[b] for a, b in pairs)
    if not pairs:
        return 0, 0, None, 1.0
    rng = random.Random(seed)
    used = sorted({i for pair in pairs for i in pair})
    totals = []
    for _ in range(trials):
        shuffled = {i: rng.sample(colours[i], len(colours[i])) for i in used}
        totals.append(sum(shuffled[a] == shuffled[b] for a, b in pairs))
    return len(pairs), observed, sum(totals) / trials, (1 + sum(t >= observed for t in totals)) / (trials + 1)


def _largest_first(khipu):
    chances, observed = [], 0
    for g in pendant_groups(khipu):
        values = [okr.cord_value(c)["value"] for c in g]
        if len(values) < 3 or None in values or values.count(max(values)) != 1:
            continue
        chances.append(1 / len(values))
        observed += values[0] == max(values)
    return len(chances), observed, sum(chances) if chances else None, _upper_tail(chances, observed) if chances else 1.0


def bar(khipu, test) -> float:
    """This rule's fixed share of the khipu's 5%. The colour rule splits its share over the khipu's colours."""
    share = ALPHA / len(TESTS)
    return share / max(1, len(colours(khipu))) if TESTS[test].get("param") else share


def run(khipu, test, params, *, seed: int, trials: int = TRIALS) -> dict:
    """Count, chance level and p-value for one rule."""
    params = check_rule(khipu, test, params)
    relation = TESTS[test].get("relation")
    if relation:
        null = okr.null_model(khipu, trials=trials, seed=seed, strata="role_depth_magnitude")
        places, observed = null["candidates"][relation], null["observed"][relation]
        expected, p = null["null_mean"][relation], null["p"][relation]
        method = f"{trials} shuffles"
    elif test == "colour_first":
        places, observed, expected, p = _colour_first(khipu, params["colour"])
        method = "exact"
    elif test == "colour_repeat":
        places, observed, expected, p = _colour_repeat(khipu, trials, seed)
        method = f"{trials} shuffles"
    else:
        places, observed, expected, p = _largest_first(khipu)
        method = "exact"
    return {"places": places, "observed": observed, "expected": None if expected is None else round(expected, 4),
            "p": round(p, 6), "method": method}


def verdict(result: dict, needed: float) -> dict:
    """Compare p with the rule's own share of the allowance."""
    if not result["places"]:
        word = "NOT_TESTABLE"
    elif result["observed"] and result["p"] <= needed:
        word = "HOLDS_UP"
    else:
        word = "NO_BETTER_THAN_CHANCE"
    return {"verdict": word, "bar": round(needed, 8)}
