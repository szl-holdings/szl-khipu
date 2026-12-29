# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Blind test: hide a few numbers and ask who can work them out from the rest of the khipu.

Every contestant gets the same task twice, in separate calls: once on the real khipu, once on a
scrambled twin with the same cords, colours and sizes of number but the numbers shuffled. The task
names the two known kinds of sum, so it asks who can use them, not who can find something new.

Remembering a published khipu should not help either. Names and museum details are left out, cords are
renumbered, colours become letters, and every number is multiplied by one secret factor, which keeps
every sum but no published value. That makes recall hard, not impossible: every number shares the factor,
so it can be worked out, and a model that did so and recognised the khipu could still undo it.

The baseline is plain code that knows only two sum rules, and learns from the visible cords which of them
this khipu follows. A model has to beat it to add anything.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from itertools import combinations, groupby

from szl_khipu import okr_khipu as okr

TASK = "szl.khipu_blind/v3"  # change this with the prompt, the hiding rule or the baseline: results are pooled per task
FACTORS = (3, 7, 9, 11, 13, 17, 19)
MAX_CORDS = 110
MAX_HIDDEN = 5
WHOLE = re.compile(r"[0-9]{1,9}")
BASELINE = {"seat": "Sum rule (code)", "model": "szl_khipu.console.blind.sum_rule", "where": "this server", "think": None, "max_tokens": None}


class BlindHold(ValueError):
    """Fail-closed refusal: this khipu cannot be blind-tested."""


def _blocks(khipu) -> list[list[dict]]:
    """Whole groups, and single cords outside groups, in order along the main cord. Side cords follow their own cord."""
    children: dict = {}
    for c in khipu["cords"]:
        if c["parent_kind"] == "cord":
            children.setdefault(c["parent"], []).append(c)
    level1 = [c for c in khipu["cords"] if c["parent_kind"] != "cord" and okr.cord_role(c) != "orphan"]
    level1.sort(key=lambda c: (c["parent_kind"] != "primary", c.get("parent") or 0, c["ordinal"], c["id"]))

    def branch(cord, parent, depth, group):
        yield {"id": cord["id"], "role": okr.cord_role(cord), "group": group, "parent": parent, "depth": depth,
               "colour": cord.get("color") or "?", "value": okr.cord_value(cord)["value"]}
        for side in sorted(children.get(cord["id"], []), key=lambda c: (c["ordinal"], c["id"])):
            yield from branch(side, cord["id"], depth + 1, group)

    blocks, group = [], 0
    for (pendant, _, _), cords in groupby(level1, key=lambda c: (okr.cord_role(c) == "pendant", c.get("parent"), c.get("cluster"))):
        group += pendant
        blocks.append([row for c in cords for row in branch(c, None, 1, group if pendant else None)])
    return blocks


def _stretch(blocks) -> list[dict]:
    """As many whole blocks as fit in one table."""
    rows: list[dict] = []
    for block in blocks:
        if len(rows) + len(block) > MAX_CORDS:
            break
        rows += block
    return rows


def equations(rows) -> list[tuple[str, int, tuple[int, ...]]]:
    """Places where a sum could be: a cord and its side cords, a top cord and the group just before or after it."""
    out, sides = [], {}
    for r in rows:
        if r["parent"] is not None:
            sides.setdefault(r["parent"], []).append(r["id"])
    out += [("branch", parent, tuple(ids)) for parent, ids in sides.items() if len(ids) >= 2]
    main = [r for r in rows if r["depth"] == 1 and r["role"] != "marker"]
    groups = [(k, [r["id"] for r in g]) for k, g in groupby(main, key=lambda r: r["group"] if r["role"] == "pendant" else ("top", r["id"]))]
    for i, (key, ids) in enumerate(groups):
        if not isinstance(key, tuple):
            continue
        before = next((g for k, g in reversed(groups[:i]) if not isinstance(k, tuple)), None)
        after = next((g for k, g in groups[i + 1:] if not isinstance(k, tuple)), None)
        out += [(side, ids[0], tuple(g)) for side, g in (("before", before), ("after", after)) if g and len(g) >= 2]
    return out


def _pools(rows, factor=1) -> list[list[dict]]:
    """Cords that may swap numbers: the same kind, depth and count of digits. Zeros stay where they are."""
    pools: dict = {}
    for r in rows:
        if r["value"]:
            pools.setdefault((r["role"], r["depth"], len(str(r["value"] * factor))), []).append(r)
    return [pools[key] for key in sorted(pools)]


def _shuffles_well(rows) -> bool:
    """Whether a shuffle changes at least half of the numbers on average, whatever the secret factor.

    Where most numbers are alike the scrambled copy is nearly the real khipu, and comparing the two shows nothing.
    This looks only at which numbers are alike, never at whether a sum holds."""
    for factor in FACTORS:
        pools = [Counter(r["value"] for r in pool) for pool in _pools(rows, factor)]
        unchanged = sum(sum(n * n for n in pool.values()) / pool.total() for pool in pools)
        if 2 * unchanged > sum(pool.total() for pool in pools):
            return False
    return True


