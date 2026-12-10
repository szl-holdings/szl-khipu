"""Deterministic local-only F7 adapter ablation sweep.

This module trains tiny numpy adapters on synthetic data. Its receipt is a
computational silhouette, not flagship, production, or generalization
evidence. No network, GPU, Hub, timing, speedup, or energy measurement is
used.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np


_SCHEMA_ID = "szl.f7-ablation-sweep/v1"
_EVIDENCE_SCOPE = (
    "SYNTHETIC_TINY_SCALE_SILHOUETTE_NOT_FLAGSHIP_EVIDENCE"
)
_ARM_FIELDS = frozenset(("arm_id", "adapter", "rank", "alpha"))
_ARM_ID_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")

_DEFAULT_CONFIG = {
    "seed": 122,
    "input_dim": 12,
    "train_examples": 72,
    "test_examples": 120,
    "train_steps": 64,
    "learning_rate": 0.02,
    "abstain_threshold": 0.60,
    "arms": [
        {
            "arm_id": "lora_baseline",
            "adapter": "lora",
            "rank": 64,
            "alpha": 16.0,
        },
        {
            "arm_id": "rslora_r64",
            "adapter": "rslora",
            "rank": 64,
            "alpha": 16.0,
        },
        {
            "arm_id": "dora_r64",
            "adapter": "dora",
            "rank": 64,
            "alpha": 16.0,
        },
        {
            "arm_id": "lora_r256_rank_inflation",
            "adapter": "lora",
            "rank": 256,
            "alpha": 16.0,
        },
    ],
}


class F7AblationError(ValueError):
    """Fail-closed F7 error with a stable ALL_CAPS reason code."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        message = reason if not detail else f"{reason}: {detail}"
        super().__init__(message)


