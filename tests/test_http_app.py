# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Python frontend + backend — stdlib HTTP, fail-closed."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from szl_khipu import http_app
from szl_khipu.doctrine import proven_trust
from szl_khipu.http_app import SZL_ASSETS, SZL_DIR, make_server

ROOT = Path(__file__).resolve().parents[1]


class HttpAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = make_server("127.0.0.1", 0)
        cls.port = int(cls.httpd.server_address[1])
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _get(self, path: str) -> tuple[int, bytes, str]:
        with urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
            return r.status, r.read(), r.headers.get_content_type()

    def _post(self, path: str, body: dict) -> dict:
        req = Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))

    def test_index_is_python_frontend(self) -> None:
        code, raw, ctype = self._get("/")
        text = raw.decode("utf-8")
        self.assertEqual(code, 200)
        self.assertEqual(ctype, "text/html")
        self.assertIn("Knot the run", text)
        self.assertIn("Conjecture 1", text)
        self.assertIn("energy unavailable", text.lower())
        self.assertIn("Python FE+BE", text)
        self.assertNotIn("proven_trust=true", text.lower().replace(" ", ""))

    def test_head_health(self) -> None:
        req = Request(f"http://127.0.0.1:{self.port}/healthz", method="HEAD")
        with urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.read(), b"")

    def test_health_and_version(self) -> None:
        _, raw, _ = self._get("/healthz")
        health = json.loads(raw)
        self.assertTrue(health["ok"])
        self.assertFalse(health["proven_trust"])
        _, raw, _ = self._get("/version")
        ver = json.loads(raw)
        self.assertFalse(ver["proven_trust"])
        self.assertEqual(ver["energy_status"], "UNAVAILABLE")
        self.assertEqual(ver["conjecture_1"], "OPEN")
        self.assertEqual(ver["frontend"], "python-stdlib")
        self.assertIs(proven_trust, False)

    def test_lambda_zero_route(self) -> None:
        ok = self._post("/api/lambda", {})
        self.assertFalse(ok["blocked"])
        self.assertFalse(ok["proven_trust"])
        z = self._post("/api/lambda", {"zero": 0})
        self.assertTrue(z["blocked"])
        self.assertEqual(z["value"], 0.0)

    def test_anatomy_fail_closed_and_no_joule(self) -> None:
        live = self._post("/api/anatomy", {})
        self.assertEqual(live["live_count"], 5)
        self.assertFalse(live["blocked"])
        self.assertIsNone(live["energy_j"])
        dead = self._post("/api/anatomy", {"zero_heart": True})
        self.assertTrue(dead["blocked"])
        fake = self._post("/api/anatomy", {"fabricate_joule": True})
        self.assertTrue(fake["blocked"])
        self.assertIsNone(fake["energy_j"])

    def test_greenlight_fail_closed(self) -> None:
        ok = self._post("/api/greenlight", {})
        self.assertEqual(ok["greenlit"], 1)
        self.assertFalse(ok["proven_trust"])
        self.assertEqual(ok["energy"], "UNAVAILABLE")
        sorry = self._post("/api/greenlight", {"paint_sorry": 1})
        self.assertEqual(sorry["blocked"], 1)
        claim = self._post("/api/greenlight", {"claim_proven": 1})
        self.assertEqual(claim["blocked"], 1)
        joule = self._post("/api/greenlight", {"stamp_joule": 1})
        self.assertEqual(joule["blocked"], 1)
        self.assertEqual(joule["energy"], "UNAVAILABLE")

    def test_yarqa_and_grid(self) -> None:
        y = self._post("/api/yarqa", {"n_canals": 3})
        self.assertLessEqual(y["leaked"], 1e-9)
        self.assertEqual(y["cuda"], "UNAVAILABLE")
        g = self._post("/api/tiledigest", {"tamper": 1})
        self.assertEqual(g["gridBreaks"], 1)

    def test_prefix_route_bench_infer(self) -> None:
        p = self._post("/api/prefix", {})
        self.assertEqual(p["hold"], 1)
        self.assertFalse(p["proven_trust"])
        poisoned = self._post("/api/prefix", {"hijack": 1})
        self.assertEqual(poisoned["hold"], 0)
        r = self._post("/api/route", {})
        self.assertEqual(r["hold"], 1)
        swapped = self._post("/api/route", {"tamper": 1})
        self.assertEqual(swapped["hold"], 0)
        b = self._post("/api/bench", {"seed": 11})
        self.assertEqual(b["passed"], b["total"])
        self.assertGreaterEqual(b["total"], 10)
        inf = self._post("/api/infer", {"kind": "tiny_khipu", "query": "resolve F18 handle"})
        self.assertIn(inf["decision"], ("NAVIGATE", "ABSTAIN"))
        self.assertEqual(inf["hallucinated"], 0)
        self.assertIn("Not Qwen", inf["what_not"])
        ra = self._post("/api/infer", {"kind": "receipt_agent", "hard_deny": 1})
        self.assertEqual(ra["kernel"], "BLOCKED")
        self.assertEqual(ra["decision"], "BLOCKED")

    def test_tiny_infer_uses_only_supplied_formula_handles(self) -> None:
        query = {"kind": "tiny_khipu", "query": "resolve F18 handle"}
        other = {"id": "h.f1", "note": "F1 node"}
        target = {"id": "h.f18", "note": "F18 spare"}
        for body in (query, dict(query, handles=[]), dict(query, handles=[other]),
                     {"kind": "tiny_khipu", "handles": [target]}):
            with self.subTest(body=body):
                result = self._post("/api/infer", body)
                self.assertEqual((result["decision"], result["cited"]), ("ABSTAIN", []))
                self.assertEqual(result["grounding_policy"], "tiny-khipu.formula-id.v1")
        resolved = self._post("/api/infer", dict(query, handles=[other, target]))
        self.assertEqual(resolved["raw_decision"], "NAVIGATE")
        self.assertEqual((resolved["decision"], resolved["cited"]), ("NAVIGATE", ["h.f18"]))
        refused = self._post("/api/infer", dict(query, handles=[other]))
        self.assertEqual(refused["raw_decision"], resolved["raw_decision"])
        self.assertEqual(refused["p"], resolved["p"])

    def test_tiny_infer_rejects_invalid_inputs(self) -> None:
        good = {"id": "a", "note": "F18"}
        for value in (None, {}, "bad", [None], [{}], [good, good], [dict(good, id=" ")],
                      [dict(good, note=1)], [dict(good, id=42)]):
            with self.subTest(value=value), self.assertRaises(HTTPError) as ctx:
                self._post("/api/infer", {"kind": "tiny_khipu", "handles": value})
            self.assertEqual(ctx.exception.code, 400)
            self.assertTrue(json.loads(ctx.exception.read())["blocked"])
        with self.assertRaises(HTTPError) as ctx:
            self._post("/api/infer", {"kind": "tiny_khipu", "query": 18})
        self.assertEqual(ctx.exception.code, 400)

    def test_unknown_is_404(self) -> None:
        with self.assertRaises(HTTPError) as ctx:
            self._get("/nope")
        self.assertEqual(ctx.exception.code, 404)

    def test_infer_unknown_kind_is_an_explicit_400_not_a_200(self) -> None:
        for kind in ("nope", "TINY_KHIPU", "1.5B"):
            with self.subTest(kind=kind), self.assertRaises(HTTPError) as ctx:
                self._post("/api/infer", {"kind": kind})
            self.assertEqual(ctx.exception.code, 400)
            payload = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertIn("unknown kind", payload["error"])
            self.assertTrue(payload["blocked"])
            self.assertIs(payload["proven_trust"], False)

    def test_infer_names_the_committed_archive_that_answered(self) -> None:
        receipt = json.loads((ROOT / "artifacts" / "TRAINING_RECEIPT.json").read_text("utf-8"))
        for kind, body, archive in (
            ("tiny_khipu", {}, "tiny_khipu.npz"),
            ("receipt_agent", {}, "receipt_agent.npz"),
            ("moons", {"x": 0.2, "y": 0.3}, "moons.npz"),
            ("mini_embed", {"query": "F18"}, "mini_embed.npz"),
        ):
            with self.subTest(kind=kind):
                weights = self._post("/api/infer", {"kind": kind, **body})["weights"]
                self.assertEqual(weights["source"], f"artifacts/{archive}")
                self.assertEqual(weights["sha256"], receipt["artifacts"][archive]["sha256"])

    def test_reference_missing_archive_fails_and_explicit_demo_is_labelled(self) -> None:
        with tempfile.TemporaryDirectory() as empty, \
                mock.patch.dict(http_app._INFER_CACHE, {}, clear=True), \
                mock.patch.object(http_app, "_SNAPSHOT", http_app.capture("reference", Path(empty))):
            build = mock.Mock(return_value=object())
            with self.assertRaises(http_app.RequestRejected) as ctx:
                http_app._weights("test", "moons.npz", mock.Mock(), {"seed": 11}, build)
            self.assertEqual(ctx.exception.status, 503)
            build.assert_not_called()
            with mock.patch.object(http_app, "_SNAPSHOT", http_app.capture("demo", Path(empty))):
                _, weights = http_app._weights("test", "moons.npz", mock.Mock(), {"seed": 11}, build)
        self.assertEqual(weights["source"], "built-on-request (committed archive absent)")
        self.assertEqual(weights["mode"], "demo")
        self.assertEqual(weights["seed"], 11)
        self.assertFalse(weights["artifact_identity_verified"])
        self.assertNotIn("sha256", weights)
        build.assert_called_once()

    def test_page_loads_vendored_szl_design_system_locally(self) -> None:
        _code, raw, _ctype = self._get("/")
        text = raw.decode("utf-8")
        self.assertIn('href="./szl/szl-design-system.css"', text)
        self.assertNotIn("fonts.googleapis", text)
        self.assertNotIn("@font-face", text)
        for path, (name, content_type) in SZL_ASSETS.items():
            with self.subTest(path=path):
                code, body, ctype = self._get(path)
                self.assertEqual(code, 200)
                self.assertEqual(ctype, content_type.split(";")[0])
                self.assertEqual(body, (SZL_DIR / name).read_bytes())
                req = Request(f"http://127.0.0.1:{self.port}{path}", method="HEAD")
                with urlopen(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(r.headers["content-length"], str(len(body)))
                    self.assertEqual(r.read(), b"")
        for path in ("/szl/SOURCE.json", "/szl/../page.html", "/szl/szl-console.css", "/kanchay/kanchay.css"):
            with self.subTest(path=path), self.assertRaises(HTTPError) as ctx:
                self._get(path)
            self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
