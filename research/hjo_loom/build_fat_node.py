#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Build or re-check the sealed fat-node census (V12).

    python research/hjo_loom/build_fat_node.py --jobs 4 --write research/hjo_loom/fat_node_v1.json
    python research/hjo_loom/build_fat_node.py --jobs 4 --check research/hjo_loom/fat_node_v1.json

Every row counts submodules L of F = F_q[[x,y]]^r with x^u y^v F in L, of colength n,
by exact enumeration, and compares them with Huang-Jiang-Oblomkov, "Sheaves on nodal
singularities I" (arXiv:2610.34676): Theorem A(a) at r = 1, proved there, and
Theorem 11.1 at r >= 2, stated there with its proof deferred to part II. Only the
cases of Theorem 11.1 that need no Macdonald polynomial beyond a single row are
compared (v = 1, or u = 0). --check recomputes every number and requires
byte-identical output. Finite checks and finite data; no theorem is proved.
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

SCHEMA = "szl.khipu.fat-node-quot/v1"
WORK_CAP = 80_000_000
PLAN = (  # (u, v, rank, field, n_max)
    [(1, 1, 1, q, 8) for q in (2, 3, 4, 5)]
    + [(2, 1, 1, 2, 7), (2, 1, 1, 3, 6), (3, 1, 1, 2, 6), (4, 1, 1, 2, 6),
       (2, 2, 1, 2, 6), (2, 2, 1, 3, 5), (3, 2, 1, 2, 6), (3, 3, 1, 2, 6)]
    + [(0, 2, 2, 2, 6), (0, 2, 2, 3, 5), (0, 2, 2, 4, 4), (0, 3, 2, 2, 5), (0, 2, 3, 2, 4)]
    + [(1, 1, 2, 2, 7), (1, 1, 2, 3, 5), (1, 1, 2, 4, 4), (2, 1, 2, 2, 6), (3, 1, 2, 2, 4),
       (1, 1, 3, 2, 4)]
)


def run_row(row: tuple) -> dict:
    u, v, rank, q, n_max = row
    field = h.galois_field(q)
    work, counts, steps = [0], [], []
    for n in range(n_max + 1):
        counts.append(h._fat_node_count(u, v, rank, field, n, work, WORK_CAP))
        steps.append(work[0])
    formula = h.hjo_fat_node_formula_counts(u, v, rank, q, n_max)
    return {"u": u, "v": v, "rank": rank, "field": q, "colength_max": n_max,
            "counts": counts, "formula_counts": formula,
            "agree": [x == y for x, y in zip(counts, formula)],
            "cumulative_work_steps": steps,
            "formula_source": "THEOREM_A_A_PROVED" if rank == 1 else "THEOREM_11_1_STATED_PROOF_DEFERRED"}


def build(jobs: int = 1) -> dict:
    if jobs > 1:
        with multiprocessing.Pool(jobs) as pool:
            rows = pool.map(run_row, PLAN, chunksize=1)
    else:
        rows = [run_row(r) for r in PLAN]
    if any(not all(r["agree"]) for r in rows):
        raise h.HjoHold("V12_MISMATCH")
    record = {
        "schema": SCHEMA,
        "statements": {
            "V12": "brute-force #{L in F_q[[x,y]]^r : x^u y^v F in L, dim F/L = n} == the generating "
                   "function of arXiv:2610.34676 at the prime power q: Theorem A(a) (r = 1, "
                   "C_{u,v}(qQ,Q) / ((Q;qQ)_u (Q;qQ)_v)) or Theorem 11.1 (r >= 2, "
                   "Pi_u Pi_v H~_(r^v)[1 - Q + Q s^u; q, s], s = q^r Q), for v = 1 or u = 0 only",
        },
        "sources": {
            "arXiv:2610.34676v1": "Huang, Jiang, Oblomkov. Sheaves on nodal singularities I. "
                                  "Theorem A(a) (Theorems 3.5, 5.6, 7.7); Theorem 11.1, "
                                  "to be proved in part II (in preparation)",
        },
        "method": "exact echelon enumeration over GF(q) (szl_khipu/hjo_loom.py, fat_node_counts) "
                  "on F / (m^n F + x^u y^v F), basis x^i y^j e_k ordered by degree; see METHOD.md",
        "work_cap_steps_per_series": WORK_CAP,
        "work_unit": "one call of the echelon recursion",
        "V12": rows,
        "summary": {
            "series": len(rows),
            "colength_counts": sum(len(r["counts"]) for r in rows),
            "theorem_a_series": sum(1 for r in rows if r["rank"] == 1),
            "theorem_11_1_series": sum(1 for r in rows if r["rank"] > 1),
            "series_agreeing": sum(1 for r in rows if all(r["agree"])),
        },
        "finite_check_only": True,
        "new_theorem_proved": False,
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