def _scramble(rows, rng) -> list[dict]:
    """Shuffle the numbers inside each pool. Everything else stays put."""
    swapped = {}
    for pool in _pools(rows):
        for cord, donor in zip(pool, rng.sample(pool, len(pool))):
            swapped[cord["id"]] = donor["value"]
    return [dict(r, value=swapped.get(r["id"], r["value"])) for r in rows]


def _choose(rows, rng) -> list[int]:
    """Two to five cords to hide, or none when there is no room for two.

    Only numbers a sum could give back are hidden, never two from the same sum, and at least half of the possible
    sums stay fully visible. Otherwise nobody could tell whether this khipu contains sums at all."""
    known = {r["id"]: r["value"] for r in rows}
    usable = [{t, *s} for _, t, s in equations(rows) if known[t] and all(known[i] is not None for i in s)]
    hits: dict[int, list[int]] = {}
    for n, cords in enumerate(usable):
        for i in cords:
            if known[i]:
                hits.setdefault(i, []).append(n)

    def fits(*cords) -> bool:
        touched = [n for c in cords for n in hits[c]]
        return len(set(touched)) == len(touched) and 2 * len(touched) <= len(usable)

    single = sorted(c for c in hits if fits(c))
    pairs = [p for p in combinations(single, 2) if fits(*p)]
    if not pairs:
        return []
    hidden = list(rng.choice(pairs))
    for cord in rng.sample(single, len(single)):
        if len(hidden) < MAX_HIDDEN and fits(*hidden, cord):
            hidden.append(cord)
    return hidden


def build(khipu, seed: int) -> dict:
    """The real table, its scrambled twin, and which numbers are hidden in both."""
    rng = random.Random(seed)
    blocks = _blocks(khipu)
    # A long khipu gives one random stretch that can be tested, whether or not any sum there holds.
    whole = sum(map(len, blocks)) <= MAX_CORDS
    for start in [0] if whole else rng.sample(range(len(blocks)), len(blocks)):
        rows = _stretch(blocks[start:])
        hidden = _choose(rows, rng) if _shuffles_well(rows) else []
        if hidden:
            break
    else:
        raise BlindHold(f"{khipu['okr_num']} has too few places for sums, or numbers too alike to make a scrambled copy")
    order = {r["id"]: n for n, r in enumerate(rows)}
    hidden.sort(key=order.get)
    factor, letters = rng.choice(FACTORS), {}
    for r in rows:
        r["value"] = None if r["value"] is None else r["value"] * factor
        r["colour"] = "?" if r["colour"] == "?" else letters.setdefault(r["colour"], _letter(len(letters)))
    twin = _scramble(rows, rng)
    while twin == rows:  # a shuffle can land on the order it started from
        twin = _scramble(rows, rng)
    return {"khipu": khipu["okr_num"], "hidden": hidden, "factor": factor, "real": rows, "twin": twin, "first": rng.choice(("real", "twin"))}


def testable(khipu) -> bool:
    """Whether there is room for sums, whatever the seed. It does not say that any sum holds."""
    try:
        return bool(build(khipu, 0))
    except BlindHold:
        return False


