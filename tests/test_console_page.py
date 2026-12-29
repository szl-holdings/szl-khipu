# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""The khipu console's page, used as a person uses it: a real Chrome, the real server, stand-in models.

Chrome is driven over two pipes with its own DevTools protocol, so this needs no driver and no package. GitHub's
runners have Chrome, and there a missing one is a failure. Elsewhere set CHROME_BIN, or these tests are skipped.
"""

import contextlib
import decimal
import io
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

from szl_khipu import okr_khipu as okr
from szl_khipu.console import bench, blind, ledger, models, server

CORPUS = okr.load_corpus()
SEATS = server.DEFAULT_SEATS
CHROME = os.name == "posix" and next(filter(None, map(shutil.which, filter(None, (
    os.environ.get("CHROME_BIN"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser")))), None)
FLAGS = ("--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "--no-proxy-server",
         "--disable-background-networking", "--disable-component-update", "--remote-debugging-pipe")


class Chrome:
    def __init__(self, path):
        import fcntl
        self.profile, self.events, self._buffer, self._n = tempfile.mkdtemp(), [], b"", 0
        commands, out = os.pipe()
        self._in, answers = os.pipe()
        self._out = os.fdopen(out, "wb")
        ends = [fcntl.fcntl(fd, fcntl.F_DUPFD, 10) for fd in (commands, answers)]  # clear of 3 and 4, where Chrome wants them
        start = "import os, sys; os.dup2(int(sys.argv[1]), 3); os.dup2(int(sys.argv[2]), 4); os.execv(sys.argv[3], sys.argv[3:])"
        self.process = subprocess.Popen([sys.executable, "-c", start, *map(str, ends), path, *FLAGS, f"--user-data-dir={self.profile}"],
                                        pass_fds=ends, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for fd in (commands, answers, *ends):
            os.close(fd)

    def call(self, method, session=None, **params):
        self._n += 1
        self._out.write(json.dumps({"id": self._n, "method": method, "params": params, **({"sessionId": session} if session else {})}).encode() + b"\0")
        self._out.flush()
        while True:
            while b"\0" not in self._buffer:
                chunk = os.read(self._in, 1 << 20) if select.select([self._in], [], [], 30)[0] else b""
                if not chunk:
                    raise AssertionError(f"Chrome gave no answer to {method}")
                self._buffer += chunk
            line, self._buffer = self._buffer.split(b"\0", 1)
            got = json.loads(line)
            if got.get("id") != self._n:
                self.events.append(got)
            elif "error" in got:
                raise AssertionError(f"{method}: {got['error']['message']}")
            else:
                return got["result"]

    def close(self):
        with contextlib.suppress(AssertionError, OSError):
            self.call("Browser.close")
        with contextlib.suppress(OSError):
            self._out.close()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        os.close(self._in)
        shutil.rmtree(self.profile, ignore_errors=True)


class Tab:
    """One private window, and only what a person can do in it: read what is in view, click it, press keys."""

    def __init__(self, chrome):
        self.chrome = chrome
        self.context = chrome.call("Target.createBrowserContext")["browserContextId"]
        target = chrome.call("Target.createTarget", url="about:blank", browserContextId=self.context, width=1280, height=1000)["targetId"]
        self.session = chrome.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        for domain in ("Page", "Runtime", "Log", "Network"):
            self.do(f"{domain}.enable")

    def do(self, method, **params):
        return self.chrome.call(method, self.session, **params)

    def close(self):
        self.chrome.call("Target.disposeBrowserContext", browserContextId=self.context)

    def open(self, url):
        self.do("Page.navigate", url="about:blank")  # so an address that differs only after the # is loaded again too
        self.do("Page.navigate", url=url)
        self.until("#source", "Open Khipu Repository")
        self.until("#health", "^(?!Connecting)")

    def js(self, code):
        got = self.do("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in got:
            raise AssertionError(got["exceptionDetails"]["exception"]["description"])
        return got["result"].get("value")

    def texts(self, selector):
        return self.js(f"[...document.querySelectorAll({json.dumps(selector)})].filter((n) => n.checkVisibility()).map((n) => n.innerText)")

    def text(self, selector):
        return next(iter(self.texts(selector)), None)

    def until(self, selector, pattern):
        """Wait until the element says what it should, and return its words."""
        end = time.monotonic() + 15
        while True:
            text = self.text(selector)
            if text is not None and re.search(pattern, text):
                return text
            if time.monotonic() > end:
                raise AssertionError(f"{selector} says {text!r}, not {pattern!r}")
            time.sleep(0.02)

    def click(self, selector, says=""):
        """Click the first element that says this, where a person would, and only if they could."""
        spot = self.js(f"""((n) => {{
          if (!n) return "is not there";
          n.scrollIntoView({{ block: "center", inline: "center" }});
          const r = n.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2;
          if (!n.contains(document.elementFromPoint(x, y))) return "cannot be reached";
          return n.disabled ? "is switched off" : [x, y];
        }})([...document.querySelectorAll({json.dumps(selector)})].find((n) => n.checkVisibility() && n.textContent.includes({json.dumps(says)})))""")
        if isinstance(spot, str):
            raise AssertionError(f"{selector} {says!r} {spot}")
        for kind in ("mousePressed", "mouseReleased"):
            self.do("Input.dispatchMouseEvent", type=kind, x=spot[0], y=spot[1], button="left", clickCount=1)

    def press(self, key, code=0):
        for kind in ("rawKeyDown", "char", "keyUp") if key == "\r" else ("rawKeyDown", "keyUp"):
            self.do("Input.dispatchKeyEvent", type=kind, key="Enter" if key == "\r" else key, windowsVirtualKeyCode=code,
                    **({"text": key} if kind == "char" else {}))

    def pick(self, name):
        self.click("#pick")
        self.js("document.activeElement.select()")
        self.do("Input.insertText", text=name)
        self.press("\r", 13)

    def faults(self):
        """What the page did wrong behind the reader's back: script errors, and anything its own security rules had to stop."""
        mine = [e for e in self.chrome.events if e.get("sessionId") == self.session]
        return [e["params"]["exceptionDetails"] for e in mine if e["method"] == "Runtime.exceptionThrown"] + [
            e["params"]["entry"] for e in mine if e["method"] == "Log.entryAdded" and e["params"]["entry"]["source"] == "security"]


