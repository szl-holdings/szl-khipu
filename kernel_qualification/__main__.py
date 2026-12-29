# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Qualify every kernel of this checkout and write the evidence folder. Local files only.

    python -m kernel_qualification --commit "$(git rev-parse HEAD)" \
        --observed-at 2026-12-29T12:00:00Z --out build/kernel-qualification

Writes one record per kernel, graph.json and a copy of the page. It publishes
nothing, runs no GPU code and creates no benchmark: retained receipts are read
as they are. Exits 1 if any kernel owned here fails its correctness cases.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from kernel_qualification import benchmarks, contracts, graph, qualify, support_matrix

ROOT = Path(__file__).resolve().parents[1]
RECEIPTS = "benchmarks/results/yarqa-cpu-*.json"
PAGE = ("app.mjs", "evidence-graph.mjs", "index.html", "numeric-view.mjs", "style.css")


def current_sources(root, receipts):
    """SHA-256 of every file the receipts name, read from this checkout."""
    paths = {path for receipt in receipts for path in receipt.get("source_files_sha256", {})}
    return {path: hashlib.sha256((root / path).read_bytes()).hexdigest()
            for path in sorted(paths) if (root / path).is_file()}


def evidence(root, *, source_commit, observed_at):
    """Return ``(records, graph)`` for the checkout at ``root``."""
    raw = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(root.glob(RECEIPTS))]
    sources = current_sources(root, raw)
    validated = [benchmarks.points(receipt, sources) for receipt in raw]
    owned = [c["kernel"] for c in contracts.CONTRACTS if c["class"] == "NUMERICAL_KERNEL"]
    # No kernel here declares a built variant, so only the NumPy reference path is recorded.
    supports = {name: support_matrix.matrix(name, [], reference_environment=qualify.environment())
                for name in owned}
    performances = {name: benchmarks.summary(name, validated) for name in owned}
    records = qualify.qualify_all(root=root, source_commit=source_commit, observed_at=observed_at,
                                  supports=supports, performances=performances)
    return records, graph.build(records, observed_at=observed_at, supports=supports,
                                performances=performances)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kernel_qualification", description="Qualify every kernel of this checkout and write the evidence folder.")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--observed-at", required=True, help="UTC, YYYY-MM-DDTHH:MM:SSZ")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        parser.error("output folder is not empty")
    problems = contracts.check_inventory(ROOT)
    if problems:
        parser.error("contracts do not match the inventory: " + "; ".join(problems))
    records, built = evidence(ROOT, source_commit=args.commit, observed_at=args.observed_at)
    (out / "records").mkdir(parents=True)
    for record in records:
        (out / "records" / (record["kernel"] + ".json")).write_bytes(qualify.canonical_bytes(record))
    (out / "graph.json").write_bytes(graph.canonical_bytes(built))
    for name in PAGE:
        shutil.copyfile(Path(__file__).with_name("page") / name, out / name)
    failed = [r["kernel"] for r in records if r["states"]["numerical_correctness"] == "FAIL"]
    for record in records:
        print(record["kernel"], record["states"]["numerical_correctness"], "-", record["next_action"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
