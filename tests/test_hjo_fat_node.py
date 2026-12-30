#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Submodules L of F = F_q[[x,y]]^r with x^u y^v F in L, the free module of rank r over
the fat node x^u y^v = 0, counted by brute force and compared with Huang-Jiang-Oblomkov,
"Sheaves on nodal singularities I", arXiv:2610.34676: Theorem A(a) (r = 1, proved there)
and Theorem 11.1 (r >= 2, stated there, proof deferred to part II)."""
import collections
import importlib.util
import itertools
import json
import math
import unittest
import unittest.mock
from pathlib import Path

from szl_khipu import hjo_loom as h
from tests.test_hjo_free_quot import FREE_CERT, _naive_stable_count

ROOT = Path(__file__).resolve().parents[1]
FAT_CERT = ROOT / "research" / "hjo_loom" / "fat_node_v1.json"
FAT_BUILDER = ROOT / "research" / "hjo_loom" / "build_fat_node.py"


def _naive_fat_node(u, v, rank, q, n):
    basis = [(i, d - i, k) for d in range(n) for i in range(d + 1) for k in range(rank)
             if not (i >= u and d - i >= v)]
    where = {t: p for p, t in enumerate(basis)}
    images = [[where.get((i + di, j + dj, k)) for (i, j, k) in basis] for di, dj in ((1, 0), (0, 1))]
    return _naive_stable_count(len(basis), images, q, n)


def _rref(rows, q):
    """Row-reduced basis over the prime field F_q, as a hashable tuple."""
    rows = [[x % q for x in row] for row in rows]
    out, width = [], len(rows[0]) if rows else 0
    for col in range(width):
        pivot = next((i for i, row in enumerate(rows) if row[col]), None)
        if pivot is None:
            continue
        row = rows.pop(pivot)
        inv = pow(row[col], q - 2, q)
        row = [x * inv % q for x in row]
        rows = [[(x - r[col] * y) % q for x, y in zip(r, row)] for r in rows]
        out = [[(x - o[col] * y) % q for x, y in zip(o, row)] for o in out]
        out.append(row)
    return tuple(tuple(row) for row in out)


def _fat_line_submodules(v, rank, q, n):
    """Every L in F_q[[x,y]]^r with m^n F + y^v F in L and dim F/L = n (q prime).

    Built one colength at a time: the submodules of colength k + 1 inside a submodule S
    are exactly the hyperplanes of S that contain mS. Shares no code with the engine.
    The basis x^i y^j e_k is sorted by j, so L and y^l F is spanned by the rows of the
    reduced basis whose pivot lies in the last block of columns.
    """
    basis = sorted(((i, j, k) for j in range(min(v, n)) for i in range(n - j) for k in range(rank)),
                   key=lambda t: (t[1], t[0], t[2]))
    where = {t: p for p, t in enumerate(basis)}
    shifts = [[where.get((i + di, j + dj, k)) for (i, j, k) in basis] for di, dj in ((1, 0), (0, 1))]
    dim = len(basis)
    level = {tuple(tuple(int(c == p) for c in range(dim)) for p in range(dim))}
    for _ in range(n):
        nxt = set()
        for sub in level:
            images = []
            for row in sub:
                for shift in shifts:
                    moved = [0] * dim
                    for x, val in enumerate(row):
                        if val and shift[x] is not None:
                            moved[shift[x]] = val
                    images.append(moved)
            m_sub = [list(r) for r in _rref(images, q)] if images else []
            comp, span = [], list(m_sub)
            for row in sub:
                if len(_rref(span + [list(row)], q)) > len(span):
                    span = [list(r) for r in _rref(span + [list(row)], q)]
                    comp.append(row)
            d = len(comp)
            for p in range(d):
                for tail in itertools.product(range(q), repeat=d - p - 1):
                    phi = [0] * p + [1] + list(tail)
                    kernel = [[int(t == j) for t in range(d)] for j in range(p)]
                    for j in range(p + 1, d):
                        vec = [0] * d
                        vec[j], vec[p] = 1, -phi[j] % q
                        kernel.append(vec)
                    rows = m_sub + [[sum(lam[t] * comp[t][x] for t in range(d)) % q for x in range(dim)]
                                    for lam in kernel]
                    nxt.add(_rref(rows, q) if rows else ())
        level = nxt
    return basis, level


def _y_adic_chain(basis, sub, q):
    """The images L_l of L and y^l F in F_q[[x]]^r (mod x^(n-l)), and their colengths."""
    key, colengths = [], []
    for lvl in range(max(j for _, j, _ in basis) + 1):
        cols = [p for p, (_, j, _) in enumerate(basis) if j == lvl]
        rows = [[row[c] for c in cols] for row in sub if next(c for c, x in enumerate(row) if x) >= cols[0]]
        image = _rref(rows, q) if rows else ()
        key.append(image)
        colengths.append(len(cols) - len(image))
    return tuple(key), colengths


def _sublattices(rank, q, d):
    """#{sublattices of F_q[[x]]^r of colength d}: t^d in prod_{k<r} 1 / (1 - q^k t)."""
    series = [1] + [0] * d
    for k in range(rank):
        for i in range(1, d + 1):
            series[i] += q ** k * series[i - 1]
    return series[d]


