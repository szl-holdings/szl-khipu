#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Exact tests for #Quot_m^R(R^n): submodules of the FREE module R^n, R = F_q[[T^a,T^b]].

The engine is checked against (1) published closed formulas, transcribed below,
(2) a naive enumerator in this file that shares no code with the engine, and
(3) the structure Huang-Jiang prove for every Gorenstein curve germ.
"""
import importlib.util
import itertools
import json
import unittest
from pathlib import Path
from unittest import mock

from szl_khipu import hjo_loom as h

ROOT = Path(__file__).resolve().parents[1]
FREE_CERT = ROOT / "research" / "hjo_loom" / "free_quot_v1.json"
FREE_BUILDER = ROOT / "research" / "hjo_loom" / "build_free_quot.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_free_quot", FREE_BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _series_from_normalized(n_poly, rank, q, m_max):
    """Coefficients of N(t) / (t; q)_rank through t^m_max."""
    out = [0] * (m_max + 1)
    for k, c in enumerate(n_poly[: m_max + 1]):
        out[k] += c
    for j in range(rank):          # divide by (1 - q^j t), one factor at a time
        for m in range(1, m_max + 1):
            out[m] += q ** j * out[m - 1]
    return out


# Huang-Jiang, arXiv:2305.06411v2, Theorem 1.6 (cusp x^2 = y^3), transcribed:
#   NQ_1 = 1 + L t^2;  NQ_2 = 1 + (L^2 + L^3) t^2 + L^4 t^4;
#   NQ_3 = 1 + (L^3 + L^4 + L^5) t^2 + (L^6 + L^7 + L^8) t^4 + L^9 t^6.
def _cusp_theorem_1_6(rank, q):
    if rank == 1:
        return [1, 0, q]
    if rank == 2:
        return [1, 0, q ** 2 + q ** 3, 0, q ** 4]
    if rank == 3:
        return [1, 0, q ** 3 + q ** 4 + q ** 5, 0, q ** 6 + q ** 7 + q ** 8, 0, q ** 9]
    raise AssertionError(rank)


def _naive_count(a, b, rank, q, m, K):
    """#codim-m subspaces of R^rank / T^K O^rank (q prime) stable under T^a, T^b.

    Every subspace is listed once through its row-reduced basis and expanded to
    its full set of vectors; stability is tested by set membership. No linear
    solving, no shared code with the engine.
    """
    semigroup = sorted({i * a + j * b for i in range(K) for j in range(K) if i * a + j * b < K})
    basis = [(s, i) for s in semigroup for i in range(rank)]
    where = {v: p for p, v in enumerate(basis)}
    dim = len(basis)
    images = [[where.get((s + g, i)) for (s, i) in basis] for g in (a, b)]
    r = dim - m
    if r < 0:
        return 0
    total = 0
    for pivots in itertools.combinations(range(dim), r):
        slots = [(row, col) for row, p in enumerate(pivots) for col in range(p + 1, dim) if col not in pivots]
        for values in itertools.product(range(q), repeat=len(slots)):
            rows = [[0] * dim for _ in range(r)]
            for row, p in enumerate(pivots):
                rows[row][p] = 1
            for (row, col), v in zip(slots, values):
                rows[row][col] = v
            span = set()
            for coeffs in itertools.product(range(q), repeat=r):
                span.add(tuple(sum(c * rows[k][x] for k, c in enumerate(coeffs)) % q for x in range(dim)))
            ok = True
            for row in rows:
                for img in images:
                    moved = [0] * dim
                    for x, val in enumerate(row):
                        if val and img[x] is not None:
                            moved[img[x]] = val
                    if tuple(moved) not in span:
                        ok = False
                        break
                if not ok:
                    break
            total += ok
    return total


class PublishedFormulas(unittest.TestCase):
    def test_cusp_rank_one_by_hand(self):
        # Ideals of F_q[[T^2,T^3]]: colength 1 is the maximal ideal; colength m >= 2
        # gives q + 1, the series (1 + q t^2) / (1 - t).
        for q in (2, 3):
            self.assertEqual(h.quot_free_counts(2, 3, 1, q, 5), [1, 1, q + 1, q + 1, q + 1, q + 1])

    def test_cusp_matches_huang_jiang_2305_06411_theorem_1_6(self):
        plan = [(1, 2, 6), (1, 3, 6), (2, 2, 5), (2, 3, 4), (3, 2, 3)]
        for rank, q, mm in plan:
            with self.subTest(rank=rank, q=q):
                expected = _series_from_normalized(_cusp_theorem_1_6(rank, q), rank, q, mm)
                self.assertEqual(h.quot_free_counts(2, 3, rank, q, mm), expected)

    def test_two_strand_formula_reproduces_the_earlier_cusp_theorem(self):
        # Huang-Jiang arXiv:2312.12528 Thm 1.6 at b = 3 must agree with
        # arXiv:2305.06411 Thm 1.6: two papers, one transcription each.
        for rank in (1, 2, 3):
            for q in (2, 3, 5):
                with self.subTest(rank=rank, q=q):
                    self.assertEqual(h.huang_jiang_two_strand_polynomial(3, rank, q),
                                     _cusp_theorem_1_6(rank, q))

    def test_two_strand_rank_one_closed_form(self):
        # b = 2k+1, rank 1: N(t) = sum_{j<=k} q^j t^(2j), by hand from the AG sum.
        for b in (3, 5, 7, 9):
            for q in (2, 3):
                expected = [0] * (b)
                for j in range((b - 1) // 2 + 1):
                    expected[2 * j] = q ** j
                with self.subTest(b=b, q=q):
                    self.assertEqual(h.huang_jiang_two_strand_polynomial(b, 1, q), expected[: b])

    def test_enumeration_matches_two_strand_theorem(self):
        plan = [(5, 1, 2, 7), (5, 1, 3, 6), (5, 2, 2, 4), (7, 1, 2, 7), (7, 2, 2, 3), (9, 1, 2, 6)]
        for b, rank, q, mm in plan:
            with self.subTest(b=b, rank=rank, q=q):
                self.assertEqual(h.quot_free_counts(2, b, rank, q, mm),
                                 h.huang_jiang_two_strand_counts(b, rank, q, mm))


class IndependentChecks(unittest.TestCase):
    def test_matches_naive_enumeration(self):
        plan = [(2, 3, 1, 2, 4), (2, 3, 1, 3, 3), (2, 3, 2, 2, 2), (3, 4, 1, 2, 3),
                (2, 5, 1, 2, 3), (3, 5, 1, 2, 2), (3, 4, 2, 2, 1)]
        for a, b, rank, q, mm in plan:
            for m in range(mm + 1):
                K = h.quot_free_cutoff(a, b, rank, m)
                with self.subTest(a=a, b=b, rank=rank, q=q, m=m):
                    self.assertEqual(h.quot_free_counts(a, b, rank, q, m)[m],
                                     _naive_count(a, b, rank, q, m, K + 1))

    def test_count_does_not_depend_on_the_cutoff(self):
        # If the containment bound were too small, a larger ambient space would
        # find more submodules. It finds exactly the same number.
        field = h.galois_field(2)
        for a, b, rank, mm in [(2, 3, 1, 5), (2, 3, 2, 3), (3, 4, 1, 4), (2, 5, 2, 2), (3, 5, 1, 3)]:
            for m in range(mm + 1):
                K = h.quot_free_cutoff(a, b, rank, m)
                counts = {extra: h._free_count(a, b, rank, field, m, K + extra, [0], 10 ** 7)
                          for extra in (0, 1, 3)}
                with self.subTest(a=a, b=b, rank=rank, m=m):
                    self.assertEqual(len(set(counts.values())), 1, counts)

    def test_cutoff_values(self):
        # m-fold sums of nonzero elements of <2,3> are every integer >= 2m, so the
        # m-th power bound is 2m (c = 2 at m = 0); from m = 4 on, c + n*delta + m
        # = m + 3 is the smaller one.
        self.assertEqual([h.quot_free_cutoff(2, 3, 1, m) for m in range(5)], [2, 2, 4, 6, 7])
        # Never above either proved bound.
        for a, b in [(2, 3), (3, 4), (2, 5), (3, 5), (4, 5)]:
            delta = (a - 1) * (b - 1) // 2
            for rank in (1, 2, 3):
                for m in range(7):
                    K = h.quot_free_cutoff(a, b, rank, m)
                    self.assertLessEqual(K, a * m + 2 * delta)
                    self.assertLessEqual(K, 2 * delta + rank * delta + m)
                    self.assertGreaterEqual(K, 2 * delta)

    def test_rank_one_free_and_normalization_differ(self):
        # Ideals of R are not R-submodules of F_q[[T]]: colength 1 already differs.
        self.assertEqual(h.quot_free_counts(2, 3, 1, 2, 1), [1, 1])
        self.assertEqual(h.quot_bruteforce_counts(2, 3, 1, 2, 1), [1, 3])


class GorensteinStructure(unittest.TestCase):
    """Huang-Jiang arXiv:2312.12528: Thm 1.2 ((t;q)_n Z is a polynomial) and
    Thm 1.5 (N(t) = q^(n^2 delta) t^(2 n delta) N(q^-n t^-1) on F_q-points)."""

    def test_normalized_coefficients(self):
        counts = h.quot_free_counts(2, 3, 2, 2, 5)
        self.assertEqual(h.normalized_quot_coefficients(counts, 2, 2), [1, 0, 12, 0, 16, 0])

    def test_reflection_holds_beyond_the_two_strand_family(self):
        for a, b, rank, q, mm in [(3, 4, 1, 2, 7), (3, 4, 1, 3, 7), (3, 5, 1, 2, 9), (4, 5, 1, 2, 7)]:
            report = h.reflection_report(a, b, rank, q, h.quot_free_counts(a, b, rank, q, mm, budget=4_000_000))
            with self.subTest(a=a, b=b, rank=rank, q=q):
                self.assertTrue(report["holds"], report)
                self.assertGreater(report["nontrivial_pairs"], 0)

    def test_reflection_report_catches_a_wrong_count(self):
        counts = h.quot_free_counts(3, 4, 1, 2, 7)
        bad = list(counts)
        bad[5] += 1
        self.assertFalse(h.reflection_report(3, 4, 1, 2, bad)["holds"])

    def test_reflection_report_marks_short_series(self):
        report = h.reflection_report(3, 4, 2, 2, h.quot_free_counts(3, 4, 2, 2, 2))
        self.assertEqual(report["nontrivial_pairs"], 0)
        self.assertEqual(report["status"], "TOO_SHORT_TO_TEST")


class Census(unittest.TestCase):
    def test_census_matches_counts_and_records_work(self):
        run = h.quot_free_census(3, 4, 2, 2, 4, budget=10 ** 6)
        self.assertEqual(run["counts"], [1, 3, 19, 99, 371])
        self.assertEqual(run["counts"], h.quot_free_counts(3, 4, 2, 2, 4))
        self.assertEqual(run["cumulative_work"], [13, 89, 275, 9798, 160363])
        self.assertEqual((run["stop"], run["work_steps"]), ("COLENGTH_CEILING", 160363))

    def test_census_discards_the_colength_that_passes_the_cap(self):
        run = h.quot_free_census(3, 4, 2, 2, 8, budget=200_000)
        self.assertEqual(run["counts"], [1, 3, 19, 99, 371])
        self.assertEqual(run["stop"], "WORK_CAP")

    def test_census_rejects_bad_budget(self):
        for budget in (0, -1, 1.5, True):
            with self.subTest(budget=budget), self.assertRaises(h.HjoHold):
                h.quot_free_census(2, 3, 1, 2, 3, budget=budget)


class SealedCensus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert = json.loads(FREE_CERT.read_text())
        cls.builder = _load_builder()
        cls.rows = cls.cert["V9"] + cls.cert["V10"]

    def test_seal_schema_and_labels(self):
        body = {k: v for k, v in self.cert.items() if k != "sha256"}
        self.assertEqual(h.seal(body)["sha256"], self.cert["sha256"])
        self.assertEqual(self.cert["schema"], self.builder.SCHEMA)
        self.assertIs(self.cert["finite_check_only"], True)
        for key in ("new_theorem_proved", "polynomial_in_q_claimed", "independent_replication",
                    "signature_verified"):
            self.assertIs(self.cert[key], False)

    def test_rows_follow_the_plan(self):
        got = sorted((*r["pair"], r["rank"], r["field"], r["colength_ceiling"]) for r in self.rows)
        self.assertEqual(got, sorted(self.builder.PLAN))
        self.assertTrue(all(r["pair"][0] == 2 for r in self.cert["V9"]))
        self.assertTrue(all(r["pair"][0] > 2 for r in self.cert["V10"]))

    def test_rows_are_internally_consistent(self):
        for r in self.rows:
            a, b = r["pair"]
            with self.subTest(row=(a, b, r["rank"], r["field"])):
                self.assertEqual(len(r["counts"]), r["colength_ceiling"] + 1)
                self.assertEqual(r["normalized"], h.normalized_quot_coefficients(r["counts"], r["rank"], r["field"]))
                self.assertEqual(r["reflection"]["status"],
                                 h.reflection_report(a, b, r["rank"], r["field"], r["counts"])["status"])
                self.assertNotEqual(r["reflection"]["status"], "FAILS")
        for r in self.cert["V9"]:
            self.assertEqual(r["theorem_counts"],
                             h.huang_jiang_two_strand_counts(r["pair"][1], r["rank"], r["field"], r["colength_ceiling"]))
            self.assertTrue(all(r["agree"]))

    def test_headline_rank_two_row(self):
        row = next(r for r in self.cert["V10"] if r["pair"] == [3, 4] and r["rank"] == 2 and r["field"] == 2)
        self.assertEqual(row["counts"], [1, 3, 19, 99, 371, 1107, 3795, 9939, 24019])
        self.assertEqual((row["reflection"]["status"], row["reflection"]["nontrivial_pairs"]), ("HOLDS", 2))
        self.assertEqual(row["implied_polynomial"]["coefficients"],
                         [1, 0, 12, 48, 112, 192, 1216, 768, 1792, 3072, 3072, 0, 4096])
        self.assertEqual(row["implied_polynomial"]["measured_through_degree"], 8)

    def test_cheap_rows_replay_from_scratch(self):
        cheap = [r for r in self.rows if r["rank"] == 1 and r["field"] <= 3][:8]
        for r in cheap:
            with self.subTest(row=r["pair"]):
                self.assertEqual(self.builder.run_row((*r["pair"], r["rank"], r["field"], r["colength_ceiling"])), r)

    def test_builder_guards_fail_closed(self):
        b = self.builder
        with mock.patch.object(b, "PLAN", [(3, 4, 2, 2, 8)]), mock.patch.object(b, "WORK_CAP", 1000):
            with self.assertRaises(b.h.HjoHold) as ctx:
                b.build()
            self.assertEqual(str(ctx.exception), "PLAN_ROW_HIT_WORK_CAP")
        with mock.patch.object(b, "PLAN", [(2, 3, 1, 2, 4)]), \
                mock.patch.object(b.h, "huang_jiang_two_strand_counts", lambda *args: [1, 1, 3, 3, 4]):
            with self.assertRaises(b.h.HjoHold) as ctx:
                b.build()
            self.assertEqual(str(ctx.exception), "V9_MISMATCH")


class FailClosed(unittest.TestCase):
    def test_rejects_bad_input(self):
        for args in [(2, 4, 1, 2, 2), (2, 3, 0, 2, 2), (2, 3, 4, 2, 2), (2, 3, 1, 6, 2), (2, 3, 1, 2, 13)]:
            with self.subTest(args=args), self.assertRaises(h.HjoHold):
                h.quot_free_counts(*args)
        for args in [(4, 1, 2), (1, 1, 2), (5, 0, 2), (5, 1, 6)]:
            with self.subTest(args=args), self.assertRaises(h.HjoHold):
                h.huang_jiang_two_strand_polynomial(*args)

    def test_operator_that_does_not_raise_is_refused(self):
        field = h.galois_field(2)
        for maps in [((1, 0, -1),), ((1, 2, 3),), ((1, 2),)]:
            with self.subTest(maps=maps), self.assertRaises(h.HjoHold):
                h._stable_subspace_count(3, maps, field, 1, [0], 100)

    def test_budget_refuses_instead_of_truncating(self):
        with self.assertRaises(h.HjoHold) as ctx:
            h.quot_free_counts(3, 4, 2, 2, 4, budget=500)
        self.assertEqual(str(ctx.exception), "BRUTE_FORCE_BUDGET_EXCEEDED")


if __name__ == "__main__":
    unittest.main()
