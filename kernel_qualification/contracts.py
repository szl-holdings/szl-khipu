# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Operation contracts for every kernel entry of atelier-space/models.json.

A contract states what the software does, on which inputs, and the tolerance it
must meet against an independent reference. Tolerances are declared here, before
any test runs. A kernel is a software artifact: nothing here describes training.

Three classes:

* NUMERICAL_KERNEL            source lives in this repository and is tested here.
* NOT_A_NUMERICAL_KERNEL      an entry that is a card-only suite or plain arithmetic.
* UNAVAILABLE_NOT_OWNED_HERE  source is REPORTED to live in another repository;
                              it is never tested or qualified from here.
"""
from __future__ import annotations

import json
from pathlib import Path

INVENTORY = "atelier-space/models.json"
SOURCE_LOCK = "hardware/khipu-x1/source-lock.json"
THIS_REPO = "szl-holdings/szl-khipu"

# abs <= ATOL + RTOL * |reference|, element by element. The reference is
# correctly-summed pure Python; the kernels use float64 BLAS. 1e-9 is far above
# float64 rounding for the declared input ranges and far below any modelling use.
ATTENTION_TOL = {"abs": 1e-9, "rel": 1e-9}
NORM_TOL = {"abs": 1e-9, "rel": 1e-9}
# Purely relative: a geometric mean can be far below 1e-9, where an absolute
# tolerance would accept any small number.
WGM_TOL = {"abs": 0.0, "rel": 1e-9}
EXACT = {"abs": 0.0, "rel": 0.0}

_ATTN_INPUTS = [
    {"name": "Q", "rank": 2, "shape": "(S, D)", "dtype": "real; coerced to float64"},
    {"name": "K", "rank": 2, "shape": "(S, D)", "dtype": "real; coerced to float64"},
    {"name": "V", "rank": 2, "shape": "(S, Dv)", "dtype": "real; coerced to float64"},
]
_LAYOUT = "C-order dense arrays; no device, stride or memory-format contract"


def _op(name, function, definition, inputs, tolerance, unsupported, probes=(), findings=()):
    return {"op": name, "function": function, "definition": definition, "inputs": inputs,
            "layout": _LAYOUT, "tolerance": dict(tolerance), "unsupported": list(unsupported),
            "probes": list(probes), "findings": list(findings)}


def _owned(slug, hub, path, operations, findings=(), helpers=()):
    return {"kernel": slug, "hub_repo": hub, "class": "NUMERICAL_KERNEL",
            "source": {"owner_status": "REPORTED", "repo": THIS_REPO, "path": path},
            # Other files of this repository whose code decides the numerical result.
            "helpers": list(helpers), "operations": operations, "findings": list(findings)}


def _other(slug, hub, repo, klass="UNAVAILABLE_NOT_OWNED_HERE", path=None, findings=()):
    return {"kernel": slug, "hub_repo": hub, "class": klass,
            "source": {"owner_status": "REPORTED", "repo": repo, "path": path},
            "helpers": [], "operations": [], "findings": list(findings)}


CONTRACTS = (
    _owned("yarqa-attn", "SZLHOLDINGS/YARQA-ATTN", "szl_khipu/yarqa.py", [
        _op("yarqa_attn", "szl_khipu.yarqa:yarqa_attn",
            "Scaled dot-product attention restricted to contiguous canals: rows are split "
            "into min(n_canals, S) canals whose sizes differ by at most one, larger first; "
            "each row attends only inside its canal. Returns (out, probs, leaked).",
            _ATTN_INPUTS + [{"name": "n_canals", "rank": 0, "shape": "()", "dtype": "int; clamped to [1, S]"}],
            ATTENTION_TOL, ["rank1_q", "sequence_mismatch", "head_dim_mismatch", "non_numeric"],
            probes=["complex_input"]),
        _op("yarqa_attn_output", "szl_khipu.yarqa:yarqa_attn_output",
            "The same canal-local output without the dense probability matrix.",
            _ATTN_INPUTS + [{"name": "n_canals", "rank": 0, "shape": "()", "dtype": "positive int; not clamped"}],
            ATTENTION_TOL, ["rank1_q", "sequence_mismatch", "complex_input", "zero_canals",
                            "bool_canals"]),
    ]),
    _owned("szl-receipt-attn", "SZLHOLDINGS/szl-receipt-attn", "szl_khipu/receipt_attn.py", [
        _op("naive_attn", "szl_khipu.receipt_attn:naive_attn",
            "Scaled dot-product attention: softmax(Q K^T / sqrt(D)) V. Returns (out, probs, 0.0).",
            _ATTN_INPUTS, ATTENTION_TOL,
            ["rank1_q", "sequence_mismatch", "head_dim_mismatch", "non_numeric"],
            probes=["complex_input"]),
        _op("tiled_attn", "szl_khipu.receipt_attn:tiled_attn",
            "The same attention output accumulated tile by tile with an online softmax.",
            _ATTN_INPUTS + [{"name": "br, bc", "rank": 0, "shape": "()", "dtype": "int; clamped to >= 1"}],
            ATTENTION_TOL, ["rank1_q", "sequence_mismatch", "head_dim_mismatch"],
            probes=["complex_input"],
            findings=["tiled_attn has no explicit shape validation: malformed inputs are refused " +
                      "only by errors raised inside NumPy or by its closing naive_attn call.",
                      "tiled_attn returns the probabilities computed by naive_attn, not by the " +
                      "tiled path, so only its output is evidence about the tiled computation.",
                      "tiled_attn calls naive_attn on every use, so its cost includes a full " +
                      "dense attention."]),
    ]),
    _owned("szl-maskmod", "SZLHOLDINGS/szl-maskmod", "szl_khipu/maskmod.py", [
        _op("maskmod_attn", "szl_khipu.maskmod:maskmod_attn",
            "Masked scaled dot-product attention. causal keeps j <= i; sliding keeps j <= i "
            "and i - j <= window; prefix keeps j <= i or j < prefix. Returns (out, probs, "
            "future_mass).",
            _ATTN_INPUTS + [{"name": "kind", "rank": 0, "shape": "()", "dtype": "causal|sliding|prefix"}],
            ATTENTION_TOL, ["unknown_kind", "rank1_q", "sequence_mismatch"],
            probes=["complex_input"],
            findings=["maskmod_attn has no explicit shape validation."]),
    ], helpers=["szl_khipu/receipt_attn.py"]),
    _owned("szl-block-kv", "SZLHOLDINGS/szl-block-kv", "szl_khipu/block_kv.py", [
        _op("block_kv_gather", "szl_khipu.block_kv:block_kv_gather",
            "out[l] = pages[table[l]] for each logical block l. Page dtype is preserved.",
            [{"name": "pages", "rank": ">=1", "shape": "(P, ...)", "dtype": "any; preserved"},
             {"name": "table", "rank": 1, "shape": "(L,)", "dtype": "int; coerced to int64"}],
            EXACT, ["index_too_large", "negative_index"]),
    ]),
    _owned("szl-governed-norm", "SZLHOLDINGS/szl-governed-norm", "szl_khipu/governed_norm.py", [
        _op("rms_norm", "szl_khipu.governed_norm:rms_norm",
            "y = x / sqrt(mean(x^2, last axis) + eps) * gamma. Returns (y, unit_rms, digest).",
            [{"name": "x", "rank": "1 or 2", "shape": "(..., D)", "dtype": "real; coerced to float64"},
             {"name": "gamma", "rank": 1, "shape": "(D,)", "dtype": "real; optional"}],
            NORM_TOL, ["gamma_mismatch", "non_numeric"]),
        _op("layer_norm", "szl_khipu.governed_norm:layer_norm",
            "y = (x - mean) / sqrt(var + eps) * gamma + beta over the last axis, population variance.",
            [{"name": "x", "rank": ">=1", "shape": "(..., D)", "dtype": "real; coerced to float64"},
             {"name": "gamma, beta", "rank": 1, "shape": "(D,)", "dtype": "real; optional"}],
            NORM_TOL, ["gamma_mismatch", "beta_mismatch", "non_numeric"]),
    ]),
    _owned("szl-lambda-gate", "SZLHOLDINGS/szl-lambda-gate", "szl_khipu/lambda_gate.py", [
        _op("wgm", "szl_khipu.lambda_gate:wgm",
            "Weighted geometric mean prod(x_i ^ w_i) for x in [0, 1], w > 0, sum(w) = 1; 0.0 "
            "for a zero axis. Total: an input outside the contract returns 0.0, it does not raise.",
            [{"name": "x", "rank": 1, "shape": "(N,)", "dtype": "real in [0, 1]"},
             {"name": "w", "rank": 1, "shape": "(N,)", "dtype": "real > 0, sums to 1 within 1e-12"}],
            WGM_TOL, ["rejects_axis_above_one", "rejects_negative_weight", "rejects_weight_sum",
                       "rejects_length_mismatch", "rejects_nan", "rejects_empty"]),
    ], findings=["The inventory describes this entry as a 'Torch lambda gate'. The source in this "
                 "repository is NumPy; no torch implementation was found here."]),
    _other("szl-khipu-kernels", "SZLHOLDINGS/szl-khipu-kernels", THIS_REPO,
           klass="NOT_A_NUMERICAL_KERNEL", path="szl_khipu",
           findings=["Card-only suite entry: it names the package, not one operation. Its "
                     "members are qualified individually; the suite inherits nothing from them."]),
    _other("szl-ouroboros", "SZLHOLDINGS/szl-ouroboros", THIS_REPO,
           klass="NOT_A_NUMERICAL_KERNEL", path="szl_khipu/ouroboros.py",
           findings=["loop_tax is bookkeeping arithmetic over supplied attempt times, not a "
                     "numerical kernel. It has no tensor contract and no tolerance."]),
    _other("szl-kernels", "SZLHOLDINGS/szl-kernels", "szl-holdings/szl-kernels"),
    _other("governed-inference-meter", "SZLHOLDINGS/governed-inference-meter",
           "szl-holdings/szl-energy-attest"),
    _other("szl-invariants", "SZLHOLDINGS/szl-invariants", "szl-holdings/szl-invariants"),
    _other("szl-formulas", "SZLHOLDINGS/szl-formulas", "szl-holdings/szl-formulas"),
    _other("szl-govsign", "SZLHOLDINGS/szl-govsign", "szl-holdings/szl-govsign"),
    _other("szl-provctl", "SZLHOLDINGS/szl-provctl", "szl-holdings/szl-provctl"),
    _other("szl-blocked", "SZLHOLDINGS/szl-blocked", "szl-holdings/szl-blocked"),
)


class ContractError(ValueError):
    """The contract set does not describe the inventory."""


def by_kernel(slug):
    for contract in CONTRACTS:
        if contract["kernel"] == slug:
            return contract
    raise ContractError("no contract for kernel " + str(slug))


def inventory_entries(root):
    """The kernel entries of the inventory, read from the repository."""
    data = json.loads((Path(root) / INVENTORY).read_text(encoding="utf-8"))
    return [row for row in data["models"] if row.get("weights") == "kernel"]


def check_inventory(root):
    """Every inventory kernel has exactly one contract naming the same hub repo and source.

    Returns the list of differences; an empty list means the two agree.
    """
    problems = []
    entries = {row["slug"]: row for row in inventory_entries(root)}
    contracts = {c["kernel"]: c for c in CONTRACTS}
    if len(contracts) != len(CONTRACTS):
        problems.append("duplicate contract")
    for slug in sorted(set(entries) - set(contracts)):
        problems.append("inventory kernel without a contract: " + slug)
    for slug in sorted(set(contracts) - set(entries)):
        problems.append("contract without an inventory kernel: " + slug)
    for slug in sorted(set(entries) & set(contracts)):
        row, contract = entries[slug], contracts[slug]
        github = row.get("github") or {}
        if row.get("hf") != contract["hub_repo"]:
            problems.append("hub repo differs: " + slug)
        if github.get("repo") != contract["source"]["repo"]:
            problems.append("source repo differs: " + slug)
        owned_here = contract["source"]["repo"] == THIS_REPO
        if owned_here != (contract["class"] != "UNAVAILABLE_NOT_OWNED_HERE"):
            problems.append("class does not match the recorded owner: " + slug)
        if contract["class"] == "NUMERICAL_KERNEL" and github.get("path") != contract["source"]["path"]:
            problems.append("source path differs: " + slug)
    return problems


def owner_conflicts(root):
    """Kernels whose source the hardware source lock pins to a different repository.

    The inventory says the source is here; the source lock pins a separate
    repository of the same name as REFERENCE_ONLY. Both are REPORTED. This
    function records the disagreement. It does not decide which is right.
    """
    lock = json.loads((Path(root) / SOURCE_LOCK).read_text(encoding="utf-8"))
    pinned = {row["repository"]: row for row in lock["repositories"]}
    conflicts = {}
    for contract in CONTRACTS:
        other = "szl-holdings/" + contract["kernel"]
        if contract["source"]["repo"] == THIS_REPO and other in pinned:
            conflicts[contract["kernel"]] = {
                "status": "UNRESOLVED",
                "inventory_owner": THIS_REPO,
                "source_lock_repository": other,
                "source_lock_commit": pinned[other]["commit"],
                "source_lock_claim": pinned[other]["claim"],
            }
    return conflicts
