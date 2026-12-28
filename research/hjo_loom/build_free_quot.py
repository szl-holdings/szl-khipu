#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Build or re-check the sealed free-module Quot census (V9, V10).

    python research/hjo_loom/build_free_quot.py --jobs 4 --write research/hjo_loom/free_quot_v1.json
    python research/hjo_loom/build_free_quot.py --jobs 4 --check research/hjo_loom/free_quot_v1.json

For R = F_q[[T^a, T^b]] every row counts R-submodules of the free module R^n of
colength m by exact enumeration. V9 compares the counts for (2, b) with the closed
formula of Huang-Jiang (arXiv:2312.12528 Thm 1.6). V10 tests the counts for other
(a, b), where no closed formula is published, against the rationality and
reflection principle Huang-Jiang prove for every Gorenstein germ (Thm 1.2, 1.5).
--check recomputes every number and requires byte-identical output; --jobs only
spreads rows over processes. Finite checks and finite data; no theorem is proved.
"""
import argparse
import importlib.util
import json
import multiprocessing
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# By path, not through the szl_khipu package: its __init__ imports numpy.
_SPEC = importlib.util.spec_from_file_location("hjo_loom", ROOT / "szl_khipu" / "hjo_loom.py")
h = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = h
_SPEC.loader.exec_module(h)

SCHEMA = "szl.khipu.free-quot/v1"
WORK_CAP = 80_000_000
ALL_FIELDS = [2, 3, 4, 5, 7, 8, 9]
PLAN = (  # (a, b, rank, field, colength_ceiling)
    [(2, 3, 1, q, 10) for q in ALL_FIELDS]
    + [(2, 3, 2, 2, 8), (2, 3, 2, 3, 8), (2, 3, 3, 2, 6)]
    + [(2, 5, 1, q, 10) for q in ALL_FIELDS] + [(2, 5, 2, 2, 8)]
    + [(2, 7, 1, q, 12) for q in (2, 3, 4, 5)] + [(2, 9, 1, q, 12) for q in (2, 3)]
    + [(3, 4, 1, q, 8) for q in ALL_FIELDS] + [(3, 4, 2, 2, 8), (3, 4, 2, 3, 5)]
    + [(3, 5, 1, q, 10) for q in (2, 3, 4, 5)] + [(3, 5, 2, 2, 6)]
    + [(4, 5, 1, q, 12) for q in (2, 3)]
    + [(3, 7, 1, 2, 12), (4, 7, 1, 2, 12), (5, 6, 1, 2, 12)]
)


def run_row(row: tuple) -> dict:
    a, b, rank, q, ceiling = row
    run = h.quot_free_census(a, b, rank, q, ceiling, budget=WORK_CAP)
    counts = run["counts"]
    rep = h.reflection_report(a, b, rank, q, counts)
    out = {"pair": [a, b], "rank": rank, "field": q, "colength_ceiling": ceiling,
           "counts": counts, "cumulative_work_steps": run["cumulative_work"], "stop": run["stop"],
           "normalized": rep["normalized"],
           "reflection": {k: rep[k] for k in ("status", "degree_bound", "nontrivial_pairs",
                                              "vanishing_checked", "failed_at")}}
    delta = h.gap_poset(a, b).delta
    top, measured = 2 * rank * delta, len(counts) - 1
    if measured >= rank * delta:
        n = rep["normalized"]
        out["implied_polynomial"] = {
            "label": "IMPLIED_BY_THM_1_2_AND_1_5",
            "measured_through_degree": min(measured, top),
            "coefficients": [n[k] if k <= measured else q ** (rank * (k - rank * delta)) * n[top - k]
                             for k in range(top + 1)]}
    if a == 2:
        theorem = h.huang_jiang_two_strand_counts(b, rank, q, measured)
        out["theorem_counts"] = theorem
        out["agree"] = [x == y for x, y in zip(counts, theorem)]
        if "implied_polynomial" in out:
            out["implied_equals_theorem_polynomial"] = (
                out["implied_polynomial"]["coefficients"] == h.huang_jiang_two_strand_polynomial(b, rank, q))
    return out


def build(jobs: int = 1) -> dict:
    if jobs > 1:
        with multiprocessing.Pool(jobs) as pool:
            rows = pool.map(run_row, PLAN, chunksize=1)
    else:
        rows = [run_row(r) for r in PLAN]
    v9 = [r for r in rows if r["pair"][0] == 2]
    v10 = [r for r in rows if r["pair"][0] != 2]
    if any(not all(r["agree"]) or r.get("implied_equals_theorem_polynomial") is False for r in v9):
        raise h.HjoHold("V9_MISMATCH")
    if any(r["reflection"]["status"] == "FAILS" for r in rows):
        raise h.HjoHold("V10_REFLECTION_FAILS")
    if any(r["stop"] != "COLENGTH_CEILING" for r in rows):
        raise h.HjoHold("PLAN_ROW_HIT_WORK_CAP")
    status = [r["reflection"]["status"] for r in v10]
    record = {
        "schema": SCHEMA,
        "statements": {
            "V9": "brute-force #R-submodules of R^n of colength m, R = F_q[[T^2,T^b]], b odd, "
                  "== Huang-Jiang arXiv:2312.12528 Thm 1.6 at L = q, N(t) = AG_n(1/q, q^n t; b+2)",
            "V10": "for (a, b) with a >= 3 the counts satisfy what Huang-Jiang arXiv:2312.12528 prove for "
                   "every Gorenstein germ: N(t) = (t;q)_n Z(t) is a polynomial (Thm 1.2) with "
                   "N(t) = q^(n^2 delta) t^(2 n delta) N(1/(q^n t)) on F_q-points (Thm 1.5); only the "
                   "relations the counts reach are tested",
            "implied_polynomial": "coefficients above the measured degree are computed from the "
                                  "measured ones with Thm 1.5, not enumerated",
        },
        "sources": {
            "arXiv:2312.12528v3": "Huang, Jiang. Motivic Coh and Quot zeta functions of singular curves. "
                                  "Thm 1.2, Thm 1.5, Thm 1.6 (= Thm 10.1)",
            "arXiv:2305.06411v2": "Huang, Jiang. Punctual Quot schemes and Cohen-Lenstra series of the cusp "
                                  "singularity. Thm 1.6 (tested in tests/test_hjo_free_quot.py)",
        },
        "method": "exact echelon enumeration over GF(q) (szl_khipu/hjo_loom.py, quot_free_census); "
                  "ambient R^n / T^K O^n with K = quot_free_cutoff; see METHOD.md",
        "fields": ALL_FIELDS,
        "work_cap_steps_per_series": WORK_CAP,
        "work_unit": "one call of the echelon recursion",
        "V9": v9,
        "V10": v10,
        "summary": {
            "series": len(rows),
            "colength_counts": sum(len(r["counts"]) for r in rows),
            "v9_series_agreeing": sum(1 for r in v9 if all(r["agree"])),
            "v9_series": len(v9),
            "v10_series": len(v10),
            "v10_reflection_holds": status.count("HOLDS"),
            "v10_too_short_to_test": status.count("TOO_SHORT_TO_TEST"),
            "v10_nontrivial_pairs_tested": sum(r["reflection"]["nontrivial_pairs"] for r in v10),
        },
        "finite_check_only": True,
        "new_theorem_proved": False,
        "polynomial_in_q_claimed": False,
        "independent_replication": False,
        "signature_verified": False,
    }
    return h.seal(record)


def render(record: dict) -> bytes:
    return (json.dumps(record, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", type=Path)
    g.add_argument("--check", type=Path)
    ap.add_argument("--jobs", type=int, default=1, help="worker processes")
    args = ap.parse_args()
    start = time.time()
    if args.jobs < 1:
        print(json.dumps({"status": "HOLD", "reason": "JOBS_INVALID"}))
        return 3
    if args.write and args.write.exists():
        print(json.dumps({"status": "HOLD", "reason": "REFUSE_OVERWRITE"}))
        return 3
    if args.check:
        try:
            declared = json.loads(args.check.read_bytes()).get("schema")
        except (OSError, ValueError, AttributeError):
            declared = None
        if declared != SCHEMA:
            print(json.dumps({"status": "HOLD", "reason": "SCHEMA_MISMATCH", "expected": SCHEMA}))
            return 3
    try:
        body = render(build(args.jobs))
    except h.HjoHold as exc:
        print(json.dumps({"status": "HOLD", "reason": str(exc)}))
        return 3
    if args.write:
        args.write.write_bytes(body)
        status = "WRITTEN"
    elif args.check.read_bytes() != body:
        print(json.dumps({"status": "HOLD", "reason": "CERTIFICATE_REPLAY_MISMATCH"}))
        return 3
    else:
        status = "REPLAY_MATCH"
    print(json.dumps({"status": status, "sha256": json.loads(body)["sha256"],
                      "seconds": round(time.time() - start, 1)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
