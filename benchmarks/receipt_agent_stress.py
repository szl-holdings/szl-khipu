# SPDX-License-Identifier: Apache-2.0
"""Offline ReceiptAgent-Nano training experiment. No publication or authorization."""
from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from szl_khipu.train import receipt_agent as agent

FLAGS = (1, 2, 3, 4, 5, 7, 8, 9)
STEPS = 2400
BATCH = 128
LABELS = ("ALLOW", "WARN", "BLOCKED", "ESCALATE")


def mixed(seed, count):
    """Vary simultaneous faults and continuous values on either side of each cutoff."""
    rng = np.random.default_rng(seed)
    x = np.zeros((count, agent.FEATURE_DIM))
    x[:, FLAGS] = (0, 1, 1, 1, 1, 1, 0, 1)
    # Oversample otherwise rare valid, warning and escalation contexts. The
    # remaining rows can have several faults with competing priority.
    flips = rng.random((count, len(FLAGS))) < 0.16
    flips[:count // 2, :] = False
    flips[:count // 2, 1] = rng.random(count // 2) < 0.15
    flips[:count // 2, 5] = rng.random(count // 2) < 0.18
    x[:, FLAGS] = np.abs(x[:, FLAGS] - flips)
    x[:, 0] = rng.uniform(0.35, 1, count)
    x[:, 6] = rng.random(count)
    x[:, 13] = rng.uniform(0.78, 1, count)
    return x


def boundary():
    """Cross eight bits with exact cutoffs, adjacent float64s and endpoints."""
    def points(t):
        return (0.0, np.nextafter(t, 0.0), t, np.nextafter(t, 1.0), 1.0)

    grid = itertools.product(*([(0.0, 1.0)] * len(FLAGS)), points(0.5), points(0.9))
    x = np.zeros((2 ** len(FLAGS) * 25, agent.FEATURE_DIM))
    x[:, (*FLAGS, 0, 13)] = list(grid)
    return x


def require_disjoint(*groups):
    x = np.vstack(groups)
    if len(np.unique(x, axis=0)) != len(x):
        raise ValueError("duplicate feature row within or across experimental splits")


def fit(x):
    """Fixed-budget SGD. Fit in centered coordinates, then fold into the first layer."""
    center = np.zeros(agent.FEATURE_DIM)
    scale = np.ones(agent.FEATURE_DIM)
    center[[0, 13]] = (0.5, 0.9)
    scale[[0, 13]] = (2.0, 8.0)
    train = (x - center) * scale
    labels = np.array([agent.rule_check(row) for row in x])
    rng = np.random.default_rng(103)
    w = agent.init_weights(102)
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        for step in range(STEPS):
            idx = rng.integers(len(x), size=BATCH)
            loss = agent._step(w, train[idx], labels[idx], lr=0.09 if step < 1800 else 0.03)
            if not np.isfinite(loss):
                raise ValueError("nonfinite training loss")
        before = agent.forward_batch(w, train)["logits"]
        w["W1"] *= scale
        w["b1"] -= w["W1"] @ center
        after = agent.forward_batch(w, x)["logits"]
    if not np.isfinite(after).all() or not np.allclose(before, after, rtol=1e-10, atol=1e-10):
        raise ValueError("input scaling did not fold into the checkpoint")
    return w


def score(w, x):
    """Rows are rule labels. Columns are the raw advisory predictions."""
    matrix = np.zeros((4, 4), dtype=np.int64)
    for row in x:
        truth = agent.rule_check(row)
        observed = agent.decide(row, w)
        if observed["decision"] != LABELS[truth] or observed["kernel"] != LABELS[truth]:
            raise ValueError("kernel decision changed")
        predicted = LABELS.index(observed["surrogate"])
        if observed["agree"] is not (truth == predicted):
            raise ValueError("invalid agreement field")
        matrix[truth, predicted] += 1
    return {"n": len(x), "matrix": matrix.tolist(), "correct": int(matrix.trace()),
            "false_allow": int(matrix[1:, 0].sum()), "non_allow": int(matrix[1:].sum()),
            "kernel_preserved": int(matrix.sum())}


def weights_digest(weights):
    digest = hashlib.sha256()
    for key in sorted(weights):
        array = np.asarray(weights[key], dtype="<f8")
        digest.update(f"{key}:{array.shape}:".encode("ascii"))
        digest.update(array.tobytes(order="C"))
    return digest.hexdigest()


def experiment():
    if agent.LABELS != LABELS:
        raise ValueError("review class order before interpreting results")
    archive = "receipt_agent.npz"
    receipt = json.loads((ROOT / "artifacts/TRAINING_RECEIPT.json").read_bytes())
    raw = (ROOT / "artifacts" / archive).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != receipt["artifacts"][archive]["sha256"]:
        raise ValueError("reference archive differs from its recorded digest")
    reference = agent.load_npz(io.BytesIO(raw))
    training = mixed(101, 8192)
    candidate = fit(training)
    # No score, test label or early stopping signal enters the optimizer.
    suites = {"generator": agent.synth_features(2048, 201)[0],
              "mixed": mixed(202, 4096), "boundary": boundary()}
    require_disjoint(training, *suites.values())
    results = {key: {name: score(w, cases) for name, cases in suites.items()}
               for key, w in (("reference", reference), ("candidate", candidate))}
    report = {
        "schema": "receipt-agent-nano-stress-v1", "labels": LABELS, "synthetic_only": True,
        "training_rows": len(training), "steps": STEPS, "batch": BATCH,
        "python": sys.version.split()[0], "numpy": np.__version__,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "kernel_source_sha256": hashlib.sha256(Path(agent.__file__).read_bytes()).hexdigest(),
        "reference_npz_sha256": digest, "candidate_parameters_sha256": weights_digest(candidate),
        "results": results, "promotion_authorized": False, "proven_trust": False,
        "energy_j": None, "energy_status": "UNAVAILABLE",
    }
    return report, candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new experiment directory")
    dest = parser.parse_args().out
    dest.mkdir(exist_ok=False)
    report, candidate = experiment()
    archive = dest / "experimental_candidate.npz"
    agent.save_npz(str(archive), candidate)
    if weights_digest(agent.load_npz(str(archive))) != report["candidate_parameters_sha256"]:
        raise ValueError("checkpoint readback differs")
    report["candidate_npz_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    with (dest / "comparison.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps(report, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
