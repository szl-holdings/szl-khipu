# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Tests a person can freeze before looking, each with its own chance level.

A rule is one test on one khipu. The caller freezes it first. The seed for the shuffles comes from
the rule itself, so a rule has one result on a khipu, whoever freezes it and whenever.

Each khipu has a 5% allowance for lucky passes, shared out in advance over every rule that could
be tested on it. A rule holds up only if its p-value fits inside its own share. The shares never
change, so trying more rules, in any order, or choosing one after seeing the numbers, cannot push
the chance of a lucky pass on that khipu above 5%. Across many khipus luck still adds up; the
record keeps count of how many passes luck alone would give.
"""
from __future__ import annotations

import random
from itertools import groupby
from math import prod

from szl_khipu import okr_khipu as okr
from szl_khipu.chain import canon_strict, sha256_hex

ALPHA = 0.05
TRIALS = 1999

# "in_view" marks the rules about colour. The drawing always shows the colours, so nobody freezes those rules unseen.
TESTS = {
    "top_sum": {
        "title": "A top cord adds up the group beside it",
        "how": "Counts top cords that equal the total of one, two or three whole groups beside them.",
        "unit": ["top cord", "top cords"],
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R2",
    },
    "branch_sum": {
        "title": "A cord adds up its own side cords",
        "how": "Counts cords that equal the total of their own side cords, where there are two or more.",
        "unit": ["cord", "cords"],
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R1",
    },
    "far_sum": {
        "title": "A cord adds up a whole group somewhere else",
        "how": "Counts hanging cords of 10 or more that equal the total of a whole group they are not in.",
        "unit": ["cord", "cords"],
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R3",
    },
    "end_sum": {
        "title": "The first or last cord of a group adds up the rest",
        "how": "Counts first and last cords, in groups of three or more, that equal the total of the other cords in the group.",
        "unit": ["cord", "cords"],
        "null": "The khipu's numbers are shuffled among cords of the same kind and size of number, and counted again.",
        "relation": "R4",
    },
    "colour_first": {
        "title": "Groups start with one chosen colour",
        "how": "Counts groups whose first cord has the colour you chose. Only groups that mix it with other colours count.",
        "unit": ["mixed group", "mixed groups"],
        "null": "Each group keeps its own cords, in random order (exact chance: the colour's share of the group).",
        "param": "colour",
        "in_view": True,
    },
    "colour_repeat": {
        "title": "Neighbouring groups repeat the same colour order",
        "how": "Counts neighbouring groups of equal size, every colour recorded, that have the same colours in the same order (at least two colours).",
        "unit": ["pair of groups", "pairs of groups"],
        "null": "Each group keeps its own cords, but their order inside the group is shuffled.",
        "in_view": True,
    },
    "largest_first": {
        "title": "Groups start with their largest number",
        "how": "Counts groups of three or more whose first cord holds the group's single largest number.",
        "unit": ["group", "groups"],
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
    if not isinstance(test, str) or test not in TESTS:
        raise BenchHold(f"unknown test {str(test)[:40]!r}")
    if not isinstance(params, dict):
        raise BenchHold("params must be an object")
    want = {TESTS[test]["param"]} if TESTS[test].get("param") else set()
    if set(params) != want:
        raise BenchHold(f"{test} takes {sorted(want) or 'no'} params")
    if test == "colour_first":
        colour = params["colour"]
        if not isinstance(colour, str) or colour not in colours(khipu):
            raise BenchHold(f"no hanging cord on {khipu['okr_num']} has colour {str(colour)[:40]!r}")
    return dict(params)


def _upper_tail(probabilities, observed) -> float:
    """P(count >= observed) for independent yes/no chances, exactly."""
    dist = [1.0]
    for p in probabilities:
        dist = [(dist[i] if i < len(dist) else 0.0) * (1 - p) + (dist[i - 1] * p if i else 0.0)
                for i in range(len(dist) + 1)]
    return min(1.0, sum(dist[observed:]))


def _sum_places(shape, numbers, relation) -> set[int]:
    """Cords the rule could be true for: a number above zero, and a total beside it made of known numbers, two or more above zero.

    The shuffles keep the size of every cord's number, zero included, so this set is the same in all of them."""
    def adds_up(cords) -> bool:
        return sum(numbers[i] > 0 for i in cords) >= 2

    groups, known = shape.groups, shape.group_known
    if relation == "R1":
        return {t for t, sides in shape.r1 if numbers[t] and adds_up(sides)}
    if relation == "R4":
        return {t for t, rest in shape.r4 if numbers[t] and adds_up(rest)}
    if relation == "R3":
        full = [g for g in shape.r3_groups if adds_up(groups[g])]
        return {t for t in shape.r3_targets if numbers[t] >= okr.R3_MIN_TARGET and any(shape.group_of[t] != g for g in full)}
    return {t for t, ways in shape.r2 if numbers[t] and any(
        all(known[g] for g in way) and (len(way) == 1 or all(any(numbers[i] for i in groups[g]) for g in way))
        and adds_up([i for g in way for i in groups[g]]) for way in ways)}


