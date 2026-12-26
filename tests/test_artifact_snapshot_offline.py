# SPDX-License-Identifier: Apache-2.0
"""Offline handler contracts with synthetic tensors and no model execution."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
# Allow the documented standalone invocation from a clean checkout.
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location("offline_artifact_snapshot", ROOT / "szl_khipu/artifact_snapshot.py")
assert SPEC and SPEC.loader
mod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


class Refusal(ValueError):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


def extract(path, names, namespace):
    """Compile the actual functions/classes but skip all model imports and initialization."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names]
    if {node.name for node in nodes} != set(names):
        raise RuntimeError("entry point missing")
    exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), namespace)
    return namespace


def synthetic_archive(name):
    """Build independent, shape-correct zero tensors without reading released weights."""
    shapes = {
        "tiny_khipu.npz": {"E": (24, 12), "W": (2, 12), "b": (2,), "Wc": (12,)},
        "receipt_agent.npz": {"W1": (16, 24), "b1": (16,), "W2": (8, 16),
                              "b2": (8,), "W3": (4, 8), "b3": (4,)},
        "moons.npz": {"W1": (8, 2), "b1": (8,), "W2": (2, 8), "b2": (2,)},
        "mini_embed.npz": {"table": (64, 12)},
    }
    arrays = {key: np.zeros(shape, dtype=np.float32) for key, shape in shapes[name].items()}
    if name == "mini_embed.npz":
        arrays.update(V=np.array(64), D=np.array(12))
    stream = io.BytesIO()
    np.savez(stream, **arrays)
    return stream.getvalue()


class ArtifactContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        records = {}
        for name in mod.NAMES:
            raw = synthetic_archive(name)
            (self.root / name).write_bytes(raw)
            records[name] = {"sha256": hashlib.sha256(raw).hexdigest()}
        self.manifest = json.dumps({"artifacts": records}).encode()
        (self.root / "TRAINING_RECEIPT.json").write_bytes(self.manifest)
        self.pin = hashlib.sha256(self.manifest).hexdigest()

    def snapshot(self):
        return mod.capture("qualified", self.root, self.pin)

    def namespace(self, snapshot):
        return extract("szl_khipu/http_app.py", {"_weights", "artifact_readiness", "Handler"}, {
            "Any": Any, "io": io, "hashlib": hashlib, "threading": threading,
            "_SNAPSHOT": snapshot, "_INFER_CACHE": {}, "_INFER_LOCK": threading.Lock(),
            "RequestRejected": Refusal, "BaseHTTPRequestHandler": BaseHTTPRequestHandler,
            "SOCKET_TIMEOUT_S": 2.0, "urlparse": urlparse, "SZL_ASSETS": {}, "json": json,
            "sys": sys, "ROUTES": {},
        })

    def test_qualified_bytes_verified_and_immutable(self):
        snap = self.snapshot()
        self.assertTrue(snap.ready)
        self.assertTrue(snap.status()["archive_schema_verified"])
        self.assertFalse(snap.status()["training_eval_verified"])
        old = snap.archives["tiny_khipu.npz"]
        (self.root / "tiny_khipu.npz").write_bytes(b"changed")
        ns = self.namespace(snap)
        maker = mock.Mock()
        loader = mock.Mock(side_effect=lambda stream: stream.read())
        result, source = ns["_weights"]("tiny", "tiny_khipu.npz", loader, {}, maker)
        self.assertEqual(result, old)
        self.assertEqual(source["sha256"], hashlib.sha256(old).hexdigest())
        self.assertTrue(source["artifact_identity_verified"])
        self.assertFalse(self.snapshot().ready)
        maker.assert_not_called()
        loader.assert_called_once()

    def test_bad_manifest_and_missing_archive_fail_closed(self):
        cases = ("bad-pin", "missing", "tamper", "duplicate", "extra")
        for case in cases:
            with self.subTest(case=case):
                original = self.root / "tiny_khipu.npz"
                before = original.read_bytes()
                raw = self.manifest
                pin = self.pin
                if case == "bad-pin":
                    pin = "0" * 64
                elif case == "missing":
                    original.unlink()
                elif case == "tamper":
                    original.write_bytes(b"wrong")
                elif case == "duplicate":
                    raw = b'{"artifacts": {}, "artifacts": {}}'
                    pin = hashlib.sha256(raw).hexdigest()
                elif case == "extra":
                    obj = json.loads(raw)
                    obj["artifacts"]["extra.npz"] = {"sha256": "0" * 64}
                    raw = json.dumps(obj).encode()
                    pin = hashlib.sha256(raw).hexdigest()
                (self.root / "TRAINING_RECEIPT.json").write_bytes(raw)
                snap = mod.capture("qualified", self.root, pin)
                self.assertFalse(snap.ready)
                self.assertEqual(len(snap.archives), 0)
                ns = self.namespace(snap)
                loader, builder = mock.Mock(), mock.Mock()
                with self.assertRaises(Refusal) as err:
                    ns["_weights"]("tiny", "tiny_khipu.npz", loader, {}, builder)
                self.assertEqual(err.exception.status, 503)
                loader.assert_not_called()
                builder.assert_not_called()
                original.write_bytes(before)
                (self.root / "TRAINING_RECEIPT.json").write_bytes(self.manifest)

    def test_matching_digest_does_not_admit_invalid_tensor_bytes(self):
        name = "moons.npz"
        raw = b"this matches the manifest but is not a tensor archive"
        (self.root / name).write_bytes(raw)
        obj = json.loads(self.manifest)
        obj["artifacts"][name]["sha256"] = hashlib.sha256(raw).hexdigest()
        manifest = json.dumps(obj).encode()
        (self.root / "TRAINING_RECEIPT.json").write_bytes(manifest)
        snap = mod.capture("qualified", self.root, hashlib.sha256(manifest).hexdigest())
        self.assertFalse(snap.ready)
        self.assertFalse(snap.status()["archive_schema_verified"])
        self.assertEqual(len(snap.archives), 0)
        for mode in ("qualified", "reference", "demo"):
            with self.subTest(mode=mode):
                ns = self.namespace(snap if mode == "qualified" else mod.capture(mode, self.root))
                loader, builder = mock.Mock(), mock.Mock()
                with self.assertRaises(Refusal) as caught:
                    ns["_weights"]("moons", name, loader, {}, builder)
                self.assertEqual(caught.exception.status, 503)
                loader.assert_not_called()
                builder.assert_not_called()

    def test_reference_and_demo_never_qualified(self):
        (self.root / "moons.npz").unlink()
        for mode in ("reference", "demo", "bad"):
            snap = mod.capture(mode, self.root)
            self.assertFalse(snap.ready)
            ns = self.namespace(snap)
            builder = mock.Mock(return_value=object())
            if mode == "demo":
                _, source = ns["_weights"]("moons", "moons.npz", mock.Mock(), {"seed": 11}, builder)
                self.assertEqual(source["mode"], "demo")
                self.assertFalse(source["artifact_identity_verified"])
                self.assertNotIn("sha256", source)
                builder.assert_called_once()
            else:
                with self.assertRaises(Refusal):
                    ns["_weights"]("moons", "moons.npz", mock.Mock(), {}, builder)
                builder.assert_not_called()

    def test_decode_failure_does_not_build(self):
        ns = self.namespace(self.snapshot())
        builder = mock.Mock()
        with self.assertRaises(Refusal) as error:
            ns["_weights"]("tiny", "tiny_khipu.npz", mock.Mock(side_effect=ValueError("bad")), {}, builder)
        self.assertEqual(error.exception.status, 503)
        self.assertEqual(ns["_INFER_CACHE"], {})
        builder.assert_not_called()

    def test_actual_get_head_routes(self):
        for snap in (self.snapshot(), mod.capture("reference", self.root)):
            ns = self.namespace(snap)
            space = extract("space/server.py", {"Handler"}, {
                "BaseHTTPRequestHandler": BaseHTTPRequestHandler, "_body": None,
                "_artifact_readiness": ns["artifact_readiness"], "urlparse": urlparse,
                "STATIC_ASSETS": {}, "json": json, "KERNEL": "UNAVAILABLE",
            })
            for handler in (ns["Handler"], space["Handler"]):
                for method in ("GET", "HEAD"):
                    for path, status in (("/healthz", 200), ("/readyz", 200 if snap.ready else 503)):
                        with self.subTest(handler=handler, method=method, path=path, status=status):
                            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
                            worker = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
                            worker.start()
                            try:
                                req = Request(f"http://127.0.0.1:{server.server_port}{path}", method=method)
                                try:
                                    response = urlopen(req, timeout=3)
                                except HTTPError as error:
                                    response = error
                                with response:
                                    self.assertEqual(response.status, status)
                                    raw = response.read()
                                if method == "HEAD":
                                    self.assertEqual(raw, b"")
                                elif path == "/readyz":
                                    self.assertEqual(json.loads(raw)["artifact_identity_verified"], snap.ready)
                            finally:
                                server.shutdown()
                                server.server_close()
                                worker.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
