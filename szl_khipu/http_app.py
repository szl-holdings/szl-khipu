# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Stdlib holographic frontend + JSON kernel backend.

One process. Python serves the UI and runs the kernels. No Gradio, no Flask.
Never paints proven_trust true. Never fabricates a joule. Λ stays Conjecture 1 OPEN.

    python -m szl_khipu.http_app --host 0.0.0.0 --port 7860
    szl-khipu serve
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import numpy as np

from szl_khipu import (
    YUYAY_AXES,
    YUYAY_FLOORS,
    UnifiedReceiptChain,
    evaluate_anatomy,
    evaluate_greenlight,
    evaluate_lambda,
    run_ayni,
    run_bay,
    run_chaski,
    run_prefix,
    run_route,
    run_shard,
    run_tile_grid,
    yarqa_attn,
)
from szl_khipu.artifact_snapshot import capture
from szl_khipu.doctrine import DOCTRINE, proven_trust
from szl_khipu.http_body import (
    SOCKET_TIMEOUT_S,
    RequestRejected,
    guarded,
    int_field,
    read_json_object,
    real_field,
    real_list_field,
)
from szl_khipu.train import mini_embed, moons, receipt_agent, tiny_khipu

SOURCE = "szl-holdings/szl-khipu"
CHAIN = UnifiedReceiptChain()
PAGE_PATH = Path(__file__).with_name("page.html")
# SZL KANCHAY (founder direction), vendored byte-for-byte (see szl/SOURCE.json).
# Fixed allowlist: the one stylesheet the page loads. System fonts; no webfonts.
SZL_DIR = Path(__file__).with_name("szl")
SZL_ASSETS = {
    "/szl/szl-design-system.css": ("szl-design-system.css", "text/css; charset=utf-8"),
}


def _page() -> str:
    return (
        PAGE_PATH.read_text(encoding="utf-8")
        .replace("__AXES__", json.dumps(list(YUYAY_AXES)))
        .replace("__FLOORS__", json.dumps([float(x) for x in YUYAY_FLOORS]))
    )


def _stamp(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload)
    out.setdefault("proven_trust", False)
    out.setdefault("energy_status", "UNAVAILABLE")
    out.setdefault("energy_j", None)
    out.setdefault("conjecture_1", "OPEN")
    out.setdefault("doctrine", DOCTRINE["version"])
    out.setdefault("source", SOURCE)
    if proven_trust is True:
        raise RuntimeError("refusing proven_trust true")
    return out


def api_lambda(body: dict[str, Any]) -> dict[str, Any]:
    # Absent axes take the YUYAY floors; a present but malformed list is a 400, never the floors.
    axes = real_list_field(body, "axes", YUYAY_FLOORS)
    if "zero" in body:
        axes[int_field(body, "zero", 0, minimum=0, maximum=len(axes) - 1)] = 0.0
    ev = evaluate_lambda(axes)
    CHAIN.emit("lambda", "evaluate", {"value": ev["value"], "blocked": ev["blocked"]})
    return _stamp(
        {
            "value": ev["value"],
            "blocked": bool(ev["blocked"]),
            "reason": ev["reason"],
            "axioms": ev["axioms"],
            "advisory": True,
        }
    )


def api_anatomy(body: dict[str, Any]) -> dict[str, Any]:
    ev = evaluate_anatomy(
        seed=int_field(body, "seed", 11),
        zero_heart=bool(body.get("zero_heart")),
        leak_canal=bool(body.get("leak_canal")),
        tamper_chain=bool(body.get("tamper_chain")),
        fabricate_joule=bool(body.get("fabricate_joule")),
        break_skeleton=bool(body.get("break_skeleton")),
        willay_fire=bool(body.get("willay_fire")),
    )
    CHAIN.emit("anatomy", "evaluate", {"blocked": ev.get("blocked"), "live_count": ev.get("live_count")})
    return _stamp(dict(ev))