def khipu(name):
    return okr.get_khipu(CORPUS, name)


def two_digits(x):
    """As the page writes a number: JavaScript rounds a tie up, Python's own formatting to the even digit."""
    return f"{float(decimal.Context(prec=2, rounding=decimal.ROUND_HALF_UP).create_decimal(x)):g}"


@unittest.skipUnless(CHROME or os.environ.get("GITHUB_ACTIONS"), "no Chrome here; set CHROME_BIN")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHROME:
            raise AssertionError("this runner has no Chrome, so nothing would test the page")
        cls.chrome = Chrome(CHROME)
        cls.addClassCleanup(cls.chrome.close)
        cls.quiet = unittest.mock.patch.object(server.Handler, "log_message", lambda *args: None)
        cls.quiet.start()
        cls.addClassCleanup(cls.quiet.stop)

    def setUp(self):
        self.replies = {s.name: '{"H1": null}' for s in SEATS}
        self.app = self.console()
        self.web = server.Server(("127.0.0.1", 0), self.app)
        threading.Thread(target=self.web.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.web.server_close)
        self.addCleanup(self.web.shutdown)
        self.base = f"http://127.0.0.1:{self.web.server_address[1]}/"
        self.tab = self.window()

    def console(self, seats=SEATS):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return server.Console(Path(folder), seats, ask=self.ask)

    def window(self):
        tab = Tab(self.chrome)
        self.addCleanup(tab.close)
        self.addCleanup(lambda: self.assertEqual(tab.faults(), []))
        return tab

    def ask(self, seat, text, timeout=0):
        reply = self.replies[seat.name]
        reply = reply(text) if callable(reply) else reply
        if isinstance(reply, Exception):
            raise reply
        return models.Reply(reply, 0.01, 10, 2)

    def freeze(self, title, colour=None):
        """Choose a rule and freeze it. Returns what the list says about it."""
        self.tab.click("#tests label", title)
        if colour:
            self.tab.js(f"document.getElementById('colour').value = {json.dumps(colour)}")
        number = len(self.app.ledger.entries())
        self.tab.click("#freeze")
        self.tab.until("#rule-note", f"^Frozen as entry {number}\\.")
        return self.tab.text("#frozen li")

    # ------------------------------------------------------------ rules

    def test_a_rule_is_frozen_before_its_result_is_shown(self):
        tab, k = self.tab, khipu("KH0217")  # gives every one of the four verdicts
        tab.open(self.base + "#KH0217")
        tab.click("#freeze")
        self.assertEqual(tab.until("#rule-note", "Choose"), "Choose a rule first.")
        words = {"HOLDS_UP": ("✓", "Holds up"), "COULD_BE_LUCK": ("✕", "Could be luck"), "NOT_FOUND": ("✕", "Not found here"),
                 "NOT_TESTABLE": ("–", "Cannot be tested on this khipu")}
        met = []
        for test, params in (("top_sum", {}), ("far_sum", {}), ("largest_first", {}), ("branch_sum", {}), ("colour_first", {"colour": "W"})):
            rule, want = bench.TESTS[test], bench.run(k, test, params)
            verdict = bench.verdict(want, bench.bar(k, test))
            frozen = self.freeze(rule["title"], params.get("colour"))
            self.assertIn(rule["title"] + (": W" if params else ""), frozen)
            self.assertNotRegex(frozen, "p = |Holds|Could be|Not found|Cannot be")
            self.assertEqual(tab.js("document.activeElement.innerText"), "Show the result", "the keyboard is where the next step is")
            tab.press("\r", 13)
            shown = tab.until("#frozen li", "Chance alone|nothing to test|too small")
            mark, word = words[verdict["verdict"]]
            self.assertIn(f"\n{word}\n", shown)
            self.assertEqual(tab.js("document.querySelector('#frozen .verdict').dataset.mark"), mark)
            tab.until("#rule-note", f"^Result: {word.lower()}")
            self.assertEqual(tab.js("document.activeElement.id"), f"rule-{len(self.app.ledger.entries()) - 2}", "and stays with the rule")
            count = f"True for {want['observed']} of {want['places']} {rule['unit'][want['places'] != 1]}"
            needs = f"to hold up it must be {two_digits(verdict['bar'])} or less"
            if not want["places"]:
                self.assertIn("This khipu has nothing to test the rule on.", shown)
            elif verdict["verdict"] == "NOT_TESTABLE":
                self.assertIn(f"{count}, but this khipu is too small to tell. Even the highest count possible comes up too often by chance (p = {two_digits(want['least'])}; {needs}).", shown)
            else:
                self.assertIn(f"{count}. Chance alone gives about {two_digits(want['expected'])}. p = {two_digits(want['p'])}; {needs}.", shown)
            self.assertIn("with the colours in view" if params else "before any numbers were shown here", shown)
            met.append(verdict["verdict"])
        self.assertEqual(met, ["HOLDS_UP", "NOT_FOUND", "COULD_BE_LUCK", "NOT_TESTABLE", "NOT_TESTABLE"])
        self.assertEqual((len(tab.texts("#tests label")), "(frozen below)" in tab.text("#tests label")), (len(bench.TESTS), True))
        self.assertIn("3 rules tested so far, 1 held up.", tab.text("#luck"))

    def test_the_colour_menu_offers_this_khipus_colours_and_keeps_the_choice(self):
        tab = self.tab
        tab.open(self.base + "#KH0405")
        self.assertEqual(tab.texts("#colour-field"), [], "only the colour rule needs it")
        tab.click("#tests label", bench.TESTS["colour_first"]["title"])
        self.assertIn("The drawing already shows the colours", tab.text("#how"))
        offered = tab.js("[...document.querySelectorAll('#colour option')].map((o) => o.value)")
        self.assertEqual(set(offered), bench.colours(khipu("KH0405")))
        for colour in offered[:2]:  # the menu is still there after freezing, so a second colour is one step away
            self.assertIn(f": {colour}", self.freeze(bench.TESTS["colour_first"]["title"], colour))
            self.assertEqual(tab.js("document.getElementById('colour').value"), colour)
        self.assertEqual([r["params"] for r in self.app.detail("KH0405")["rules"]], [{"colour": c} for c in offered[:2]])
        tab.pick("KH0593")  # nobody recorded its colours
        tab.until("#khipu-title", "KH0593")
        self.assertIn(f"{bench.TESTS['colour_first']['title']} (no colours recorded on hanging cords)", tab.texts("#tests label"))
        self.assertEqual(tab.js("[...document.querySelectorAll('#tests input:disabled, #tests input:checked')].map((n) => [n.value, n.checked])"), [["colour_first", False]])
        self.assertEqual(tab.texts("#colour-field"), [])

    # ------------------------------------------------------------ the drawing

    def show(self, name):
        self.tab.click("label.switch")
        self.tab.until("#stage", r"\d")
        self.assertIn(name, {e["body"]["khipu"] for e in self.app.ledger.entries() if e["kind"] in ("show", "blind")})

    def test_numbers_are_held_back_until_someone_asks_for_them(self):
        tab, k = self.tab, khipu("KH0405")
        tab.open(self.base + "#KH0405")
        self.assertEqual(len(tab.js("[...document.querySelectorAll('#stage [data-i]')].map((n) => 1)")), len(k["cords"]))
        self.freeze(bench.TESTS["top_sum"]["title"])
        tab.click("#stage [data-i='3'] .hit")
        self.assertNotIn("number", tab.until("#cord", "^Cord c4"))
        self.assertEqual(tab.js("document.querySelectorAll('#stage text, #stage .knot').length"), 0)
        self.show("KH0405")
        values = {c["label"]: c["value"] for c in self.app.detail("KH0405")["cords"]}
        want = {str(i): "?" if v is None else str(v) for i, v in enumerate(values.values())}
        self.assertEqual(tab.js("Object.fromEntries([...document.querySelectorAll('#stage [data-i]')].map((g) => [g.dataset.i, g.querySelector('text').textContent]))"), want)
        self.assertGreater(tab.js("document.querySelectorAll('#stage .knot').length"), 100)
        self.assertIn(f"number {values['c4']:,}", tab.until("#cord", "number"))
        frozen = self.freeze(bench.TESTS["end_sum"]["title"])
        self.assertIn("after the numbers were shown here", frozen)
        self.assertIn("before any numbers were shown here", tab.texts("#frozen li")[1])
        tab.click("label.switch")  # hides them again, but does not take the entry back
        self.assertEqual(tab.js("document.querySelectorAll('#stage text').length"), 0)
        tab.open(self.base + "#KH0405")
        self.assertFalse(tab.js("document.getElementById('peek').checked"))
        self.assertEqual([e["kind"] for e in self.app.ledger.entries()], ["freeze", "show", "freeze"])

    def test_the_drawing_says_what_is_not_known(self):
        def fits(k):
            cords = [okr.cord_value(c) for c in k["cords"]]
            return (len(cords) < 60 and any(c["value"] is None for c in cords) and any(c["broken"] for c in cords)
                    and any(not c.get("rgb") for c in k["cords"]) and any(c.get("rgb") for c in k["cords"]))
        k = next(k for k in CORPUS["khipus"] if fits(k))
        self.app.show({"khipu": k["okr_num"]})
        cords, tab = self.app.detail(k["okr_num"])["cords"], self.tab
        tab.open(self.base + "#" + k["okr_num"])
        self.show(k["okr_num"])
        for wanted, words in ((lambda c: c["value"] is None, "number unknown"), (lambda c: c["broken"], "broken or cut, so knots may be missing"),
                              (lambda c: not c["colour"], "colour not recorded")):
            i = next(i for i, c in enumerate(cords) if wanted(c))
            tab.click(f"#stage [data-i='{i}'] .hit")
            self.assertIn(words, tab.until("#cord", f"^Cord {cords[i]['label']} "))
        bare = sum(not c["rgb"] for c in cords)
        self.assertEqual(tab.js("document.querySelectorAll('#stage .strand.bare').length"), bare)
        self.assertIn(f"{bare} of unknown colour, drawn striped", tab.text("#khipu-facts"))
        self.assertEqual(tab.js("document.querySelectorAll('#stage .torn').length"), sum(c["broken"] for c in cords))

    def test_cords_hang_the_right_way_and_the_arrow_keys_follow_them(self):
        tab = self.tab
        for name in ("KH0405", "KH0491"):  # with top cords, and with side cords that reach above them
            tab.open(f"{self.base}#{name}")
            self.show(name)
            place = tab.js("""(() => { const main = document.querySelector("#stage .main-cord").getBoundingClientRect(), svg = document.querySelector("#stage svg").getBoundingClientRect();
              return [...document.querySelectorAll("#stage [data-i]")].map((g) => { const r = g.querySelector(".strand").getBoundingClientRect(), all = g.getBoundingClientRect();
                return [Number(g.dataset.i), (r.top + r.bottom) / 2 - main.top, r.right, all.top - svg.top, svg.bottom - all.bottom]; }); })()""")
            cords = self.app.detail(name)["cords"]
            up = {c["label"] for c in cords if c["role"] == "top"}
            for _ in range(6):
                up |= {c["label"] for c in cords if c["parent"] in up}
            for i, middle, _, above, below in place:
                self.assertEqual(middle < 0, cords[i]["label"] in up, cords[i]["label"])
                self.assertGreaterEqual(min(above, below), 0, f"{cords[i]['label']} runs off the drawing")
        order = [i for i, *_ in sorted(place, key=lambda row: row[2])]
        tab.click(f"#stage [data-i='{order[4]}'] .hit")
        tab.js("document.getElementById('stage').focus()")
        for key, code, at in (("ArrowRight", 39, 5), ("ArrowRight", 39, 6), ("ArrowLeft", 37, 5)):
            tab.press(key, code)
            tab.until("#cord", f"^Cord {cords[order[at]]['label']} ")

    # ------------------------------------------------------------ models

    def blind(self, tab, name="KH0405"):
        """One blind test: Kimi gets the real khipu right and leaves the other blank, Nemotron hits a limit."""
        kept, build = [], blind.build

        def kimi(text):
            built = kept[-1]
            real = text == blind.prompt(built["real"], built["hidden"])
            return json.dumps({f"H{n}": v if real else None for n, v in enumerate(blind.truth(built["real"], built["hidden"]), 1)})

        self.replies = {"Kimi": kimi, "Nemotron": models.ModelError("the model's usage limit was reached (HTTP 429)", "come back tomorrow")}
        with unittest.mock.patch.object(blind, "build", lambda k, seed: kept.append(build(k, seed)) or kept[-1]):
            tab.open(f"{self.base}#{name}")
            tab.click("#blind")
            tab.until("#blind-note", "^Finished")
        return self.app.ledger.entries()[-1]["body"]

    def test_the_big_test_shows_its_progress_and_no_score_before_its_end(self):
        count = {"right": 41, "wrong": 90, "blank": 19}
        other = {"right": 2, "wrong": 1100, "blank": 48}
        far = {"khipus": 82, "done": 31, "finished": False, "bar": 0.0125, "main": None, "failures": [], "waiting": None,
               "record": {"started": "2026-12-29T14:05:27Z", "last": "2026-12-29T15:40:00Z"}}
        one = {"khipus": 75, "failed": 0, "hidden": 1150, "findable": {"real": 60, "twin": 3}, "model": {"real": count, "twin": other}, "plain_code": {"real": other, "twin": count},
               "real_against_scrambled": {"lead": 39, "chance": 0.0000012, "answer": "more on the real khipus"},
               "net_score_against_plain_code": {"model": -1147, "plain_code": 5, "chance": 0.4, "answer": "not shown"},
               "against_silence": {"lead": -1147, "chance": 1, "answer": "not shown"}}
        better = {"model": 4, "plain_code": -1147, "chance": 0.0002, "answer": "better than plain code"}
        tab, answer = self.tab, {}
        self.app.study = lambda: answer["now"]

        def later(now):
            """The page asks again by itself, every 30 seconds and when someone comes back to it."""
            answer["now"] = now
            tab.js("document.dispatchEvent(new Event('visibilitychange'))")

        later(None)
        tab.open(self.base)
        self.freeze("The first or last cord of a group adds up the rest")  # by then the page has asked for everything it shows
        self.assertIsNone(tab.text("#study"))
        answer["now"] = far
        tab.open(self.base)
        self.assertNotIn("waiting", tab.until("#study", "31 of 82 khipus are done"))
        self.assertEqual(tab.js("[document.getElementById('study-bar').value, document.getElementById('study-bar').max, document.getElementById('study-result').children.length]"), [31, 82, 0])
        later({**far, "done": 32, "waiting": "the model's usage limit was reached (HTTP 429)"})
        self.assertIn("It is waiting: The model's usage limit was reached (HTTP 429). It tries again by itself.", tab.until("#study", "32 of 82 khipus are done"))
        later({**far, "done": 82, "finished": True, "main": {"Kimi": one, "Nemotron": {**one, "failed": 2}}})
        said = tab.until("#study", "Done")
        self.assertIn("The result rests on 75 khipus with 1,150 hidden numbers. The other 7 were in the first test", said)
        self.assertIn("gives 60 of the hidden numbers on the real khipus and 3 on the scrambled copies", said)
        self.assertIn("An answer counts as shown when its chance is 1.25% or less.", said)
        self.assertIsNone(tab.text("#study-bar"))
        rows = tab.js("[...document.querySelectorAll('#study-result tbody tr')].map((r) => [...r.children].map((c) => c.textContent))")
        self.assertEqual(rows[0], ["Kimi", "41 (4%)", "2 (0%)", "90 (8%)", "1,100 (96%)", "More on the real khipus (chance under 0.01%).", "-1,147 against 5: not shown (chance 40%)."])
        self.assertEqual((rows[1][0], rows[2]), ("Nemotron, no answer on 2 khipus", ["Plain code", "2 (0%)", "41 (4%)", "1,100 (96%)", "90 (8%)", "–", "–"]))

        later({**far, "done": 82, "finished": True, "main": {"Kimi": {**one, "net_score_against_plain_code": better},
                                                              "Nemotron": {**one, "net_score_against_plain_code": better, "against_silence": {"lead": 4, "chance": 0.001, "answer": "better than silence"}}}})
        tab.until("#study-result", "better than plain code")
        self.assertEqual(tab.js("[...document.querySelectorAll('#study-result tbody tr')].slice(0, 2).map((r) => r.lastChild.textContent)"),
                         ["4 against -1,147: better than plain code (chance 0.02%), but no better than leaving every number blank.", "4 against -1,147: better than plain code (chance 0.02%)."])

        def damaged():
            raise server.reject(503, "the record of this test does not check out: entry 9 is wrong")
        good, self.app.study = self.app.study, damaged
        tab.open(self.base)
        tab.until("#study-trouble", "^The record of this test does not check out: entry 9 is wrong.$")
        self.app.study = good
        later(far)
        tab.until("#study", "31 of 82 khipus are done")
        self.assertEqual(tab.js("document.getElementById('study-trouble').textContent"), "")

    def test_a_blind_test_ends_up_in_the_right_columns(self):
        tab = self.tab
        body = self.blind(tab)
        n, key = body["hidden_count"], body["sealed"]
        code = next(s for s in body["seats"] if s["seat"] == blind.BASELINE["seat"])
        rows = [r.split("\t") for r in tab.texts("#blind-result tbody tr")]
        self.assertEqual(rows, [["Kimi", f"{n} right, 0 wrong, 0 blank", f"0 right, 0 wrong, {n} blank"],
                                ["Nemotron", "Failed: The model's usage limit was reached (HTTP 429). It said: Come back tomorrow. Not counted."],
                                [code["seat"], *(f"{code[side]['exact']} right, {code[side]['wrong']} wrong, {code[side]['blank']} blank" for side in ("real", "twin"))]])
        values = {c["label"]: c["value"] for c in self.app.detail("KH0405")["cords"]}
        told = tab.text("#blind-result p")
        self.assertIn("Hidden: " + ", ".join(f"{c} ({values[c]:,})" for c in key["hidden"]) + ".", told)
        self.assertIn(f"every number multiplied by {key['factor']},", told)
        score = {r.split("\n")[0]: [cell.strip() for cell in r.split("\t")[1:]] for r in tab.texts("#score tbody tr")}
        kimi = score["Kimi, thinking low"]
        self.assertTrue(kimi.pop(2).startswith(f"{code['real']['exact']} of {n} ("), "what plain code got on the same test")
        self.assertEqual(kimi, ["1", f"{n} of {n} (100%)", f"0 of {n} (0%)", f"0 of {2 * n} (0%)", "0.5"])
        self.assertEqual(score["Nemotron"], ["0 (1 failed)", "–", "–", "–", "–", "–"])
        self.assertNotIn("tomorrow", (Path(self.app.ledger.path)).read_text(encoding="utf-8"))
        tab.open(self.base + "#KH0405")
        self.assertNotIn("tomorrow", tab.until("#blind-result tbody", "usage limit"), "a server's own words are for whoever ran the test")

    def test_a_long_khipu_is_tested_on_one_stretch_and_the_page_says_so(self):
        tab, every = self.tab, len(khipu("KH0079")["cords"])
        self.blind(tab, "KH0405")
        self.assertNotIn("The models saw", tab.text("#blind-result p"), "they got all of it")
        saw = self.blind(tab, "KH0079")["cords"]
        self.assertLess(saw, every)
        self.assertIn(f"The models saw {saw} of its {every} cords.", tab.text("#blind-result p"))
        self.assertIn("It said: Come back tomorrow.", tab.text("#blind-result tbody"))
        tab.pick("KH0405")  # a call failed there too, but what the server said on KH0079 is not about it
        tab.until("#khipu-title", "KH0405")
        self.assertNotIn("tomorrow", tab.until("#blind-result tbody", "usage limit"))

    def test_a_run_is_followed_from_any_page_and_the_buttons_wait(self):
        gate, tab = threading.Event(), self.tab
        self.addCleanup(gate.set)
        self.replies["Kimi"] = lambda text: gate.wait(20) and '{"H1": null}'
        tab.open(self.base + "#KH0405")
        tab.click("#blind")
        tab.until("#blind-note", r"KH0405 · Kimi: reading table 1 of 2 · Nemotron: answered \(\d+ s\)")
        with self.assertRaisesRegex(AssertionError, "switched off"):
            tab.click("#suggest")
        later = self.window()
        later.open(self.base + "#KH0079")
        later.until("#blind-note", "KH0405 · Kimi: reading table 1 of 2")
        gate.set()
        tab.until("#blind-note", "^Finished")
        self.assertRegex(later.until("#blind-note", "finished"), r"^The test on KH0405 has finished\. Sends public cord data")
        self.assertEqual(later.texts("#blind-result tr"), [], "the result belongs to the other khipu")
        later.until("#record li", "Blind test finished on KH0405")

    def test_a_run_that_fails_says_so_beside_its_button_on_every_page(self):
        gate, tab, later = threading.Event(), self.tab, self.window()
        self.addCleanup(gate.set)
        self.replies["Kimi"] = lambda text: gate.wait(20) and '{"H1": null}'
        tab.open(self.base + "#KH0405")
        tab.click("#blind")
        tab.until("#blind-note", "Kimi: reading table 1 of 2")
        later.open(self.base + "#KH0405")
        later.until("#blind-note", "Kimi: reading table 1 of 2")
        with unittest.mock.patch.object(self.app.ledger, "append", side_effect=ledger.LedgerHold("the disk is full")), contextlib.redirect_stderr(io.StringIO()):
            gate.set()
            for page in (tab, later):
                self.assertEqual(page.until("#blind-note", "disk"), "The disk is full.")
                self.assertEqual(page.text("#health"), "Connected · 1 entry on the record")
                self.assertFalse(page.js("document.getElementById('blind').disabled"))

    def test_a_khipu_that_cannot_be_blind_tested_says_so_and_offers_another(self):
        tab = self.tab
        tab.open(self.base + "#KH0277")
        self.assertIn("A blind test would show nothing here", tab.text("#blind-note"))
        with self.assertRaisesRegex(AssertionError, "switched off"):
            tab.click("#blind")
        tab.click("#other")
        tab.until("#blind-note", "^Sends public cord data")
        self.assertNotEqual(tab.js("location.hash"), "#KH0277")
        self.web.app = self.console(seats=())
        tab.open(self.base + "#KH0405")
        self.assertEqual(tab.text("#blind-note"), "No model is set up on this console.")
        self.assertEqual(tab.js("[document.getElementById('blind').disabled, document.getElementById('suggest').disabled]"), [True, True])

    def test_suggestions_keep_their_authors_and_their_doubts(self):
        tab, title = self.tab, bench.TESTS["end_sum"]["title"]
        trap = "<img src=x onerror=document.title='owned'>"
        self.replies = {"Kimi": json.dumps({"rules": [{"test": "end_sum", "why": trap}, {"test": "far_sum", "why": "no reason"}]}), "Nemotron": '{"1": "small numbers repeat"}'}
        tab.open(self.base + "#KH0405")
        tab.click("#suggest")
        tab.until("#rule-note", "^The models have answered")
        first, second = tab.texts("#ideas li")
        self.assertIn(f"Kimi: {trap}.", first)
        self.assertIn("Nemotron objects: Small numbers repeat.", first)
        self.assertIn("Nemotron gave no objection.", second)
        self.assertEqual((tab.js("document.title"), tab.js("document.querySelectorAll('#ideas img').length")), ("Khipu console", 0))
        tab.click("#ideas button")
        self.assertIn("by a person, on Kimi's suggestion", tab.until("#frozen li", re.escape(title)))
        self.assertEqual(tab.texts("#ideas button"), ["Frozen below", "Freeze this rule"])
        self.assertNotIn("suggestion", self.freeze(bench.TESTS["top_sum"]["title"]))
        for kimi, nemotron, want in (
                ('{"rules": [{"test": "far_sum", "why": "x"}]}', models.ModelError("no answer within 600 seconds"), "Nemotron did not check this: No answer within 600 seconds."),
                (models.ModelError("the model's usage limit was reached (HTTP 429)", "come back tomorrow"), "", "Kimi gave no usable answer: The model's usage limit was reached (HTTP 429). It said: Come back tomorrow."),
                ('{"rules": [{"test": "end_sum", "why": "again"}]}', "", "Kimi named 1 rule, but only ones already frozen here or not usable on this khipu."),
                ('{"rules": []}', "", "Kimi named no rule.")):
            self.replies = {"Kimi": kimi, "Nemotron": nemotron}
            tab.click("#suggest")
            tab.until("#ideas", re.escape(want))
            tab.until("#rule-note", "^The models have answered")

    def test_an_idea_for_one_khipu_is_never_frozen_on_another(self):
        tab, detail, slow = self.tab, self.app.detail, threading.Event()
        self.addCleanup(slow.set)
        self.replies = {"Kimi": '{"rules": [{"test": "end_sum", "why": "x"}]}', "Nemotron": "{}"}
        tab.open(self.base + "#KH0405")
        tab.click("#suggest")
        tab.until("#rule-note", "^The models have answered")
        with unittest.mock.patch.object(self.app, "detail", lambda key: (slow.wait(10) if key == "KH0079" else None, detail(key))[1]):
            tab.pick("KH0079")
            tab.click("#ideas button")  # still on screen while the next khipu is on its way
            slow.set()
            tab.until("#khipu-title", "KH0079")
        time.sleep(0.3)
        self.assertEqual([e["kind"] for e in self.app.ledger.entries()], ["ask", "suggest"])

    # ------------------------------------------------------------ when something is wrong

    def test_a_refused_request_is_an_error_and_changes_nothing(self):
        tab = self.tab
        tab.open(self.base + "#KH0405")
        tab.pick("KH9999")
        self.assertEqual(tab.until("#cord", "KH9999"), "No khipu called 'KH9999' in the corpus.")
        self.assertEqual((tab.text("#khipu-title"), tab.js("document.getElementById('pick').value")), ("KH0405 (UR166)", "KH0405"))
        tab.pick("ur1097")
        tab.until("#khipu-title", "KH0110|UR1097")
        tab.open(self.base + "#KH9999")
        self.assertEqual((tab.text("#cord"), tab.text("#khipu-title")), ("No khipu called 'KH9999' in the corpus.", "KH0405 (UR166)"))
        self.freeze(bench.TESTS["top_sum"]["title"])
        with unittest.mock.patch.object(bench, "run", side_effect=RuntimeError("broken")), contextlib.redirect_stderr(io.StringIO()):
            tab.click("#frozen button")
            self.assertEqual(tab.until("#rule-note", "error"), "Internal error.")
        with unittest.mock.patch.object(self.app, "show", side_effect=ledger.LedgerHold("the disk is full")):
            tab.click("label.switch")
            self.assertEqual(tab.until("#cord", "disk"), "Nothing was written to the record: the disk is full.")
        self.assertFalse(tab.js("document.getElementById('peek').checked"), "no numbers came, so the box must not say so")
        self.assertNotRegex(tab.text("#frozen li"), "Holds|Could|Not found")
        tab.click("#frozen button")
        tab.until("#frozen li", "Holds up")

    def test_a_button_pressed_on_a_khipu_that_does_not_open_does_nothing_and_says_so(self):
        tab, detail, slow = self.tab, self.app.detail, threading.Event()
        self.addCleanup(slow.set)
        tab.open(self.base + "#KH0405")
        tab.click("#tests label", bench.TESTS["top_sum"]["title"])
        with unittest.mock.patch.object(self.app, "detail", lambda key: (slow.wait(10) if key == "KH9999" else None, detail(key))[1]):
            for button, note, want in (("#freeze", "#rule-note", "nothing was frozen"), ("#blind", "#blind-note", "no model was asked"), ("#suggest", "#rule-note", "no model was asked")):
                slow.clear()
                tab.pick("KH9999")
                tab.click(button)
                slow.set()
                self.assertEqual(tab.until(note, want), f"That khipu could not be opened, so {want}.")
        self.assertEqual(self.app.ledger.entries(), [])
        tab.click("#freeze")  # the page has said what went wrong, so this press is meant for the khipu on screen
        tab.until("#rule-note", "^Frozen as entry 0")
        self.assertEqual(self.app.ledger.entries()[0]["body"]["khipu"], "KH0405")

    def test_a_damaged_record_is_named_on_opening_and_on_checking(self):
        tab, path = self.tab, Path(self.app.ledger.path)
        self.app.show({"khipu": "KH0405"})
        self.app.show({"khipu": "KH0079"})
        tab.open(self.base)
        self.assertEqual(tab.text("#health"), "Connected · 2 entries on the record")
        tab.click("#verify")
        self.assertEqual(tab.until("#verify-note", "All"), "All 2 entries follow from the one before, and every receipt adds up.")
        good = path.read_text(encoding="utf-8")
        path.write_text(good.replace("KH0405", "KH0406"), encoding="utf-8")
        for look in (lambda: tab.click("#verify"), lambda: tab.open(self.base)):
            look()
            self.assertRegex(tab.until("#health", "breaks"), "^The stored record breaks at entry 0: .* That entry or an earlier one was changed.$")
            self.assertTrue(tab.js("document.getElementById('health').classList.contains('bad')"))
        path.write_text(good, encoding="utf-8")
        tab.click("#verify")
        tab.until("#health", "^Connected")

    def test_this_browser_remembers_the_record_it_saw(self):
        tab = self.tab
        for name in ("KH0405", "KH0079"):
            self.app.show({"khipu": name})
        tab.open(self.base)
        for names, want in ((("KH0055", "KH0217", "KH0349"), "Entry 1 is not the one this browser saw. The record has been rewritten."),
                            (("KH0359",), "This browser saw entry 2, but the record now holds only 1 entry. Entries were removed, or this is another record.")):
            self.web.app = self.console()  # sound in itself, so only a witness can tell that it is not the same record
            for name in names:
                self.web.app.show({"khipu": name})
            tab.open(self.base)
            self.assertEqual(tab.until("#health", "browser saw"), want)
            tab.click("#verify")
            tab.until("#verify-note", re.escape(want))
            tab.click("#accept")
            tab.until("#health", "^Connected")
            self.assertEqual(tab.texts("#accept"), [])
        tab.open(self.base)
        self.assertRegex(tab.text("#health"), "^Connected")

    def test_a_server_that_is_gone_is_said_and_so_is_its_return(self):
        tab = self.tab
        tab.open(self.base)
        tab.do("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=-1, uploadThroughput=-1)
        tab.click("#verify")
        self.assertEqual(tab.until("#verify-note", "answer"), "The console server did not answer.")
        self.assertEqual(tab.text("#health"), "The console server is not answering.")
        tab.do("Network.emulateNetworkConditions", offline=False, latency=0, downloadThroughput=-1, uploadThroughput=-1)
        tab.click("#verify")
        tab.until("#health", "^Connected")
        tab.do("Network.setBlockedURLs", urls=["*/api/*"])  # gone while the page was loading
        tab.do("Page.reload")
        tab.until("#health", "^The console server is not answering")
        tab.do("Network.setBlockedURLs", urls=[])
        tab.js("document.dispatchEvent(new Event('visibilitychange'))")
        tab.until("#khipu-title", "KH0405")
        tab.until("#health", "^Connected")

    def test_the_record_lists_everything_newest_first(self):
        tab = self.tab
        self.app.ledger.append("freeze", {"what": "blind", "khipu": "KH0405", "calls": 4})
        names = [k["okr_num"] for k in CORPUS["khipus"][:24]]
        for name in names:
            self.app.show({"khipu": name})
        tab.open(self.base)
        rows = tab.texts("#record > li")
        self.assertEqual(rows[0], "1 blind test sealed but never finished. The server stopped during the run.")
        self.assertRegex(rows[1], f"^Showed the numbers of {names[-1]}\n")
        self.assertEqual(len(rows), 21)
        tab.click("#older")
        tab.until("#record > li:last-child", "^Sealed a blind test on KH0405")
        self.assertEqual((len(tab.texts("#record > li")), tab.texts("#older")), (26, []))

    def test_older_entries_come_once_and_without_a_gap(self):
        tab, record, slow = self.tab, self.app.record, threading.Event()
        self.addCleanup(slow.set)
        for k in CORPUS["khipus"][:45]:
            self.app.show({"khipu": k["okr_num"]})
        tab.open(self.base)

        def listed():
            return [int(n) for n in re.findall(r"^Entry (\d+) ", "\n".join(tab.texts("#record > li")), re.M)]

        with unittest.mock.patch.object(self.app, "record", lambda before=None: (slow.wait(10) if before else None, record(before))[1]):
            tab.js("[1, 2].forEach(() => document.getElementById('older').click())")  # pressed twice
            time.sleep(0.2)
            slow.set()
            tab.until("#record > li:nth-child(40)", "Entry 5 ")
            time.sleep(0.3)
            self.assertEqual(listed(), list(range(44, 4, -1)))
            slow.clear()
            tab.click("#older")
            self.app.show({"khipu": CORPUS["khipus"][45]["okr_num"]})
            tab.click("#verify")  # draws the list again, with a newer entry on top
            tab.until("#record > li", "Entry 45 ")
            slow.set()
            time.sleep(0.3)
            self.assertEqual(listed(), list(range(45, 25, -1)))

    # ------------------------------------------------------------ getting about

    def test_links_the_back_button_and_the_skip_link(self):
        tab = self.tab
        tab.open(self.base)
        self.assertEqual(tab.js("location.hash"), "#KH0405")
        tab.pick("KH0079")
        tab.until("#khipu-title", "KH0079")
        tab.js("history.back()")
        tab.until("#khipu-title", "KH0405")
        tab.js("document.querySelector('.skip-link').click()")
        time.sleep(0.1)
        self.assertEqual((tab.text("#khipu-title"), tab.text("#cord")), ("KH0405 (UR166)", "Select a cord to read it."))

    def test_the_last_khipu_asked_for_wins(self):
        tab, detail, slow = self.tab, self.app.detail, threading.Event()
        self.addCleanup(slow.set)
        tab.open(self.base)
        with unittest.mock.patch.object(self.app, "detail", lambda key: (slow.wait(10) if key == "KH0079" else None, detail(key))[1]):
            tab.pick("KH0079")
            tab.pick("KH0055")
            tab.until("#khipu-title", "KH0055")
            slow.set()
            time.sleep(0.3)
            self.assertRegex(tab.text("#khipu-title"), "KH0055")
            self.freeze(bench.TESTS["top_sum"]["title"])
        self.assertEqual(self.app.ledger.entries()[-1]["body"]["khipu"], "KH0055")

    def test_it_fits_a_phone(self):
        tab = self.tab
        tab.do("Emulation.setDeviceMetricsOverride", width=320, height=700, deviceScaleFactor=1, mobile=True)
        self.blind(tab)
        self.freeze(bench.TESTS["top_sum"]["title"])
        self.show("KH0405")
        self.assertEqual(tab.js("document.documentElement.scrollWidth"), 320, "nothing pushes the page sideways")
        wide = tab.js("[...document.querySelectorAll('button, input, select, h1, h2, h3, p, .card')].filter((n) => n.checkVisibility() && n.getBoundingClientRect().right > 321 && !n.closest('.scroll, .stage, .record')).map((n) => n.id || n.textContent)")
        self.assertEqual(wide, [])


if __name__ == "__main__":
    unittest.main()
