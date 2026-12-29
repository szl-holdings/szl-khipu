# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""The blind test on every khipu that can be tested. research/okr_blind_test/README.md holds the plan, fixed before any call.

    python3 -m szl_khipu.console.study run --data DIR --plan COMMIT
    python3 -m szl_khipu.console.study score --data DIR

``run`` is a console without a page. It keeps a record of its own, gives each khipu one test, shows no score, and goes on where
it stopped when it is started again. ``score`` needs only that folder and asks nobody. It makes every task again from its opened
seed, compares it with what was frozen before the models were asked, reads the stored replies again and counts again.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from szl_khipu import okr_khipu as okr
from szl_khipu.chain import canon_strict, sha256_hex
from szl_khipu.console import blind, models
from szl_khipu.console.ledger import Ledger, LedgerHold, claim
from szl_khipu.console.server import Console

# The plan. Changing any of this after the first call needs a written amendment.
CORPUS = "6ef204b641826b37c320509952ed4181e93865af20f1cdfefd7516a49cf8ad0d"
TASK = "szl.khipu_blind/v3"
KHIPUS = "dee56f191763132a8bb20ac2be7f9f25d7c6a8bdffb361bf94d9466f3b3a7d38"  # digest of the 82 numbers, in the order they are asked
SEATS = (
    models.Seat("Kimi", "kimi-k3.1-pro:cloud", "Ollama cloud", think="low", max_tokens=32_000),
    models.Seat("Nemotron", "nemotron-3.5-super:cloud", "Ollama cloud", max_tokens=65_536),
)
TIMEOUT = 1800.0  # seconds. The token limits end a slow model long before, so silence this long is the service's fault
FIRST_TEST = ("KH0405", "KH0055", "KH0079", "KH0109", "KH0217", "KH0358", "KH0408", "KH0359")  # plain code was improved with these answers known
TOGETHER = {"KH0362": "KH0049"}  # a matched pair (research/okr_readings, section 6): they carry many of the same numbers, so they count as one
BAR = 0.05 / 4  # two models, two questions each
# The service was at fault, not the model, so the khipu is asked again later. Any other failure is the model's own, and stands.
NO_CHANCE = ("the model's usage limit", "the model server", "no answer within", "a different model", "internal error")
SIDES = ("real", "twin")
WAIT = 1.0
TRY_LATER = 75  # exit code


class Stop(Exception):
    """Why this ends here, in words for the person who started it."""


class Later(Stop):
    """The service is at fault. Starting this again goes on from here."""


def in_order(corpus: dict) -> list[str]:
    """The khipus in the order they are asked. The digest of the number decides, not a person."""
    order = sorted((k["okr_num"] for k in corpus["khipus"] if blind.testable(k)), key=sha256_hex)
    if (corpus["sha256"], blind.TASK, sha256_hex("\n".join(order))) != (CORPUS, TASK, KHIPUS):
        raise Stop("these are not the khipu records or the task rules that the plan was made for")
    return order


def no_chance(row: dict) -> bool:
    return row["state"] != "answered" and row["why"].startswith(NO_CHANCE)


def settled(entries) -> dict:
    """(model, khipu) -> the first test where that model had its chance, and its line there. Nothing later counts."""
    first: dict = {}
    for e in entries:
        for row in e["body"]["seats"] if e["kind"] == "blind" else ():
            if not no_chance(row):
                first.setdefault((row["seat"], e["body"]["khipu"]), (e, row))
    return first


def left(entries, order) -> list[str]:
    """The khipus still to ask. One that the service failed on waits behind the others."""
    first, tried = settled(entries), Counter(e["body"]["khipu"] for e in entries if e["kind"] == "blind")
    return sorted((k for k in order if any((s.name, k) not in first for s in SEATS)), key=lambda k: tried[k])


