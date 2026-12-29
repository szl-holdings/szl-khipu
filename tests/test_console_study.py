# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""The planned blind test of every testable khipu, run on a few of them with stand-in models. No real model is ever asked."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
import unittest.mock
from collections import Counter
from itertools import product
from pathlib import Path

from szl_khipu import okr_khipu as okr
from szl_khipu.chain import ZERO, canon_strict, sha256_hex
from szl_khipu.console import blind, ledger, models, server, study

ROOT = Path(__file__).resolve().parents[1]
CORPUS = okr.load_corpus()
PLAN = "a" * 40
# Two of the first test, a matched pair, and four more.
FEW = ("KH0405", "KH0079", "KH0049", "KH0362", "KH0229", "KH0083", "KH0193", "KH0587")
OLD = ("KH0405", "KH0079")


def right(true, side):
    return true if side == "real" else [n + 1 for n in true]


class ThePlan(unittest.TestCase):
    def test_it_is_about_the_82_khipus_and_says_which_belong_together(self):
        order = study.in_order(CORPUS)
        self.assertEqual((len(order), len(set(order) - set(study.FIRST_TEST))), (82, 75))
        first = json.loads((ROOT / "research/okr_blind_test/design2.json").read_text(encoding="utf-8"))
        self.assertEqual(study.FIRST_TEST, tuple(first["khipus"]))
        matched = json.loads((ROOT / "research/okr_readings/matching_khipus_v1.json").read_text(encoding="utf-8"))["pairs"]
        self.assertEqual([{p["a"], p["b"]} for p in matched if {p["a"], p["b"]} <= set(order)], [{a, b} for a, b in study.TOGETHER.items()])

    def test_other_records_or_other_rules_are_refused(self):
        with self.assertRaisesRegex(study.Stop, "not the khipu records or the task rules"):
            study.in_order({**CORPUS, "sha256": "0" * 64})
        with unittest.mock.patch.object(blind, "TASK", "szl.khipu_blind/v4"), self.assertRaises(study.Stop):
            study.in_order(CORPUS)


