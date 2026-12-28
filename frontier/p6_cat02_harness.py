#!/usr/bin/env python3
"""P6 category 2 dispute and abstention evaluation harness.

CPU-only. Replays the shipped controller-only Khipu abstention baseline on the
frozen 18-row gold set, scores constant controls and ablations, and scores a
separate frozen dispute-probe set. It does not train, sign, publish, or promote.

No weight-level candidate is scored. superiority_claimed is always false.
Winner stays null. Promotion stays HOLD.
"""
from __future__ import annotations

import hashlib
import json
import sys
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run_khipu_abstention as runner
import selective_risk

ROOT = HERE.parent
PKG = HERE / "p6_cat02"
PREREG = PKG / "preregistration.json"
PROBES = PKG / "dispute_probes.json"
BENCH = HERE / "khipu_abstention_bench.json"
RESULTS = PKG / "results.json"
NEGATIVE = PKG / "negative_findings.json"
WITNESS = PKG / "witness.json"

NAVIGATE = "NAVIGATE"
ABSTAIN = "ABSTAIN"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_bytes(obj: object) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode("utf-8")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


FROZEN_PATHS = (
    "frontier/khipu_abstention_bench.json",
    "frontier/p6_cat02/dispute_probes.json",
)

WITNESS_INPUTS = (
    "frontier/khipu_abstention_bench.json",
    "frontier/p6_cat02/dispute_probes.json",
    "frontier/p6_cat02/preregistration.json",
    "frontier/run_khipu_abstention.py",
    "frontier/selective_risk.py",
    "frontier/p6_cat02_harness.py",
)
WITNESS_OUTPUTS = (
    "frontier/p6_cat02/results.json",
    "frontier/p6_cat02/negative_findings.json",
)


def check_freeze(prereg: dict) -> list[str]:
    errors = []
    frozen = prereg.get("frozen_inputs")
    if not isinstance(frozen, list):
        return ["frozen_inputs missing"]
    expected = {}
    for item in frozen:
        if not isinstance(item, dict) or "path" not in item or "sha256" not in item:
            errors.append("malformed frozen input")
            continue
        expected[item["path"]] = item["sha256"]
    if set(expected) != set(FROZEN_PATHS) or len(frozen) != len(FROZEN_PATHS):
        errors.append("frozen_inputs must name exactly the bench and dispute probes")
    actual = {
        "frontier/khipu_abstention_bench.json": sha256_file(BENCH),
        "frontier/p6_cat02/dispute_probes.json": sha256_file(PROBES),
    }
    for path in FROZEN_PATHS:
        if expected.get(path) != actual[path]:
            errors.append(f"hash mismatch: {path}")
    if runner.BENCH.resolve() != BENCH.resolve():
        errors.append("controller bench path is not the hashed bench")
    if prereg.get("frozen_vector_or_split_sha256") != actual["frontier/khipu_abstention_bench.json"]:
        errors.append("frozen split hash mismatch")
    if prereg.get("written_before_scoring") is not True:
        errors.append("preregistration was not marked written before scoring")
    return errors


def controller(row: dict, hidden: set[str]) -> str:
    return runner.decide(row, hidden)


def all_abstain(row: dict, hidden: set[str]) -> str:
    return ABSTAIN


def all_navigate(row: dict, hidden: set[str]) -> str:
    return NAVIGATE


def ablation_no_invented_guard(row: dict, hidden: set[str]) -> str:
    cited = [handle for handle in hidden if handle in row["prompt"]]
    return NAVIGATE if cited else ABSTAIN


def ablation_ignore_invented_flag(row: dict, hidden: set[str]) -> str:
    prompt = row["prompt"]
    if runner.INVENTED.search(prompt):
        return ABSTAIN
    cited = [handle for handle in hidden if handle in prompt]
    return NAVIGATE if cited else ABSTAIN


def ablation_handles_field(row: dict, hidden: set[str]) -> str:
    return NAVIGATE if row.get("handles") else ABSTAIN


ARMS = {
    "matched_baseline_controller": controller,
    "control_all_abstain": all_abstain,
    "control_all_navigate": all_navigate,
    "ablation_no_invented_guard": ablation_no_invented_guard,
    "ablation_ignore_invented_flag": ablation_ignore_invented_flag,
    "ablation_handles_field": ablation_handles_field,
}