def keeping(path: Path):
    """Asks a model as the console does, and keeps every reply word for word. The record itself holds only their digests."""
    lock = threading.Lock()

    def ask(seat, text, *, timeout):
        line = {"model": seat.model, "prompt_sha256": sha256_hex(text)}
        try:
            reply = models.ask(seat, text, timeout=timeout)
            line["text"] = reply.text
            return reply
        except models.ModelError as exc:
            line["error"] = str(exc)
            raise
        finally:
            with lock, path.open("a", encoding="utf-8") as out:
                out.write(canon_strict(line) + "\n")
                out.flush()
                os.fsync(out.fileno())  # the record is on the disk before anything goes on, so the replies must be too

    return ask


def run(data: Path, plan: str, *, say=print) -> None:
    if not re.fullmatch("[0-9a-f]{40}", plan):
        raise Stop("give the full commit id of the published plan")
    with claim(data):
        console = Console(data, SEATS, daily_calls=10**9, timeout=TIMEOUT, ask=keeping(data / "replies.jsonl"))
        order, record = in_order(console.corpus), console.ledger.entries
        # Each seed comes from the entry before it, so no table could be made before the plan had its commit id.
        start = {"what": "plan", "commit": plan, "corpus": CORPUS, "task": TASK, "khipus": KHIPUS}
        if not record():
            console.ledger.append("freeze", start)
        if record()[0]["body"] != start:
            raise Stop("this folder holds the record of another plan")
        say(f"{len(order) - len(left(record(), order))} of {len(order)} khipus are done. No score is shown before the end.")
        while todo := left(record(), order):
            job = console.blind_test({"khipu": todo[0]})
            while job["state"] == "running":
                time.sleep(WAIT)
                job = console.job(job["id"])
            if job["state"] != "done":
                raise Stop(f"the test on {todo[0]} came to nothing: {job['why']}")
            rows = record()[-1]["body"]["seats"][:-1]
            told = ", ".join(r["seat"] + (" answered" if r["state"] == "answered" else f" failed ({r['why']})") for r in rows)
            say(f"{todo[0]}: {told}. {len(order) - len(left(record(), order))} of {len(order)} done.")
            for row in filter(no_chance, rows):
                raise Later(f"{row['seat']} never had its chance on {todo[0]}: {row['why']}. Start this again later and it goes on from here")
        say("Every khipu is done. The score can be worked out now.")


# ---------------------------------------------------------------- score


def findable(rows, hidden) -> list[bool]:
    """Which hidden numbers one visible sum gives: a place for a sum where the sum truly holds."""
    value = {r["id"]: r["value"] for r in rows}
    true = [{t, *parts} for _, t, parts in blind.equations(rows) if None not in (known := [value[p] for p in parts]) and value[t] == sum(known)]
    return [any(cord in cords for cords in true) for cord in hidden]


def trouble(line: dict, count: int) -> str | None:
    """Why this kept reply was a failure, or None for one that can be read."""
    if "text" not in line:
        return line.get("error", "internal error")
    try:
        blind.parse(line["text"], count)
    except blind.BlindHold as exc:
        return str(exc)
    return None