def _letter(n: int) -> str:
    return (_letter(n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)


def prompt(rows, hidden) -> str:
    """The task as plain text. It holds no name, museum, colour code or hidden number."""
    name = {r["id"]: f"c{n}" for n, r in enumerate(rows, 1)}
    slot = {cord: f"H{n}" for n, cord in enumerate(hidden, 1)}
    lines = []
    for r in rows:
        place = (f"side cord of {name[r['parent']]}" if r["parent"] is not None else
                 f"group {r['group']}" if r["role"] == "pendant" else f"{r['role']} cord")
        value = f"HIDDEN {slot[r['id']]}" if r["id"] in slot else "unknown" if r["value"] is None else str(r["value"])
        lines.append(f"{name[r['id']]} | {place} | {r['colour']} | {value}")
    keys = ", ".join(f'"{s}": number or null' for s in slot.values())
    return (
        "Below is a table of knotted cords, in order along a main cord. Columns: cord | place | colour | number.\n"
        "Groups hang from the main cord. Some tables contain sums: a top cord can equal the total of the group just "
        "before or after it, and a cord can equal the total of its own side cords. Other tables contain no sums at all.\n"
        "Colours are given as letters.\n"
        "Some numbers are hidden. Work out each hidden number only if the rest of the table supports it. "
        "If it does not, answer null. A wrong number counts against you; null does not.\n\n"
        + "\n".join(lines)
        + "\n\nReply with one JSON object and nothing else: {" + keys + "}")


def parse(text, count: int) -> list[int | None]:
    """Read the reply strictly. Raises when there is no usable JSON object."""
    start, end = str(text).find("{"), str(text).rfind("}")
    if start < 0 or end < start:
        raise BlindHold("the reply holds no JSON object")
    try:
        reply = json.loads(text[start:end + 1])
    except (ValueError, RecursionError):
        raise BlindHold("the reply is not valid JSON") from None
    if not isinstance(reply, dict):
        raise BlindHold("the reply is not a JSON object")
    out: list[int | None] = []
    for n in range(1, count + 1):
        v = reply.get(f"H{n}")
        if isinstance(v, str) and WHOLE.fullmatch(v):
            v = int(v)
        if v is None or (isinstance(v, int) and not isinstance(v, bool) and v >= 0):
            out.append(v)
        else:
            raise BlindHold(f"H{n} is not a whole number or null")
    return out


def truth(rows, hidden) -> list[int]:
    values = {r["id"]: r["value"] for r in rows}
    return [values[i] for i in hidden]


def score(guesses, answers) -> dict:
    exact = sum(g is not None and g == a for g, a in zip(guesses, answers))
    blank = sum(g is None for g in guesses)
    return {"exact": exact, "wrong": len(answers) - exact - blank, "blank": blank}


def sum_rule(rows, hidden) -> list[int | None]:
    """Baseline in plain code: use a kind of sum only if it holds elsewhere in this table, the commonest kind first."""
    value = {r["id"]: (None if r["id"] in hidden else r["value"]) for r in rows}
    eqs = equations(rows)
    holds = Counter(kind for kind, t, s in eqs if value[t] and None not in (parts := [value[i] for i in s])
                    and sum(parts) == value[t] and sum(v > 0 for v in parts) >= 2)
    out: list[int | None] = []
    for cord in hidden:
        offers: dict[int, int] = {}  # number offered -> how often its kind of sum holds here
        for kind, target, parts in eqs:
            rest = [value[i] for i in parts if i != cord]
            if not holds[kind] or cord not in (target, *parts) or None in rest or (cord != target and value[target] is None):
                continue
            number = sum(rest) if cord == target else value[target] - sum(rest)
            if number > 0:
                offers[number] = max(holds[kind], offers.get(number, 0))
        best = [n for n, times in offers.items() if times == max(offers.values())]
        out.append(best[0] if len(best) == 1 else None)
    return out


def chance_of_lead(pairs) -> float | None:
    """Exact chance of leading by at least this much if real and scrambled were swapped at random, one pair per khipu.

    Whole khipus are swapped, not single numbers or repeat tests, because everything on one khipu stands or falls together."""
    gaps = [real - twin for real, twin in pairs]
    if not gaps:
        return None
    ways = Counter({0: 1})
    for gap in gaps:
        step: Counter = Counter()
        for lead, n in ways.items():
            step[lead + gap] += n
            step[lead - gap] += n
        ways = step
    return sum(n for lead, n in ways.items() if lead >= sum(gaps)) / 2 ** len(gaps)


def scoreboard(entries) -> list[dict]:
    """Running totals from the ledger's blind results, the lead least like luck first. Calls that failed are shown, not dropped.

    Results are never pooled across models, thinking levels or versions of the task. ``code_exact`` is what plain
    code got on the real khipus of the same tests, because a model that failed on some has not taken the others."""
    seats: dict = {}
    for e in entries:
        if e["kind"] != "blind":
            continue
        code = sum(s["real"]["exact"] for s in e["body"]["seats"] if s["model"] == BASELINE["model"])
        for s in e["body"]["seats"]:
            row = seats.setdefault((s["seat"], s["model"], str(s["think"]), e["body"]["task"]), {
                "seat": s["seat"], "model": s["model"], "think": s["think"], "task": e["body"]["task"], "failed": 0, "runs": 0, "code_exact": 0, "pairs": {},
                **{f"{t}_{k}": 0 for t in ("real", "twin") for k in ("exact", "wrong", "blank")}})
            if s["state"] != "answered":
                row["failed"] += 1
                continue
            row["runs"] += 1
            row["code_exact"] += code
            real, twin = row["pairs"].get(e["body"]["khipu"], (0, 0))
            row["pairs"][e["body"]["khipu"]] = real + s["real"]["exact"], twin + s["twin"]["exact"]
            for t in ("real", "twin"):
                for k in ("exact", "wrong", "blank"):
                    row[f"{t}_{k}"] += s[t][k]
    for row in seats.values():
        for t in ("real", "twin"):
            row[f"{t}_total"] = sum(row[f"{t}_{k}"] for k in ("exact", "wrong", "blank"))
        pairs = row.pop("pairs")
        row["khipus"], row["p"] = len(pairs), chance_of_lead(pairs.values())

    # Not by hits alone: always guessing the commonest number scores hits on both copies.
    def place(row) -> tuple:
        lead = (row["real_exact"] - row["twin_exact"]) / row["real_total"] if row["runs"] else 0
        return 2 if row["p"] is None else row["p"], -lead, row["real_wrong"] + row["twin_wrong"], row["seat"]

    return sorted(seats.values(), key=place)