def _at(poly, q):
    return sum(c * q ** e for e, c in enumerate(poly))


class ByHand(unittest.TestCase):
    def test_reduced_node_rank_one(self):
        # ideals of k[[x,y]]/(xy): 1, the maximal ideal, then m^2 + a line in m/m^2 (q + 1 of them)
        for q in (2, 3):
            self.assertEqual(h.fat_node_counts(1, 1, 1, q, 2), [1, 1, q + 1])

    def test_smooth_line_is_classical(self):
        # u = 0, v = 1 is k[[x]]: sum_N #Quot_N(k[[x]]^r) Q^N = prod_{k<r} 1 / (1 - q^k Q)
        self.assertEqual(h.fat_node_counts(0, 1, 2, 2, 4), [1, 3, 7, 15, 31])

    def test_matches_naive_enumeration(self):
        for u, v, rank, q, n in [(1, 1, 1, 2, 3), (1, 1, 1, 3, 3), (2, 1, 1, 2, 3), (1, 1, 2, 2, 2),
                                 (0, 2, 2, 2, 2), (2, 2, 1, 2, 3)]:
            with self.subTest(u=u, v=v, rank=rank, q=q, n=n):
                self.assertEqual(h.fat_node_counts(u, v, rank, q, n)[n], _naive_fat_node(u, v, rank, q, n))

    def test_swapping_the_branches_changes_nothing(self):
        for u, v, rank, n in [(2, 1, 1, 6), (2, 1, 2, 4), (3, 1, 1, 6), (0, 2, 2, 4)]:
            with self.subTest(u=u, v=v, rank=rank):
                self.assertEqual(h.fat_node_counts(u, v, rank, 2, n), h.fat_node_counts(v, u, rank, 2, n))


class TheoremA(unittest.TestCase):
    """r = 1: Z = C_{u,v}(qQ, Q) / ((Q; qQ)_u (Q; qQ)_v), proved in arXiv:2610.34676."""

    def test_formula_by_hand(self):
        for q in (2, 3, 5):
            # node: (1 - Q + q Q^2) / (1 - Q)^2
            self.assertEqual(h.hjo_fat_node_formula_counts(1, 1, 1, q, 4), [1, 1, 1 + q, 1 + 2 * q, 1 + 3 * q])

    def test_enumeration_matches(self):
        for u, v, q, n in [(1, 1, 2, 8), (1, 1, 3, 7), (2, 1, 2, 7), (2, 1, 3, 6), (2, 2, 2, 6),
                           (3, 1, 2, 6), (3, 2, 2, 6), (2, 2, 3, 5)]:
            with self.subTest(u=u, v=v, q=q):
                self.assertEqual(h.fat_node_counts(u, v, 1, q, n), h.hjo_fat_node_formula_counts(u, v, 1, q, n))