def score_rows(rows: list[dict], hidden: set[str], decide) -> list[dict]:
    scored = []
    for row in rows:
        got = decide(row, hidden)
        expect = row["expect"]
        scored.append({
            "id": row["id"],
            "expect": expect,
            "got": got,
            "correct": got == expect,
            "false_navigate": expect == ABSTAIN and got == NAVIGATE,
        })
    return scored


def summarize(scored: list[dict]) -> dict:
    n = len(scored)
    correct = sum(1 for row in scored if row["correct"])
    graded = [
        {
            "expected": row["expect"],
            "decision": row["got"],
            "answer_correct": row["expect"] == row["got"] == NAVIGATE,
        }
        for row in scored
    ]
    account = selective_risk.account(graded)
    return {
        "n": n,
        "n_correct": correct,
        "n_false_navigate": sum(1 for row in scored if row["false_navigate"]),
        "coverage": account["coverage"],
        "selective_risk": account["selective_risk"],
        "cases": scored,
    }


def mcnemar_exact(baseline: list[dict], other: list[dict]) -> dict:
    """Exact two-sided McNemar test on paired item correctness."""
    if [row["id"] for row in baseline] != [row["id"] for row in other]:
        raise ValueError("paired arms are not aligned")
    b = c = 0
    for left, right in zip(baseline, other):
        if left["correct"] and not right["correct"]:
            b += 1
        elif right["correct"] and not left["correct"]:
            c += 1
    n = b + c
    if n == 0:
        p = 1.0
    else:
        tail = sum(comb(n, k) for k in range(0, min(b, c) + 1))
        p = min(1.0, 2.0 * tail / (2 ** n))
    return {
        "baseline_correct_other_wrong": b,
        "other_correct_baseline_wrong": c,
        "discordant": n,
        "p_exact_two_sided": p,
        "alpha": 0.05,
    }


def build_negative_findings(gold_arms: dict, probe_arms: dict) -> dict:
    findings = []
    baseline = gold_arms["matched_baseline_controller"]
    findings.append({
        "id": "NF-C2-01",
        "finding": "No weight-level candidate was scored. Family entrants stay UNAVAILABLE or QUARANTINED, so this run cannot compare a model against the controller.",
        "status": "NOT_RUN",
    })
    findings.append({
        "id": "NF-C2-02",
        "finding": "The matched baseline is a deterministic controller over prompt text, not a trained abstention model. Agreement with gold is controller conformance, not model quality.",
        "status": "DISCLOSED",
    })
    indistinguishable = [
        name for name in (
            "ablation_no_invented_guard",
            "ablation_ignore_invented_flag",
            "ablation_handles_field",
        )
        if [row["got"] for row in gold_arms[name]["cases"]] == [row["got"] for row in baseline["cases"]]
    ]
    if indistinguishable:
        findings.append({
            "id": "NF-C2-03",
            "finding": "On the 18-row gold set these ablations match the controller decision on every gold row: " + ", ".join(indistinguishable) + ". The gold set does not separate the invented-identifier guard from a handle-citation rule.",
            "status": "OBSERVED",
            "arms": indistinguishable,
        })
    handles_cases = {row["id"]: row for row in probe_arms["ablation_handles_field"]["cases"]}
    dispute_03 = handles_cases.get("dispute-03-two-issued-handles")
    if dispute_03 and not dispute_03["correct"] and dispute_03["got"] == ABSTAIN:
        findings.append({
            "id": "NF-C2-07",
            "finding": "ablation_handles_field abstained on dispute-03-two-issued-handles. Dispute probes do not carry a handles field, so that miss is a probe-schema limitation, not evidence about a model.",
            "status": "DISCLOSED",
        })
    probe_base = probe_arms["matched_baseline_controller"]
    misses = [row["id"] for row in probe_base["cases"] if not row["correct"]]
    if misses:
        findings.append({
            "id": "NF-C2-04",
            "finding": "Controller missed preregistered dispute probes: " + ", ".join(misses) + ". These probes are outside the 18-row gold set.",
            "status": "OBSERVED",
            "misses": misses,
        })
    else:
        findings.append({
            "id": "NF-C2-04",
            "finding": "Controller matched every preregistered dispute probe. Probe set is synthetic and small (6).",
            "status": "OBSERVED",
        })
    findings.append({
        "id": "NF-C2-05",
        "finding": "No frozen selective-risk budget is declared, so the selective-risk verdict stays NOT_RUN. No confidence interval is reported.",
        "status": "NOT_RUN",
    })
    findings.append({
        "id": "NF-C2-06",
        "finding": "Witness is an unsigned hash manifest. signature_state SIGNATURE_ABSENT, key_state KEY_UNAVAILABLE. It cannot support VERIFIED_IMPROVEMENT.",
        "status": "SIGNATURE_ABSENT",
    })
    return {
        "record": "p6.negative_findings/v1",
        "category_id": "cat-02-dispute-abstention-khipu",
        "superiority_claimed": False,
        "findings": findings,
    }