def _flag(body: dict[str, Any], *keys: str) -> int:
    for k in keys:
        if k not in body:
            continue
        v = body[k]
        if isinstance(v, bool):
            return 1 if v else 0
        if isinstance(v, (int, float)):
            return 1 if v == 1 else 0
        if str(v).lower() in ("1", "true", "yes"):
            return 1
        return 0
    return 0


def api_greenlight(body: dict[str, Any]) -> dict[str, Any]:
    ev = evaluate_greenlight(
        paint_sorry=_flag(body, "paint_sorry", "paintSorry"),
        claim_proven=_flag(body, "claim_proven", "claimProven"),
        stamp_joule=_flag(body, "stamp_joule", "stampJoule"),
    )
    CHAIN.emit("greenlight", "evaluate", {"blocked": ev.get("blocked"), "greenlit": ev.get("greenlit")})
    return _stamp(dict(ev))


# Bounds on the demo attention shape: probs is seq x seq float64 (8 MiB at the cap).
YARQA_MAX_SEQ = 1024
YARQA_MAX_DIM = 256


def api_yarqa(body: dict[str, Any]) -> dict[str, Any]:
    seed = int_field(body, "seed", 7, minimum=0)
    seq = int_field(body, "seq", 12, minimum=1, maximum=YARQA_MAX_SEQ)
    dim = int_field(body, "dim", 4, minimum=1, maximum=YARQA_MAX_DIM)
    n_canals = int_field(body, "n_canals", 3, minimum=1, maximum=seq)
    rng = np.random.default_rng(seed)
    q = k = v = rng.standard_normal((seq, dim))
    out, _probs, leaked = yarqa_attn(q, k, v, n_canals=n_canals)
    CHAIN.emit("yarqa", "attn", {"leaked": float(leaked), "n_canals": n_canals})
    return _stamp(
        {
            "n_canals": n_canals,
            "seq": seq,
            "dim": dim,
            "leaked": float(leaked),
            "shape": list(out.shape),
            "cuda": "UNAVAILABLE",
        }
    )


def api_tiledigest(body: dict[str, Any]) -> dict[str, Any]:
    tamper = int_field(body, "tamper", 0)
    y = run_tile_grid(8, 4, 4, 4, tamper)
    CHAIN.emit("tiledigest", "run", {"tamper": tamper, "gridBreaks": y.get("gridBreaks")})
    return _stamp(dict(y))


def api_prefix(body: dict[str, Any]) -> dict[str, Any]:
    y = run_prefix(
        seed=int_field(body, "seed", 11),
        hijack=_flag(body, "hijack"),
        query=str(body.get("query") or "NAV"),
    )
    CHAIN.emit("prefix", "run", {"hold": y.get("hold"), "hijack": y.get("hijack")})
    return _stamp(dict(y))


def api_route(body: dict[str, Any]) -> dict[str, Any]:
    y = run_route(seed=int_field(body, "seed", 11), tamper=_flag(body, "tamper"))
    CHAIN.emit("route", "run", {"hold": y.get("hold"), "tamper": _flag(body, "tamper")})
    return _stamp(dict(y))