class Theorem111(unittest.TestCase):
    """r >= 2, in the cases where H~_{(r^v)} needs no Macdonald machinery (v = 1, u = 0)."""

    def test_fat_line_formula_by_hand(self):
        # u = 0: Z = prod_{i<v} prod_{k<r} 1 / (1 - q^(ri+k) Q^(i+1)); v = 1, r = 2 is k[[x]]^2
        self.assertEqual(h.hjo_fat_node_formula_counts(0, 1, 2, 2, 4), [1, 3, 7, 15, 31])

    def test_enumeration_matches_on_the_fat_line(self):
        for v, rank, q, n in [(2, 2, 2, 5), (2, 2, 3, 4), (3, 2, 2, 4), (2, 3, 2, 3)]:
            with self.subTest(v=v, rank=rank, q=q):
                self.assertEqual(h.fat_node_counts(0, v, rank, q, n), h.hjo_fat_node_formula_counts(0, v, rank, q, n))

    def test_enumeration_matches_with_one_thin_branch(self):
        for u, rank, q, n in [(1, 2, 2, 6), (1, 2, 3, 4), (2, 2, 2, 4), (1, 3, 2, 3), (3, 2, 2, 4)]:
            with self.subTest(u=u, rank=rank, q=q):
                self.assertEqual(h.fat_node_counts(u, 1, rank, q, n), h.hjo_fat_node_formula_counts(u, 1, rank, q, n))

    def test_other_cases_are_refused(self):
        with self.assertRaises(h.HjoHold) as ctx:
            h.hjo_fat_node_formula_counts(2, 2, 2, 2, 3)
        self.assertEqual(str(ctx.exception), "FORMULA_CASE_NOT_IMPLEMENTED")


class FatLineMeetsTorusKnot(unittest.TestCase):
    """F_q[[T^a, T^b]] = F_q[[x,y]]/(y^a - x^b), and y^a - x^b = y^a mod m^b, so up to
    colength b the free-module counts of V10 are those of the fat line y^a = 0."""

    def test_low_colengths_agree_then_split(self):
        cert = json.loads(FREE_CERT.read_text())
        rows = {(tuple(r["pair"]), r["rank"], r["field"]): r["counts"] for r in cert["V10"]}
        for (a, b), q in (((3, 4), 2), ((3, 4), 3), ((3, 5), 2)):
            sealed = rows[((a, b), 2, q)]
            fat = h.hjo_fat_node_formula_counts(0, a, 2, q, len(sealed) - 1)
            with self.subTest(pair=(a, b), q=q):
                self.assertEqual(sealed[: b + 1], fat[: b + 1])
                self.assertNotEqual(sealed[b + 1], fat[b + 1])

    def test_the_two_engines_agree(self):
        self.assertEqual(h.fat_node_counts(0, 3, 2, 2, 4), h.quot_free_counts(3, 4, 2, 2, 4))

    def test_fat_line_gives_the_low_coefficients(self):
        # (t; q)_2 * Pi^(2)_3 = 1 / ((1 - q^2 t^2)(1 - q^3 t^2)(1 - q^4 t^3)(1 - q^5 t^3))
        for q in h.CENSUS_FIELDS:
            n = h.normalized_quot_coefficients(h.hjo_fat_node_formula_counts(0, 3, 2, q, 5), 2, q)
            with self.subTest(q=q):
                self.assertEqual(n, [1, 0, q**2 + q**3, q**4 + q**5, q**4 + q**5 + q**6, q**6 + 2 * q**7 + q**8])

    def test_first_correction_to_the_fat_line_is_q7_plus_q8(self):
        cert = json.loads(FREE_CERT.read_text())
        for q in (2, 3):
            row = next(r for r in cert["V10"] if r["pair"] == [3, 4] and r["rank"] == 2 and r["field"] == q)
            measured = h.normalized_quot_coefficients(row["counts"], 2, q)[5]
            fat = h.normalized_quot_coefficients(h.hjo_fat_node_formula_counts(0, 3, 2, q, 5), 2, q)[5]
            with self.subTest(q=q):
                self.assertEqual(measured, q**6 + q**7)
                self.assertEqual(fat - measured, q**7 + q**8)


