# SPDX-License-Identifier: Apache-2.0
"""Offline SHA-256 Merkle consistency for nonempty log prefixes.

RFC 9162 sections 2.1.1 and 2.1.4. Callers supply already serialized
leaf inputs and authenticate both tree heads separately. No wire format,
signature validation, persistence, or admission policy is implied.
"""
from __future__ import annotations

from collections.abc import Sequence
from hashlib import sha256


def _branch(left: bytes, right: bytes) -> bytes:
    return sha256(b"\x01" + left + right).digest()


def _split(n: int) -> int:
    """Largest power of two strictly below n, for n >= 2."""
    return 1 << ((n - 1).bit_length() - 1)


def tree_hash(entries: Sequence[bytes]) -> bytes:
    """Merkle tree hash of a sequence of serialized leaves."""
    n = len(entries)
    if n == 0:
        return sha256(b"").digest()
    if n == 1:
        if not isinstance(entries[0], bytes):
            raise TypeError("leaves must be bytes")
        return sha256(b"\x00" + entries[0]).digest()
    k = _split(n)
    return _branch(tree_hash(entries[:k]), tree_hash(entries[k:]))


def consistency_path(entries: Sequence[bytes], prefix_size: int) -> list[bytes]:
    """Return SUBPROOF(prefix_size, entries, true), bottom up."""
    if type(prefix_size) is not int or not 0 < prefix_size <= len(entries):
        raise ValueError("a nonempty prefix is required")

    def prove(items: Sequence[bytes], m: int, known: bool) -> list[bytes]:
        if m == len(items):
            return [] if known else [tree_hash(items)]
        k = _split(len(items))
        if m <= k:
            return prove(items[:k], m, known) + [tree_hash(items[k:])]
        return prove(items[k:], m - k, False) + [tree_hash(items[:k])]

    return prove(entries, prefix_size, True)


def verify_consistency(
    m: int, n: int, old_root: bytes, new_root: bytes, path: Sequence[bytes]
) -> bool:
    """Check two nonempty heads without reading the underlying leaves.

    Reconstruct the pair of roots in the recursive SUBPROOF relation,
    consuming exactly the expected number of nodes. A same-size receipt
    requires an empty proof and identical roots (RFC 9162 section 5.3).
    """
    if type(m) is not int or type(n) is not int or not 0 < m <= n < 1 << 64:
        return False
    if not isinstance(path, (list, tuple)) or len(path) > 65:
        return False
    if any(type(x) is not bytes or len(x) != 32 for x in (old_root, new_root, *path)):
        return False
    nodes = iter(path)

    def reconstruct(a: int, b: int, known: bool) -> tuple[bytes, bytes]:
        if a == b:
            root = old_root if known else next(nodes)
            return root, root
        k = _split(b)
        if a <= k:
            old, new = reconstruct(a, k, known)
            return old, _branch(new, next(nodes))
        old, new = reconstruct(a - k, b - k, False)
        left = next(nodes)
        return _branch(left, old), _branch(left, new)

    try:
        roots = reconstruct(m, n, True)
    except StopIteration:
        return False
    return next(nodes, None) is None and roots == (old_root, new_root)