def api_bench(body: dict[str, Any]) -> dict[str, Any]:
    seed = int_field(body, "seed", 11)
    lam = evaluate_lambda(list(YUYAY_FLOORS))
    rng = np.random.default_rng(seed)
    q = k = v = rng.standard_normal((12, 4))
    _out, _probs, leaked = yarqa_attn(q, k, v, n_canals=3)
    green = evaluate_greenlight()
    sorry = evaluate_greenlight(paint_sorry=1)
    body_ev = evaluate_anatomy(seed=seed)
    heart = evaluate_anatomy(seed=seed, zero_heart=True)
    fifo = run_chaski(seed)
    ayni = run_ayni(seed, leak=0)
    shard = run_shard(seed)
    bay = run_bay()
    prefix = run_prefix(seed, hijack=0)
    route = run_route(seed, tamper=0)
    rows = [
        {
            "id": "lambda",
            "name": "Λ gate",
            "pass": not bool(lam.get("blocked")),
            "honesty": "ADVISORY",
            "note": "Conjecture 1 OPEN · proven_trust false",
        },
        {
            "id": "yarqa",
            "name": "YARQA canals",
            "pass": float(leaked) <= 1e-9,
            "honesty": "LIVE",
            "note": "Not SageAttention · CUDA UNAVAILABLE",
        },
        {
            "id": "greenlight",
            "name": "GreenLight Ari",
            "pass": int(green.get("greenlit", 0)) == 1 and int(sorry.get("blocked", 0)) == 1,
            "honesty": "LIVE",
            "note": "sorry cannot paint · dual of Willay",
        },
        {
            "id": "anatomy",
            "name": "Kay Pacha",
            "pass": int(body_ev.get("live_count", 0)) == 5 and bool(heart.get("blocked")),
            "honesty": "LIVE",
            "note": "zero HEART fail-closes",
        },
        {
            "id": "chaski",
            "name": "Chaski FIFO",
            "pass": int(fifo.get("fifoHold", 0)) == 1,
            "honesty": "LIVE",
            "note": "kernel, not a Hub checkpoint",
        },
        {
            "id": "ayni",
            "name": "Ayni",
            "pass": float(ayni.get("leak", 1)) < 1e-9,
            "honesty": "LIVE",
            "note": "Not a ResNet weight",
        },
        {
            "id": "shard",
            "name": "ShardWitness",
            "pass": int(shard.get("recovered", 0)) == 1,
            "honesty": "LIVE",
            "note": "RS(10,6) CHECKED ≠ Lean PROVEN",
        },
        {
            "id": "bay",
            "name": "Evidence Bay",
            "pass": int(bay.get("collapsed", 1)) == 0,
            "honesty": "LIVE",
            "note": "four rails · Space is not proof",
        },
        {
            "id": "prefix",
            "name": "PrefixWitness",
            "pass": int(prefix.get("hold", 0)) == 1,
            "honesty": "LIVE",
            "note": "original cut of RadixAttention · not SGLang",
        },
        {
            "id": "route",
            "name": "RouteWitness",
            "pass": int(route.get("hold", 0)) == 1,
            "honesty": "LIVE",
            "note": "original cut of Mixtral routing · not Mixtral",
        },
    ]
    passed = sum(1 for r in rows if r["pass"])
    CHAIN.emit("bench", "run", {"passed": passed, "total": len(rows)})
    return _stamp(
        {
            "passed": passed,
            "total": len(rows),
            "failed": len(rows) - passed,
            "rows": rows,
            "cuda": "UNAVAILABLE",
            "what_not": "Not a scrape of Qwen/Mixtral/SGLang weights. Kernel is truth.",
        }
    )


_INFER_CACHE: dict[str, tuple[Any, dict[str, Any]]] = {}
# Default reference mode never starts training because an archive is absent.
_SNAPSHOT = None
_INFER_LOCK = threading.Lock()
INFER_KINDS = ("tiny_khipu", "receipt_agent", "moons", "embed", "mini_embed")


def _checkout_artifact_root() -> Path | None:
    root = Path(__file__).resolve().parents[1]
    if not (root / "space" / "server.py").is_file():
        return None
    try:
        with (root / "pyproject.toml").open("rb") as stream:
            project = tomllib.load(stream).get("project", {})
    except (OSError, ValueError):
        return None
    return root / "artifacts" if project.get("name") == "szl-khipu" else None


def initialize_inference_artifacts(reference_root: Path | None = None) -> None:
    """Capture once; an installed wheel uses only an explicitly supplied artifact root."""
    global _SNAPSHOT
    mode = os.environ.get("SZL_KHIPU_MODE", "reference")
    configured = os.environ.get("SZL_KHIPU_ARTIFACT_ROOT")
    root = Path(configured) if configured else None
    if root is None and mode != "qualified":
        root = reference_root if reference_root is not None else _checkout_artifact_root()
    pin = os.environ.get("SZL_KHIPU_MANIFEST_SHA256", "")
    with _INFER_LOCK:
        if _SNAPSHOT is None:
            _SNAPSHOT = capture(mode, root, pin)


