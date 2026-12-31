"""Bounded crossing-free graph-polynomial witness for Khipu research.

Original independent implementation of the classical Yamada/Negami graph
term, Eq. 6 of Akgun et al. (arXiv:2609.31152v1). This is not a spatial
embedding, projection, knot classifier, historical encoding, or proof of
production eligibility. Graph identity is labeled combinatorial identity.
"""
from __future__ import annotations
from collections import Counter
import hashlib
import json

SCHEMA = "szl.khipu.crossing-free-graph/v1"
MAX_VERTICES = 6
MAX_EDGES = 12
Edge = tuple[int, int]
Polynomial = tuple[tuple[int, int], ...]


class GraphTermHold(ValueError):
    """Input or exact reference agreement is unavailable."""


def _graph(n: int, edges: list | tuple) -> tuple[Edge, ...]:
    if type(n) is not int or not 0 <= n <= MAX_VERTICES:
        raise GraphTermHold("VERTEX_BOUND")
    if type(edges) not in (list, tuple) or len(edges) > MAX_EDGES:
        raise GraphTermHold("EDGE_BOUND")
    result = []
    for edge in edges:
        if type(edge) not in (tuple, list) or len(edge) != 2:
            raise GraphTermHold("EDGE_SHAPE")
        a, b = edge
        if type(a) is not int or type(b) is not int or not 0 <= a < n or not 0 <= b < n:
            raise GraphTermHold("ENDPOINT_INVALID")
        result.append((min(a, b), max(a, b)))
    return tuple(sorted(result))


def _clean(terms: Counter) -> Polynomial:
    return tuple(sorted((k, v) for k, v in terms.items() if v))


def _subset(n: int, edges: tuple[Edge, ...]) -> Polynomial:
    """Independent exhaustive spanning-subgraph oracle (component search)."""
    out: Counter[int] = Counter()
    for mask in range(1 << len(edges)):
        adj: list[list[int]] = [[] for _ in range(n)]
        count = 0
        for i, (a, b) in enumerate(edges):
            if mask & (1 << i):
                adj[a].append(b)
                adj[b].append(a)
                count += 1
        seen: set[int] = set()
        components = 0
        for v in range(n):
            if v in seen:
                continue
            components += 1
            stack = [v]
            seen.add(v)
            while stack:
                for w in adj[stack.pop()]:
                    if w not in seen:
                        seen.add(w)
                        stack.append(w)
        out[count - n + components] += (-1) ** (n + count)
    return _clean(out)


def _partition(n: int, edges: tuple[Edge, ...]) -> tuple[Polynomial, int]:
    """Merge equivalent full-vertex connectivity states, retaining cycle rank."""
    states = {(tuple(range(n)), 0): 1}
    peak = 1
    for a, b in edges:
        nxt: Counter[tuple[tuple[int, ...], int]] = Counter()
        for (p, rank), weight in states.items():
            nxt[p, rank] += weight
            if p[a] == p[b]:
                nxt[p, rank + 1] -= weight
            else:
                lo, hi = sorted((p[a], p[b]))
                merged = tuple(lo if label == hi else label for label in p)
                nxt[merged, rank] -= weight
        states = {state: weight for state, weight in nxt.items() if weight}
        peak = max(peak, len(states))
    out: Counter[int] = Counter()
    for (_, rank), weight in states.items():
        out[rank] += (-1) ** n * weight
    return _clean(out), peak


def crossing_free_record(n: int, edges: list | tuple) -> dict:
    """Produce a reproducible research record, not a signed or spatial proof."""
    canonical = _graph(n, edges)
    direct = _subset(n, canonical)
    combined, peak = _partition(n, canonical)
    if direct != combined:
        raise GraphTermHold("EXACT_REFERENCE_MISMATCH")
    record = {
        "schema": SCHEMA,
        "graph": {"vertex_count": n, "undirected_labeled_edges": [list(e) for e in canonical]},
        "variable": "t=Y+2+Y^-1",
        "polynomial_t": [list(term) for term in direct],
        "evaluation": {"subset_count": 1 << len(canonical), "peak_partition_states": peak,
                        "comparison": "EXACT_FINITE_MATCH"},
        "method_reference": "https://arxiv.org/abs/2609.31152v1",
        "scope": "CROSSING_FREE_GRAPH_TERM_ONLY",
        "spatial_embedding_verified": False,
        "signature_verified": False,
        "production_authority": False,
    }
    payload = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    return {**record, "sha256": hashlib.sha256(b"szl-khipu-crossing-free-v1\0" + payload).hexdigest()}