class FirstDeviation(unittest.TestCase):
    """METHOD.md v5: at colength b + 1 only curvilinear quotients tell y^a = x^b from y^a = 0."""

    def test_by_hand(self):
        self.assertEqual(h.first_deviation_from_fat_line(3, 4, 2, 2), 2**7 + 2**8)
        self.assertEqual(h.first_deviation_from_fat_line(3, 5, 2, 2), 2**9 + 2**10)
        self.assertEqual(h.first_deviation_from_fat_line(2, 3, 1, 3), 3**2)
        self.assertEqual(h.first_deviation_from_fat_line(2, 5, 3, 2), 2**3 * 2**10 * 7)

    def test_every_sealed_series_that_reaches_it(self):
        cert = json.loads(FREE_CERT.read_text())
        seen = 0
        for r in cert["V9"] + cert["V10"]:
            (a, b), n, q, counts = r["pair"], r["rank"], r["field"], r["counts"]
            if a > h.MAX_FAT_NODE_EXPONENT:
                continue
            fat = h.hjo_fat_node_formula_counts(0, a, n, q, b + 1)
            with self.subTest(row=(a, b, n, q)):
                self.assertEqual(counts[: b + 1], fat[: b + 1])
                self.assertEqual(fat[b + 1] - counts[b + 1], h.first_deviation_from_fat_line(a, b, n, q))
            seen += 1
        self.assertEqual(seen, 42)

    def test_both_sides_enumerated(self):
        for a, b, n, q in ((2, 3, 1, 2), (2, 3, 2, 2), (2, 3, 1, 3), (2, 5, 1, 2), (3, 4, 1, 2), (3, 4, 2, 2)):
            fat = h.fat_node_counts(0, a, n, q, b + 1, budget=10**7)
            free = h.quot_free_counts(a, b, n, q, b + 1, budget=10**7)
            with self.subTest(case=(a, b, n, q)):
                self.assertEqual(fat[: b + 1], free[: b + 1])
                self.assertEqual(fat[b + 1] - free[b + 1], h.first_deviation_from_fat_line(a, b, n, q))

    def test_fails_closed(self):
        for args in ((3, 3, 1, 2), (2, 4, 1, 2), (1, 3, 1, 2), (3, 4, 0, 2), (3, 4, 1, 6), (3, 4, 1, 2.0)):
            with self.subTest(args=args), self.assertRaises(h.HjoHold):
                h.first_deviation_from_fat_line(*args)


class FatLineByChains(unittest.TestCase):
    """METHOD.md v6: the u = 0 case of Theorem 11.1, through the y-adic chain of a submodule."""

    CASES = ((2, 1, 3, 3), (2, 2, 2, 3), (3, 2, 2, 2), (2, 2, 3, 3), (2, 3, 2, 2), (2, 2, 2, 4))

    def test_enumerator_matches_the_naive_one(self):
        for q, rank, v, n in ((2, 2, 2, 2), (3, 1, 2, 3), (2, 1, 3, 3)):
            with self.subTest(case=(q, rank, v, n)):
                self.assertEqual(len(_fat_line_submodules(v, rank, q, n)[1]), _naive_fat_node(0, v, rank, q, n))

    def test_each_chain_is_hit_q_to_the_r_times_its_upper_colengths(self):
        for q, rank, v, n in self.CASES:
            basis, subs = _fat_line_submodules(v, rank, q, n)
            self.assertEqual(len(subs), h.fat_node_counts(0, v, rank, q, n)[n])
            hits, shapes = collections.Counter(), {}
            for sub in subs:
                key, colengths = _y_adic_chain(basis, sub, q)
                hits[key] += 1
                shapes[key] = colengths
            for key, size in hits.items():
                with self.subTest(case=(q, rank, v, n), colengths=shapes[key]):
                    self.assertEqual(size, q ** (rank * sum(shapes[key][1:])))
            chains = collections.Counter(tuple(c) for c in shapes.values())
            for c, count in chains.items():
                steps = list(c) + [0]
                with self.subTest(case=(q, rank, v, n), chain=c):
                    self.assertEqual(count, math.prod(_sublattices(rank, q, steps[i] - steps[i + 1])
                                                      for i in range(len(c))))
            w = min(v, n)
            shapes_expected = {c for c in itertools.product(range(n + 1), repeat=w)
                               if sum(c) == n and all(c[i] >= c[i + 1] for i in range(w - 1))}
            self.assertEqual(set(chains), shapes_expected)

    def test_series_is_the_product(self):
        for v in range(1, h.MAX_FAT_NODE_EXPONENT + 1):
            for rank in range(1, h.MAX_FREE_RANK + 1):
                series = h.fat_line_series(v, rank, 8)
                for q in h.CENSUS_FIELDS:
                    with self.subTest(v=v, rank=rank, q=q):
                        self.assertEqual([_at(p, q) for p in series], h.hjo_fat_node_formula_counts(0, v, rank, q, 8))

    def test_fails_closed(self):
        for args in ((0, 1, 3), (2, 0, 3), (2, 1, -1), (2, 1.0, 3), (2, h.MAX_RANK + 1, 3)):
            with self.subTest(args=args), self.assertRaises(h.HjoHold):
                h.fat_line_series(*args)