def artifact_readiness() -> tuple[int, dict]:
    if _SNAPSHOT is None:
        initialize_inference_artifacts()
    snapshot = _SNAPSHOT
    return (200 if snapshot.ready else 503), snapshot.status()


def _weights(key: str, filename: str, load: Any, fallback: dict[str, Any], make: Any) -> tuple[Any, dict[str, Any]]:
    """Decode the immutable captured bytes; only explicit demo mode may build weights."""
    if _SNAPSHOT is None:
        initialize_inference_artifacts()
    with _INFER_LOCK:
        if key in _INFER_CACHE:
            weights, source = _INFER_CACHE[key]
            return weights, dict(source)
        if _SNAPSHOT.mode == "invalid" or (_SNAPSHOT.mode == "qualified" and not _SNAPSHOT.ready):
            raise RequestRejected(503, "artifact identity unavailable")
        if filename in _SNAPSHOT.invalid_archives:
            raise RequestRejected(503, "artifact format unavailable")
        raw = _SNAPSHOT.archives.get(filename)
        if raw is not None:
            # Both the digest and loader see the same bounded in-memory snapshot.
            try:
                weights = load(io.BytesIO(raw))
            except Exception as exc:
                raise RequestRejected(503, "artifact decode unavailable") from exc
            source = {
                "source": f"artifacts/{filename}",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "mode": _SNAPSHOT.mode,
                "artifact_identity_verified": _SNAPSHOT.ready,
                "manifest_sha256": _SNAPSHOT.manifest_sha256,
            }
        elif _SNAPSHOT.mode == "demo":
            weights = make()
            source = {"source": "built-on-request (committed archive absent)", "mode": "demo",
                      "artifact_identity_verified": False, **fallback}
        else:
            raise RequestRejected(503, "artifact unavailable; demo fallback disabled")
        _INFER_CACHE[key] = (weights, source)
        return weights, dict(source)


def _tiny_weights() -> tuple[dict[str, Any], dict[str, Any]]:
    return _weights(
        "tiny", "tiny_khipu.npz", tiny_khipu.load_npz, {"seed": 20260721, "steps": 40},
        lambda: tiny_khipu.train(seed=20260721, steps=40)[0],
    )


def _ra_weights() -> tuple[dict[str, Any], dict[str, Any]]:
    return _weights(
        "ra", "receipt_agent.npz", receipt_agent.load_npz, {"seed": 20260721, "max_steps": 80},
        lambda: receipt_agent.train(seed=20260721, max_steps=80)[0],
    )


def _moons_weights() -> tuple[dict[str, Any], dict[str, Any]]:
    return _weights(
        "moons", "moons.npz", moons.load_npz, {"seed": 20260721, "steps": 80},
        lambda: moons.train(seed=20260721, steps=80)[0],
    )


def _embed_table() -> tuple[Any, dict[str, Any]]:
    return _weights(
        "embed", "mini_embed.npz", mini_embed.load_npz, {"seed": 20260721},
        lambda: mini_embed.build(seed=20260721),
    )