def _sum_rule(khipu, relation, trials, seed):
    """Count cords, not matches. One cord can match many groups when numbers repeat, and repeats alone are not sums."""
    shape = okr._Structure(khipu)
    numbers = okr._value_vector(shape)
    places = _sum_places(shape, numbers, relation)
    if not places:
        return 0, 0, None, 1.0, 1.0

    def found(values) -> int:
        return len({t for kind, t, _, _ in shape.iter_relations(values) if kind == relation})

    rng, strata, totals = random.Random(seed), shape.strata("role_depth_magnitude"), []
    for _ in range(trials):
        shuffled = list(numbers)
        for cords in strata:
            for i, donor in zip(cords, rng.sample(cords, len(cords))):
                shuffled[i] = numbers[donor]
        totals.append(found(shuffled))
    observed = found(numbers)
    # Whoever tied the cords chose the numbers, so a sum could always have been there: no count is out of reach.
    return len(places), observed, sum(totals) / trials, (1 + sum(t >= observed for t in totals)) / (trials + 1), 1 / (trials + 1)


def _first_cords(groups):
    """Groups whose first cord is a marked one, against the exact chance of that if the order inside each group were random.

    ``groups`` holds a list of True and False per group. One that is all marked, or not at all, comes out the same in any
    order, so it is left out. Otherwise a khipu with whole groups in one colour would pass, whichever cord came first."""
    groups = [g for g in groups if 0 < sum(g) < len(g)]
    if not groups:
        return 0, 0, None, 1.0, 1.0
    chances, observed = [sum(g) / len(g) for g in groups], sum(g[0] for g in groups)
    return len(groups), observed, sum(chances), _upper_tail(chances, observed), prod(chances)


def _colour_first(khipu, colour):
    return _first_cords([[c.get("color") == colour for c in g] for g in pendant_groups(khipu)])


def _colour_repeat(khipu, trials, seed):
    colours = [[c.get("color") for c in g] for g in pendant_groups(khipu)]
    pairs = [(i, i + 1) for i in range(len(colours) - 1) if len(colours[i]) == len(colours[i + 1])
             and all(all(g) and len(set(g)) >= 2 for g in colours[i:i + 2])]
    observed = sum(colours[a] == colours[b] for a, b in pairs)
    if not pairs:
        return 0, 0, None, 1.0, 1.0
    rng = random.Random(seed)
    used = sorted({i for pair in pairs for i in pair})
    totals = []
    for _ in range(trials):
        shuffled = {i: rng.sample(colours[i], len(colours[i])) for i in used}
        totals.append(sum(shuffled[a] == shuffled[b] for a, b in pairs))

    def at_least(count) -> float:
        return (1 + sum(t >= count for t in totals)) / (trials + 1)

    return len(pairs), observed, sum(totals) / trials, at_least(observed), at_least(max(1, observed, *totals))


def _largest_first(khipu):
    groups = [[okr.cord_value(c)["value"] for c in g] for g in pendant_groups(khipu)]
    return _first_cords([[v == max(g) for v in g] for g in groups if len(g) >= 3 and None not in g and g.count(max(g)) == 1])


def bar(khipu, test) -> float:
    """This rule's fixed share of the khipu's 5%. The colour rule splits its share over the khipu's colours."""
    share = ALPHA / len(TESTS)
    return share / max(1, len(colours(khipu))) if TESTS[test].get("param") else share


def run(khipu, test, params, *, seed: int | None = None, trials: int = TRIALS) -> dict:
    """Count, chance level and p-value for one rule. ``least`` is the smallest p this khipu could give, had the count been as high as it can go."""
    params = check_rule(khipu, test, params)
    if seed is None:
        seed = int(sha256_hex(canon_strict({"khipu": khipu["okr_num"], "test": test, "params": params}))[:12], 16)
    relation = TESTS[test].get("relation")
    if relation:
        places, observed, expected, p, least = _sum_rule(khipu, relation, trials, seed)
        method = f"{trials} shuffles"
    elif test == "colour_first":
        places, observed, expected, p, least = _colour_first(khipu, params["colour"])
        method = "exact"
    elif test == "colour_repeat":
        places, observed, expected, p, least = _colour_repeat(khipu, trials, seed)
        method = f"{trials} shuffles"
    else:
        places, observed, expected, p, least = _largest_first(khipu)
        method = "exact"
    return {"places": places, "observed": observed, "expected": None if expected is None else round(expected, 4),
            "p": float(f"{p:.6g}"), "least": float(f"{least:.6g}"), "method": method}


def verdict(result: dict, needed: float) -> dict:
    """Compare p with the rule's own share of the allowance. A khipu too small for the rule to pass says nothing against it."""
    if not result["places"] or result["least"] > needed:
        word = "NOT_TESTABLE"
    elif not result["observed"]:
        word = "NOT_FOUND"
    elif result["p"] <= needed:
        word = "HOLDS_UP"
    else:
        word = "COULD_BE_LUCK"
    return {"verdict": word, "bar": round(needed, 8)}