def check(test: dict, due: str | None, frozen: dict | None, corpus: dict, replies: dict) -> dict:
    """Make one test again from its opened seed. Stop at the first thing that differs from what was frozen or kept."""
    def need(true, what: str) -> None:
        if not true:
            raise Stop(f"entry {test['seq']} does not hold: {what}")

    body, sealed, khipu = test["body"], test["body"]["sealed"], test["body"]["khipu"]
    need(khipu == due, "another khipu was due")
    need(frozen and frozen["seq"] < test["seq"], "no test was frozen for it")
    before = frozen["body"]
    need((before["khipu"], before["corpus"], before["task"], body["task"]) == (khipu, CORPUS, TASK, TASK), "something else was frozen for it")
    need(before["answers_commit"] == sha256_hex(canon_strict(sealed)), "the opened seal is not the one that was frozen")
    need(sealed["seed"] == int(sha256_hex(f"{frozen['prev']}|{khipu}|{sealed['nonce']}")[:12], 16), "the seed does not follow from the record")
    built = blind.build(okr.get_khipu(corpus, khipu), sealed["seed"])
    answers = {side: blind.truth(built[side], built["hidden"]) for side in SIDES}
    need(before["prompts"] == {side: sha256_hex(blind.prompt(built[side], built["hidden"])) for side in SIDES}
         and (sealed["answers"], body["hidden_count"]) == (answers, len(built["hidden"])), "the seed does not give the tables that were frozen")
    asked = [s.record() for s in SEATS]
    need(before["seats"] == asked and [{k: row[k] for k in asked[0]} for row in body["seats"]] == [*asked, blind.BASELINE], "other models were asked")
    for row in body["seats"]:
        said = {side: replies.get((row["model"], before["prompts"][side]), []) for side in SIDES}
        why = {side: [trouble(line, len(built["hidden"])) for line in said[side]] for side in SIDES}
        # An internal error is the console's own fault, and can lose a reply. It must not cover up a reply that is there and failed.
        lost = row["why"] == "internal error" and [] in why.values() and not any(why["real"] + why["twin"])
        need(row["state"] == "answered" or lost or row["why"] in why["real"] + why["twin"], f"the failure of {row['seat']} is not among the stored replies")
        for side in SIDES if row["state"] == "answered" else ():
            guesses, count = row[side]["guesses"], {k: row[side][k] for k in ("exact", "wrong", "blank")}
            need(len(guesses) == len(answers[side]) and count == blind.score(guesses, answers[side]), f"the count of {row['seat']} does not follow from its guesses")
            if row["model"] == blind.BASELINE["model"]:
                need(guesses == blind.sum_rule(built[side], built["hidden"]), "plain code guesses otherwise")
            else:
                text = next((line["text"] for line in said[side] if "text" in line and sha256_hex(line["text"]) == row[side]["reply_sha256"]), None)
                need(text is not None and blind.parse(text, len(guesses)) == guesses, f"the stored reply of {row['seat']} is missing or says something else")
    return {side: findable(built[side], built["hidden"]) for side in SIDES}


def compare(tests, findable_in: dict) -> dict:
    """One model on some khipus, next to plain code on the same tables. Where the model failed it gave no number at all."""
    def side_of(row, side: str, hidden: int) -> dict:
        return row[side] if row["state"] == "answered" else {"exact": 0, "wrong": 0, "blank": hidden, "guesses": [None] * hidden}

    out = {"khipus": len(tests), "failed": 0, "hidden": 0, "findable": Counter(), "model": {s: Counter() for s in SIDES}, "plain_code": {s: Counter() for s in SIDES},
           "only_model": 0, "only_plain_code": 0, "right_without_a_sum": Counter()}
    units: dict[str, Counter] = {}
    for khipu, test, row in tests:
        body, unit = test["body"], units.setdefault(TOGETHER.get(khipu, khipu), Counter())
        hidden, code = body["hidden_count"], body["seats"][-1]
        out["failed"] += row["state"] != "answered"
        out["hidden"] += hidden
        for side in SIDES:
            pair, by_sum = {"model": side_of(row, side, hidden), "plain_code": code[side]}, findable_in[test["sha256"]][side]
            out["findable"][side] += sum(by_sum)
            out["right_without_a_sum"][side] += sum(g == a and not s for g, a, s in zip(pair["model"]["guesses"], body["sealed"]["answers"][side], by_sum))
            for who, line in pair.items():
                out[who][side].update(right=line["exact"], wrong=line["wrong"], blank=line["blank"])
                unit[who] += line["exact"] - line["wrong"]
            unit[side] += pair["model"]["exact"]
        for model, plain, true in zip(side_of(row, "real", hidden)["guesses"], code["real"]["guesses"], body["sealed"]["answers"]["real"]):
            out["only_model"] += model == true != plain
            out["only_plain_code"] += plain == true != model
    real, twin, own, plain = (sum(u[k] for u in units.values()) for k in (*SIDES, "model", "plain_code"))
    ahead = [(u["model"], u["plain_code"]) if own >= plain else (u["plain_code"], u["model"]) for u in units.values()]
    chance, one_way = blind.chance_of_lead([(u["real"], u["twin"]) for u in units.values()]), blind.chance_of_lead(ahead)
    out["real_against_scrambled"] = {"lead": real - twin, "chance": chance}
    out["net_score_against_plain_code"] = {"model": own, "plain_code": plain, "chance": None if one_way is None else min(1.0, 2 * one_way)}
    # Plain code loses points on these tables, so a model that stays silent can beat it. This asks whether the model beats silence.
    out["against_silence"] = {"lead": own, "chance": blind.chance_of_lead([(u["model"], 0) for u in units.values()])}
    out["counted_as"] = len(units)
    return out


