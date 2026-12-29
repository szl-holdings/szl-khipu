# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""HTTP back end for the khipu console. Standard library only, loopback by default.

Two rules shape it. Nothing is counted before the rule that asks for it is on the ledger, and a
model call that fails is stored and shown as failed. A run cut off by a restart stays on the
ledger as a frozen test with no result, and the page counts it.
"""
from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from szl_khipu import okr_khipu as okr
from szl_khipu.chain import ZERO, canon_strict, sha256_hex
from szl_khipu.console import bench, blind, models
from szl_khipu.console.ledger import Ledger, LedgerHold, claim, knot_receipt
from szl_khipu.http_body import RequestRejected, read_json_object

HERE = Path(__file__).resolve().parent
ASSETS = {
    "/": (HERE / "index.html", "text/html; charset=utf-8"),
    "/console.css": (HERE / "console.css", "text/css; charset=utf-8"),
    "/console.js": (HERE / "console.js", "text/javascript; charset=utf-8"),
    "/szl/szl-design-system.css": (HERE.parent / "szl" / "szl-design-system.css", "text/css; charset=utf-8"),
    "/szl/logos/szl_favicon.svg": (HERE.parent / "szl" / "logos" / "szl_favicon.svg", "image/svg+xml"),
}
SECURITY_HEADERS = {
    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "cache-control": "no-store",
}
# Measured 2026-12-28. The service stops Kimi at 32,768 output tokens, which its own thinking level used up without an
# answer; at "low" it answered 17 of 17 within 4,000. Nemotron may write 65,536 and refuses a call that asks for more.
DEFAULT_SEATS = (
    models.Seat("Kimi", "kimi-k3.1-pro:cloud", "Ollama cloud", think="low", max_tokens=32_000),
    models.Seat("Nemotron", "nemotron-3.5-super:cloud", "Ollama cloud", max_tokens=65_536),
)
SUGGEST_MAX = 3
REASON_MAX = 240


def reject(status: int, reason: str) -> RequestRejected:
    return RequestRejected(status, reason)


_INDEX: dict[str, list[dict]] = {}


def _index(corpus) -> list[dict]:
    """One row per khipu for the picker."""
    if corpus["sha256"] not in _INDEX:
        _INDEX[corpus["sha256"]] = sorted(({"id": k["okr_num"], "name": k["investigator_num"] or "", "museum": k["museum"] or "",
                                            "cords": len(k["cords"]), "blind": blind.testable(k)} for k in corpus["khipus"]), key=lambda r: r["id"])
    return _INDEX[corpus["sha256"]]


class Console:
    """Everything the page can ask for. No HTTP in here, so tests can call it directly."""

    def __init__(self, data_dir: Path, seats=DEFAULT_SEATS, *, daily_calls: int = 60, timeout: float = 600.0, ask=models.ask, study: Path | None = None):
        self.corpus = okr.load_corpus()
        self.ledger = Ledger(Path(data_dir) / "ledger.jsonl")
        self.seats = tuple(seats)
        names = [s.name for s in self.seats] + ["person", blind.BASELINE["seat"]]
        if len(set(names)) != len(names):
            raise ValueError("seat names must differ from each other, from 'person' and from the plain-code contestant")
        self.daily_calls, self.timeout, self._ask = daily_calls, timeout, ask
        self._jobs: dict[str, dict] = {}
        self._work = threading.Lock()  # freeze, look and job bookkeeping are serialised
        self._running: str | None = None
        self._study, self._studied, self._reading = study, (None, None), threading.Lock()
        self._index = _index(self.corpus)
        # Scholars know a khipu by its recorder's number: KH0405 is UR166, and KH0001 is LL01, UR176 or "LL01/UR176".
        self._names = {name.strip().upper(): k["okr_num"] for k in self.corpus["khipus"] for known in (k["investigator_num"], k["other_names"])
                       if known for name in (known, *re.split("[/,]", known))}

    # ---------------------------------------------------------------- reading

    def khipu(self, key) -> dict:
        try:
            return okr.get_khipu(self.corpus, self._names.get(str(key).strip().upper(), key))
        except (okr.OkrHold, KeyError, TypeError, ValueError):
            raise reject(404, f"no khipu called {str(key)[:20]!r} in the corpus") from None

    def index(self) -> dict:
        return {"khipus": self._index, "corpus": self.source(), "seats": [s.record() for s in self.seats]}

    def source(self) -> dict:
        return {"sha256": self.corpus["sha256"], "khipus": len(self.corpus["khipus"]), "doi": okr.OKR_DOI, "license": okr.OKR_LICENSE}

    def detail(self, key) -> dict:
        """One khipu for the page. Its knots and numbers are held back until someone has asked for them on the record."""
        k = self.khipu(key)
        numbers = self._numbers_shown(k["okr_num"])
        label = {c["id"]: f"c{n}" for n, c in enumerate(k["cords"], 1)}
        group_of = {c["id"]: n for n, g in enumerate(bench.pendant_groups(k), 1) for c in g}
        cords = []
        for c in k["cords"]:
            v = okr.cord_value(c)
            cords.append({"label": label[c["id"]], "role": okr.cord_role(c), "group": group_of.get(c["id"]),
                          "parent": label.get(c["parent"]) if c["parent_kind"] == "cord" else None, "ordinal": c["ordinal"],
                          "primary": c.get("parent") if c["parent_kind"] == "primary" else None,
                          "colour": c.get("color") or "", "rgb": c.get("rgb"), "length": c.get("length") or None,
                          "value": v["value"] if numbers else None, "broken": v["broken"],
                          "knots": [[n["type"], n["value"], n.get("turns")] for n in c.get("knots") or []] if numbers else []})
        colours = Counter(c.get("color") for g in bench.pendant_groups(k) for c in g if c.get("color"))
        return {"id": k["okr_num"], "name": k["investigator_num"] or "", "museum": k["museum"] or "",
                "provenance": k["provenance"] or "", "country": k["country"] or "", "cords": cords,
                "groups": len(bench.pendant_groups(k)), "colours": colours.most_common(), "numbers": numbers,
                "rules": [dict(self._rule_view(e), id=e["sha256"]) for e in self._rules(k["okr_num"])],
                "blind": self._latest("blind", k["okr_num"]), "ideas": self._latest("suggest", k["okr_num"])}

    def _rules(self, khipu: str) -> list[dict]:
        return [e for e in self.ledger.entries() if e["kind"] == "freeze" and e["body"]["what"] == "rule" and e["body"]["khipu"] == khipu]

    def _latest(self, kind: str, khipu: str) -> dict | None:
        return next((e for e in reversed(self.ledger.entries()) if e["kind"] == kind and e["body"]["khipu"] == khipu), None)

    def _result(self, freeze: str) -> dict | None:
        return next((e for e in self.ledger.entries() if e["kind"] in ("look", "blind") and e["body"]["freeze"] == freeze), None)

    def _rule_view(self, e: dict) -> dict:
        done = self._result(e["sha256"])
        return {"test": e["body"]["test"], "params": e["body"]["params"], "title": bench.TESTS[e["body"]["test"]]["title"],
                "by": e["body"]["by"], "numbers_shown": e["body"]["numbers_shown"], "utc": e["utc"], "seq": e["seq"],
                "result": done and done["body"]["result"], "verdict": done and done["body"]["verdict"]}

    # ---------------------------------------------------------------- freeze, then look

    def _numbers_shown(self, khipu: str) -> bool:
        """Whether this console has already given out the khipu's numbers. A blind test's result holds some of them."""
        return any(e["kind"] in ("show", "blind") and e["body"]["khipu"] == khipu for e in self.ledger.entries())

    def show(self, body: dict) -> dict:
        """Give out a khipu's knots and numbers. The first time goes on the record, so later rules cannot claim otherwise."""
        k = self.khipu(body.get("khipu"))
        with self._work:
            if not self._numbers_shown(k["okr_num"]):
                self.ledger.append("show", {"khipu": k["okr_num"], "corpus": self.corpus["sha256"]})
        return self.detail(k["okr_num"])

    def freeze(self, body: dict) -> tuple[int, dict]:
        if set(body) - {"khipu", "test", "params", "by"}:
            raise reject(400, "a rule takes khipu, test, params and by; nothing else")
        k = self.khipu(body.get("khipu"))
        try:
            params = bench.check_rule(k, body.get("test"), body.get("params", {}))
        except bench.BenchHold as exc:
            raise reject(400, str(exc)) from None
        by = body.get("by", "person")
        if by not in ("person", *(s.name for s in self.seats)):
            raise reject(400, "by must be person or a model on this console")
        with self._work:
            for e in self._rules(k["okr_num"]):
                if e["body"]["test"] == body["test"] and e["body"]["params"] == params:
                    return 200, {"id": e["sha256"], "already": True, **self._rule_view(e)}
            entry = self.ledger.append("freeze", {
                "what": "rule", "khipu": k["okr_num"], "corpus": self.corpus["sha256"], "test": body["test"], "params": params,
                "by": by, "numbers_shown": self._numbers_shown(k["okr_num"])})
        return 201, {"id": entry["sha256"], "already": False, **self._rule_view(entry)}

    def look(self, body: dict) -> dict:
        frozen = self.ledger.get(str(body.get("id")))
        if not frozen or frozen["kind"] != "freeze" or frozen["body"]["what"] != "rule":
            raise reject(404, "freeze a rule first")
        with self._work:
            if not self._result(frozen["sha256"]):
                f = frozen["body"]
                k = self.khipu(f["khipu"])
                result = bench.run(k, f["test"], f["params"])
                self.ledger.append("look", {"freeze": frozen["sha256"], "khipu": f["khipu"], "test": f["test"], "params": f["params"],
                                            "result": result, "verdict": bench.verdict(result, bench.bar(k, f["test"]))})
        return {"id": frozen["sha256"], **self._rule_view(frozen)}

    # ---------------------------------------------------------------- models

    def calls_today(self) -> int:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        return sum(e["body"].get("calls", 0) for e in self.ledger.entries() if e["utc"].startswith(day) and e["kind"] in ("freeze", "ask"))

    def _reserve(self, calls: int) -> None:
        if not self.seats:
            raise reject(503, "no model is set up on this console")
        if self._running:
            raise reject(409, "a model run is already in progress")
        left = self.daily_calls - self.calls_today()
        if calls > left:
            raise reject(429, f"the daily limit of {self.daily_calls} model calls is used up; {max(left, 0)} left today")

    def _start(self, kind: str, khipu: str, work) -> dict:
        job = {"id": secrets.token_hex(8), "kind": kind, "khipu": khipu, "state": "running", "entry": None, "why": None,
               "seats": {s.name: "waiting" for s in self.seats}, "said": {}, "started": time.time()}
        self._jobs[job["id"]] = job
        self._running = job["id"]
        for old in list(self._jobs)[:-50]:
            del self._jobs[old]

        def body() -> None:
            state = "failed"
            try:
                job["entry"] = work(job)["sha256"]
                state = "done"
            except Exception as exc:  # noqa: BLE001 - a crashed run must end as failed, not run for ever
                job["why"] = str(exc) if isinstance(exc, (LedgerHold, models.ModelError, blind.BlindHold)) else "the run stopped on an internal error"
                if getattr(exc, "said", ""):
                    job["why"] += f". It said: {exc.said}"
                print(f"console run failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            finally:
                self._running = None
                job["state"] = state  # last, so whoever sees the run end can start the next one

        threading.Thread(target=body, daemon=True).start()
        return self.job(job["id"])

    def job(self, job_id) -> dict:
        job = self._jobs.get(str(job_id))
        if not job:
            raise reject(404, "no such run on this server; it may have restarted")
        return {**job, "seconds": round(time.time() - job["started"], 1), "seats": dict(job["seats"]), "said": dict(job["said"])}

    def blind_test(self, body: dict) -> dict:
        k = self.khipu(body.get("khipu"))
        with self._work:
            self._reserve(2 * len(self.seats))
            # The seed comes from the entry just before this one and a random nonce, so the opened seal can be checked against the record.
            nonce = secrets.token_hex(16)
            seed = int(sha256_hex(f"{self.ledger.head()}|{k['okr_num']}|{nonce}")[:12], 16)
            try:
                built = blind.build(k, seed)
            except blind.BlindHold as exc:
                raise reject(422, str(exc)) from None
            sides = [built["first"], "twin" if built["first"] == "real" else "real"]
            prompts = {s: blind.prompt(built[s], built["hidden"]) for s in sides}
            answers = {s: blind.truth(built[s], built["hidden"]) for s in sides}
            label = {c["id"]: f"c{n}" for n, c in enumerate(k["cords"], 1)}  # the drawing's names, not the table's
            # Its digest goes on the record before any model is asked, and the contents after all have answered.
            sealed = {"nonce": nonce, "seed": seed, "factor": built["factor"], "hidden": [label[i] for i in built["hidden"]], "answers": answers}
            frozen = self.ledger.append("freeze", {
                "what": "blind", "khipu": k["okr_num"], "corpus": self.corpus["sha256"], "task": blind.TASK, "cords": len(built["real"]),
                "hidden_count": len(built["hidden"]), "answers_commit": sha256_hex(canon_strict(sealed)), "prompts": {s: sha256_hex(prompts[s]) for s in sides}, "order": sides,
                "calls": 2 * len(self.seats), "seats": [s.record() for s in self.seats]})

            def seat_result(seat, job) -> dict:
                row: dict[str, Any] = {**seat.record(), "state": "answered", "why": None}
                try:
                    for side in sides:
                        job["seats"][seat.name] = "reading table 1 of 2" if side == sides[0] else "reading table 2 of 2"
                        reply = self._ask(seat, prompts[side], timeout=self.timeout)
                        guesses = blind.parse(reply.text, len(built["hidden"]))
                        row[side] = dict(blind.score(guesses, answers[side]), guesses=guesses, reply_sha256=sha256_hex(reply.text),
                                         seconds=reply.seconds, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out)
                except (models.ModelError, blind.BlindHold) as exc:
                    # Half a result would tilt real against twin, so a seat counts only when both sides came back.
                    row = {**seat.record(), "state": "failed", "why": str(exc)}
                    job["said"][seat.name] = getattr(exc, "said", "")
                job["seats"][seat.name] = row["state"]
                return row

            def work(job) -> dict:
                rows: list[dict | None] = [None] * len(self.seats)
                threads = [threading.Thread(target=lambda i=i, s=s: rows.__setitem__(i, seat_result(s, job)), daemon=True)
                           for i, s in enumerate(self.seats)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                done = [r or {**s.record(), "state": "failed", "why": "internal error"} for r, s in zip(rows, self.seats)]
                code = {side: blind.sum_rule(built[side], built["hidden"]) for side in sides}
                done.append({**blind.BASELINE, "state": "answered", "why": None,
                             **{side: dict(blind.score(code[side], answers[side]), guesses=code[side]) for side in sides}})
                return self.ledger.append("blind", {"freeze": frozen["sha256"], "khipu": k["okr_num"], "task": blind.TASK, "cords": len(built["real"]),
                                                    "hidden_count": len(built["hidden"]), "sealed": sealed, "seats": done})

            return self._start("blind", k["okr_num"], work)

    def _layout(self, k, frozen) -> str:
        """What the models are told about a khipu before a rule is chosen: its shape and the rules tried, no numbers."""
        groups = bench.pendant_groups(k)
        colours = Counter(c.get("color") for g in groups for c in g if c.get("color")).most_common(12)
        tried = [f"{test} {json.dumps(params, sort_keys=True)}" for test, params in frozen]
        return (f"Groups of hanging cords, by size: {[len(g) for g in groups][:60]}\n"
                f"Top cords: {sum(okr.cord_role(c) == 'top' for c in k['cords'])}\n"
                f"Cords with side cords: {len({c['parent'] for c in k['cords'] if c['parent_kind'] == 'cord'})}\n"
                f"Commonest colours: {', '.join(f'{c} x{n}' for c, n in colours) or 'none recorded'}\n"
                f"Rules already tried here: {'; '.join(tried) or 'none'}")

    def suggest(self, body: dict) -> dict:
        """One model names rules worth testing, the other looks for holes in them. Code checks both; a person decides."""
        k = self.khipu(body.get("khipu"))
        if not self.seats:
            raise reject(503, "no model is set up on this console")
        proposer, skeptic = self.seats[0], self.seats[1] if len(self.seats) > 1 else None
        frozen = [(e["body"]["test"], e["body"]["params"]) for e in self._rules(k["okr_num"])]
        layout = self._layout(k, frozen)
        catalogue = "\n".join(f"- {name}: {t['title']}. {t['how']}" + (" Needs a colour." if t.get("param") else "") for name, t in bench.TESTS.items())
        question = (
            "You are helping someone choose which rule to test on one khipu before they see any result. Only its layout is given.\n\n"
            f"{layout}\n\nTests available:\n{catalogue}\n\n"
            f"Pick at most {SUGGEST_MAX} that this layout could really answer, best first, and skip rules already tried. "
            "Reply with one JSON object and nothing else: "
            '{"rules": [{"test": "name from the list", "colour": "code or null", "why": "one plain sentence"}]}')
        with self._work:
            calls = 2 if skeptic else 1
            self._reserve(calls)
            # On the record before the first call, so a call that fails or is cut off still counts against the day.
            asked = self.ledger.append("ask", {"khipu": k["okr_num"], "calls": calls, "seats": [s.record() for s in self.seats[:2]]})

            def answer(job, seat, doing, text) -> tuple[dict | None, str | None]:
                job["seats"][seat.name] = doing
                try:
                    reply = _object(self._ask(seat, text, timeout=self.timeout).text)
                except (models.ModelError, blind.BlindHold) as exc:
                    job["seats"][seat.name], job["said"][seat.name] = "failed", getattr(exc, "said", "")
                    return None, str(exc)
                job["seats"][seat.name] = "answered"
                return reply, None

            def work(job) -> dict:
                reply, why = answer(job, proposer, "proposing rules", question)
                rules, dropped, doubt_why = [], 0, None
                for item in (reply or {}).get("rules", [])[:SUGGEST_MAX]:
                    try:
                        test = item["test"]
                        params = bench.check_rule(k, test, {"colour": item.get("colour")} if test == "colour_first" else {})
                        if (test, params) in frozen + [(r["test"], r["params"]) for r in rules]:
                            raise bench.BenchHold("already tried or named twice")
                        rules.append({"test": test, "params": params, "why": str(item["why"])[:REASON_MAX], "doubt": None})
                    except (AttributeError, KeyError, TypeError, bench.BenchHold):
                        dropped += 1
                if rules and skeptic:
                    listed = "\n".join(f"{n}. {bench.TESTS[r['test']]['title']} {r['params'].get('colour', '')}: {r['why']}" for n, r in enumerate(rules, 1))
                    doubts, doubt_why = answer(job, skeptic, "looking for holes", (
                        f"Someone wants to test these rules on one khipu:\n{listed}\n\nIts layout:\n{layout}\n\nYou are the sceptic. For each rule give the "
                        "strongest reason it could look true by luck, or because of how the cords were recorded. One plain sentence each. "
                        'Reply with one JSON object and nothing else: {"1": "sentence", "2": "sentence"}'))
                    for n, r in enumerate(rules, 1):
                        said = (doubts or {}).get(str(n))
                        r["doubt"] = str(said)[:REASON_MAX] if said else None
                return self.ledger.append("suggest", {
                    "ask": asked["sha256"], "khipu": k["okr_num"], "proposer": proposer.name, "proposer_model": proposer.model, "why": why,
                    "skeptic": skeptic and skeptic.name, "skeptic_model": skeptic and skeptic.model, "skeptic_why": doubt_why,
                    "rules": rules, "dropped": dropped})

            return self._start("suggest", k["okr_num"], work)

    # ---------------------------------------------------------------- the record

    def record(self, before=None, limit: int = 20) -> dict:
        """The newest entries, or the ones just before entry ``before``, with the totals over all of them."""
        entries = self.ledger.entries()
        end = len(entries) if before is None else _entry_number(before, len(entries))
        done = {e["body"].get("freeze") for e in entries if e["kind"] in ("look", "blind")}
        now = self._running  # read once: the run may end while this answer is put together
        run = self.job(now) if now in self._jobs else None
        live = run is not None and run["kind"] == "blind"
        open_blind = [e for e in entries if e["kind"] == "freeze" and e["body"]["what"] == "blind" and e["sha256"] not in done]
        shown = []
        for e in reversed(entries[max(0, end - limit):end]):
            receipt = knot_receipt(e)
            shown.append({**e, "knots": [{"name": receipt["labels"][c["id"]], "value": okr.cord_value(c)["value"], "role": okr.cord_role(c),
                                          "group": c["cluster"] // 10, "knots": [[n["type"], n["value"], n["turns"]] for n in c["knots"]]}
                                         for c in receipt["cords"]]})
        tested = [e["body"] for e in entries if e["kind"] == "look" and e["body"]["verdict"]["verdict"] != "NOT_TESTABLE"]
        # Whoever has seen a khipu's numbers may have picked its best-looking rule, so all of its allowance counts, not one share.
        seen = {e["body"]["khipu"] for e in entries if e["kind"] in ("show", "blind")}
        by_luck = len(seen) * bench.ALPHA + sum(b["verdict"]["bar"] for b in tested if b["khipu"] not in seen)
        return {"total": len(entries), "entries": shown, "head": entries[-1]["sha256"] if entries else ZERO,
                "rules_tested": len(tested), "rules_held": sum(b["verdict"]["verdict"] == "HOLDS_UP" for b in tested),
                "rules_by_luck": round(by_luck, 4), "unfinished": max(0, len(open_blind) - live), "run": run}

    def entry(self, seq) -> dict:
        entries = self.ledger.entries()
        return entries[_entry_number(seq, len(entries) - 1)]

    def scoreboard(self) -> dict:
        return {"seats": blind.scoreboard(self.ledger.entries()), "baseline": blind.BASELINE["seat"], "calls_today": self.calls_today(), "daily_calls": self.daily_calls}

    def study(self) -> dict | None:
        """The planned test of every testable khipu, which runs beside this console: how far it is, and its result once all are done."""
        from szl_khipu.console import study  # here, because it imports this module

        book = self._study and self._study / "ledger.jsonl"
        if not book or not book.is_file():
            return None
        with self._reading:
            size = os.stat(book).st_size
            if self._studied[0] != size:  # it only grows, and checking all of it takes a second or two
                try:
                    found, last = study.score(self._study), json.loads(book.read_bytes().splitlines()[-1])
                except (study.Stop, LedgerHold, ValueError) as exc:
                    raise reject(503, f"the record of this test does not check out: {exc}") from None
                rows = last["body"]["seats"] if last["kind"] == "blind" else ()
                self._studied = size, {**found, "waiting": next((r["why"] for r in rows if study.no_chance(r)), None)}
            return self._studied[1]

    def ready(self) -> tuple[int, dict]:
        state = self.ledger.verify()
        return (200 if state["ok"] else 503), {
            "ready": state["ok"], "corpus": self.source(), "ledger": state,
            "seats": [s.record() for s in self.seats]}


def _entry_number(text, last: int) -> int:
    if not str(text).isdecimal() or len(str(text)) > 12 or int(text) > last:
        raise reject(404, "the record has no such entry")
    return int(text)


def _object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    try:
        value = json.loads(text[start:end + 1]) if start >= 0 else None
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise blind.BlindHold("the reply holds no JSON object")
    if "rules" in value and not isinstance(value["rules"], list):
        raise blind.BlindHold("the reply holds no list of rules")
    return value


class Tailnet:
    """Who is calling, according to this machine's own Tailscale daemon. Unknown callers are refused."""

    def __init__(self, allowed, *, whois=None, keep: float = 60.0):
        self.allowed = {a.strip().lower() for a in allowed}
        if not self.allowed or not all("@" in a for a in self.allowed):
            raise ValueError("--allow-login needs a person's Tailscale login name, such as you@example.com")
        self._whois = whois or self._ask_daemon
        self._keep, self._cache, self._lock = keep, {}, threading.Lock()

    @staticmethod
    def _ask_daemon(address: str) -> str | None:
        try:
            out = subprocess.run(["tailscale", "whois", "--json", address], capture_output=True, timeout=5, check=True).stdout
            caller = json.loads(out)
            # A tagged machine belongs to nobody, whatever stands where a person's login would be.
            return "" if caller["Node"].get("Tags") else caller["UserProfile"]["LoginName"]
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def allows(self, host: str, port: int) -> bool:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(host)
        if not hit or now > hit[1]:
            login = self._whois(f"{host}:{port}")
            # No answer means refused, but ask again soon: the daemon may only be starting.
            hit = (isinstance(login, str) and login.lower() in self.allowed, now + (self._keep if login else min(self._keep, 5)))
            with self._lock:
                self._cache[host] = hit
        return hit[0]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20
    server: Server

    def log_message(self, fmt: str, *args: Any) -> None:
        # A caller chooses the path, and a request that cannot be read has none.
        path = getattr(self, "path", "-").split("?")[0]
        if path == "/healthz":
            return
        line = f"{getattr(self, 'command', None) or '-'} {path} {args[1] if len(args) > 1 else ''}"
        sys.stderr.write("".join(c if c.isprintable() else "?" for c in line)[:300] + "\n")

    def _url(self):
        try:
            return urlparse(self.path)
        except ValueError:
            return urlparse("/not-an-address")

    def _send(self, status: int, payload: bytes, content_type: str, *, close: bool = False) -> None:
        self.send_response(status)
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(payload)))
        if close:
            self.close_connection = True
            self.send_header("connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _json(self, status: int, payload: Any, *, close: bool = False) -> None:
        # Plain ASCII: a model can put half of a two-part character in its answer, which UTF-8 cannot carry.
        self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8", close=close)

    def _gate(self) -> None:
        # A page on another site can make a browser call us. Its Host or Origin gives it away.
        if self.headers.get("host", "").lower() not in self.server.names:
            raise reject(421, "this address is not one the console answers to")
        origin = self.headers.get("origin")
        if self.command == "POST" and origin is not None and urlparse(origin).netloc.lower() != self.headers["host"].lower():
            raise reject(403, "requests from other sites are refused")
        if self.server.tailnet and not self.server.tailnet.allows(*self.client_address[:2]):
            raise reject(403, "your Tailscale login is not on this console's list, or Tailscale could not say who you are")

    def _answer(self, call) -> None:
        post = self.command == "POST"
        try:
            self._gate()
            status, payload = call()
        except RequestRejected as exc:
            self._json(exc.status, exc.payload(), close=post)
        except LedgerHold as exc:
            self._json(503, {"error": f"nothing was written to the record: {exc}"}, close=post)
        except Exception as exc:  # noqa: BLE001 - never leak a traceback, never answer 200 for a failure
            print(f"console error: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._json(500, {"error": "internal error"}, close=post)
        else:
            self._json(status, payload)

    def do_GET(self) -> None:
        url = self._url()
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        app = self.server.app
        if url.path == "/healthz":
            self._json(200, {"ok": True})
            return
        if url.path in ASSETS:
            try:
                self._gate()
                path, content_type = ASSETS[url.path]
                self._send(200, path.read_bytes(), content_type)
            except RequestRejected as exc:
                self._json(exc.status, exc.payload())
            return
        routes = {
            "/readyz": app.ready,
            "/api/khipus": lambda: (200, app.index()),
            "/api/khipu": lambda: (200, app.detail(query.get("id", ""))),
            "/api/tests": lambda: (200, {"tests": bench.TESTS, "alpha": bench.ALPHA}),
            "/api/run": lambda: (200, app.job(query.get("id", ""))),
            "/api/record": lambda: (200, app.record(query.get("before"))),
            "/api/entry": lambda: (200, app.entry(query.get("seq", ""))),
            "/api/verify": lambda: (200, app.ledger.verify()),
            "/api/scoreboard": lambda: (200, app.scoreboard()),
            "/api/study": lambda: (200, {"study": app.study()}),
        }
        self._answer(routes.get(url.path, _missing))

    do_HEAD = do_GET

    def do_POST(self) -> None:
        app = self.server.app
        routes = {"/api/freeze": app.freeze, "/api/look": lambda b: (200, app.look(b)),
                  "/api/show": lambda b: (200, app.show(b)), "/api/blind": lambda b: (202, app.blind_test(b)), "/api/suggest": lambda b: (202, app.suggest(b))}
        route = routes.get(self._url().path)

        def call():
            if route is None:
                _missing()
            if self.headers.get_content_type() != "application/json":
                raise reject(415, "send application/json")
            return route(read_json_object(self.headers, self.rfile))

        self._answer(call)


def _missing():
    raise reject(404, "not found")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64  # the default of 5 makes a browser's parallel requests wait
    most_open, most_each = 64, 32  # connections in all, and from one address: a silent one keeps a thread and an open file

    def __init__(self, address, app: Console, *, names=(), tailnet: Tailnet | None = None):
        host = address[0]
        if not ipaddress.ip_address(host).is_loopback and tailnet is None:
            raise ValueError("refusing to listen beyond this machine without a list of allowed Tailscale logins")
        if ipaddress.ip_address(host).is_unspecified:
            raise ValueError("refusing to listen on every network; name one address")
        super().__init__(address, Handler)
        self._open: Counter = Counter()
        self._count = threading.Lock()
        port = self.server_address[1]
        self.app, self.tailnet = app, tailnet
        known = {host, *names} | ({"localhost"} if ipaddress.ip_address(host).is_loopback else set())
        self.names = {f"{n.lower()}:{port}" for n in known} | {n.lower() for n in names}

    def handle_error(self, request, client_address) -> None:
        exc = sys.exception()
        if not isinstance(exc, ConnectionError):  # a reader who closes the page is not a fault
            print(f"console error: {type(exc).__name__}: {exc}", file=sys.stderr)

    def process_request(self, request, client_address) -> None:
        host = client_address[0]
        with self._count:
            full = self._open.total() >= self.most_open or self._open[host] >= self.most_each
            self._open[host] += not full
        if full:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except RuntimeError:  # no thread could be started, so process_request_thread will not run
            self._let_go(host)
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._let_go(client_address[0])

    def _let_go(self, host) -> None:
        with self._count:
            self._open[host] -= 1
            if not self._open[host]:
                del self._open[host]


def load_seats(path) -> tuple[models.Seat, ...]:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("the seats file must be a list of objects")
    try:
        return tuple(models.Seat(**r) for r in rows)
    except TypeError:  # a field is missing or unknown
        raise ValueError("each model in the seats file needs name, model and where (in words, where it runs); "
                         "url, api, think and max_tokens are optional") from None


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", default="127.0.0.1", help="one address to listen on; a tailnet address needs --allow-login")
    p.add_argument("--port", type=int, default=28960)
    p.add_argument("--data", default=str(Path.home() / ".local/share/szl-khipu-console/data"), help="folder for the record")
    p.add_argument("--name", action="append", default=[], help="another host name the console answers to")
    p.add_argument("--allow-login", action="append", default=[], help="Tailscale login allowed to use the console (repeatable)")
    p.add_argument("--seats", help="JSON list of models, each with name, model and where it runs; default is Kimi and Nemotron through local Ollama")
    p.add_argument("--no-models", action="store_true", help="run without any model")
    p.add_argument("--daily-calls", type=int, default=60, help="most model calls per UTC day")
    p.add_argument("--study", type=Path, help="folder of a planned test (python3 -m szl_khipu.console.study) to show on the page")


def serve(args: argparse.Namespace) -> int:
    with contextlib.ExitStack() as running:  # closes what was opened, whichever way this ends
        try:
            seats = () if args.no_models else load_seats(args.seats) if args.seats else DEFAULT_SEATS
            running.enter_context(claim(Path(args.data)))  # two servers writing one record would break it
            app = Console(Path(args.data), seats, daily_calls=args.daily_calls, study=args.study)
            server = running.enter_context(Server((args.host, args.port), app, names=args.name, tailnet=Tailnet(args.allow_login) if args.allow_login else None))
        except (LedgerHold, OSError, TypeError, ValueError) as exc:  # a broken record, a bad setting, a busy port, missing data
            print(f"the console did not start: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({"console": f"http://{args.host}:{server.server_address[1]}/", "entries": app.ledger.verify()["entries"],
                          "seats": [s.model for s in seats]}), flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            server.serve_forever()
    return 0
