# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Independent reference implementations in pure Python.

Written from the mathematical definitions with lists, ``math`` and correctly
rounded summation (``math.fsum``). Nothing here imports NumPy or the kernels
under test, so agreement between the two is evidence and not a tautology.
Deliberately slow and simple; use only on small inputs.
"""
from __future__ import annotations

import math


class ReferenceError_(ValueError):
    """The input is outside the reference definition."""


def _matrix(rows, name):
    if not isinstance(rows, list) or any(not isinstance(row, list) for row in rows):
        raise ReferenceError_(name + " must be a rank-2 list")
    if rows and any(len(row) != len(rows[0]) for row in rows):
        raise ReferenceError_(name + " is ragged")
    return rows


def softmax(scores):
    """Stable softmax of one row. ``-inf`` entries get probability 0.

    A row with no finite entry returns all zeros, which is what the kernels do.
    """
    finite = [s for s in scores if s != -math.inf]
    if not finite:
        return [0.0] * len(scores)
    top = max(finite)
    weights = [0.0 if s == -math.inf else math.exp(s - top) for s in scores]
    total = math.fsum(weights)
    return [w / total for w in weights]


def attention(Q, K, V, keep=None):
    """softmax(Q K^T / sqrt(D)) V with an optional boolean ``keep[i][j]`` mask.

    Returns ``(out, probs)``.
    """
    Q, K, V = _matrix(Q, "Q"), _matrix(K, "K"), _matrix(V, "V")
    s = len(Q)
    if s == 0 or len(K) != s or len(V) != s:
        raise ReferenceError_("Q, K, V must share a non-zero sequence length")
    d = len(Q[0])
    if d == 0 or len(K[0]) != d:
        raise ReferenceError_("Q and K must share a non-zero head dimension")
    scale = 1.0 / math.sqrt(d)
    width = len(V[0])
    out, probs = [], []
    for i in range(s):
        row = []
        for j in range(s):
            if keep is not None and not keep[i][j]:
                row.append(-math.inf)
            else:
                row.append(math.fsum(Q[i][c] * K[j][c] for c in range(d)) * scale)
        p = softmax(row)
        probs.append(p)
        out.append([math.fsum(p[j] * V[j][c] for j in range(s)) for c in range(width)])
    return out, probs


def canal_sizes(seq, n_canals):
    """Contiguous canals: min(n_canals, seq) of them, sizes differ by at most one, larger first."""
    count = max(1, min(int(n_canals), seq))
    base, extra = divmod(seq, count)
    return [base + 1 if index < extra else base for index in range(count)]


def canal_keep(seq, n_canals):
    owner = []
    for canal, size in enumerate(canal_sizes(seq, n_canals)):
        owner.extend([canal] * size)
    return [[owner[i] == owner[j] for j in range(seq)] for i in range(seq)]


def canal_attention(Q, K, V, n_canals):
    return attention(Q, K, V, canal_keep(len(Q), n_canals))


def mask_keep(kind, n, window=3, prefix=4):
    if kind == "causal":
        return [[j <= i for j in range(n)] for i in range(n)]
    if kind == "sliding":
        return [[j <= i and i - j <= window for j in range(n)] for i in range(n)]
    if kind == "prefix":
        return [[j <= i or j < prefix for j in range(n)] for i in range(n)]
    raise ReferenceError_("unknown mask kind")


def masked_attention(Q, K, V, kind, window=3, prefix=4):
    return attention(Q, K, V, mask_keep(kind, len(Q), window, prefix))


def gather(pages, table):
    out = []
    for index in table:
        if type(index) is not int or not 0 <= index < len(pages):
            raise ReferenceError_("block table index out of range")
        out.append(pages[index])
    return out


def rms_norm(x, gamma=None, eps=1e-5):
    """One row: x / sqrt(mean(x^2) + eps) * gamma."""
    d = len(x)
    gamma = [1.0] * d if gamma is None else gamma
    if d == 0 or len(gamma) != d:
        raise ReferenceError_("gamma length mismatch")
    root = math.sqrt(math.fsum(v * v for v in x) / d + eps)
    return [x[c] / root * gamma[c] for c in range(d)]


def layer_norm(x, gamma=None, beta=None, eps=1e-5):
    """One row: (x - mean) / sqrt(population variance + eps) * gamma + beta."""
    d = len(x)
    gamma = [1.0] * d if gamma is None else gamma
    beta = [0.0] * d if beta is None else beta
    if d == 0 or len(gamma) != d or len(beta) != d:
        raise ReferenceError_("gamma or beta length mismatch")
    mean = math.fsum(x) / d
    var = math.fsum((v - mean) ** 2 for v in x) / d
    root = math.sqrt(var + eps)
    return [(x[c] - mean) / root * gamma[c] + beta[c] for c in range(d)]


def weighted_geometric_mean(x, w):
    """prod(x_i ^ w_i) for x in [0, 1], w > 0, sum(w) = 1. Zero if any axis is zero."""
    if not x or len(x) != len(w):
        raise ReferenceError_("x and w must be non-empty and the same length")
    if any(not 0.0 <= v <= 1.0 for v in x) or any(not v > 0.0 for v in w):
        raise ReferenceError_("x must be in [0, 1] and w positive")
    if any(v == 0.0 for v in x):
        return 0.0
    return math.exp(math.fsum(w[i] * math.log(x[i]) for i in range(len(x))))
