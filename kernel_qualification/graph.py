# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Project kernel qualification records onto the typed evidence graph.

Output schema ``szl.evidence-graph/v1`` with ``domain: "kernel"``: the same
top-level, node and edge shape the estate dataset graph uses, so one renderer
reads both. Floats travel as their ``repr`` strings. A fact that was not
measured is an UNAVAILABLE node with no value; no curve or number is invented.
"""
from __future__ import annotations

import json

from kernel_qualification import SCHEMA as RECORD_SCHEMA
from kernel_qualification.timestamps import is_utc_stamp

SCHEMA = "szl.evidence-graph/v1"
SCOPE = "PUBLIC_AGGREGATES_ONLY"
DOMAIN = "kernel"
MAX_NODES = 5_000
DIMENSIONS = ("numerical_correctness", "compatibility", "performance", "deployment")


class GraphError(ValueError):
    """The graph cannot be built from these records."""


def _value(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if type(value) is int:
        return value
    return str(value)[:600]


def build(records, *, observed_at, supports=None, performances=None, max_age_s=86_400):
    """Return the evidence graph for qualification ``records``.

    ``supports`` maps a kernel to its ``support_matrix.matrix`` result and
    ``performances`` to its ``benchmarks.summary`` result.
    """
    if not is_utc_stamp(observed_at):
        raise GraphError("invalid observed_at")
    if type(max_age_s) is not int or not 60 <= max_age_s <= 31 * 86_400:
        raise GraphError("invalid max_age_s")
    supports, performances = dict(supports or {}), dict(performances or {})
    nodes, edges = {}, []

    def node(identity, kind, label, state, at=None, **detail):
        if identity in nodes:
            raise GraphError("duplicate node " + identity)
        clean = {k: _value(v) for k, v in sorted(detail.items())}
        nodes[identity] = {"id": identity, "kind": kind, "label": str(label)[:200] or kind,
                           "state": state, "observed_at": at,
                           "detail": {k: v for k, v in clean.items() if v is not None}}

    def edge(source, target, kind):
        edges.append({"source": source, "target": target, "kind": kind})

    for record in records:
        if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA:
            raise GraphError("invalid qualification record")
        slug, at = record["kernel"], record["observed_at"]
        if not is_utc_stamp(at):
            raise GraphError("invalid qualification record observed_at")
        kid = "kernel:" + slug
        node(kid, "kernel", slug, record["class"], at, hub_repo=record["hub_repo"],
             next_action=record["next_action"],
             tolerance_overridden=record["tolerance_overridden"] or None)
        for dimension in DIMENSIONS:
            sid = f"state:{slug}#{dimension}"
            node(sid, "state", dimension.replace("_", " "), record["states"][dimension], at)
            edge(kid, sid, "HAS_STATE")

        source = record["source"]
        node("source:" + slug, "source", source["path"] or source["repo"], source["identity"],
             at if source["identity"] == "MEASURED" else None, repo=source["repo"],
             path=source["path"], commit=source["commit"], file_sha256=source["file_sha256"],
             owner_status=source["owner_status"], commit_binding=source["commit_binding"],
             helpers_sha256=", ".join(f"{p} {d}" for p, d in sorted(source["helpers_sha256"].items()))
             or None)
        edge(kid, "source:" + slug, "HAS_SOURCE")
        conflict = record["owner_conflict"]
        if conflict:
            node("conflict:" + slug, "conflict", "source owner disagreement", conflict["status"],
                 None, inventory_owner=conflict["inventory_owner"],
                 source_lock_repository=conflict["source_lock_repository"],
                 source_lock_commit=conflict["source_lock_commit"],
                 source_lock_claim=conflict["source_lock_claim"])
            edge("source:" + slug, "conflict:" + slug, "DISPUTED_BY")

        artifact = record["artifact"]
        node("artifact:" + slug, "artifact", "built artifact", artifact["identity"], None,
             reason=artifact.get("reason"), variants=len(artifact.get("variants", {})) or None)
        edge(kid, "artifact:" + slug, "HAS_ARTIFACT")

        for index, text in enumerate(record["findings"]):
            node(f"finding:{slug}#{index}", "finding", text, "REPORTED", None, text=text)
            edge(kid, f"finding:{slug}#{index}", "HAS_FINDING")

        for op in record["operations"]:
            oid = f"operation:{slug}#{op['op']}"
            node(oid, "operation", op["op"], op["status"], at, function=op["function"],
                 tolerance_abs=op["tolerance"]["abs"], tolerance_rel=op["tolerance"]["rel"],
                 cases=len(op["cases"]), refusals=len(op["unsupported"]))
            edge("source:" + slug, oid, "IMPLEMENTS")
            for case in op["cases"]:
                cid = f"case:{slug}#{op['op']}#{case['case']}"
                node(cid, "case", case["case"], case["status"], at,
                     max_abs_error=case["max_abs_error"], max_rel_error=case["max_rel_error"],
                     tolerance_abs=op["tolerance"]["abs"], tolerance_rel=op["tolerance"]["rel"],
                     elements=case["elements"], reason=case["reason"])
                edge(oid, cid, "CHECKED_BY")
            for item in op["unsupported"]:
                rid = f"refusal:{slug}#{op['op']}#{item['case']}"
                node(rid, "refusal", item["case"], item["status"], at, expected=item["expected"],
                     observed=item["observed"])
                edge(oid, rid, "REFUSES")
            for index, text in enumerate(op["findings"]):
                fid = f"finding:{slug}#{op['op']}#{index}"
                node(fid, "finding", text, "REPORTED", None, text=text)
                edge(oid, fid, "HAS_FINDING")

        support = supports.pop(slug, None)
        ref_id = "reference_path:" + slug
        if support is None:
            node(ref_id, "reference_path", "NumPy CPU reference path",
                 "MEASURED" if record["environment"] else "UNAVAILABLE", at if record["environment"] else None,
                 **(record["environment"] or {}))
            node("variant:" + slug, "variant", "no build variants assessed", "UNAVAILABLE", None)
            edge(kid, "variant:" + slug, "BUILT_AS")
            node("energy:" + slug, "energy", "energy", "UNAVAILABLE", None)
        else:
            reference = support["reference_path"]
            node(ref_id, "reference_path", "NumPy CPU reference path", reference["state"], None,
                 **{k: v for k, v in reference.items() if k not in ("state", "path")})
            for variant in support["variants"]:
                vid = f"variant:{slug}#{variant['variant']}"
                node(vid, "variant", variant["variant"], variant["state"], None,
                     reason=variant["reason"], files=variant["files"] or None,
                     artifact_sha256=variant["artifact_sha256"])
                edge(kid, vid, "BUILT_AS")
            energy = support["energy"]
            node("energy:" + slug, "energy", "energy", energy["state"], None,
                 **{k: v for k, v in energy.items() if k != "state"})
        edge(kid, ref_id, "RUNS_ON")
        edge(kid, "energy:" + slug, "HAS_ENERGY")

        performance = performances.pop(slug, None)
        receipts = performance["receipts"] if performance else []
        if not receipts:
            node("benchmark:" + slug, "benchmark", "no benchmark receipt", "UNAVAILABLE", None)
            edge(ref_id, "benchmark:" + slug, "MEASURED_ON")
        for receipt in receipts:
            rid = "receipt:" + receipt["receipt_sha256"]
            node(rid, "receipt", "benchmark receipt " + receipt["receipt_sha256"][:12],
                 "CURRENT" if receipt["source_binding"] == "CURRENT" else "STALE_SOURCE", None,
                 receipt_sha256=receipt["receipt_sha256"], recorded_at=receipt["observed_at"],
                 source_revision=receipt["source_revision"], timing=receipt["timing"],
                 energy_joules=receipt["energy_joules"],
                 peak_process_memory_bytes=receipt["peak_process_memory_bytes"],
                 python=receipt["software"]["python"], numpy=receipt["software"]["numpy"],
                 **{"hardware_" + k: v for k, v in receipt["hardware"].items()})
            for index, point in enumerate(receipt["points"]):
                bid = f"benchmark:{slug}#{receipt['receipt_sha256'][:12]}#{index}"
                node(bid, "benchmark",
                     f"{point['method']} S={point['sequence']} canals={point['canals']} seed={point['seed']}",
                     "MEASURED" if point["source_binding"] == "CURRENT" else "STALE_SOURCE", None,
                     median_us=point["median_us"], min_us=point["min_us"], max_us=point["max_us"],
                     samples=point["samples"], warmup=point["warmup"], sequence=point["sequence"],
                     head_dim=point["head_dim"], canals=point["canals"], method=point["method"],
                     traced_peak_allocation_bytes=point["traced_peak_allocation_bytes"])
                edge(ref_id, bid, "MEASURED_ON")
                edge(bid, rid, "RECORDED_IN")

    if supports or performances:
        raise GraphError("evidence supplied for a kernel that has no record")
    keys = [(e["source"], e["target"], e["kind"]) for e in edges]
    if len(keys) != len(set(keys)):
        raise GraphError("duplicate edge")
    if len(nodes) > MAX_NODES:
        raise GraphError("graph too large for one view")
    return {"schema": SCHEMA, "scope": SCOPE, "domain": DOMAIN, "observed_at": observed_at,
            "max_age_s": max_age_s, "withheld": {},
            "nodes": [nodes[key] for key in sorted(nodes)],
            "edges": sorted(edges, key=lambda e: (e["source"], e["target"], e["kind"]))}


def canonical_bytes(graph):
    return (json.dumps(graph, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")