class PolynomialSeries(unittest.TestCase):
    """V13 and V14 give N_0..N_(b+1) of R^N for every q. Huang-Jiang Thms 1.2 and 1.5 and
    HJO Thm 1.3 then give the rest of N(t) whenever N delta <= b + 2."""

    @classmethod
    def setUpClass(cls):
        cert = json.loads(FREE_CERT.read_text())
        cls.rows = [(tuple(r["pair"]), r["rank"], r["field"], r["counts"]) for r in cert["V9"] + cert["V10"]]

    def test_low_coefficients_match_every_sealed_series(self):
        for (a, b), n, q, counts in self.rows:
            low = h.free_module_low_coefficients(a, b, n)
            self.assertEqual(len(low), b + 2)
            norm = h.normalized_quot_coefficients(counts, n, q)
            with self.subTest(row=(a, b, n, q)):
                self.assertEqual(norm[: b + 2], [_at(p, q) for p in low])
        self.assertEqual(len(self.rows), 43)

    def test_full_series_predicts_every_sealed_count(self):
        undetermined = {((3, 5), 2), ((5, 6), 1)}
        checked = 0
        for (a, b), n, q, counts in self.rows:
            if ((a, b), n) in undetermined:
                with self.assertRaises(h.HjoHold) as ctx:
                    h.free_module_polynomial(a, b, n)
                self.assertEqual(str(ctx.exception), "NOT_DETERMINED_BY_LOW_TERMS")
                continue
            poly = h.free_module_polynomial(a, b, n)
            norm = h.normalized_quot_coefficients(counts, n, q)
            with self.subTest(row=(a, b, n, q)):
                self.assertEqual(norm, [_at(poly[k], q) if k < len(poly) else 0 for k in range(len(norm))])
            checked += 1
        self.assertEqual(checked, sum(1 for r in self.rows if (r[0], r[1]) not in undetermined))

    def test_two_strand_agrees_with_huang_jiang_theorem_1_6(self):
        seen = 0
        for b in (3, 5, 7, 9):
            for rank in range(1, h.MAX_FREE_RANK + 1):
                if rank * (b - 1) // 2 > b + 2:
                    continue
                poly = h.free_module_polynomial(2, b, rank)
                for q in h.CENSUS_FIELDS:
                    with self.subTest(b=b, rank=rank, q=q):
                        self.assertEqual([_at(p, q) for p in poly], h.huang_jiang_two_strand_polynomial(b, rank, q))
                seen += 1
        self.assertEqual(seen, 11)

    def test_every_case_it_reaches_agrees_with_the_published_theorems(self):
        # Past N_(n delta - 1) each low coefficient is a symbolic check of V13 and V14
        # against Huang-Jiang Thms 1.2, 1.5 and HJO Thm 1.3; a mismatch would refuse.
        cases, checks = 0, 0
        for a in range(2, 8):
            for b in range(a + 1, 30):
                if math.gcd(a, b) != 1:
                    continue
                for rank in range(1, h.MAX_RANK + 1):
                    top = rank * h.gap_poset(a, b).delta
                    try:
                        h.free_module_polynomial(a, b, rank)
                    except h.HjoHold as e:
                        self.assertEqual(str(e), "NOT_DETERMINED_BY_LOW_TERMS")
                        self.assertGreater(top - 1, b + 1)
                        continue
                    cases += 1
                    checks += (b + 1) - (top - 1)
        self.assertEqual((cases, checks), (53, 248))

    def test_torus_knot_3_4_rank_2(self):
        q2, q3 = [0, 0, 1, 1], [0, 0, 0, 0, 1, 1]
        expected = [[1], [0], q2, q3, [0, 0, 0, 0, 1, 1, 1], [0] * 6 + [1, 1], [0] * 6 + [1, 1, 2, 1],
                    [0] * 8 + [1, 1], [0] * 8 + [1, 1, 1], [0] * 10 + [1, 1], [0] * 10 + [1, 1], [0],
                    [0] * 12 + [1]]
        self.assertEqual(h.free_module_polynomial(3, 4, 2), expected)

    def test_fails_closed(self):
        for args in ((3, 3, 1), (1, 3, 1), (3, 4, 0), (3, 4, 2.0), (3, 4, h.MAX_RANK + 1)):
            with self.subTest(args=args):
                with self.assertRaises(h.HjoHold):
                    h.free_module_low_coefficients(*args)
                with self.assertRaises(h.HjoHold):
                    h.free_module_polynomial(*args)
        with self.assertRaises(h.HjoHold) as ctx:
            h.free_module_polynomial(2, 9, 3)
        self.assertEqual(str(ctx.exception), "NOT_DETERMINED_BY_LOW_TERMS")


