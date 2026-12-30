# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Turn retained benchmark receipts into benchmark points. Real measurements only.

Reads receipts of the existing ``szl.yarqa-cpu-benchmark/v1`` shape (see
``benchmarks/yarqa_cpu.py``). A receipt is refused unless its own digest
verifies, it came from a clean tree, it reports its warm-up and sample counts
and every method carries its raw samples. Points keep the hardware they were
measured on; nothing is scaled, averaged across machines or projected onto
hardware that was not exercised.
"""
from __future__ import annotations

import hashlib
import json
import math

RECEIPT_SCHEMA = "szl.yarqa-cpu-benchmark/v1"
KERNEL_BY_SOURCE = {"szl_khipu/yarqa.py": "yarqa-attn"}


class BenchmarkError(ValueError):
    """The receipt is not usable evidence. Carries one stable reason code."""


def _median(samples):
    ordered = sorted(samples)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2.0


def points(receipt, current_source_sha256):
    """Validate one receipt and return its benchmark points.

    ``current_source_sha256`` maps repository paths to the SHA-256 of the bytes
    in the tree being qualified. A receipt measured on other bytes is kept but
    marked STALE_SOURCE: it is history, not evidence about the current source.
    """
    if not isinstance(receipt, dict) or receipt.get("schema") != RECEIPT_SCHEMA:
        raise BenchmarkError("UNKNOWN_RECEIPT_SCHEMA")
    body = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
    try:
        text = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except ValueError:
        raise BenchmarkError("RECEIPT_NOT_CANONICAL") from None
    if receipt.get("receipt_sha256") != hashlib.sha256(text.encode()).hexdigest():
        raise BenchmarkError("RECEIPT_DIGEST_MISMATCH")
    if receipt.get("observation") != "LOCAL_MEASUREMENT":
        raise BenchmarkError("NOT_A_MEASUREMENT")
    if receipt.get("tracked_worktree_dirty") is not False:
        raise BenchmarkError("DIRTY_WORKTREE")
    protocol, hardware, software = (receipt.get(k) for k in ("protocol", "hardware", "software"))
    sources = receipt.get("source_files_sha256")
    if not all(isinstance(v, dict) for v in (protocol, hardware, software, sources)):
        raise BenchmarkError("RECEIPT_INCOMPLETE")
    warmup, count = protocol.get("warmup"), protocol.get("samples")
    if type(warmup) is not int or warmup < 0 or type(count) is not int or count < 1:
        raise BenchmarkError("WARMUP_OR_SAMPLE_COUNT_MISSING")
    kernels = sorted({KERNEL_BY_SOURCE[path] for path in sources if path in KERNEL_BY_SOURCE})
    if len(kernels) != 1:
        raise BenchmarkError("RECEIPT_NOT_BOUND_TO_ONE_KERNEL")
    binding = ("CURRENT" if all(current_source_sha256.get(path) == digest
                                for path, digest in sources.items()) else "STALE_SOURCE")
    cases = receipt.get("cases")
    if not isinstance(cases, list) or not cases:
        raise BenchmarkError("NO_CASES")
    out = []
    for row in cases:
        methods = row.get("methods") if isinstance(row, dict) else None
        if not isinstance(methods, dict) or not methods:
            raise BenchmarkError("CASE_WITHOUT_METHODS")
        if (any(type(row.get(k)) is not int or not 0 <= row[k] < 2**53
                for k in ("sequence", "head_dim", "canals", "seed"))
                or not isinstance(row.get("input_sha256"), str)):
            raise BenchmarkError("CASE_INCOMPLETE")
        for method in sorted(methods):
            metrics = methods[method]
            samples = metrics.get("samples_us") if isinstance(metrics, dict) else None
            if not isinstance(samples, list) or not samples:
                raise BenchmarkError("RAW_SAMPLES_MISSING")
            if (len(samples) != count or any(isinstance(s, bool) or not isinstance(s, (int, float))
                                             or not math.isfinite(s) or s <= 0 for s in samples)):
                raise BenchmarkError("RAW_SAMPLES_INVALID")
            peak = metrics.get("traced_peak_allocation_bytes")
            if peak is not None and (type(peak) is not int or not 0 <= peak < 2**53):
                raise BenchmarkError("ALLOCATION_INVALID")
            if metrics.get("correctness_parity_pass") is not True:
                raise BenchmarkError("TIMED_AN_INCORRECT_RESULT")
            out.append({
                "kernel": kernels[0], "method": method,
                "sequence": row["sequence"], "head_dim": row["head_dim"], "canals": row["canals"],
                "seed": row["seed"], "input_sha256": row["input_sha256"],
                "samples": len(samples), "warmup": warmup,
                "median_us": repr(float(_median(samples))),
                "min_us": repr(float(min(samples))), "max_us": repr(float(max(samples))),
                "traced_peak_allocation_bytes": peak,
                "source_binding": binding,
            })
    return {
        "kernel": kernels[0], "receipt_sha256": receipt["receipt_sha256"],
        "observed_at": receipt.get("observed_at"), "source_revision": receipt.get("source_revision"),
        "source_binding": binding,
        "hardware": {k: hardware.get(k) for k in ("system", "release", "machine", "processor",
                                                  "logical_cpus", "gpu")},
        "software": {"python": software.get("python"), "numpy": software.get("numpy")},
        "threads": receipt.get("thread_controls_requested"),
        "timing": protocol.get("timing"),
        "energy_joules": "UNAVAILABLE" if protocol.get("energy_joules") is None else "REPORTED",
        "peak_process_memory_bytes": ("UNAVAILABLE" if protocol.get("peak_process_memory_bytes") is None
                                      else "REPORTED"),
        "points": out,
    }


def summary(kernel, receipts):
    """The performance state of one kernel from its validated receipts (``points`` results)."""
    mine = [r for r in receipts if r["kernel"] == kernel]
    if not mine:
        state = "UNAVAILABLE"
    elif any(r["source_binding"] == "CURRENT" for r in mine):
        state = "MEASURED"
    else:
        state = "STALE_SOURCE"
    return {"kernel": kernel, "state": state, "receipts": mine,
            "gpu": "NOT_EXERCISED" if mine and all(r["hardware"].get("gpu") == "NOT_EXERCISED"
                                                    for r in mine) else "UNAVAILABLE"}