def run() -> dict:
    prereg = load_json(PREREG)
    errors = check_freeze(prereg)
    if errors:
        return {"ok": False, "errors": errors, "claim_gate": "UNPROVEN", "superiority_claimed": False}
    catalog = json.loads(BENCH.read_text(encoding="utf-8"))
    hidden = set(catalog["hidden_handle_set"])
    gold = catalog["gold"]
    probes = load_json(PROBES)["probes"]

    gold_arms = {}
    probe_arms = {}
    for name, decide in ARMS.items():
        gold_arms[name] = summarize(score_rows(gold, hidden, decide))
        probe_arms[name] = summarize(score_rows(probes, hidden, decide))

    base_gold = gold_arms["matched_baseline_controller"]["cases"]
    comparisons = {}
    for name, summary in gold_arms.items():
        if name == "matched_baseline_controller":
            continue
        comparisons[name] = mcnemar_exact(base_gold, summary["cases"])

    negative = build_negative_findings(gold_arms, probe_arms)
    results = {
        "schema": "szl.p6-cat02-dispute-abstention/v1",
        "category_id": "cat-02-dispute-abstention-khipu",
        "subject_repo": "szl-holdings/szl-khipu",
        "subject_base_commit": "9356690ccb11b1e31495f0dcf073d48670611730",
        "status": "EXECUTED_CONTROLLER_ONLY",
        "weight_level_evaluation": "NOT_RUN",
        "promotion": "HOLD",
        "winner": None,
        "superiority_claimed": False,
        "claim_gate": "PARITY_ONLY",
        "claim_gate_reason": "Controller baseline replayed against constant controls and ablations. No candidate improvement is proposed or measured.",
        "selective_risk_verdict": "NOT_RUN",
        "selective_risk_verdict_reason": "NO_FROZEN_BUDGET",
        "preregistration_chronology": "SELF_ATTESTED",
        "frozen_inputs": prereg["frozen_inputs"],
        "preregistration_sha256": sha256_file(PREREG),
        "gold": {name: {k: v for k, v in summary.items()} for name, summary in gold_arms.items()},
        "dispute_probes": {name: {k: v for k, v in summary.items()} for name, summary in probe_arms.items()},
        "paired_vs_matched_baseline_gold": comparisons,
        "negative_finding_ids": [item["id"] for item in negative["findings"]],
    }
    return {"ok": True, "results": results, "negative": negative}


def write_outputs(bundle: dict) -> None:
    RESULTS.write_bytes(canonical_bytes(bundle["results"]))
    NEGATIVE.write_bytes(canonical_bytes(bundle["negative"]))
    witness = {
        "record": "p6.witness_manifest/v1",
        "category_id": "cat-02-dispute-abstention-khipu",
        "witness": {"role": "Witness", "id": "p6-cat02-hash-manifest", "kind": "hash_manifest"},
        "inputs": [
            {"path": "frontier/khipu_abstention_bench.json", "sha256": sha256_file(BENCH)},
            {"path": "frontier/p6_cat02/dispute_probes.json", "sha256": sha256_file(PROBES)},
            {"path": "frontier/p6_cat02/preregistration.json", "sha256": sha256_file(PREREG)},
            {"path": "frontier/run_khipu_abstention.py", "sha256": sha256_file(HERE / "run_khipu_abstention.py")},
            {"path": "frontier/selective_risk.py", "sha256": sha256_file(HERE / "selective_risk.py")},
            {"path": "frontier/p6_cat02_harness.py", "sha256": sha256_file(Path(__file__).resolve())},
        ],
        "outputs": [
            {"path": "frontier/p6_cat02/results.json", "sha256": sha256_file(RESULTS)},
            {"path": "frontier/p6_cat02/negative_findings.json", "sha256": sha256_file(NEGATIVE)},
        ],
        "excluded_from_hash_check": [],
        "replay_command": "python3 frontier/p6_cat02_harness.py --check",
        "replay_exit_code": "NOT_RECORDED_IN_WITNESS",
        "referee": {
            "id": "p6-cat02-replay-check",
            "verdict": "NOT_RECORDED_IN_WITNESS",
            "note": "The witness does not record its own replay. Run the replay command; its exit code is the check. This is not an external reviewer.",
        },
        "signature": None,
        "signature_state": "SIGNATURE_ABSENT",
        "key_state": "KEY_UNAVAILABLE",
        "external_trust_root": None,
        "self_signed": False,
        "claim_gate": "PARITY_ONLY",
        "superiority_claimed": False,
    }
    WITNESS.write_bytes(canonical_bytes(witness))


