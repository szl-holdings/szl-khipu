# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Run each owned kernel against its independent reference and record the result.

A record keeps four states apart: numerical correctness, compatibility,
performance and deployment. Correctness is measured here. The other three are
filled only from evidence the caller supplies; without it they say UNAVAILABLE
or NOT_QUALIFIED. A kernel's package name or file name sets none of them.
"""
from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import math
import platform
import re
import subprocess
from pathlib import Path

from kernel_qualification import SCHEMA, contracts, reference, vectors

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
STAMP = re.compile(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
TILES = ((4, 4), (1, 1), (3, 5))
CANALS = (1, 2, 3)
MASKS = (("causal", 3, 4), ("sliding", 3, 4), ("sliding", 1, 4), ("prefix", 3, 4), ("prefix", 3, 2))


class QualificationError(ValueError):
    """The qualification request is invalid. No record is produced."""


def _flat(value):
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_flat(item))
        return out
    return [value]


def _shape(value):
    """The full nesting structure, so ragged results cannot pass as rectangular ones."""
    if isinstance(value, (list, tuple)):
        return [_shape(item) for item in value]
    return None


def compare(measured, expected, tolerance):
    """Element-wise check ``|m - e| <= abs + rel * |e|``. Returns the worst errors."""
    if _shape(measured) != _shape(expected):
        return {"status": "FAIL", "reason": "SHAPE_MISMATCH", "elements": 0,
                "max_abs_error": None, "max_rel_error": None}
    got, want = _flat(measured), _flat(expected)
    worst_abs = worst_rel = 0.0
    ok = True
    for m, e in zip(got, want):
        m, e = float(m), float(e)
        if not (math.isfinite(m) and math.isfinite(e)):
            return {"status": "FAIL", "reason": "NON_FINITE", "elements": len(want),
                    "max_abs_error": None, "max_rel_error": None}
        err = abs(m - e)
        worst_abs = max(worst_abs, err)
        if e != 0.0:
            worst_rel = max(worst_rel, err / abs(e))
        if not err <= tolerance["abs"] + tolerance["rel"] * abs(e):
            ok = False
    return {"status": "PASS" if ok else "FAIL", "reason": None if ok else "OUTSIDE_TOLERANCE",
            "elements": len(want), "max_abs_error": repr(worst_abs),
            "max_rel_error": repr(worst_rel)}


def _lists(array):
    return array.tolist()


# --- per-operation plans: (case name, kernel thunk, reference thunk) ------------------
def _plan(op, np, fn):
    plan = []
    if op in ("yarqa_attn", "yarqa_attn_output", "naive_attn", "tiled_attn", "maskmod_attn"):
        for case in vectors.attention_cases():
            a = case["args"]
            q, k, v = a["Q"], a["K"], a["V"]
            s = len(q)
            if op == "yarqa_attn":
                for n in CANALS + (s + 5,):
                    plan.append((f"{case['case']}/canals={n}",
                                 lambda q=q, k=k, v=v, n=n: [_lists(x) for x in fn(q, k, v, n)[:2]],
                                 lambda q=q, k=k, v=v, n=n: list(reference.canal_attention(q, k, v, n))))
            elif op == "yarqa_attn_output":
                for n in sorted({min(c, s) for c in CANALS}):
                    plan.append((f"{case['case']}/canals={n}",
                                 lambda q=q, k=k, v=v, n=n: _lists(fn(q, k, v, n)),
                                 lambda q=q, k=k, v=v, n=n: reference.canal_attention(q, k, v, n)[0]))
            elif op == "naive_attn":
                plan.append((case["case"],
                             lambda q=q, k=k, v=v: [_lists(x) for x in fn(q, k, v)[:2]],
                             lambda q=q, k=k, v=v: list(reference.attention(q, k, v))))
            elif op == "tiled_attn":
                for br, bc in TILES:
                    plan.append((f"{case['case']}/tile={br}x{bc}",
                                 lambda q=q, k=k, v=v, br=br, bc=bc: _lists(fn(q, k, v, br, bc)[0]),
                                 lambda q=q, k=k, v=v: reference.attention(q, k, v)[0]))
            else:
                for kind, window, prefix in MASKS:
                    plan.append((f"{case['case']}/{kind}/w={window}/p={prefix}",
                                 lambda q=q, k=k, v=v, kind=kind, window=window, prefix=prefix:
                                 [_lists(x) for x in fn(q, k, v, kind, window, prefix)[:2]],
                                 lambda q=q, k=k, v=v, kind=kind, window=window, prefix=prefix:
                                 list(reference.masked_attention(q, k, v, kind, window, prefix))))
    elif op == "block_kv_gather":
        for case in vectors.gather_cases():
            pages, table = case["args"]["pages"], case["args"]["table"]

            def run(pages=pages, table=table):
                source = np.asarray(pages)
                result = fn(source, table)
                if result.dtype != source.dtype:
                    raise QualificationError("page dtype was not preserved")
                return _lists(result)
            plan.append((case["case"], run,
                         lambda pages=pages, table=table: reference.gather(pages, table)))
    elif op in ("rms_norm", "layer_norm"):
        for case in vectors.norm_cases():
            a = case["args"]
            x, gamma, eps = a["x"], a.get("gamma"), a["eps"]
            if op == "rms_norm":
                plan.append((case["case"],
                             lambda x=x, gamma=gamma, eps=eps: _lists(fn(x, gamma, eps)[0]),
                             lambda x=x, gamma=gamma, eps=eps:
                             [reference.rms_norm(row, gamma, eps) for row in x]))
                plan.append((case["case"] + "/rank1",
                             lambda x=x, gamma=gamma, eps=eps: _lists(fn(x[0], gamma, eps)[0]),
                             lambda x=x, gamma=gamma, eps=eps: reference.rms_norm(x[0], gamma, eps)))
            else:
                beta = None if gamma is None else vectors.floats(case["case"] + ":beta", len(gamma))
                plan.append((case["case"],
                             lambda x=x, gamma=gamma, beta=beta, eps=eps: _lists(fn(x, gamma, beta, eps)),
                             lambda x=x, gamma=gamma, beta=beta, eps=eps:
                             [reference.layer_norm(row, gamma, beta, eps) for row in x]))
    elif op == "wgm":
        for case in vectors.wgm_cases():
            x, w = case["args"]["x"], case["args"]["w"]
            plan.append((case["case"], lambda x=x, w=w: float(fn(x, w)),
                         lambda x=x, w=w: reference.weighted_geometric_mean(x, w)))
    else:
        raise QualificationError("no test plan for operation " + op)
    return plan


def _unsupported(op, name, fn):
    """A thunk that makes one call the contract declares unsupported."""
    base = vectors.attention_cases()[3]["args"]  # general_8x4
    q, k, v = base["Q"], base["K"], base["V"]
    extra = ("causal",) if op == "maskmod_attn" else (2,) if op.startswith("yarqa") else ()
    attention = {
        "rank1_q": lambda: fn(q[0], k, v, *extra),
        "sequence_mismatch": lambda: fn(q, k, v + [v[0]], *extra),
        "head_dim_mismatch": lambda: fn(q, [row + [0.5] for row in k], v, *extra),
        "non_numeric": lambda: fn([["a"] * 4 for _ in q], k, v, *extra),
        "complex_input": lambda: fn([[complex(x, 1.0) for x in row] for row in q], k, v, *extra),
        "zero_canals": lambda: fn(q, k, v, 0),
        "bool_canals": lambda: fn(q, k, v, True),
        "unknown_kind": lambda: fn(q, k, v, "diagonal"),
    }
    pages = vectors.gather_cases()[0]["args"]["pages"]
    x = vectors.norm_cases()[0]["args"]["x"]
    other = {
        "index_too_large": lambda: fn(pages, [0, len(pages)]),
        "negative_index": lambda: fn(pages, [0, -1]),
        "gamma_mismatch": lambda: fn(x, [1.0] * (len(x[0]) + 1)),
        "beta_mismatch": lambda: fn(x, None, [0.0] * (len(x[0]) + 1)),
        "rejects_axis_above_one": lambda: fn([0.5, 1.5], [0.5, 0.5]),
        "rejects_negative_weight": lambda: fn([0.5, 0.5], [1.5, -0.5]),
        "rejects_weight_sum": lambda: fn([0.5, 0.5], [0.5, 0.6]),
        "rejects_length_mismatch": lambda: fn([0.5, 0.5], [1.0]),
        "rejects_nan": lambda: fn([0.5, float("nan")], [0.5, 0.5]),
        "rejects_empty": lambda: fn([], []),
    }
    if op in ("rms_norm", "layer_norm") and name == "non_numeric":
        return lambda: fn([["a", "b"], ["c", "d"]])
    table = attention if name in attention else other
    if name not in table:
        raise QualificationError("no unsupported-input case named " + name)
    return table[name]


def _probe(thunk, expect):
    try:
        result = thunk()
    except Exception as exc:  # the refusal itself is the observation being recorded
        observed = "RAISED:" + type(exc).__name__
        return observed, expect == "raises"
    if expect == "returns_zero":
        return "RETURNED", isinstance(result, float) and result == 0.0
    return "RETURNED", False


def _kernel(operation, source):
    """The function under test, only if it comes from the file whose bytes are recorded."""
    module_name, function_name = operation["function"].split(":")
    module = importlib.import_module(module_name)
    loaded = inspect.getsourcefile(module)
    if loaded is None or Path(loaded).resolve() != source.resolve():
        raise QualificationError("the imported kernel is not the source file being qualified")
    return getattr(module, function_name)


def commit_binding(root, commit, path, data):
    """Whether ``data`` is the content of ``path`` at ``commit`` in the checkout at ``root``.

    MATCHES_COMMIT or DIFFERS_FROM_COMMIT when git can say, UNVERIFIED when it cannot.
    """
    try:
        found = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet",
                                f"{commit}:{path}"], capture_output=True, text=True, timeout=30,
                               check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "UNVERIFIED"
    if found.returncode != 0:
        return "UNVERIFIED"
    blob = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
    return "MATCHES_COMMIT" if found.stdout.strip() == blob else "DIFFERS_FROM_COMMIT"


def _run_operation(operation, np, tolerance, source):
    fn = _kernel(operation, source)
    declared = dict(operation["tolerance"]) if tolerance is None else dict(tolerance)
    cases = []
    for name, kernel, expected in _plan(operation["op"], np, fn):
        try:
            result = compare(kernel(), expected(), declared)
        except Exception as exc:  # a crash on a supported input is a failed case, not a skip
            result = {"status": "FAIL", "reason": "RAISED:" + type(exc).__name__, "elements": 0,
                      "max_abs_error": None, "max_rel_error": None}
        cases.append(dict(result, case=name))
    unsupported = []
    for name in operation["unsupported"]:
        expect = "returns_zero" if name.startswith("rejects_") else "raises"
        observed, ok = _probe(_unsupported(operation["op"], name, fn), expect)
        unsupported.append({"case": name, "expected": expect, "observed": observed,
                            "status": "PASS" if ok else "FAIL"})
    probes, findings = [], list(operation["findings"])
    for name in operation["probes"]:
        observed, _ = _probe(_unsupported(operation["op"], name, fn), "raises")
        probes.append({"case": name, "observed": observed})
        if observed == "RETURNED":
            findings.append(f"{operation['op']} accepted the undeclared input '{name}' without "
                            "raising. The contract does not cover it.")
    passed = (bool(cases) and all(c["status"] == "PASS" for c in cases)
              and all(u["status"] == "PASS" for u in unsupported))
    return {"op": operation["op"], "function": operation["function"],
            "tolerance": {"abs": repr(float(declared["abs"])), "rel": repr(float(declared["rel"]))},
            "status": "PASS" if passed else "FAIL", "cases": cases, "unsupported": unsupported,
            "probes": probes, "findings": findings}


def environment():
    """The interpreter and NumPy this run actually used. MEASURED, not declared."""
    import numpy as np
    return {"python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "numpy": np.__version__, "system": platform.system(), "machine": platform.machine()}


def qualify(contract, *, root, source_commit, observed_at, tolerance=None, support=None,
            performance=None, conflicts=None):
    """Return the qualification record of one contract.

    ``tolerance`` overrides the declared tolerance; a record made with an
    override says so and is for testing the gate, not for qualification.
    ``support`` is a ``support_matrix.matrix`` result and ``performance`` a
    ``benchmarks.summary`` result; both are optional evidence.
    """
    if not isinstance(source_commit, str) or not SHA40.fullmatch(source_commit):
        raise QualificationError("source_commit must be a 40-hex commit")
    if not isinstance(observed_at, str) or not STAMP.fullmatch(observed_at):
        raise QualificationError("observed_at must be a UTC time")
    root = Path(root)
    record = {
        "schema": SCHEMA, "kernel": contract["kernel"], "hub_repo": contract["hub_repo"],
        "class": contract["class"], "observed_at": observed_at,
        "source": dict(contract["source"], commit=None, file_sha256=None, identity="UNAVAILABLE",
                       commit_binding="UNAVAILABLE", helpers_sha256={}),
        "owner_conflict": (conflicts or {}).get(contract["kernel"]),
        "artifact": {"identity": "UNAVAILABLE",
                     "reason": "no build evidence supplied; a source file is not an artifact"},
        "vectors_sha256": None, "environment": None, "tolerance_overridden": tolerance is not None,
        "operations": [], "findings": list(contract["findings"]),
    }
    correctness = "NOT_RUN"
    if contract["class"] == "NUMERICAL_KERNEL":
        import numpy as np
        source = root / contract["source"]["path"]
        bindings = set()
        digests = {}
        for path in [contract["source"]["path"], *contract["helpers"]]:
            data = (root / path).read_bytes()
            digests[path] = hashlib.sha256(data).hexdigest()
            bindings.add(commit_binding(root, source_commit, path, data))
        if "DIFFERS_FROM_COMMIT" in bindings:
            raise QualificationError("source bytes differ from the named commit")
        record["source"].update(
            commit=source_commit, identity="MEASURED",
            file_sha256=digests.pop(contract["source"]["path"]), helpers_sha256=digests,
            commit_binding="MATCHES_COMMIT" if bindings == {"MATCHES_COMMIT"} else "UNVERIFIED")
        record["vectors_sha256"] = vectors.suite_digest()
        record["environment"] = environment()
        record["operations"] = [_run_operation(op, np, tolerance, source)
                                for op in contract["operations"]]
        ok = bool(record["operations"]) and all(o["status"] == "PASS" for o in record["operations"])
        # An overridden tolerance can never produce a PASS: the declared one was not tested.
        correctness = "FAIL" if not ok else "PASS" if tolerance is None else "NOT_RUN"
    if support is not None and support.get("kernel") != contract["kernel"]:
        raise QualificationError("support matrix belongs to another kernel")
    if performance is not None and performance.get("kernel") != contract["kernel"]:
        raise QualificationError("benchmark summary belongs to another kernel")
    if support is not None and support.get("artifact"):
        record["artifact"] = support["artifact"]
    record["states"] = {
        "numerical_correctness": correctness,
        "compatibility": "UNAVAILABLE" if support is None else support["state"],
        "performance": "UNAVAILABLE" if performance is None else performance["state"],
        "deployment": "NOT_QUALIFIED",
    }
    record["next_action"] = next_action(record)
    return record


def next_action(record):
    """The single next step for this kernel, in fixed priority order."""
    states = record["states"]
    if record["class"] == "UNAVAILABLE_NOT_OWNED_HERE":
        return "Qualify this kernel in its recorded source repository; it is not tested here."
    if record["class"] == "NOT_A_NUMERICAL_KERNEL":
        return "No numerical qualification applies. Keep the card from claiming a kernel build."
    if record["owner_conflict"]:
        return ("Resolve the source owner: the inventory and the hardware source lock name "
                "different repositories.")
    if states["numerical_correctness"] != "PASS":
        return "Fix the failing correctness or input-refusal cases, then rerun on the same vectors."
    if record["source"]["commit_binding"] != "MATCHES_COMMIT":
        return "Rerun in a git checkout that contains the named commit, so the source can be bound to it."
    if states["compatibility"] in ("UNAVAILABLE", "REFERENCE_PATH_ONLY"):
        return ("Build the declared variants reproducibly and supply their metadata and file "
                "digests; until then only the NumPy CPU reference path is supported.")
    if states["performance"] != "MEASURED":
        return "Record a benchmark receipt with raw samples for the current source bytes."
    return "Request separate deployment qualification; nothing here authorizes publication."


def qualify_all(*, root, source_commit, observed_at, supports=None, performances=None):
    conflicts = contracts.owner_conflicts(root)
    return [qualify(contract, root=root, source_commit=source_commit, observed_at=observed_at,
                    support=(supports or {}).get(contract["kernel"]),
                    performance=(performances or {}).get(contract["kernel"]), conflicts=conflicts)
            for contract in contracts.CONTRACTS]


def canonical_bytes(record):
    return (json.dumps(record, ensure_ascii=True, indent=2, sort_keys=True, allow_nan=False)
            + "\n").encode("utf-8")