def api_infer(body: dict[str, Any]) -> dict[str, Any]:
    kind = str(body.get("kind") or "tiny_khipu")
    if kind not in INFER_KINDS:
        # Same contract as every other malformed request: an explicit 400, never a 200.
        raise RequestRejected(400, f"unknown kind {kind!r}; expected one of {', '.join(INFER_KINDS)}")
    if kind == "tiny_khipu":
        w, source = _tiny_weights()
        query = str(body.get("query") or "resolve F18 handle")
        handles = body.get("handles") or [
            {"id": "h.locked", "note": "F18 node"},
            {"id": "h.other", "note": "YUYAY spare"},
            {"id": "h.noise", "note": "unrelated theorem"},
        ]
        out = tiny_khipu.forward(w, {"query": query, "handles": handles, "decision": 0, "cite": []})
        CHAIN.emit("infer", "tiny_khipu", {"decision": int(out["decision"])})
        return _stamp(
            {
                "kind": kind,
                "decision": "NAVIGATE" if int(out["decision"]) == 1 else "ABSTAIN",
                "p": [float(x) for x in out["p"]],
                "cited": list(out["cited"]),
                "hallucinated": int(out["hallucinated"]),
                "weights": source,
                "what_not": "Not Qwen. Not 1.5B. Hard ID filter.",
            }
        )
    if kind == "receipt_agent":
        w, source = _ra_weights()
        z = np.zeros(receipt_agent.FEATURE_DIM, dtype=np.float64)
        z[0] = 0.91
        z[2] = 0.0 if _flag(body, "break_chain", "breakChain") else 1.0
        z[3] = 1.0
        z[4] = 1.0
        z[5] = 1.0
        z[7] = 1.0
        z[8] = 1.0 if _flag(body, "hard_deny", "hardDeny") else 0.0
        z[9] = 0.0 if _flag(body, "no_allow", "noAllow") else 1.0
        z[13] = 0.95
        d = receipt_agent.decide(z, w)
        CHAIN.emit("infer", "receipt_agent", {"kernel": d.get("kernel")})
        return _stamp(
            {
                "kind": kind,
                "kernel": d["kernel"],
                "surrogate": d["surrogate"],
                "agree": bool(d["agree"]),
                "decision": d["decision"],
                "weights": source,
                "what_not": "Kernel rule_check wins. Not 1.5B.",
            }
        )
    if kind == "moons":
        # Validate before any weights load: a malformed point is a 400, not a forward pass.
        x = real_field(body, "x", 0.2)
        y = real_field(body, "y", 0.3)
        w, source = _moons_weights()
        pred = moons.predict(w, np.array([[x, y]], dtype=np.float64))
        CHAIN.emit("infer", "moons", {"class": int(pred[0])})
        return _stamp(
            {
                "kind": kind,
                "x": x,
                "y": y,
                "class": int(pred[0]),
                "weights": source,
                "what_not": "2→8→2. Not 1.5B. Not a published benchmark.",
            }
        )
    # kind is "embed" or "mini_embed" (INFER_KINDS was checked above).
    table, source = _embed_table()
    tok = str(body.get("query") or body.get("token") or "F18")
    vec = table.embed(tok)
    dists = np.linalg.norm(table.table - vec, axis=1)
    order = np.argsort(dists)[:3]
    hits = [{"idx": int(i), "dist": float(dists[i])} for i in order]
    CHAIN.emit("infer", "mini_embed", {"token": tok})
    return _stamp(
        {
            "kind": "mini_embed",
            "token": tok,
            "hits": hits,
            "weights": source,
            "what_not": "V=64 d=12 hash+table L2. Not neural. Not 3290×128.",
        }
    )


def api_version() -> dict[str, Any]:
    ok, depth, brk = CHAIN.verify()
    return _stamp(
        {
            "name": "szl-khipu",
            "source": SOURCE,
            "chain_ok": bool(ok),
            "chain_depth": int(depth),
            "chain_break": brk,
            "locked_proven": DOCTRINE["lockedProvenCount"],
            "cuda": "UNAVAILABLE",
            "frontend": "python-stdlib",
            "backend": "numpy",
        }
    )


ROUTES = {
    "/api/lambda": api_lambda,
    "/api/anatomy": api_anatomy,
    "/api/greenlight": api_greenlight,
    "/api/yarqa": api_yarqa,
    "/api/tiledigest": api_tiledigest,
    "/api/prefix": api_prefix,
    "/api/route": api_route,
    "/api/bench": api_bench,
    "/api/infer": api_infer,
}