def score(data: Path) -> dict:
    if not (data / "ledger.jsonl").is_file():
        raise Stop(f"there is no record in {data}")
    corpus = okr.load_corpus()
    entries, order = Ledger(data / "ledger.jsonl").entries(), in_order(corpus)
    if not entries or entries[0]["body"].get("what") != "plan":
        raise Stop("this is not the record of a planned test")
    replies: dict = {}
    for n, line in enumerate((data / "replies.jsonl").read_text(encoding="utf-8").splitlines() if (data / "replies.jsonl").is_file() else (), 1):
        try:
            said = json.loads(line)
        except ValueError:
            raise Stop(f"line {n} of the stored replies is damaged") from None
        replies.setdefault((said["model"], said["prompt_sha256"]), []).append(said)
    frozen = {e["sha256"]: e for e in entries if e["kind"] == "freeze" and e["body"]["what"] == "blind"}
    tests = [e for e in entries if e["kind"] == "blind"]
    findable_in = {}
    for t in tests:
        due = next(iter(left(entries[:t["seq"]], order)), None)
        findable_in[t["sha256"]] = check(t, due, frozen.pop(t["body"]["freeze"], None), corpus, replies)  # taken out, so one frozen test has one result
    first, todo = settled(entries), left(entries, order)
    out = {"schema": "szl.khipu_study/v1", "plan": entries[0]["body"]["commit"], "khipus": len(order), "done": len(order) - len(todo), "finished": not todo, "bar": BAR,
           "record": {"head": entries[-1]["sha256"], "started": entries[0]["utc"], "last": entries[-1]["utc"], "tests": len(tests)},
           "failures": [{"khipu": t["body"]["khipu"], "model": r["seat"], "why": r["why"], "asked_again": no_chance(r), "counts": first.get((r["seat"], t["body"]["khipu"]), [None])[0] is t}
                        for t in tests for r in t["body"]["seats"] if r["state"] != "answered"],
           "cut_off": [e["body"]["khipu"] for e in frozen.values()], "main": None, "first_test": None}
    if todo:
        return out
    for group, wanted in (("main", False), ("first_test", True)):
        out[group] = {s.name: compare([(k, *first[s.name, k]) for k in order if (k in FIRST_TEST) == wanted], findable_in) for s in SEATS}
    for result in out["main"].values():
        a, b, c = (result[k] for k in ("real_against_scrambled", "net_score_against_plain_code", "against_silence"))
        a["answer"] = "more on the real khipus" if a["chance"] <= BAR else "not shown"
        b["answer"] = "not shown" if b["chance"] > BAR else "better than plain code" if b["model"] > b["plain_code"] else "worse than plain code"
        c["answer"] = "better than silence" if c["chance"] <= BAR else "not shown"
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m szl_khipu.console.study", description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("run", help="ask the models about the khipus that are still missing")
    asking.add_argument("--plan", required=True, help="full commit id of the published plan")
    for command in (asking, commands.add_parser("score", help="check a finished record and work out the result")):
        command.add_argument("--data", required=True, type=Path, help="folder with the test's own record")
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            run(args.data, args.plan, say=lambda text: print(text, flush=True))
        else:
            print(json.dumps(score(args.data), indent=1))
    except (Stop, LedgerHold, okr.OkrHold) as why:
        print(f"Stopped: {why}.", file=sys.stderr)
        return TRY_LATER if isinstance(why, Later) else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