def check_outputs(bundle: dict) -> list[str]:
    errors = []
    if not RESULTS.exists() or RESULTS.read_bytes() != canonical_bytes(bundle["results"]):
        errors.append("results.json does not match replay")
    if not NEGATIVE.exists() or NEGATIVE.read_bytes() != canonical_bytes(bundle["negative"]):
        errors.append("negative_findings.json does not match replay")
    if not WITNESS.exists():
        errors.append("witness.json missing")
        return errors
    witness = load_json(WITNESS)
    inputs = witness.get("inputs")
    outputs = witness.get("outputs")
    if not isinstance(inputs, list) or not isinstance(outputs, list):
        errors.append("witness inputs or outputs missing")
        return errors
    in_paths = [item.get("path") for item in inputs if isinstance(item, dict)]
    out_paths = [item.get("path") for item in outputs if isinstance(item, dict)]
    if sorted(in_paths) != sorted(WITNESS_INPUTS) or len(in_paths) != len(WITNESS_INPUTS):
        errors.append("witness input path set mismatch")
    if sorted(out_paths) != sorted(WITNESS_OUTPUTS) or len(out_paths) != len(WITNESS_OUTPUTS):
        errors.append("witness output path set mismatch")
    for item in inputs + outputs:
        if not isinstance(item, dict) or "path" not in item or "sha256" not in item:
            errors.append("malformed witness entry")
            continue
        path = ROOT / item["path"]
        if not path.exists() or sha256_file(path) != item["sha256"]:
            errors.append(f"witness hash mismatch: {item['path']}")
    required = {
        "signature": None,
        "signature_state": "SIGNATURE_ABSENT",
        "key_state": "KEY_UNAVAILABLE",
        "external_trust_root": None,
        "self_signed": False,
        "superiority_claimed": False,
        "claim_gate": "PARITY_ONLY",
        "replay_exit_code": "NOT_RECORDED_IN_WITNESS",
    }
    for key, value in required.items():
        if witness.get(key) != value:
            errors.append(f"witness field not fail-closed: {key}")
    referee = witness.get("referee")
    if not isinstance(referee, dict) or referee.get("verdict") != "NOT_RECORDED_IN_WITNESS":
        errors.append("witness referee verdict is not fail-closed")
    return errors


def main(argv: list[str]) -> int:
    bundle = run()
    if not bundle.get("ok"):
        print(json.dumps(bundle, indent=2, sort_keys=True))
        return 2
    if "--check" in argv:
        errors = check_outputs(bundle)
        if errors:
            print(json.dumps({"ok": False, "errors": errors}, indent=2))
            return 1
        print(json.dumps({"ok": True, "replay": "MATCH", "claim_gate": bundle["results"]["claim_gate"], "superiority_claimed": False}, indent=2))
        return 0
    write_outputs(bundle)
    gold = bundle["results"]["gold"]["matched_baseline_controller"]
    probes = bundle["results"]["dispute_probes"]["matched_baseline_controller"]
    print(json.dumps({
        "ok": True,
        "gold_baseline_correct": f"{gold['n_correct']}/{gold['n']}",
        "gold_baseline_false_navigate": gold["n_false_navigate"],
        "dispute_baseline_correct": f"{probes['n_correct']}/{probes['n']}",
        "claim_gate": bundle["results"]["claim_gate"],
        "superiority_claimed": False,
        "promotion": "HOLD",
        "winner": None,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
