# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual package and Space handlers using the committed Nano fixtures."""

import hashlib
import importlib.util
import io
import json
import os
import select
import signal
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from szl_khipu import http_app
from szl_khipu.artifact_snapshot import NAMES, capture

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def archives(tmp_path):
    for name in (*NAMES, "TRAINING_RECEIPT.json"):
        shutil.copyfile(ROOT / "artifacts" / name, tmp_path / name)
    return tmp_path


def pin(root):
    return digest((root / "TRAINING_RECEIPT.json").read_bytes())


def rewrite_record(root, name, data):
    (root / name).write_bytes(data)
    path = root / "TRAINING_RECEIPT.json"
    manifest = json.loads(path.read_bytes())
    manifest["artifacts"][name]["sha256"] = digest(data)
    path.write_text(json.dumps(manifest))


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(http_app, "_SNAPSHOT", None)
    monkeypatch.setattr(http_app, "_INFER_CACHE", {})


def configure(monkeypatch, root, mode="qualified"):
    monkeypatch.setenv("SZL_KHIPU_MODE", mode)
    monkeypatch.setenv("SZL_KHIPU_ARTIFACT_ROOT", str(root))
    monkeypatch.setenv("SZL_KHIPU_MANIFEST_SHA256", pin(root))


@contextmanager
def serve(handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def request(port, method, path, body=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(method, path, body=json.dumps(body) if body else None,
                     headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if raw else None
    finally:
        conn.close()


@pytest.mark.parametrize("surface", ["package", "space"])
@pytest.mark.parametrize("mode", ["reference", "qualified"])
def test_http_surfaces(fresh, archives, monkeypatch, surface, mode):
    configure(monkeypatch, archives, mode)
    if surface == "space":
        spec = importlib.util.spec_from_file_location("artifact_space", ROOT / "space/server.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        handler = module.Handler
    else:
        http_app.initialize_inference_artifacts()
        handler = http_app.Handler

    ready = mode == "qualified"
    (archives / "tiny_khipu.npz").write_bytes(b"later disk change")
    with serve(handler) as port:
        for method in ("GET", "HEAD"):
            status, payload = request(port, method, "/readyz")
            assert status == (200 if ready else 503)
            if method == "GET":
                assert payload["archive_schema_verified"] is ready
                assert payload["training_eval_verified"] is False
            else:
                assert payload is None
            assert request(port, method, "/healthz")[0] == 200
        for kind in ("tiny_khipu", "receipt_agent", "moons", "embed", "mini_embed"):
            status, result = request(port, "POST", "/api/infer", {"kind": kind})
            assert status == 200
            archive = ("mini_embed" if kind == "embed" else kind) + ".npz"
            weights = result["weights"]
            assert weights["sha256"] == digest((ROOT / "artifacts" / archive).read_bytes())
            assert weights["artifact_identity_verified"] is ready
            assert weights["mode"] == mode


@pytest.mark.parametrize("variant", ["invalid", "shape", "nonfinite", "metadata"])
def test_digest_matching_unusable_archive_is_rejected(archives, variant):
    raw = b"unreadable archive"
    name = "mini_embed.npz"
    if variant != "invalid":
        with np.load(archives / name) as archive:
            arrays = dict(archive)
        if variant == "shape":
            arrays["table"] = arrays["table"][:2]
        if variant == "nonfinite":
            arrays["table"][0, 0] = np.nan
        if variant == "metadata":
            arrays["D"] = np.array(17)
        buffer = io.BytesIO()
        np.savez(buffer, **arrays)
        raw = buffer.getvalue()
    rewrite_record(archives, name, raw)
    snapshot = capture("qualified", archives, pin(archives))
    assert not snapshot.ready and not snapshot.archives


def test_demo_only_builds_for_missing_archives(fresh, archives, monkeypatch):
    (archives / "moons.npz").write_bytes(b"")
    (archives / "tiny_khipu.npz").unlink()
    configure(monkeypatch, archives, "demo")
    build = Mock(return_value=object())
    with pytest.raises(http_app.RequestRejected) as error:
        http_app._weights("moons", "moons.npz", Mock(), {}, build)
    assert error.value.status == 503
    build.assert_not_called()
    _, source = http_app._weights("tiny", "tiny_khipu.npz", Mock(), {}, build)
    assert source["mode"] == "demo" and not source["artifact_identity_verified"]
    build.assert_called_once()


@pytest.mark.parametrize("variant", ["pin", "missing", "tamper", "duplicate", "extra"])
def test_manifest_failures(archives, variant):
    path = archives / "TRAINING_RECEIPT.json"
    if variant == "missing":
        (archives / "moons.npz").unlink()
    if variant == "tamper":
        (archives / "moons.npz").write_bytes(b"different")
    if variant == "duplicate":
        path.write_text('{"artifacts": {}, "artifacts": {}}')
    if variant == "extra":
        manifest = json.loads(path.read_bytes())
        manifest["artifacts"]["other"] = {"sha256": "0" * 64}
        path.write_text(json.dumps(manifest))
    snapshot = capture("qualified", archives, "a" * 64 if variant == "pin" else pin(archives))
    assert not snapshot.ready and not snapshot.archives


def test_qualified_needs_explicit_root_and_pin(fresh, archives, monkeypatch):
    configure(monkeypatch, archives)
    monkeypatch.delenv("SZL_KHIPU_ARTIFACT_ROOT")
    assert http_app.artifact_readiness()[0] == 503
    with pytest.raises(http_app.RequestRejected) as error:
        http_app.api_infer({"kind": "moons"})
    assert error.value.status == 503


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required for frontend callback test")
def test_space_inference_labels():
    subprocess.run(["node", str(ROOT / "tests/test_artifact_ui_offline.cjs")], check=True)


@pytest.mark.skipif(os.name != "posix", reason="container termination uses POSIX signals")
def test_space_process_exits_cleanly_on_sigterm():
    env = {**os.environ, "PORT": "0", "SZL_KHIPU_MODE": "reference"}
    process = subprocess.Popen([sys.executable, "-u", str(ROOT / "space/server.py")],
                               stdout=subprocess.PIPE, text=True, env=env)
    try:
        if not select.select([process.stdout], [], [], 10)[0]:
            pytest.fail("Space server did not announce a port")
        line = process.stdout.readline()
        port = int(line.split("0.0.0.0:")[1].split()[0])
        assert request(port, "GET", "/healthz")[0] == 200
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
