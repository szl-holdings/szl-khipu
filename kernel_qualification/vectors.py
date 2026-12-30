# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Deterministic synthetic inputs for kernel qualification.

Values come from a SHA-256 counter stream, so the same seed gives the same
floats on every platform and Python version. No random module, no clock.
Inputs are plain nested lists so the reference and the kernel read the same
numbers.
"""
from __future__ import annotations

import hashlib
import json

DOMAIN = "szl.kernel-qualification.vectors/v1"


def floats(seed, count, scale=1.0):
    """``count`` floats in [-scale, scale) from the stream named ``seed``."""
    out = []
    for counter in range(count):
        block = hashlib.sha256(f"{DOMAIN}|{seed}|{counter}".encode("utf-8")).digest()
        unit = (int.from_bytes(block[:8], "big") >> 11) / float(1 << 53)  # [0, 1)
        out.append((2.0 * unit - 1.0) * scale)
    return out


def matrix(seed, rows, cols, scale=1.0):
    flat = floats(seed, rows * cols, scale)
    return [flat[r * cols:(r + 1) * cols] for r in range(rows)]


def unit_interval(seed, count):
    """Floats in (0, 1]: never zero, so a zero axis appears only where a case sets one."""
    return [(v + 1.0) / 2.0 if v > -1.0 else 1.0 for v in floats(seed, count)]


def weights(seed, count):
    raw = [v + 0.05 for v in unit_interval(seed, count)]
    total = sum(raw)
    return [v / total for v in raw]


def _qkv(seed, s, d, dv, scale=1.0):
    return {"Q": matrix(seed + ":q", s, d, scale), "K": matrix(seed + ":k", s, d, scale),
            "V": matrix(seed + ":v", s, dv, scale)}


def attention_cases():
    """Shared by every attention operation. Sizes stay small: the reference is O(S^2 D)."""
    cases = [
        ("s1_d1", _qkv("s1d1", 1, 1, 1)),
        ("s1_d4", _qkv("s1d4", 1, 4, 3)),
        ("d1", _qkv("d1", 6, 1, 2)),
        ("general_8x4", _qkv("g84", 8, 4, 3)),
        ("general_13x5", _qkv("g135", 13, 5, 7)),
        ("large_magnitude", _qkv("large", 9, 4, 2, scale=8.0)),
        ("tiny_magnitude", _qkv("tiny", 7, 3, 2, scale=1e-8)),
    ]
    zero_q = _qkv("zeroq", 6, 3, 2)
    zero_q["Q"][2] = [0.0] * 3
    zero_v = _qkv("zerov", 6, 3, 2)
    zero_v["V"][4] = [0.0] * 2
    equal = _qkv("equal", 5, 2, 2)
    equal["K"] = [list(equal["K"][0]) for _ in range(5)]
    cases += [("zero_query_row", zero_q), ("zero_value_row", zero_v), ("equal_scores", equal)]
    return [{"case": name, "args": args} for name, args in cases]


def gather_cases():
    pages = matrix("pages", 6, 3)
    ints = [[r * 10 + c for c in range(4)] for r in range(5)]
    return [
        {"case": "permutation", "args": {"pages": pages, "table": [5, 0, 3, 1, 4, 2]}},
        {"case": "repeats", "args": {"pages": pages, "table": [2, 2, 0, 2]}},
        {"case": "single", "args": {"pages": pages, "table": [3]}},
        {"case": "empty_table", "args": {"pages": pages, "table": []}},
        {"case": "integer_pages", "args": {"pages": ints, "table": [4, 1, 1, 0]}},
    ]


def norm_cases():
    cases = [
        ("general_4x8", {"x": matrix("n48", 4, 8), "eps": 1e-5}),
        ("with_gamma", {"x": matrix("ng", 3, 5), "gamma": floats("ng:g", 5), "eps": 1e-5}),
        ("d1", {"x": matrix("nd1", 4, 1), "eps": 1e-5}),
        ("single_row", {"x": matrix("n1", 1, 6), "eps": 1e-5}),
        ("zero_row", {"x": [[0.0] * 5, floats("nz", 5)], "eps": 1e-5}),
        ("constant_row", {"x": [[0.75] * 6, floats("nc", 6)], "eps": 1e-5}),
        ("tiny_eps", {"x": matrix("ne", 3, 4), "eps": 1e-30}),
        ("huge_eps", {"x": matrix("nh", 3, 4), "eps": 1e3}),
        ("large_magnitude", {"x": matrix("nl", 3, 4, scale=1e6), "eps": 1e-5}),
        ("tiny_magnitude", {"x": matrix("nt", 3, 4, scale=1e-9), "eps": 1e-5}),
    ]
    return [{"case": name, "args": args} for name, args in cases]


def wgm_cases():
    zero = unit_interval("wz", 5)
    zero[3] = 0.0
    cases = [
        ("general_9", {"x": unit_interval("w9", 9), "w": weights("w9:w", 9)}),
        ("single_axis", {"x": [0.37], "w": [1.0]}),
        ("all_ones", {"x": [1.0] * 4, "w": weights("w1:w", 4)}),
        ("zero_axis", {"x": zero, "w": weights("wz:w", 5)}),
        ("tiny_axes", {"x": [1e-300, 0.5, 1e-200], "w": weights("wt:w", 3)}),
        ("uniform_weights", {"x": unit_interval("wu", 8), "w": [0.125] * 8}),
    ]
    return [{"case": name, "args": args} for name, args in cases]


def suite_digest():
    """SHA-256 of every generated input, so a record can name the exact vectors it used."""
    body = {"attention": attention_cases(), "gather": gather_cases(), "norm": norm_cases(),
            "wgm": wgm_cases()}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("ascii")).hexdigest()
