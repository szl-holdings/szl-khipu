# SPDX-License-Identifier: Apache-2.0
"""Invariant: only the complete consistency path reconstructs both heads."""
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import unittest

from szl_khipu.merkle_log import consistency_path, tree_hash, verify_consistency


class ConsistencyTests(unittest.TestCase):
    def test_rfc_9162_seven_leaves(self):
        fixtures = Path(__file__).parent / "fixtures" / "merkle_consistency.json"
        vectors = json.loads(fixtures.read_text(encoding="utf-8"))
        leaves = [x.encode("ascii") for x in vectors["leaves"]]
        nodes = {key: sha256(b"\0" + data).digest()
                 for key, data in zip("abcdefj", leaves, strict=True)}
        for parent, left, right in ("gab", "hcd", "ief", "kgh", "lij", "rkl"):
            nodes[parent] = sha256(b"\1" + nodes[left] + nodes[right]).digest()
        self.assertEqual(tree_hash(leaves), nodes["r"])
        for v in vectors["cases"]:
            path = [nodes[symbol] for symbol in v["path"]]
            m = v["m"]
            self.assertEqual(consistency_path(leaves, m), path)
            self.assertTrue(verify_consistency(m, v["n"], tree_hash(leaves[:m]),
                                               nodes["r"], path))

    def test_invalid_input_and_equal_heads(self):
        root = tree_hash([b"a"])
        self.assertEqual(tree_hash([]), sha256(b"").digest())
        self.assertTrue(verify_consistency(1, 1, root, root, []))
        for m, n in [(True, 1), (0, 1), (-1, 1), (2, 1), (1, 2**64)]:
            self.assertFalse(verify_consistency(m, n, root, root, []))
        for proof in ([root], [b"short"], "bad", None):
            self.assertFalse(verify_consistency(1, 1, root, root, proof))
        self.assertFalse(verify_consistency(1, 1, b"x", b"x", []))
        with self.assertRaises(ValueError):
            consistency_path([], 0)

    def test_ten_thousand_prefixes_and_mutations(self):
        rng = Random(9162)
        for _ in range(10_000):
            n = rng.randint(2, 64)
            m = rng.randint(1, n - 1)
            entries = [rng.randbytes(12) for _ in range(n)]
            old, new = tree_hash(entries[:m]), tree_hash(entries)
            path = consistency_path(entries, m)
            self.assertTrue(verify_consistency(m, n, old, new, path))
            self.assertFalse(verify_consistency(m, n, old, new, path[:-1]))
            self.assertFalse(verify_consistency(m, n, old, new, path + [old]))
            mutated = path.copy()
            i = rng.randrange(len(path))
            mutated[i] = bytes([path[i][0] ^ 1]) + path[i][1:]
            self.assertFalse(verify_consistency(m, n, old, new, mutated))
            edited = [b"changed"] + entries[1:]
            self.assertFalse(verify_consistency(m, n, old, tree_hash(edited),
                                                consistency_path(edited, m)))


if __name__ == "__main__":
    unittest.main()