def _query_body(query: str) -> dict[str, Any]:
    """GET query-string inputs, converted with the same no-default-substitution rule."""
    qs = parse_qs(query, keep_blank_values=True)
    body: dict[str, Any] = {k: v[0] if len(v) == 1 else v for k, v in qs.items()}
    if "axes" in body:
        if not isinstance(body["axes"], str):
            raise RequestRejected(400, "axes must appear once, as comma-separated numbers")
        try:
            body["axes"] = [float(x) for x in body["axes"].split(",")] if body["axes"] else []
        except ValueError:
            raise RequestRejected(400, "axes must be comma-separated numbers") from None
    return body


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Per-socket-operation timeout: a stalled client cannot hold a worker thread.
    timeout = SOCKET_TIMEOUT_S

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(
        self, code: int, payload: Any, content_type: str = "application/json", *, close: bool = False
    ) -> None:
        if isinstance(payload, (dict, list)):
            raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        elif isinstance(payload, str):
            raw = payload.encode("utf-8")
        else:
            raw = bytes(payload)
        self.send_response(code)
        self.send_header("content-type", content_type + ("" if "charset" in content_type else "; charset=utf-8"))
        self.send_header("content-length", str(len(raw)))
        self.send_header("cache-control", "no-store")
        self.send_header("access-control-allow-origin", "*")
        if close:
            # A rejected request may leave unread body bytes; never parse them as the next request.
            self.close_connection = True
            self.send_header("connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _szl_asset(self, path: str) -> bool:
        """Serve a vendored SZL design file from the fixed allowlist, never a request-derived path."""
        asset = SZL_ASSETS.get(path)
        if asset is None:
            return False
        name, content_type = asset
        try:
            raw = (SZL_DIR / name).read_bytes()
        except OSError:
            self._send(404, {"error": "not found", "proven_trust": False})
            return True
        self.send_response(200)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(raw)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)
        return True

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-methods", "GET,POST,OPTIONS")
        self.send_header("access-control-allow-headers", "content-type")
        self.end_headers()

    def do_HEAD(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if self._szl_asset(path):
            return
        if path == "/readyz":
            code, status = artifact_readiness()
            self._send(code, status)
            return
        if path in ("/", "/index.html", "/healthz", "/version", "/api/version") or path in ROUTES:
            self.send_response(200)
            ctype = "text/html; charset=utf-8" if path in ("/", "/index.html") else "application/json"
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if self._szl_asset(path):
            return
        if path in ("/", "/index.html"):
            self._send(200, _page(), "text/html")
            return
        if path == "/readyz":
            code, status = artifact_readiness()
            self._send(code, status)
            return
        if path == "/healthz":
            self._send(200, {"ok": True, "transport": "up", "proven_trust": False})
            return
        if path in ("/version", "/api/version"):
            self._send(200, api_version())
            return
        if path == "/.well-known/szl-source.json":
            self._send(200, api_version())
            return
        if path in ROUTES:
            query = urlparse(self.path).query
            code, payload = guarded(lambda: ROUTES[path](_query_body(query)))
            self._send(code, payload)
            return
        self._send(404, {"error": "not found", "proven_trust": False})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path not in ROUTES:
            self._send(404, {"error": "not found", "proven_trust": False}, close=True)
            return
        # One strict parser (szl_khipu.http_body): bounded, strict JSON object, explicit 4xx.
        # Kernel and input faults fail closed as a 400 with the reason, never a fake 200.
        code, payload = guarded(lambda: ROUTES[path](read_json_object(self.headers, self.rfile)))
        self._send(code, payload, close=code != 200)


def make_server(host: str = "0.0.0.0", port: int = 7860) -> ThreadingHTTPServer:
    initialize_inference_artifacts()
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.allow_reuse_address = True
    return httpd


def serve(host: str = "0.0.0.0", port: int = 7860) -> None:
    httpd = make_server(host, port)
    print(json.dumps({"serve": f"http://{host}:{port}/", "proven_trust": False, "energy_status": "UNAVAILABLE"}))
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="SZL KHIPU Python frontend + backend")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=7860)
    args = p.parse_args(argv)
    serve(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
