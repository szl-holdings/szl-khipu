# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Score the first blind test again, from the raw replies.

    python3 research/okr_blind_test/score.py           # check everything and print the result
    python3 research/okr_blind_test/score.py --write   # also write result.json

It stops if a frozen file has changed, or if the frozen code no longer makes the 16 frozen prompts.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from szl_khipu import okr_khipu as okr
from szl_khipu.console import blind as console

PINS = {
    "design1.json": "70308b7dfccd55224b5673523e7db78ce7563debd31fd9b6611764c9aa2d311f",
    "design2.json": "f367c08f5c287d0e3b44d73f683dfc637870e76034c7c642fa63559ecd0bccc8",
    "design2b.json": "6ad7d70d86211b882a61c5de8d207cf74d8734fbe1bad98baede290e39efacd4",
    "replies2.jsonl": "1de9adb41cd0831216e23cb1679472f8282233655bd9f588c5e49d763a5acbf7",
    "replies2b.jsonl": "05bfe3a04523a110bf522c641db15605e873e16162e3c3597c9a8e4672e96c75",
}
SIDES = ("real", "twin")


def read_pinned(name: str, want: str) -> bytes:
    data = (HERE / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != want:
        raise SystemExit(f"{name} is not the file that was frozen")
    return data


def frozen_tasks():
    """The code that made the tasks, and the 16 tasks: each khipu's real table, then its scrambled copy."""
    design = json.loads(read_pinned("design2.json", PINS["design2.json"]))
    read_pinned("task_v2.py", design["blind_py"])
    spec = importlib.util.spec_from_file_location("okr_blind_task_v2", HERE / "task_v2.py")
    v2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v2)
    corpus = okr.load_corpus()
    if corpus["sha256"] != design["corpus"]:
        raise SystemExit("the khipu corpus is not the one that was frozen")
    tasks = []
    for name in design["khipus"]:
        built = v2.build(okr.get_khipu(corpus, name), design["seed"])
        tasks += [{"khipu": name, "side": side, "rows": built[side], "hidden": built["hidden"]} for side in SIDES]
    if [hashlib.sha256(v2.prompt(t["rows"], t["hidden"]).encode()).hexdigest() for t in tasks] != design["prompts"]:
        raise SystemExit("the tasks are not the ones that were frozen")
    return v2, design, tasks


def visible_sum(v2, task, cord) -> bool:
    """Whether one sum of a kind the prompt names, with everything else in it visible, gives this cord's number."""
    number = {r["id"]: r["value"] for r in task["rows"]}
    seen = {i for i, v in number.items() if v is not None and i not in task["hidden"]} | {cord}
    return any(cord in (target, *parts) and seen.issuperset((target, *parts)) and number[target] == sum(number[i] for i in parts)
               for _, target, parts in v2.equations(task["rows"]))


def changed(tasks) -> dict:
    """Per khipu: how many numbers above zero differ in the scrambled copy, and how many there are. A copy that hardly differs tests little."""
    out = {}
    for real, twin in zip(tasks[::2], tasks[1::2]):
        numbers = [(a["value"], b["value"]) for a, b in zip(real["rows"], twin["rows"]) if a["value"]]
        out[real["khipu"]] = [sum(a != b for a, b in numbers), len(numbers)]
    return out


def tally(v2, tasks, guesses) -> dict:
    """Totals over the khipus where both sides came back. `guesses` holds one list, or a reason, per task."""
    row = {"khipus": 0, "not_counted": {}, "per_khipu": {}, "right_from_a_visible_sum": 0,
           **{side: {"right": 0, "wrong": 0, "blank": 0} for side in SIDES}}
    for n in range(0, len(tasks), 2):
        name, pair = tasks[n]["khipu"], guesses[n:n + 2]
        missing = [f"{t['side']}: {g}" for t, g in zip(tasks[n:n + 2], pair) if isinstance(g, str)]
        if missing:
            row["not_counted"][name] = missing
            continue
        row["khipus"] += 1
        scores = []
        for task, guess in zip(tasks[n:n + 2], pair):
            answers = v2.truth(task["rows"], task["hidden"])
            s = v2.score(guess, answers)
            scores.append(s["exact"])
            for ours, theirs in (("right", "exact"), ("wrong", "wrong"), ("blank", "blank")):
                row[task["side"]][ours] += s[theirs]
            row["right_from_a_visible_sum"] += sum(
                g == a and visible_sum(v2, task, cord) for g, a, cord in zip(guess, answers, task["hidden"]))
        row["per_khipu"][name] = scores
    row["chance_of_lead"] = v2.chance_of_lead(row["per_khipu"].values())
    return row


def result() -> dict:
    v2, design, tasks = frozen_tasks()
    for name, want in PINS.items():
        read_pinned(name, want)
    models = {s["model"]: {"name": s["seat"], "guesses": [None] * len(tasks), "refused": 0} for s in design["seats"]}
    for name in ("replies2.jsonl", "replies2b.jsonl"):
        for line in (HERE / name).read_text(encoding="utf-8").splitlines():
            if line == "END":
                continue
            reply = json.loads(line)
            model, task = models[reply["model"]], tasks[reply["task"]]
            if reply["status"] != 200:
                model["refused"] += 1  # the service's output limit was lower than ours; run again under design2b.json
                continue
            if reply["data"]["done_reason"] != "stop":
                guess = "cut off before an answer"
            else:
                guess = v2.parse(reply["data"]["message"]["content"], len(task["hidden"]))
            if model["guesses"][reply["task"]] is not None:
                raise SystemExit("a task was answered twice")
            model["guesses"][reply["task"]] = guess
    return {
        "schema": "szl.okr_blind_test.result/v1",
        "design_sha256": PINS["design2.json"], "amendment_sha256": PINS["design2b.json"],
        "hidden_numbers": sum(len(t["hidden"]) for t in tasks[::2]),
        "hidden_numbers_a_visible_sum_gives": {
            side: sum(visible_sum(v2, t, cord) for t in tasks if t["side"] == side for cord in t["hidden"]) for side in SIDES},
        "numbers_changed_in_the_copy": changed(tasks),
        "models": {m["name"]: {"refused_calls": m["refused"], **tally(v2, tasks, m["guesses"])} for m in models.values()},
        "plain_code": tally(v2, tasks, [v2.sum_rule(t["rows"], t["hidden"]) for t in tasks]),
        "plain_code_improved_afterwards": tally(v2, tasks, [console.sum_rule(t["rows"], t["hidden"]) for t in tasks]),
    }


if __name__ == "__main__":
    text = json.dumps(result(), indent=1) + "\n"
    if "--write" in sys.argv[1:]:
        (HERE / "result.json").write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