class SealedFatNode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert = json.loads(FAT_CERT.read_text())
        spec = importlib.util.spec_from_file_location("build_fat_node", FAT_BUILDER)
        cls.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.builder)

    def test_seal_schema_and_labels(self):
        body = {k: v for k, v in self.cert.items() if k != "sha256"}
        self.assertEqual(h.seal(body)["sha256"], self.cert["sha256"])
        self.assertEqual(self.cert["schema"], self.builder.SCHEMA)
        self.assertIs(self.cert["finite_check_only"], True)
        for key in ("new_theorem_proved", "independent_replication", "signature_verified"):
            self.assertIs(self.cert[key], False)

    def test_rows_follow_the_plan_and_agree(self):
        rows = self.cert["V12"]
        self.assertEqual([(r["u"], r["v"], r["rank"], r["field"], r["colength_max"]) for r in rows],
                         list(self.builder.PLAN))
        for r in rows:
            with self.subTest(row=(r["u"], r["v"], r["rank"], r["field"])):
                self.assertEqual(r["formula_counts"],
                                 h.hjo_fat_node_formula_counts(r["u"], r["v"], r["rank"], r["field"], r["colength_max"]))
                self.assertEqual(r["counts"], r["formula_counts"])
                self.assertTrue(all(r["agree"]))
                self.assertEqual(r["formula_source"], "THEOREM_A_A_PROVED" if r["rank"] == 1
                                 else "THEOREM_11_1_STATED_PROOF_DEFERRED")
        self.assertEqual(self.cert["summary"]["series_agreeing"], len(rows))

    def test_cheap_rows_replay_from_scratch(self):
        for r in [r for r in self.cert["V12"] if r["rank"] == 1]:
            with self.subTest(row=(r["u"], r["v"], r["field"])):
                self.assertEqual(self.builder.run_row((r["u"], r["v"], 1, r["field"], r["colength_max"])), r)

    def test_builder_guards_fail_closed(self):
        b = self.builder
        with unittest.mock.patch.object(b, "PLAN", [(1, 1, 2, 2, 6)]), unittest.mock.patch.object(b, "WORK_CAP", 1000):
            with self.assertRaises(b.h.HjoHold) as ctx:
                b.build()
            self.assertEqual(str(ctx.exception), "BRUTE_FORCE_BUDGET_EXCEEDED")
        with unittest.mock.patch.object(b, "PLAN", [(1, 1, 1, 2, 3)]), \
                unittest.mock.patch.object(b.h, "hjo_fat_node_formula_counts", lambda *args: [1, 1, 3, 6]):
            with self.assertRaises(b.h.HjoHold) as ctx:
                b.build()
            self.assertEqual(str(ctx.exception), "V12_MISMATCH")


class FailClosed(unittest.TestCase):
    def test_rejects_bad_input(self):
        for args in [(-1, 1, 1, 2, 2), (1, 5, 1, 2, 2), (1, 1, 0, 2, 2), (1, 1, 4, 2, 2), (1, 1, 1, 6, 2),
                     (1, 1, 1, 2, 13), (True, 1, 1, 2, 2)]:
            with self.subTest(args=args), self.assertRaises(h.HjoHold):
                h.fat_node_counts(*args)
            with self.subTest(formula=args), self.assertRaises(h.HjoHold):
                h.hjo_fat_node_formula_counts(*args)

    def test_budget_refuses_instead_of_truncating(self):
        with self.assertRaises(h.HjoHold) as ctx:
            h.fat_node_counts(1, 1, 2, 2, 6, budget=100)
        self.assertEqual(str(ctx.exception), "BRUTE_FORCE_BUDGET_EXCEEDED")


if __name__ == "__main__":
    unittest.main()