def _finite_float(value: object, reason: str, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise F7AblationError(reason, f"{field} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise F7AblationError(reason, f"{field} must be finite")
    return result


def _validate_config(config: dict | None) -> dict:
    if config is None:
        merged = copy.deepcopy(_DEFAULT_CONFIG)
    else:
        if not isinstance(config, dict):
            raise F7AblationError(
                "INVALID_CONFIG", "config must be a dictionary"
            )
        unknown = set(config).difference(_DEFAULT_CONFIG)
        if unknown:
            names = sorted((repr(key) for key in unknown))
            raise F7AblationError(
                "UNKNOWN_CONFIG_FIELD", ", ".join(names)
            )
        merged = copy.deepcopy(_DEFAULT_CONFIG)
        for key, value in config.items():
            merged[key] = copy.deepcopy(value)

    integer_specs = (
        ("seed", 0, 2**32 - 1, "INVALID_SEED"),
        ("input_dim", 4, 32, "INVALID_INPUT_DIM"),
        ("train_examples", 12, 240, "INVALID_TRAIN_EXAMPLES"),
        ("test_examples", 12, 240, "INVALID_TEST_EXAMPLES"),
        ("train_steps", 1, 128, "INVALID_TRAIN_STEPS"),
    )
    for field, minimum, maximum, reason in integer_specs:
        value = merged[field]
        if type(value) is not int or not minimum <= value <= maximum:
            raise F7AblationError(
                reason,
                f"{field} must be an integer in [{minimum}, {maximum}]",
            )

    learning_rate = _finite_float(
        merged["learning_rate"], "INVALID_LEARNING_RATE", "learning_rate"
    )
    if not 0.0 < learning_rate <= 0.2:
        raise F7AblationError(
            "INVALID_LEARNING_RATE", "learning_rate must be in (0, 0.2]"
        )
    merged["learning_rate"] = learning_rate

    threshold = _finite_float(
        merged["abstain_threshold"],
        "INVALID_ABSTAIN_THRESHOLD",
        "abstain_threshold",
    )
    if not 0.0 < threshold < 1.0:
        raise F7AblationError(
            "INVALID_ABSTAIN_THRESHOLD", "threshold must be in (0, 1)"
        )
    merged["abstain_threshold"] = threshold

    arms = merged["arms"]
    if not isinstance(arms, list) or not 1 <= len(arms) <= 8:
        raise F7AblationError(
            "INVALID_ARMS", "arms must be a list containing 1 to 8 arms"
        )

    normalized_arms = []
    seen_ids = set()
    for index, arm in enumerate(arms):
        if not isinstance(arm, dict):
            raise F7AblationError(
                "INVALID_ARMS", f"arm {index} must be a dictionary"
            )
        unknown = set(arm).difference(_ARM_FIELDS)
        if unknown:
            names = sorted((repr(key) for key in unknown))
            raise F7AblationError("UNKNOWN_ARM_FIELD", ", ".join(names))
        if set(arm) != _ARM_FIELDS:
            raise F7AblationError(
                "INVALID_ARMS", f"arm {index} has missing fields"
            )

        arm_id = arm["arm_id"]
        if not isinstance(arm_id, str) or not _ARM_ID_RE.fullmatch(arm_id):
            raise F7AblationError(
                "INVALID_ARM_ID", f"invalid arm_id at index {index}"
            )
        if arm_id in seen_ids:
            raise F7AblationError("DUPLICATE_ARM_ID", arm_id)
        seen_ids.add(arm_id)

        adapter = arm["adapter"]
        if adapter not in ("lora", "rslora", "dora"):
            raise F7AblationError("INVALID_ADAPTER", repr(adapter))

        rank = arm["rank"]
        if type(rank) is not int or not 1 <= rank <= 256:
            raise F7AblationError(
                "INVALID_RANK", "rank must be an integer in [1, 256]"
            )
        alpha = _finite_float(
            arm["alpha"], "INVALID_ALPHA", f"{arm_id}.alpha"
        )
        if not 0.0 < alpha <= 1024.0:
            raise F7AblationError(
                "INVALID_ALPHA", "alpha must be in (0, 1024]"
            )
        normalized_arms.append(
            {
                "arm_id": arm_id,
                "adapter": adapter,
                "rank": rank,
                "alpha": alpha,
            }
        )

    baselines = [
        arm for arm in normalized_arms if arm["arm_id"] == "lora_baseline"
    ]
    if len(baselines) != 1:
        raise F7AblationError(
            "BASELINE_ARM_REQUIRED", "exactly one lora_baseline is required"
        )
    if baselines[0]["adapter"] != "lora":
        raise F7AblationError(
            "INVALID_BASELINE_ADAPTER", "lora_baseline must use lora"
        )
    merged["arms"] = normalized_arms
    return merged


def _derived_seed(seed: int, label: str) -> int:
    material = f"{seed}:{label}".encode("ascii")
    digest = hashlib.sha256(material).digest()
    return int.from_bytes(digest[:8], "little")


def _make_task(
    seed: int, train_count: int, test_count: int, input_dim: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(_derived_seed(seed, "synthetic-task"))
    centers = rng.normal(size=(3, input_dim))
    centers /= np.linalg.norm(centers, axis=1, keepdims=True)

    train_y = np.arange(train_count, dtype=np.int64) % 3
    train_x = 2.0 * centers[train_y]
    train_x += rng.normal(0.0, 0.35, size=train_x.shape)

    clean_count = test_count // 2
    ambiguous_count = test_count - clean_count
    clean_y = np.arange(clean_count, dtype=np.int64) % 3
    clean_x = 2.0 * centers[clean_y]
    clean_x += rng.normal(0.0, 0.45, size=clean_x.shape)

    indices = np.arange(ambiguous_count, dtype=np.int64)
    first = indices % 3
    second = (first + 1 + (indices // 3) % 2) % 3
    ambiguous_x = centers[first] + centers[second]
    ambiguous_x += rng.normal(
        0.0, 0.70, size=(ambiguous_count, input_dim)
    )

    test_x = np.concatenate((clean_x, ambiguous_x), axis=0)
    test_abstain = np.concatenate(
        (
            np.zeros(clean_count, dtype=bool),
            np.ones(ambiguous_count, dtype=bool),
        )
    )
    return train_x, train_y, test_x, test_abstain


def _loss_and_gradient(
    weight: np.ndarray, features: np.ndarray, labels: np.ndarray
) -> tuple[float, np.ndarray]:
    logits = features @ weight.T
    logits -= np.max(logits, axis=1, keepdims=True)
    exponentials = np.exp(logits)
    probabilities = exponentials / np.sum(
        exponentials, axis=1, keepdims=True
    )
    rows = np.arange(labels.shape[0])
    chosen = np.maximum(probabilities[rows, labels], 1e-300)
    loss = float(-np.mean(np.log(chosen)))
    grad_logits = probabilities.copy()
    grad_logits[rows, labels] -= 1.0
    grad_logits /= float(labels.shape[0])
    return loss, grad_logits.T @ features


def _merge(
    base: np.ndarray,
    a: np.ndarray,
    b: np.ndarray,
    adapter: str,
    alpha: float,
    magnitude: np.ndarray | None,
) -> np.ndarray:
    rank = a.shape[0]
    scale = alpha / math.sqrt(rank) if adapter == "rslora" else alpha / rank
    direction = base + scale * (b @ a)
    if adapter != "dora":
        return direction
    if magnitude is None:
        raise F7AblationError(
            "INVALID_CONFIG", "DoRA magnitude is missing"
        )
    norms = np.linalg.norm(direction, axis=1)
    if not np.all(np.isfinite(norms)) or np.any(norms <= 1e-12):
        raise F7AblationError(
            "NONFINITE_NUMERIC", "invalid DoRA direction norm"
        )
    return magnitude[:, None] * (direction / norms[:, None])


def _adam_step(
    parameter: np.ndarray,
    gradient: np.ndarray,
    first: np.ndarray,
    second: np.ndarray,
    step: int,
    learning_rate: float,
) -> None:
    first *= 0.9
    first += 0.1 * gradient
    second *= 0.999
    second += 0.001 * gradient * gradient
    first_hat = first / (1.0 - 0.9**step)
    second_hat = second / (1.0 - 0.999**step)
    parameter -= learning_rate * first_hat / (
        np.sqrt(second_hat) + 1e-8
    )


def _train(
    base: np.ndarray,
    features: np.ndarray,
    labels: np.ndarray,
    arm: dict,
    seed: int,
    steps: int,
    learning_rate: float,
) -> tuple[np.ndarray, float, float]:
    adapter = arm["adapter"]
    rank = arm["rank"]
    alpha = arm["alpha"]
    rng = np.random.default_rng(
        _derived_seed(seed, f"adapter-init-r{rank}")
    )
    a = rng.normal(
        0.0, 1.0 / math.sqrt(base.shape[1]), size=(rank, base.shape[1])
    )
    b = np.zeros((base.shape[0], rank), dtype=float)
    magnitude = (
        np.linalg.norm(base, axis=1).copy()
        if adapter == "dora"
        else None
    )
    params = {"a": a, "b": b}
    if magnitude is not None:
        params["m"] = magnitude
    first = {name: np.zeros_like(value) for name, value in params.items()}
    second = {name: np.zeros_like(value) for name, value in params.items()}
    scale = alpha / math.sqrt(rank) if adapter == "rslora" else alpha / rank

    for step in range(1, steps + 1):
        direction = base + scale * (b @ a)
        if adapter == "dora":
            norms = np.linalg.norm(direction, axis=1)
            if not np.all(np.isfinite(norms)) or np.any(norms <= 1e-12):
                raise F7AblationError(
                    "NONFINITE_NUMERIC", "invalid DoRA direction norm"
                )
            unit = direction / norms[:, None]
            weight = magnitude[:, None] * unit
        else:
            weight = direction

        _, grad_weight = _loss_and_gradient(weight, features, labels)
        if adapter == "dora":
            projections = np.sum(grad_weight * unit, axis=1)
            gradients = {
                "m": projections,
            }
            grad_direction = (magnitude / norms)[:, None] * (
                grad_weight - unit * projections[:, None]
            )
        else:
            gradients = {}
            grad_direction = grad_weight

        gradients["b"] = scale * (grad_direction @ a.T)
        gradients["a"] = scale * (b.T @ grad_direction)
        for name, parameter in params.items():
            gradient = gradients[name]
            if not np.all(np.isfinite(gradient)):
                raise F7AblationError(
                    "NONFINITE_NUMERIC", f"non-finite gradient for {name}"
                )
            _adam_step(
                parameter,
                gradient,
                first[name],
                second[name],
                step,
                learning_rate,
            )
            if not np.all(np.isfinite(parameter)):
                raise F7AblationError(
                    "NONFINITE_NUMERIC", f"non-finite parameter {name}"
                )

    merged = _merge(base, a, b, adapter, alpha, magnitude)
    final_loss, _ = _loss_and_gradient(merged, features, labels)
    if not np.all(np.isfinite(merged)) or not math.isfinite(final_loss):
        raise F7AblationError(
            "NONFINITE_NUMERIC", "non-finite merged result"
        )
    return merged, float(final_loss), float(scale)


def _abstention_stats(
    weight: np.ndarray,
    features: np.ndarray,
    should_abstain: np.ndarray,
    threshold: float,
) -> dict:
    logits = features @ weight.T
    logits -= np.max(logits, axis=1, keepdims=True)
    exponentials = np.exp(logits)
    probabilities = exponentials / np.sum(
        exponentials, axis=1, keepdims=True
    )
    confidence = np.max(probabilities, axis=1)
    if not np.all(np.isfinite(confidence)):
        raise F7AblationError(
            "NONFINITE_NUMERIC", "non-finite evaluation confidence"
        )
    predicted = confidence < threshold
    truth = should_abstain.astype(bool, copy=False)
    tp = int(np.count_nonzero(predicted & truth))
    fp = int(np.count_nonzero(predicted & ~truth))
    fn = int(np.count_nonzero(~predicted & truth))
    tn = int(np.count_nonzero(~predicted & ~truth))
    denominator = 2 * tp + fp + fn
    f1 = 0.0 if denominator == 0 else 2.0 * tp / denominator
    return {
        "abstain_f1": float(f1),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "predicted_abstain_count": tp + fp,
    }


def _canonical_json(value: object) -> bytes:
    try:
        text = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
            ensure_ascii=True,
        )
    except (TypeError, ValueError) as exc:
        raise F7AblationError("INVALID_RECEIPT", str(exc)) from exc
    return text.encode("ascii")


def receipt_digest(receipt: dict) -> str:
    """Hash all receipt content except the self-referential digest field."""
    if not isinstance(receipt, dict):
        raise F7AblationError(
            "INVALID_RECEIPT", "receipt must be a dictionary"
        )
    payload = dict(receipt)
    payload.pop("receipt_sha256", None)
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def run_f7_ablation_sweep(config: dict | None = None) -> dict:
    """Run the complete local F7 sweep and return one complete receipt."""
    cfg = _validate_config(config)
    train_x, train_y, test_x, test_abstain = _make_task(
        cfg["seed"],
        cfg["train_examples"],
        cfg["test_examples"],
        cfg["input_dim"],
    )
    base_rng = np.random.default_rng(
        _derived_seed(cfg["seed"], "frozen-base")
    )
    base = base_rng.normal(
        0.0, 0.08, size=(3, cfg["input_dim"])
    )

    arm_results = []
    for arm in cfg["arms"]:
        merged, final_loss, scale = _train(
            base,
            train_x,
            train_y,
            arm,
            cfg["seed"],
            cfg["train_steps"],
            cfg["learning_rate"],
        )
        stats = _abstention_stats(
            merged,
            test_x,
            test_abstain,
            cfg["abstain_threshold"],
        )
        trainable = arm["rank"] * (base.shape[0] + base.shape[1])
        if arm["adapter"] == "dora":
            trainable += base.shape[0]
        result = {
            "arm_id": arm["arm_id"],
            "adapter": arm["adapter"],
            "rank": arm["rank"],
            "alpha": arm["alpha"],
            "scaling_factor": scale,
            "trainable_parameters": trainable,
            "final_train_loss": final_loss,
            "merged_evaluation": True,
            "evidence_scope": _EVIDENCE_SCOPE,
        }
        result.update(stats)
        arm_results.append(result)

    baseline = next(
        arm for arm in arm_results if arm["arm_id"] == "lora_baseline"
    )
    baseline_f1 = baseline["abstain_f1"]
    for arm in arm_results:
        if arm["arm_id"] == "lora_baseline":
            delta = 0.0
        else:
            delta = float(arm["abstain_f1"] - baseline_f1)
        arm["delta_abstain_f1_vs_lora_baseline"] = delta

    inflated = next(
        (
            arm
            for arm in arm_results
            if arm["arm_id"] == "lora_r256_rank_inflation"
        ),
        None,
    )
    rank_observation = None
    if inflated is not None:
        rank_observation = {
            "reference_arm": "lora_baseline",
            "inflated_arm": "lora_r256_rank_inflation",
            "reference_rank": baseline["rank"],
            "inflated_rank": inflated["rank"],
            "delta_abstain_f1": inflated[
                "delta_abstain_f1_vs_lora_baseline"
            ],
            "interpretation": (
                "REPORTED_WITHOUT_FORCING_A_NULL_OR_WINNER"
            ),
        }

    try:
        source_sha256 = hashlib.sha256(
            Path(__file__).read_bytes()
        ).hexdigest()
    except OSError as exc:
        raise F7AblationError("SOURCE_BINDING_ERROR", str(exc)) from exc

    clean_count = cfg["test_examples"] // 2
    receipt = {
        "schema_id": _SCHEMA_ID,
        "observation": "LOCAL_MEASUREMENT",
        "integrity": "SHA256_ONLY_NOT_A_SIGNATURE",
        "source_binding": {
            "path": "frontier/f7_ablation_sweep.py",
            "algorithm": "sha256",
            "sha256": source_sha256,
        },
        "promotion": "HOLD",
        "winner": None,
        "selection": "NO_WINNER_SELECTED_DELTAS_ONLY",
        "evidence_scope": _EVIDENCE_SCOPE,
        "synthetic_data": True,
        "local_only": True,
        "device": "CPU",
        "gpu_used": False,
        "network_access": False,
        "hub_calls": 0,
        "flagship_checkpoint": None,
        "production_claim": None,
        "speedup_claim": None,
        "energy": None,
        "task": {
            "kind": "SYNTHETIC_TINY_SCALE",
            "classes": 3,
            "input_dim": cfg["input_dim"],
            "train_examples": cfg["train_examples"],
            "test_clean_examples": clean_count,
            "test_ambiguous_examples": cfg["test_examples"] - clean_count,
            "training": "Clean labeled prototype samples only",
            "ambiguous_generation": (
                "Equal two-prototype mixtures plus Gaussian noise"
            ),
            "positive_class": "ambiguous_should_abstain",
        },
        "config": cfg,
        "adapter_formulas": {
            "lora": "W = W0 + (alpha/rank) B A",
            "rslora": "W = W0 + (alpha/sqrt(rank)) B A",
            "dora": (
                "V = W0 + (alpha/rank) B A; "
                "W_i = m_i V_i / ||V_i||_2"
            ),
        },
        "evaluation": {
            "mode": "MERGED",
            "unmerged_evaluation": False,
            "description": (
                "Adapters merged into frozen weights before all test logits"
            ),
        },
        "metric_definition": {
            "name": "abstain_f1",
            "rule": (
                "abstain iff maximum class softmax probability < threshold"
            ),
            "threshold": cfg["abstain_threshold"],
            "formula": "2TP/(2TP+FP+FN), zero denominator gives 0.0",
            "delta": "arm abstain_f1 - lora_baseline abstain_f1",
        },
        "baseline_arm": "lora_baseline",
        "arms": arm_results,
        "rank_inflation_observation": rank_observation,
    }
    receipt["receipt_sha256"] = receipt_digest(receipt)
    _canonical_json(receipt)
    return receipt
