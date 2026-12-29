# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""One strict call to one model. No retries, no fallback to another model, no partial answers.

The total-deadline watchdog and the reply checks follow szl-adversarial-arena transport.py
(MIT, Copyright (c) 2026 SZL Holdings), with its strict checks applied to every model.
A failed call is reported as failed. It is never replaced or scored as a guess.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import socket
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlparse

MAX_REPLY_BYTES = 1024 * 1024
# A model server is on this machine or this private network. Anything else needs a code change, not a setting.
ALLOWED_HOSTS = ("127.0.0.1", "localhost", "::1")


class ModelError(RuntimeError):
    """The call failed. ``str()`` is in our own words and safe to keep. ``said`` is the model server's own text, for the
    live page only: it can hold an address or an account name, so it never goes on the record."""

    def __init__(self, why: str, said: str = ""):
        super().__init__(why)
        self.said = said


@dataclass(frozen=True)
class Seat:
    name: str
    model: str
    where: str  # in words, such as "Ollama cloud" or "this server": the page and the record say where the data goes
    url: str = "http://127.0.0.1:11434"
    api: str = "ollama"  # or "openai" for llama-server's /v1/chat/completions
    think: bool | str | None = None  # Ollama's thinking level. None keeps the model's own default.
    max_tokens: int = 32_000  # thinking counts too; a reply that hits the limit is a failure

    def __post_init__(self) -> None:
        if not all(isinstance(text, str) and text for text in (self.name, self.model, self.where, self.url)):
            raise ValueError("a seat needs a name, a model and where it runs, all as text")
        parts = urlparse(self.url)
        if (self.api not in ("ollama", "openai") or parts.scheme != "http" or parts.hostname not in ALLOWED_HOSTS
                or parts.path not in ("", "/") or parts.port == 0):  # reading the port refuses one that cannot be
            raise ValueError(f"seat {self.name}: use api ollama or openai on a loopback http address")
        if self.think not in (None, True, False, "low", "medium", "high") or (self.think is not None and self.api != "ollama"):
            raise ValueError(f"seat {self.name}: think is true, false, low, medium or high, and only for api ollama")
        if not isinstance(self.max_tokens, int) or isinstance(self.max_tokens, bool) or self.max_tokens < 1:
            raise ValueError(f"seat {self.name}: max_tokens must be a positive whole number")

    def record(self) -> dict:
        """What the ledger keeps about who was asked and how."""
        return {"seat": self.name, "model": self.model, "where": self.where, "think": self.think, "max_tokens": self.max_tokens}


@dataclass(frozen=True)
class Reply:
    text: str
    seconds: float
    tokens_in: int | None
    tokens_out: int | None


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _same_model(asked: str, answered) -> bool:
    # Ollama may drop the :cloud suffix. llama-server may answer with a file path. Any other name is a different model.
    if not isinstance(answered, str):
        return False
    return answered in (asked, asked.removesuffix(":cloud"))


def _said(doc) -> str:
    """The server's own words for a refusal. Only the error text: other fields can hold a sign-in link."""
    error = doc.get("error") if isinstance(doc, dict) else None
    if isinstance(error, dict):
        error = error.get("message")
    return " ".join(error.split())[:300] if isinstance(error, str) else ""


def read_reply(seat: Seat, status: int, data: bytes, seconds: float) -> Reply:
    """Accept one complete answer from the model that was asked. Refuse everything else."""
    if len(data) > MAX_REPLY_BYTES:
        raise ModelError("the reply was too large")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        doc = None
    if status == 429:
        raise ModelError("the model's usage limit was reached (HTTP 429)", _said(doc))
    if status != 200:
        raise ModelError(f"the model server answered HTTP {status}", _said(doc))
    if doc is None:
        raise ModelError("the reply was not valid JSON")
    if not isinstance(doc, dict) or doc.get("error"):
        raise ModelError("the model server reported an error", _said(doc))
    if seat.api == "ollama":
        message, finished = doc.get("message"), doc.get("done") is True and doc.get("done_reason", "stop") == "stop"
        tokens = _count(doc.get("prompt_eval_count")), _count(doc.get("eval_count"))
    else:
        choice = (doc.get("choices") or [None])[0]
        choice = choice if isinstance(choice, dict) else {}
        message, finished = choice.get("message"), choice.get("finish_reason") == "stop"
        usage = doc.get("usage") if isinstance(doc.get("usage"), dict) else {}
        tokens = _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens"))
    if not _same_model(seat.model, doc.get("model")):
        raise ModelError("a different model answered")
    if not finished:
        raise ModelError("the answer was cut off")
    if not isinstance(message, dict) or message.get("tool_calls"):
        raise ModelError("the reply was not a plain message")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ModelError("the model sent an empty answer")
    try:
        content.encode()
    except UnicodeEncodeError:  # half of a two-part character: it can be neither stored nor given a digest
        raise ModelError("the answer holds broken characters") from None
    return Reply(content, seconds, *tokens)


def ask(seat: Seat, text: str, *, timeout: float = 600.0) -> Reply:
    body = {"model": seat.model, "messages": [{"role": "user", "content": text}], "stream": False}
    if seat.api == "ollama":
        path = "/api/chat"
        body["options"] = {"temperature": 0, "num_predict": seat.max_tokens}
        if seat.think is not None:
            body["think"] = seat.think
    else:
        path = "/v1/chat/completions"
        body |= {"temperature": 0, "max_tokens": seat.max_tokens}
    raw = json.dumps(body).encode()
    parts = urlparse(seat.url)
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)
    expired, line = threading.Event(), []  # the socket itself: http.client forgets it when the server says it will close

    def stop() -> None:
        expired.set()
        for sock in line:
            with contextlib.suppress(OSError):  # it may be closed already
                sock.shutdown(socket.SHUT_RDWR)

    watchdog = threading.Timer(timeout, stop)
    watchdog.daemon = True
    started = time.monotonic()
    try:
        watchdog.start()
        conn.connect()
        line.append(conn.sock)
        conn.request("POST", path, body=raw, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        status, data = resp.status, resp.read(MAX_REPLY_BYTES + 1)
    except (http.client.HTTPException, OSError, AttributeError, ValueError) as exc:
        if expired.is_set() or isinstance(exc, TimeoutError):
            raise ModelError(f"no answer within {timeout:g} seconds") from None
        raise ModelError("the model server could not be reached") from None
    finally:
        watchdog.cancel()
        conn.close()
    seconds = round(time.monotonic() - started, 2)
    if expired.is_set():
        raise ModelError(f"no answer within {timeout:g} seconds")
    return read_reply(seat, status, data, seconds)