class Study(unittest.TestCase):
    def setUp(self):
        server._index(CORPUS)  # keep the real list of testable khipus for the other tests
        self.data = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data, True)
        self.known, self.asked, self.lines = {}, [], []
        self.script = lambda who, khipu, side, true: right(true, side)
        self.order = sorted(FEW, key=sha256_hex)
        build = blind.build

        def watched(khipu, seed):
            built = build(khipu, seed)
            for side in study.SIDES:
                self.known[blind.prompt(built[side], built["hidden"])] = built["khipu"], side, blind.truth(built[side], built["hidden"])
            return built

        for where, name, value in ((blind, "build", watched), (blind, "testable", lambda k: k["okr_num"] in FEW), (models, "ask", self.ask),
                                   (study, "KHIPUS", sha256_hex("\n".join(self.order))), (study, "WAIT", 0.005)):
            patch = unittest.mock.patch.object(where, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, seat, text, *, timeout):
        khipu, side, true = self.known[text]
        self.asked.append((seat.name, khipu, side))
        self.patience = timeout
        said = self.script(seat.name, khipu, side, true)
        if isinstance(said, str):
            raise models.ModelError(said, "words of the server that must not be kept")
        if isinstance(said, bytes):
            return models.Reply(said.decode(), 0.01, 10, 5)
        return models.Reply(json.dumps({f"H{n}": number for n, number in enumerate(said, 1)}), 0.01, 10, 5)

    def run_it(self, plan=PLAN):
        study.run(self.data, plan, say=self.lines.append)

    def entries(self):
        return [json.loads(line) for line in (self.data / "ledger.jsonl").read_text().splitlines()]

    def results(self):
        return [e["body"] for e in self.entries() if e["kind"] == "blind"]

    def test_it_can_ask_about_all_82_in_one_day_and_wait_for_a_slow_model(self):
        with unittest.mock.patch.object(study, "Console", wraps=study.Console) as console:
            self.run_it()
        self.assertGreater(console.call_args.kwargs["daily_calls"], 10 * 82 * 4)
        self.assertEqual(self.patience, study.TIMEOUT)

    def test_the_result_is_what_a_plain_count_gives(self):
        def script(who, khipu, side, true):
            if who == "Kimi":
                return "the answer was cut off" if khipu == "KH0229" and side == "twin" else right(true, side)
            return [None] * len(true) if khipu != "KH0083" else right(true, "real")

        self.script = script
        self.run_it()
        self.assertEqual([b["khipu"] for b in self.results()], self.order)
        self.assertEqual(self.lines[0], "0 of 8 khipus are done. No score is shown before the end.")
        self.assertIn("KH0229: Kimi failed (the answer was cut off), Nemotron answered. ", "\n".join(self.lines))
        self.assertFalse([line for line in self.lines if "right" in line or "wrong" in line])
        got = study.score(self.data)
        self.assertEqual((got["plan"], got["khipus"], got["done"], got["finished"]), (PLAN, 8, 8, True))
        self.assertEqual(got["failures"], [{"khipu": "KH0229", "model": "Kimi", "why": "the answer was cut off", "asked_again": False, "counts": True}])
        self.assertEqual((got["cut_off"], got["record"]["tests"]), ([], 8))

        tests = {b["khipu"]: b for b in self.results()}
        for group, khipus in (("main", [k for k in self.order if k not in OLD]), ("first_test", [k for k in self.order if k in OLD])):
            hidden = {k: tests[k]["hidden_count"] for k in khipus}
            code = {k: tests[k]["seats"][-1] for k in khipus}
            for who, result in got[group].items():
                answered = {k: n for k, n in hidden.items() if (who, k) != ("Kimi", "KH0229")}
                if who == "Kimi":
                    real, twin = Counter(right=sum(answered.values())), Counter(wrong=sum(answered.values()))
                    gaps, net = {k: answered.get(k, 0) for k in khipus}, dict.fromkeys(khipus, 0)
                else:
                    both = hidden.get("KH0083", 0)
                    real = twin = Counter(right=both)
                    gaps, net = dict.fromkeys(khipus, 0), {k: 2 * both if k == "KH0083" else 0 for k in khipus}
                for side, count in (("real", real), ("twin", twin)):
                    count["blank"] = sum(hidden.values()) - count["right"] - count["wrong"]
                    self.assertEqual({k: v for k, v in result["model"][side].items() if v}, {k: v for k, v in count.items() if v}, (group, who, side))
                    for word, key in (("right", "exact"), ("wrong", "wrong"), ("blank", "blank")):
                        self.assertEqual(result["plain_code"][side][word], sum(c[side][key] for c in code.values()))
                self.assertEqual((result["khipus"], result["failed"], result["hidden"]), (len(khipus), len(khipus) - len(answered), sum(hidden.values())))
                right_on = answered if who == "Kimi" else {k: n for k, n in hidden.items() if k == "KH0083"}
                tables = {k: blind.build(okr.get_khipu(CORPUS, k), tests[k]["sealed"]["seed"]) for k in khipus}
                self.assertEqual(result["findable"], {side: sum(sum(study.findable(t[side], t["hidden"])) for t in tables.values()) for side in study.SIDES})
                unaided = {side: sum(not by_sum for k, t in tables.items() if k in right_on for by_sum in study.findable(t[side], t["hidden"])) for side in study.SIDES}
                self.assertEqual({s: result["right_without_a_sum"][s] for s in study.SIDES}, {"real": unaided["real"], "twin": 0 if who == "Kimi" else unaided["twin"]})
                found = {k: [g == a for g, a in zip(code[k]["real"]["guesses"], tests[k]["sealed"]["answers"]["real"])] for k in khipus}
                self.assertEqual((result["only_model"], result["only_plain_code"]), (sum(found[k].count(False) for k in right_on), sum(found[k].count(True) for k in khipus if k not in right_on)))
                plain = {k: sum(c[s]["exact"] - c[s]["wrong"] for s in study.SIDES) for k, c in code.items()}
                self.assertEqual(result["counted_as"], len(khipus) - (group == "main"))
                for key, by_khipu, sides in (("real_against_scrambled", gaps, 1), ("against_silence", net, 1),
                                             ("net_score_against_plain_code", {k: net[k] - plain[k] for k in khipus}, 2)):
                    units = Counter()
                    for k, gap in by_khipu.items():
                        units["pair" if k in ("KH0049", "KH0362") else k] += gap
                    total = sum(units.values())
                    if sides == 2:
                        self.assertEqual((result[key]["model"], result[key]["plain_code"]), (sum(net.values()), sum(plain.values())))
                    else:
                        self.assertEqual(result[key]["lead"], total)
                    signs = list(product((1, -1), repeat=len(units)))
                    as_far = sum(sum(s * g for s, g in zip(sign, units.values())) >= (abs(total) if sides == 2 else total) for sign in signs)
                    self.assertAlmostEqual(result[key]["chance"], min(1, sides * as_far / len(signs)))
        self.assertEqual(got["main"]["Kimi"]["real_against_scrambled"]["answer"], "not shown", "four khipus and one that failed cannot reach 1.25%")

    def test_enough_khipus_do_reach_an_answer(self):
        self.addCleanup(setattr, study, "BAR", study.BAR)
        study.BAR = 0.1
        self.script = lambda who, khipu, side, true: right(true, side) if who == "Kimi" else [n + 1 for n in true]
        self.run_it()
        main = study.score(self.data)["main"]
        self.assertEqual(main["Kimi"]["real_against_scrambled"]["answer"], "more on the real khipus")
        self.assertEqual(main["Nemotron"]["real_against_scrambled"]["answer"], "not shown")
        self.assertEqual(main["Nemotron"]["net_score_against_plain_code"]["answer"], "worse than plain code")
        self.assertEqual(main["Nemotron"]["against_silence"]["answer"], "not shown")
        self.assertEqual(study.score(self.data)["first_test"]["Kimi"]["real_against_scrambled"].get("answer"), None, "not part of the result")

    def test_a_silent_model_beats_plain_code_but_not_silence(self):
        # Plain code guesses wrong on every khipu here, as it does on most of the 82.
        self.addCleanup(setattr, study, "BAR", study.BAR)
        study.BAR = 0.1
        self.script = lambda who, khipu, side, true: [None] * len(true) if who == "Kimi" else right(true, "real")
        with unittest.mock.patch.object(blind, "sum_rule", lambda rows, hidden: [1] * len(hidden)):
            self.run_it()
            main = study.score(self.data)["main"]
        self.assertEqual([main[who]["net_score_against_plain_code"]["answer"] for who in ("Kimi", "Nemotron")], ["better than plain code"] * 2)
        self.assertEqual(main["Kimi"]["against_silence"], {"lead": 0, "chance": 1.0, "answer": "not shown"})
        self.assertEqual(main["Nemotron"]["against_silence"]["answer"], "better than silence")

    def test_one_sum_gives_what_the_scorer_calls_findable(self):
        rows = [{"id": n, "parent": None, "depth": 1, "group": g, "role": "pendant" if g else "top", "value": v}
                for n, (g, v) in enumerate(((1, 3), (1, 4), (None, 7), (2, 5), (2, 6), (None, 12)), 1)]
        self.assertEqual(study.findable(rows, range(1, 7)), [True, True, True, False, False, False])

    def test_a_reply_that_cannot_be_read_stands_as_a_failure(self):
        self.script = lambda who, khipu, side, true: b"I would rather not say" if (who, khipu) == ("Kimi", "KH0083") else right(true, side)
        self.run_it()
        self.assertEqual(study.score(self.data)["failures"], [{"khipu": "KH0083", "model": "Kimi", "why": "the reply holds no JSON object", "asked_again": False, "counts": True}])

    def test_an_error_of_the_console_itself_does_not_spoil_the_record(self):
        first = self.order[0]
        ask, broken, whole_open = self.ask, [first], Path.open

        def dies(seat, text, *, timeout):
            if seat.name == "Kimi" and self.known[text][0] in broken:
                if any((who, khipu) == ("Kimi", first) for who, khipu, _ in self.asked):  # its second table
                    broken.clear()
                    raise RuntimeError("nobody expected this")
            return ask(seat, text, timeout=timeout)

        def full_disk(path, mode="r", *args, **kwargs):
            if path.name == "replies.jsonl" and mode == "a" and broken:
                broken.clear()
                raise OSError(28, "No space left on device")
            return whole_open(path, mode, *args, **kwargs)

        quiet = unittest.mock.patch.object(study.threading, "excepthook", lambda *_: None)
        for what, patch in (("a call that dies", unittest.mock.patch.object(models, "ask", dies)), ("a reply that cannot be kept", unittest.mock.patch.object(Path, "open", full_disk))):
            with self.subTest(what), patch, quiet:
                broken[:], self.asked = [first], []
                self.data = Path(tempfile.mkdtemp(dir=self.data))
                with self.assertRaisesRegex(study.Later, "never had its chance on .*: internal error"):
                    self.run_it()
                self.run_it()
                got = study.score(self.data)
                self.assertEqual((got["finished"], [(f["khipu"], f["why"], f["asked_again"], f["counts"]) for f in got["failures"]]), (True, [(first, "internal error", True, False)]))

    def test_trouble_at_the_service_costs_nobody_a_khipu(self):
        first, second = self.order[:2]
        spent = ["the model's usage limit was reached (HTTP 429)", "the model server answered HTTP 503", "no answer within 1800 seconds"]

        def script(who, khipu, side, true):
            if who == "Nemotron" and khipu == first and spent:
                return spent.pop(0)
            # Kimi is right the first time it sees the first khipu and wrong when that one comes again.
            again = who == "Kimi" and khipu == first and self.asked.count((who, khipu, side)) > 1
            return [n + 1 for n in true] if again else right(true, side)

        self.script = script
        for stop, done in ((f"Nemotron never had its chance on {first}: the model's usage limit", 0), (f"Nemotron never had its chance on {first}: the model server answered", 7),
                           (f"Nemotron never had its chance on {first}: no answer within", 7)):
            with self.assertRaisesRegex(study.Later, stop.replace("(", r"\(")):
                self.run_it()
            half = study.score(self.data)
            self.assertEqual((half["done"], half["finished"], half["main"], half["first_test"]), (done, False, None, None))
        self.run_it()
        self.assertEqual([b["khipu"] for b in self.results()], [first, *self.order[1:], first, first, first], "it waits behind the others")
        self.assertEqual(sum(who == "Kimi" and khipu == second for who, khipu, _ in self.asked), 2, "a khipu that is done is not asked again")
        got = study.score(self.data)
        self.assertEqual([(f["model"], f["asked_again"], f["counts"]) for f in got["failures"]], [("Nemotron", True, False)] * 3)
        self.assertNotIn("must not be kept", (self.data / "ledger.jsonl").read_text() + (self.data / "replies.jsonl").read_text())
        for group in ("main", "first_test"):
            for who in ("Kimi", "Nemotron"):
                self.assertEqual((got[group][who]["model"]["real"]["right"], got[group][who]["failed"]), (got[group][who]["hidden"], 0), "Kimi's first answers count")
        asked = len(self.asked)
        self.run_it()
        self.assertEqual((len(self.asked), self.lines[-1]), (asked, "Every khipu is done. The score can be worked out now."))

    def test_a_console_beside_it_shows_how_far_it_is_and_the_result_only_at_the_end(self):
        page = server.Console(self.data / "page", (), study=self.data)
        self.assertIsNone(page.study(), "nothing to show before it has started")
        self.assertIsNone(server.Console(self.data / "other", ()).study())
        self.script = lambda who, khipu, side, true: "the model's usage limit was reached (HTTP 429)" if len(self.asked) > 9 else right(true, side)
        with self.assertRaises(study.Later):
            self.run_it()
        with unittest.mock.patch.object(study, "score", wraps=study.score) as score:
            seen = page.study()
            self.assertEqual((seen["done"], seen["khipus"], seen["main"], seen["waiting"]), (2, 8, None, "the model's usage limit was reached (HTTP 429)"))
            self.assertEqual(page.study(), seen)
            self.assertEqual(score.call_count, 1, "the record is checked again only when it has grown")
            self.script = lambda who, khipu, side, true: right(true, side)
            self.run_it()
            seen = page.study()
        self.assertEqual((seen.pop("waiting"), seen), (None, study.score(self.data)))
        self.assertEqual(seen["main"]["Kimi"]["model"]["real"]["right"], seen["main"]["Kimi"]["hidden"])
        replies = self.data / "replies.jsonl"
        kept = replies.read_text()
        for damaged, why in ((kept.replace("H1", "H9"), "entry 2 does not hold"), (kept[:-9], "")):
            replies.write_text(damaged)
            with self.assertRaises(server.RequestRejected) as refused:
                server.Console(self.data / "page", (), study=self.data).study()
            self.assertEqual(refused.exception.status, 503)
            self.assertIn(f"the record of this test does not check out: {why}", str(refused.exception.payload()))

    def test_a_run_that_was_killed_goes_on_and_the_gap_is_listed(self):
        self.script = lambda who, khipu, side, true: [None] * len(true)
        self.run_it()
        lines = (self.data / "ledger.jsonl").read_text().splitlines(True)
        (self.data / "ledger.jsonl").write_text("".join(lines[:-1]))  # the last test was frozen, and then the power went
        self.assertEqual(study.score(self.data)["cut_off"], [self.order[-1]])
        self.run_it()
        got = study.score(self.data)
        self.assertEqual((got["finished"], got["cut_off"], got["record"]["tests"]), (True, [self.order[-1]], 8))

    def test_what_was_changed_afterwards_does_not_pass(self):
        self.run_it()
        book, replies = self.data / "ledger.jsonl", self.data / "replies.jsonl"
        whole, said = book.read_text(), replies.read_text()
        study.score(self.data)

        def last(change, before=lambda body: None):
            """Change the last result, or what was frozen for it, and give both digests that fit, as someone who knows the format would."""
            *rest, frozen, test = self.entries()
            before(frozen["body"])
            frozen["sha256"] = test["prev"] = test["body"]["freeze"] = ledger.digest(frozen)
            change(test["body"])
            test["sha256"] = ledger.digest(test)
            return "".join(canon_strict(e) + "\n" for e in (*rest, frozen, test))

        def guess(body):
            row = body["seats"][0]["twin"]
            row["guesses"] = body["sealed"]["answers"]["twin"]
            row.update(blind.score(row["guesses"], row["guesses"]))

        def drop(body):
            row = body["seats"][1]["real"]
            row["guesses"] = row["guesses"][:1]
            row.update(blind.score(row["guesses"], body["sealed"]["answers"]["real"]))

        for why, text in (("contents do not match the digest", whole.replace('"exact":0', '"exact":1', 1)),
                          ("the count of Nemotron", last(drop)),
                          ("the seed does not give the tables", last(lambda body: body.update(hidden_count=body["hidden_count"] + 1))),
                          ("something else was frozen", last(lambda body: None, lambda before: before.update(corpus="0" * 64))),
                          ("something else was frozen", last(lambda body: body.update(task="szl.khipu_blind/v2"))),
                          ("the stored reply of Kimi", last(guess)),
                          ("the count of Kimi", last(lambda body: body["seats"][0]["real"].update(exact=0, blank=body["hidden_count"]))),
                          ("plain code guesses otherwise", last(lambda body: body["seats"][-1]["real"].update(guesses=[1] * body["hidden_count"], exact=0, wrong=body["hidden_count"], blank=0))),
                          ("the opened seal", last(lambda body: body["sealed"].update(factor=5))),
                          ("other models", last(lambda body: body["seats"][0].update(model="another"))),
                          ("the failure of Nemotron", last(lambda body: body["seats"].__setitem__(1, {**study.SEATS[1].record(), "state": "failed", "why": "the model server answered HTTP 503"}))),
                          ("the failure of Nemotron", last(lambda body: body["seats"].__setitem__(1, {**study.SEATS[1].record(), "state": "failed", "why": "internal error"}))),
                          ("another khipu was due", last(lambda body: body.update(khipu=self.order[0]))),
                          ("no test was frozen", last(lambda body: body.update(freeze="0" * 64)))):
            book.write_text(text)
            with self.subTest(why), self.assertRaisesRegex((study.Stop, ledger.LedgerHold), why):
                study.score(self.data)
        book.write_text(whole)
        for altered in (said.replace("H1", "H9", 1), said.replace('"text":"{', '"text":"Sure. {', 1)):  # another number, or only other words
            self.assertNotEqual(altered, said)
            replies.write_text(altered)
            with self.assertRaisesRegex(study.Stop, "the stored reply of"):
                study.score(self.data)
        replies.write_text(said[:-9])
        with self.assertRaisesRegex(study.Stop, f"line {said.count(chr(10))} of the stored replies is damaged"):
            study.score(self.data)

    def test_a_failure_of_the_model_cannot_be_called_an_internal_error(self):
        # Called that, it would be asked again until the answer suits.
        self.script = lambda who, khipu, side, true: b"I would rather not say" if (who, khipu) == ("Kimi", self.order[-1]) else right(true, side)
        self.run_it()
        *rest, test = self.entries()
        test["body"]["seats"][0]["why"] = "internal error"
        test["sha256"] = ledger.digest(test)
        (self.data / "ledger.jsonl").write_text("".join(canon_strict(e) + "\n" for e in (*rest, test)))
        with self.assertRaisesRegex(study.Stop, "the failure of Kimi is not among the stored replies"):
            study.score(self.data)

    def test_a_seed_someone_picked_does_not_pass(self):
        self.script = lambda who, khipu, side, true: [None] * len(true)
        self.run_it()
        *rest, frozen, test = self.entries()
        body, before = test["body"], frozen["body"]
        built = blind.build(okr.get_khipu(CORPUS, body["khipu"]), 12345)
        answers = {side: blind.truth(built[side], built["hidden"]) for side in study.SIDES}
        body["sealed"].update(seed=12345, factor=built["factor"], answers=answers)
        body["hidden_count"] = len(built["hidden"])
        before["prompts"] = {side: sha256_hex(blind.prompt(built[side], built["hidden"])) for side in study.SIDES}
        said = json.dumps({"H1": None})
        for row in body["seats"]:
            for side in study.SIDES:
                guesses = [None] * len(built["hidden"]) if row["model"] != blind.BASELINE["model"] else blind.sum_rule(built[side], built["hidden"])
                row[side].update(blind.score(guesses, answers[side]), guesses=guesses)
                if row["model"] != blind.BASELINE["model"]:
                    row[side]["reply_sha256"] = sha256_hex(said)
                    with (self.data / "replies.jsonl").open("a") as out:
                        out.write(json.dumps({"model": row["model"], "prompt_sha256": before["prompts"][side], "text": said}) + "\n")

        def forged():
            before["answers_commit"] = sha256_hex(canon_strict(body["sealed"]))
            frozen["sha256"] = test["prev"] = body["freeze"] = ledger.digest(frozen)
            test["sha256"] = ledger.digest(test)
            (self.data / "ledger.jsonl").write_text("".join(canon_strict(e) + "\n" for e in (*rest, frozen, test)))
            return study.score(self.data)

        with self.assertRaisesRegex(study.Stop, "the seed does not follow from the record"):
            forged()
        # Everything else about the forgery fits: with the seed the record gives, only its tables are wrong.
        body["sealed"]["seed"] = int(sha256_hex(f"{frozen['prev']}|{body['khipu']}|{body['sealed']['nonce']}")[:12], 16)
        with self.assertRaisesRegex(study.Stop, "the seed does not give the tables"):
            forged()

    def test_the_plan_comes_first_and_stays(self):
        with self.assertRaisesRegex(study.Stop, "full commit id"):
            self.run_it("main")
        self.assertFalse(self.asked)
        self.run_it()
        start = self.entries()[0]
        self.assertEqual((start["prev"], start["kind"], start["body"]["what"], start["body"]["commit"]), (ZERO, "freeze", "plan", PLAN))
        with self.assertRaisesRegex(study.Stop, "the record of another plan"):
            self.run_it("b" * 40)
        with ledger.claim(self.data), self.assertRaisesRegex(ledger.LedgerHold, "already using"):
            self.run_it()

    def test_the_command_says_what_happened(self):
        def command(*args):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                status = study.main([*args, "--data", str(self.data)])
            return status, out.getvalue(), err.getvalue()

        self.assertEqual(command("score"), (2, "", f"Stopped: there is no record in {self.data}.\n"))
        self.script = lambda who, *_: "the model server could not be reached"
        status, out, err = command("run", "--plan", PLAN)
        self.assertEqual((status, out.count("\n"), "Start this again later" in err), (study.TRY_LATER, 2, True))
        self.script = lambda who, khipu, side, true: [None] * len(true)
        self.assertEqual(command("run", "--plan", PLAN)[::2], (0, ""))
        status, out, _ = command("score")
        self.assertEqual((status, json.loads(out)["finished"]), (0, True))


if __name__ == "__main__":
    unittest.main()
