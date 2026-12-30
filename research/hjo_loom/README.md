<!-- SPDX-License-Identifier: Apache-2.0
(c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173 -->

# HJO Loom — exact finite replays of the X^a = Y^b Rogers–Ramanujan theorems

Status: **MEASURED finite checks of published theorems.** Nothing here proves a new theorem,
replays the Lean certificate, or says anything about historical Andean knowledge.

A one-page account of the method, including how to rerun it, is in [METHOD.md](METHOD.md).

## What is checked, and by which independent route

Definitions are transcribed from Huang–Lau–Ono, *Rogers–Ramanujan identities from the geometry
of X^a = Y^b*, [arXiv:2609.20567v2](https://arxiv.org/abs/2609.20567) (eqs. 1.4–1.17), and
Huang–Jiang–Oblomkov, *Quot scheme of points on torus knot singularities*,
[arXiv:2608.16086v1](https://arxiv.org/abs/2608.16086). All arithmetic is exact (Python `int` /
`Fraction`), standard library only (`szl_khipu/hjo_loom.py`).

| Id | Statement | Independent route used here |
| --- | --- | --- |
| V1 | Z<sub>a,b</sub>(q) = P<sub>a,b</sub>(q) (HLO Cor 1.2; HJO Conj 1.7) | Sum over the order-preserving cone of the gap poset vs. the ρ-product, coefficientwise |
| V2 | F<sub>N</sub>(q) = (q;q)<sub>N</sub> C<sub>c,≤N</sub>(q) (HLO Thm 1.1) | Cylindric partitions counted **directly** (see below), not via the paper's q-difference equation |
| V3 | Published values: F<sub>1</sub>, F<sub>2</sub> for (4,5) (§10), F<sub>2</sub> for (2,3) (§1.2), profiles | Reproduced from the definitions |
| V4 | #order filters = rational Catalan; F<sub>N</sub>(1) = Cat(a,b)<sup>N</sup> | Direct enumeration |
| V5 | #Quot<sub>m</sub><sup>R</sup>(F<sub>q</sub>[[T]]<sup>N</sup>) = coefficient of the HJO Thm 1.2 motive at L = q | **Brute-force enumeration of submodules over F<sub>2</sub>, F<sub>3</sub>** |
| V6 | Groupoid volume of commuting nilpotent pairs with A<sup>a</sup> = B<sup>b</sup> (HJO Thm 1.4) | Orbit–stabilizer enumeration; partial sums only — **consistency, not verification** |
| V7 | V5 over GF(4), GF(5), GF(7), GF(8), GF(9) as well as F<sub>2</sub>, F<sub>3</sub> | The V5 enumeration at five more values of q (v2 certificate); it does not test the GF(p<sup>k</sup>) tables (see V7 below) |
| V8 | Each colength count is a polynomial in q (HJO Thm 1.2) | Exact interpolation of the formula at integer L; the brute-force counts, interpolated separately, give its coefficients once its degree is known |
| V9 | #Quot<sub>m</sub><sup>R</sup>(R<sup>N</sup>) for R = F<sub>q</sub>[[T<sup>2</sup>,T<sup>b</sup>]], b odd, = Huang–Jiang [arXiv:2312.12528](https://arxiv.org/abs/2312.12528) Thm 1.6 at L = q | **Brute-force enumeration of submodules of the free module R<sup>N</sup>**, against the AG<sub>N</sub> sum expanded by separate code |
| V10 | For a ≥ 3, where we know of no published closed formula, the R<sup>N</sup> counts satisfy Huang–Jiang Thm 1.2 (rationality) and Thm 1.5 (reflection principle) | The same enumeration; every relation the counts reach is tested, none assumed |
| V11 | The R<sup>N</sup> counts satisfy HJO Thm 1.3, an exact identity at t = q<sup>−N</sup> | Exact rational arithmetic against N<sub>a,b;N</sub>(1/q, 1), the V5 polynomial. With Thm 1.5, it fixes the middle coefficient from the counts below it |
| V12 | Submodules of F<sub>q</sub>[[x,y]]<sup>r</sup> containing x<sup>u</sup>y<sup>v</sup>F, the free module over the fat node: Huang–Jiang–Oblomkov [arXiv:2610.34676](https://arxiv.org/abs/2610.34676) Theorem A(a) (r = 1) and Theorem 11.1 (r ≥ 2, proof deferred to part II) | **Brute-force enumeration** of the same kind, against the formulas expanded by separate code |
| V13 | Where R<sup>N</sup> first differs from the fat line y<sup>a</sup> = 0: equal through colength b, short by q<sup>b+1−⌈(b+1)/a⌉+(N−1)b</sup>[N]<sub>q</sub> at colength b + 1 | **Proved here by hand** ([METHOD.md](METHOD.md#addendum-v5-2026-12-28-where-rn-leaves-the-fat-line) v5), then checked against every sealed series it applies to |
| V14 | The fat line y<sup>v</sup> = 0 in every rank r: ∑ Z<sub>n</sub>t<sup>n</sup> = ∏<sub>i&lt;v</sub>∏<sub>k&lt;r</sub> 1/(1 − q<sup>ri+k</sup>t<sup>i+1</sup>), the u = 0 case of arXiv:2610.34676 Theorem 11.1. With V13 and the published theorems it gives all of N(t) for R<sup>N</sup> whenever Nδ ≤ b + 2, including (3,4) at N = 2 | **Proved here by hand** ([METHOD.md](METHOD.md#addendum-v6-2026-12-28-the-fat-line-in-every-rank) v6). Checked submodule by submodule in six cases, and symbolically against the published theorems in 50 cases |

### Three implementation facts that make this exact and fast

1. **Level-vector bijection (V2).** For a cylindric partition with profile c and entries ≤ N, put
   m<sub>i</sub>(v) = #{j : λ<sup>(i)</sup><sub>j</sub> ≥ v}. Then
   λ<sup>(i)</sup><sub>j</sub> ≥ λ<sup>(i+1)</sup><sub>j+c<sub>i</sub></sub> for all j iff
   m<sub>i+1</sub>(v) ≤ m<sub>i</sub>(v) + c<sub>i</sub> for all v, and rows are partitions iff
   m(1) ≥ m(2) ≥ … componentwise. So C<sub>c,≤N</sub> is a weighted count of descending chains of N
   lattice points in a cyclic polyhedron — enumerated directly.
2. **Monotone pruning (V1), published guarantee plus runtime checks.** Write
   C(F,G) = Σ<sub>i∈F,j∈G</sub> K(j−i), the implementation's `bform`.
   Each cone vector is a sum of indicators of descending nonempty order filters, and
   Q(n + 1<sub>G</sub>) − Q(n) = C(G,G) + Σ<sub>v</sub> [C(F<sub>v</sub>,G) + C(G,F<sub>v</sub>)].
   These inequalities are **established mathematics, not a new conjecture or discovery here**:
   Huang, *A quadratic form generalization of rational dinv*,
   [arXiv:2604.13238](https://arxiv.org/abs/2604.13238), Theorem 1.2 identifies the
   symmetric form on any two filters with a cross-dinv count, so the cross terms are
   nonnegative for **all** filter pairs, not just nested ones. Its D = E case is the
   Theorem 1.1 identity C(G,G) = Q(1<sub>G</sub>) = dinv(G), which is at least 1 for a
   nonempty filter. These statements are as formalized in
   [AxiomMath/quadratic-dinv](https://github.com/AxiomMath/quadratic-dinv)
   (`RationalDinv.bilinForm_eq_crossDinv`, statement marked author-verified) and
   [AxiomMath/HJO](https://github.com/AxiomMath/HJO) (`one_le_q_indicator`); both were read
   here, not replayed, and the theorem numbering is the author's. Our earlier framing of this precondition as
   possibly open was wrong, corrected by the author (personal communication, 2026-11-18).
   The paper's symmetric form is
   B(F,G) = [C(F,G) + C(G,F)] / 2, so the implementation's cross term is 2B(F,G).
   Thus Q increases strictly along chains and pruning at Q > D is exact.
   The engine retains its per-pair checks and fails closed with
   `MONOTONE_PRUNING_PRECONDITION_FAILED`; those checks protect the implementation,
   not establish the theorem. Tests compare pruned and unpruned enumeration.
   Theorem 1.3 also gives the cone bound ||n||∞ ≤ √(D|G|) when Q(n) ≤ D; the symmetrised
   form of Q is *not* positive definite for a ≥ 4, and ambient-space positive definiteness
   is not needed.
3. **Linear echelon enumeration (V5).** Every R-submodule of colength m contains
   T<sup>m+c</sup>F<sub>q</sub>[[T]]<sup>N</sup> (c = conductor), so it is a subspace of
   (F<sub>q</sub>[T]/T<sup>m+c</sup>)<sup>N</sup>. Building its reduced echelon basis from the
   highest position down, T<sup>a</sup>- and T<sup>b</sup>-stability of each new basis vector is a
   *linear* condition on its free coordinates given the higher part, so every submodule is
   produced exactly once by Gaussian elimination. No formula from the papers is used. Work is
   capped; a capped run reports `NOT_RUN_BUDGET`, never a match.

## Sealed certificate

`hjo_certificate_v1.json` (sha256 `9849e9b1cefdcb0ad67544cf0895f14e37cc62c93c089051b6541a76d0e7a4e7`,
domain-separated SHA-256 seal; unsigned) records, for all 17 coprime pairs with a + b ≤ 13:
V1 through q<sup>40</sup>; 43 V2/V4 rows (ranks 1–3 where δ ≤ 6, else 1–2), each checked through
deg F<sub>N</sub> + 4; V3; and the V5 census below. Build time on this container: 104 s.

```
python research/hjo_loom/build_certificate.py --check research/hjo_loom/hjo_certificate_v1.json
```

Standard library only: the builder loads `szl_khipu/hjo_loom.py` by file path.

### V5 census — brute-force submodule counts, all equal to HJO Thm 1.2 at L = q

| (a,b) | N | q | colength 0, 1, 2, … |
| --- | --- | --- | --- |
| (2,3) | 1 | 2 | 1, 3, 3, 3, 3, 3, 3 |
| (2,3) | 2 | 2 | 1, 15, 59, 147, 323 |
| (2,3) | 2 | 3 | 1, 40, 238, 832 |
| (2,5) | 2 | 3 | 1, 40, 1210, 7636 |
| (3,4) | 2 | 2 | 1, 63, 747, 3843 |
| (3,4) | 2 | 3 | 1, 364, 11983, 102244 |
| (3,5) | 2 | 2 | 1, 63, 1131, 9603 |
| (4,5) | 1 | 2 | 1, 15, 43, 99, 147 |
| (4,5) | 1 | 3 | 1, 40, 157, 508 |
| (5,6) | 1 | 2 | 1, 31, 171, 515 |

(Full table, 24 rows, in the certificate.) HJO prove Thm 1.2 for every coprime pair; these
rows are an independent finite-field replay of it, and the rank-2 rows exercise its high-rank
regime. Separately, the V1 rows with a ≥ 4 are the product identities first settled by HLO
(cases a ≤ 3 were known earlier).

## Sealed certificate v2 — V7 census over every prime power q ≤ 9, V8 counts as polynomials in q

Status: **MEASURED finite checks, run on 2026-11-19**; evidence, not proof. HJO Thm 1.2
already covers every finite field, nothing here is a new theorem, and the brute force and the
formula are two routes in one codebase, not independent replication.

`hjo_certificate_v2.json` (schema `szl.khipu.hjo-certificate/v2`, seal
`bd7b4197b81939c4d6aca29f919c01f5f8dc2d72756623ea75a005cf34c8bc2b`, domain-separated
SHA-256; unsigned) extends the V5 census to
GF(4), GF(5), GF(7), GF(8) and GF(9), with GF(4) = F<sub>2</sub>[x]/(x<sup>2</sup>+x+1),
GF(8) = F<sub>2</sub>[x]/(x<sup>3</sup>+x+1) and GF(9) = F<sub>3</sub>[x]/(x<sup>2</sup>+1).
Method, caps and wall time: [METHOD.md](METHOD.md#addendum-v2-2026-11-19-every-prime-power-q--9-and-the-counts-as-polynomials-in-q).

```
python research/hjo_loom/build_certificate.py --v2 --jobs 4 --check research/hjo_loom/hjo_certificate_v2.json
```

### V7 — colengths whose brute-force count equals HJO Thm 1.2 at L = q

Each of the 112 series runs colength 0, 1, 2, … under a cap of 3,000,000 recursion steps for
the whole series, up to colength 8. A range ending below 8 means the next colength was
abandoned at the cap; no partial count is recorded. Every listed colength agrees with the
formula. Of the 643 colength counts compared, 112 are colength 0, where both sides are 1 by
construction, so 531 are non-trivial; (4,5) with N = 2 compares nothing else at q = 5, 7, 8
and 9.

| (a,b) | N | q = 2 | q = 3 | q = 4 | q = 5 | q = 7 | q = 8 | q = 9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| (2,3) | 1 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 |
| (2,3) | 2 | 0–8 | 0–7 | 0–6 | 0–5 | 0–4 | 0–3 | 0–3 |
| (2,5) | 1 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 |
| (2,5) | 2 | 0–8 | 0–5 | 0–3 | 0–3 | 0–2 | 0–2 | 0–1 |
| (3,4) | 1 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 |
| (3,4) | 2 | 0–5 | 0–3 | 0–2 | 0–1 | 0–1 | 0–1 | 0–1 |
| (3,5) | 1 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 |
| (3,5) | 2 | 0–4 | 0–2 | 0–1 | 0–1 | 0–1 | 0–1 | 0–1 |
| (2,7) | 1 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 | 0–8 |
| (2,7) | 2 | 0–6 | 0–3 | 0–2 | 0–2 | 0–2 | 0–1 | 0–1 |
| (4,5) | 1 | 0–8 | 0–8 | 0–8 | 0–7 | 0–4 | 0–4 | 0–3 |
| (4,5) | 2 | 0–2 | 0–1 | 0–1 | 0–0 | 0–0 | 0–0 | 0–0 |
| (3,7) | 1 | 0–8 | 0–8 | 0–8 | 0–8 | 0–5 | 0–4 | 0–4 |
| (3,7) | 2 | 0–3 | 0–1 | 0–1 | 0–1 | 0–1 | 0–1 | 0–1 |
| (4,7) | 1 | 0–8 | 0–7 | 0–4 | 0–3 | 0–2 | 0–2 | 0–2 |
| (5,6) | 1 | 0–8 | 0–5 | 0–3 | 0–2 | 0–1 | 0–1 | 0–1 |

For example, over GF(9) the rank-2 series of (2,3) has 820, 14,752 and 140,140 submodules of
colength 1 to 3, and over GF(8) the rank-1 series of (4,5) has 585, 5,257, 42,633 and 79,497
of colength 1 to 4.

**What V7 does not test.** On the cases tried, the counts do not depend on whether the tables
form a field. Over Z/6, which has zero divisors, the same recursion returns the Thm 1.2
polynomial evaluated at 6 (1, 259, 3103 for (2,3) with N = 2 at colengths 0–2), and with a
GF(4) product in which x·x = x, which is not associative, it returns the q = 4 counts of (3,4)
with N = 1 in the same number of steps. So V7 at q = 4, 8 and 9 checks the enumeration against
the formula at more values of q, but its agreement there is not evidence that the
GF(p<sup>k</sup>) tables are right; that rests on the unit tests of the tables and of the
linear solver. Both runs are kept in `tests/test_hjo_loom.py` as negative controls.

### V8 — the counts as polynomials in q, and how far the brute-force points fix them

The formula's colength-m count is interpolated exactly at integer L = 2, 3, … (with at least
three points beyond the degree bound N²δ + (N−1)m). Separately, the brute-force counts at the
prime powers that reached colength m are interpolated on their own. **RECOVERED**: at least
degree + 1 brute-force points, the degree being that of the formula's polynomial, and their
interpolant equals that polynomial coefficient by coefficient. **UNDERDETERMINED**: fewer
points than degree + 1. Of 124 rows, 75 are RECOVERED (16 of them the constant 1 at colength
0, so 59 beyond colength 0) and 49 UNDERDETERMINED.

Given V7, a RECOVERED row is what uniqueness of interpolation predicts, and it shows that,
given the degree of the formula's polynomial, the brute-force points determine its
coefficients. It does not show that the enumeration fixes the polynomial by itself. Given only
the bound N²δ + (N−1)m, which comes from the form of Thm 1.2, the points fix the polynomial
when there are at least bound + 1 of them: 57 of the 75 RECOVERED rows (49 beyond colength 0).
The other 18 (10 beyond colength 0) are marked †: for each, the formula's polynomial plus the
product of (q − q<sub>i</sub>) over its brute-force fields q<sub>i</sub> stays within the bound
and takes the same values at those fields.

| (a,b) | N | RECOVERED: colength (degree); † fewer points than the bound + 1 | UNDERDETERMINED: colength (degree; brute-force points) |
| --- | --- | --- | --- |
| (2,3) | 1 | 0 (0), 1 (1), 2 (1), 3 (1), 4 (1), 5 (1), 6 (1), 7 (1), 8 (1) | — |
| (2,3) | 2 | 0 (0), 1 (3), 2 (4), 3 (5)† | 4 (6; 5), 5 (7; 4), 6 (8; 3), 7 (9; 2), 8 (10; 1) |
| (2,5) | 1 | 0 (0), 1 (1), 2 (2), 3 (2), 4 (2), 5 (2), 6 (2), 7 (2), 8 (2) | — |
| (2,5) | 2 | 0 (0)†, 1 (3)† | 2 (6; 6), 3 (7; 4), 4 (8; 2), 5 (9; 2), 6 (10; 1), 7 (11; 1), 8 (12; 1) |
| (3,4) | 1 | 0 (0), 1 (2), 2 (2), 3 (3), 4 (3), 5 (3), 6 (3), 7 (3), 8 (3) | — |
| (3,4) | 2 | 0 (0)†, 1 (5)† | 2 (8; 3), 3 (9; 2), 4 (11; 1), 5 (12; 1) |
| (3,5) | 1 | 0 (0), 1 (2), 2 (3), 3 (3), 4 (4), 5 (4), 6 (4), 7 (4), 8 (4) | — |
| (3,5) | 2 | 0 (0)†, 1 (5)† | 2 (8; 2), 3 (11; 1), 4 (12; 1) |
| (2,7) | 1 | 0 (0), 1 (1), 2 (2), 3 (3), 4 (3), 5 (3), 6 (3), 7 (3), 8 (3) | — |
| (2,7) | 2 | 0 (0)†, 1 (3)† | 2 (6; 5), 3 (9; 2), 4 (10; 1), 5 (11; 1), 6 (12; 1) |
| (4,5) | 1 | 0 (0), 1 (3), 2 (4), 3 (5), 4 (5)† | 5 (5; 4), 6 (6; 4), 7 (6; 4), 8 (6; 3) |
| (4,5) | 2 | 0 (0)† | 1 (7; 3), 2 (12; 1) |
| (3,7) | 1 | 0 (0), 1 (2), 2 (4), 3 (4), 4 (5) | 5 (5; 5), 6 (6; 4), 7 (6; 4), 8 (6; 4) |
| (3,7) | 2 | 0 (0)†, 1 (5)† | 2 (10; 1), 3 (13; 1) |
| (4,7) | 1 | 0 (0)†, 1 (3)†, 2 (5)† | 3 (6; 4), 4 (7; 3), 5 (7; 2), 6 (8; 2), 7 (8; 2), 8 (8; 1) |
| (5,6) | 1 | 0 (0)†, 1 (4)† | 2 (6; 4), 3 (7; 3), 4 (8; 2), 5 (8; 2), 6 (9; 1), 7 (9; 1), 8 (9; 1) |

Recovered polynomials of degree 4 or more, coefficients from the certificate (extra checks
count the points beyond the formula's degree + 1; † as above):

| (a,b) | N | colength | count as a polynomial in q | brute-force points | extra checks |
| --- | --- | --- | --- | --- | --- |
| (2,3) | 2 | 2 | 1 + q + 2q<sup>2</sup> + 2q<sup>3</sup> + 2q<sup>4</sup> | 7 | 2 |
| (2,3) | 2 | 3† | 1 + q + 2q<sup>2</sup> + 3q<sup>3</sup> + 3q<sup>4</sup> + 2q<sup>5</sup> | 7 | 1 |
| (3,4) | 2 | 1† | 1 + q + q<sup>2</sup> + q<sup>3</sup> + q<sup>4</sup> + q<sup>5</sup> | 7 | 1 |
| (3,5) | 1 | 4 to 8, each | 1 + q + 2q<sup>2</sup> + 2q<sup>3</sup> + q<sup>4</sup> | 7 | 2 |
| (3,5) | 2 | 1† | 1 + q + q<sup>2</sup> + q<sup>3</sup> + q<sup>4</sup> + q<sup>5</sup> | 7 | 1 |
| (4,5) | 1 | 2 | 1 + q + 2q<sup>2</sup> + 2q<sup>3</sup> + q<sup>4</sup> | 7 | 2 |
| (4,5) | 1 | 3 | 1 + q + 2q<sup>2</sup> + 3q<sup>3</sup> + 2q<sup>4</sup> + q<sup>5</sup> | 7 | 1 |
| (4,5) | 1 | 4† | 1 + q + 2q<sup>2</sup> + 3q<sup>3</sup> + 3q<sup>4</sup> + 2q<sup>5</sup> | 6 | 0 |
| (3,7) | 1 | 2 | 1 + q + 2q<sup>2</sup> + q<sup>3</sup> + q<sup>4</sup> | 7 | 2 |
| (3,7) | 1 | 3 | 1 + q + 2q<sup>2</sup> + 2q<sup>3</sup> + 2q<sup>4</sup> | 7 | 2 |
| (3,7) | 1 | 4 | 1 + q + 2q<sup>2</sup> + 2q<sup>3</sup> + 3q<sup>4</sup> + q<sup>5</sup> | 7 | 1 |
| (3,7) | 2 | 1† | 1 + q + q<sup>2</sup> + q<sup>3</sup> + q<sup>4</sup> + q<sup>5</sup> | 7 | 1 |
| (4,7) | 1 | 2† | 1 + q + 2q<sup>2</sup> + 2q<sup>3</sup> + 2q<sup>4</sup> + q<sup>5</sup> | 7 | 1 |
| (5,6) | 1 | 1† | 1 + q + q<sup>2</sup> + q<sup>3</sup> + q<sup>4</sup> | 7 | 2 |

A row with 0 extra checks, such as (4,5) with N = 1 at colength 4, has exactly degree + 1
brute-force points: given the formula's degree the polynomial is determined, but no spare
point tests it, and its 6 points are one short of the bound 6 + 1.

## Free modules R<sup>N</sup> — V9, V10 and V11 ([`free_quot_v1.json`](free_quot_v1.json), 2026-12-28)

V1–V8 count R-submodules of F<sub>q</sub>[[T]]<sup>N</sup>, the free module over the
normalization. Submodules of the free module R<sup>N</sup> itself are the harder case.
Huang–Jiang, *Motivic Coh and Quot zeta functions of singular curves*,
[arXiv:2312.12528v3](https://arxiv.org/abs/2312.12528), prove two things. First, for every
Gorenstein germ, N(t) = (t; q)<sub>N</sub> Z(t) is a polynomial (Thm 1.2). Second, it satisfies
N(t) = q<sup>N²δ</sup> t<sup>2Nδ</sup> N(1/(q<sup>N</sup> t)) on F<sub>q</sub>-points (Thm 1.5).
They give a closed formula only for y² = x<sup>2k+1</sup> (Thm 1.6, proved as Thm 10.1).
Huang–Jiang–Oblomkov ([arXiv:2608.16086](https://arxiv.org/abs/2608.16086), §1) write that, apart
from a = 2, they do not know whether these counts are polynomial in q. Their Thm 1.3 does give
one exact identity for every (a, b): Z(q<sup>−N</sup>) = N<sub>a,b;N</sub>(1/q, 1) / ∏<sub>j≤N</sub> (1 − q<sup>−j</sup>), with
N<sub>a,b;N</sub> the polynomial of V5. The
counts here come from the V5 enumeration, run on R<sup>N</sup>; the reduction is in
[METHOD.md](METHOD.md#addendum-v3-2026-12-28-submodules-of-the-free-module-rn).

| Part | Series | Result |
| --- | --- | --- |
| V9: (2,3) for N ≤ 3, (2,5) for N ≤ 2, (2,7) and (2,9) for N = 1; q up to 9 | 24 | Every one of the counts equals Thm 1.6 at L = q. Where the counts reach degree 2Nδ, the whole normalized polynomial equals the theorem's |
| V10: (3,4), (3,5), (4,5), (3,7), (4,7), (5,6) | 19 | 17 pass every reflection relation they reach: 62 nontrivial pairs in all, plus vanishing above degree 2Nδ where reached. 2 are too short to test and are data only |
| V11: every V9 and V10 series that reaches colength Nδ (`tests/test_hjo_free_quot.py`) | 41 | All 41 satisfy Thm 1.3 exactly |

**Rank 2 at (3,4), over F<sub>2</sub>.** This is the first case past the two-strand family. The
counts for colength 0–8 are 1, 3, 19, 99, 371, 1107, 3795, 9939, 24019. The normalized
coefficients N<sub>0</sub>–N<sub>8</sub> are 1, 0, 12, 48, 112, 192, 1216, 768, 1792. The reflection
principle predicts N<sub>7</sub> = 2²·N<sub>5</sub> = 768 and N<sub>8</sub> = 2⁴·N<sub>4</sub> = 1792, and the
enumeration gives exactly these. Thm 1.5 then fixes the rest:
N<sub>9</sub> = 3072, N<sub>10</sub> = 3072, N<sub>11</sub> = 0, N<sub>12</sub> = 4096. These four are labelled
`IMPLIED_BY_THM_1_2_AND_1_5` and were not enumerated. Thm 1.3 holds for the result:
N(1/4) = 14381/4096 = N<sub>3,4;2</sub>(1/2, 1).

**A result, found from a fit.** At (3,4) rank 2, the measured N<sub>2</sub>–N<sub>5</sub> are 12, 48,
112, 192 over F<sub>2</sub> and 36, 324, 1053, 2916 over F<sub>3</sub>. Both rows equal q²+q³, q⁴+q⁵,
q⁴+q⁵+q⁶, q⁶+q⁷. The fit then passed an out-of-sample test over F<sub>4</sub>, MEASURED once on
2026-12-28, outside the sealed file and outside CI. It predicted a colength-5 count of 82405,
and the enumeration gave 1, 5, 101, 1765, 13797, 82405 for colengths 0–5 (995,954,605 steps,
2157.9 s).

V13 and V14 (below) prove the fit for every q. Through colength 4 these counts equal those of
the fat line y³ = 0, and at colength 5 the fat line has exactly q⁷+q⁸ more (V13). The fat
line's own series is (t; q)<sub>2</sub> Z = 1/((1 − q²t²)(1 − q³t²)(1 − q⁴t³)(1 − q⁵t³)) (V14), so its
N<sub>0</sub>–N<sub>5</sub> are 1, 0, q²+q³, q⁴+q⁵, q⁴+q⁵+q⁶, q⁶+2q⁷+q⁸. Subtracting the gap gives
N<sub>5</sub> = q⁶+q⁷ for R<sup>2</sup>. HJO Thm 1.3 then fixes N<sub>6</sub> = q⁶+q⁷+2q⁸+q⁹, as a polynomial,
and Huang–Jiang Thm 1.5 fixes N<sub>7</sub>–N<sub>12</sub>. So the (3,4) rank-2 counts are polynomial in q:

N(t) = 1 + (q²+q³)t² + (q⁴+q⁵)t³ + (q⁴+q⁵+q⁶)t⁴ + (q⁶+q⁷)t⁵ + (q⁶+q⁷+2q⁸+q⁹)t⁶ + (q⁸+q⁹)t⁷
+ (q⁸+q⁹+q¹⁰)t⁸ + (q¹⁰+q¹¹)(t⁹+t¹⁰) + q¹²t¹².

**Proved here by hand, from published theorems.** This answers, for one case, the question
HJO leave open in their §1. The argument rests on V13 and V14, which are ours: written by hand,
not machine-checked, not refereed. It also uses Huang–Jiang Thms 1.2 and 1.5 and HJO Thm 1.3,
at L = q as everywhere in this folder. `free_module_polynomial(3, 4, 2)` returns this N(t).
The sealed certificate is a record of counts and still says `polynomial_in_q_claimed: false`.
The claim is made here and in METHOD.md, not there. N(t) agrees with every value enumerated.
Over F<sub>3</sub> the colength-6 count, MEASURED once outside the sealed file and CI
(316,801,304 steps, 934.7 s on 2026-12-28), is 79483. That gives N<sub>6</sub> = 35721 = 3⁶+3⁷+2·3⁸+3⁹,
as Thm 1.3 requires. At q = 1 the coefficients sum to 25 = Cat(3,4)², which Thm 1.3 forces
(N<sub>3,4;2</sub>(1, 1) = 25), so it is not separate evidence. For the two-strand family the same
sum, (k+1)<sup>N</sup> = Cat(2,2k+1)<sup>N</sup>, follows from Thm 1.6, and it parallels
F<sub>N</sub>(1) = Cat<sup>N</sup> in V4. To reproduce the two one-off counts:
`python -c "from szl_khipu import hjo_loom as h; print(h.quot_free_counts(3, 4, 2, 3, 6, budget=10**9))"`
and
`python -c "from szl_khipu import hjo_loom as h; print(h.quot_free_counts(3, 4, 2, 4, 5, budget=2*10**9))"`.

Rank 1 rows are Hilbert schemes of points, which are classical. They are included as checks of
the engine. For example, at (3,4) all seven fields give N(t) = 1 + q t² + q² t³ + q² t⁴ + q³ t⁶
at that q.

Rerun every number. Measured on 2026-12-28: `--jobs 2` took 258.5 s here, and the CI check with
`--jobs 4` took 3 min 25 s on a GitHub runner (run 52396944025):

```bash
python research/hjo_loom/build_free_quot.py --jobs 4 --check research/hjo_loom/free_quot_v1.json
```

## The fat node x<sup>u</sup>y<sup>v</sup> = 0 — V12 ([`fat_node_v1.json`](fat_node_v1.json), 2026-12-28)

Huang–Jiang–Oblomkov, *Sheaves on nodal singularities I*
([arXiv:2610.34676](https://arxiv.org/abs/2610.34676)), count submodules L ⊆ F = F<sub>q</sub>[[x,y]]<sup>r</sup>
with x<sup>u</sup>y<sup>v</sup>F ⊆ L, the punctual Quot schemes of the free module of rank r over the fat
node x<sup>u</sup>y<sup>v</sup> = 0. For r = 1 these are the Hilbert schemes of their Theorem A(a), proved
there. For r ≥ 2, their Theorem 11.1 gives
Z = Π<sup>(r)</sup><sub>u</sub> Π<sup>(r)</sup><sub>v</sub> H̃<sub>(r<sup>v</sup>)</sub>[1 − Q + Q s<sup>u</sup>; q, s], with s = q<sup>r</sup>Q, and the proof is
deferred to part II. V14 below proves the case u = 0 by hand. A colength-n submodule contains 𝔪<sup>n</sup>F, so the count is the V5
enumeration on F / (𝔪<sup>n</sup>F + x<sup>u</sup>y<sup>v</sup>F), with x and y as the operators
([METHOD.md](METHOD.md#addendum-v4-2026-12-28-the-fat-node)).

| Part | Series | Result |
| --- | --- | --- |
| Theorem A(a), r = 1: (u,v) = (1,1) over F<sub>2</sub>–F<sub>5</sub> to colength 8; (2,1), (3,1), (4,1), (2,2), (3,2), (3,3) to colength 5–7 | 12 | Every count equals the theorem |
| Theorem 11.1, r = 2 and 3: the fat line u = 0 with v = 2, 3, and one thin branch v = 1 with u = 1, 2, 3; over F<sub>2</sub>, F<sub>3</sub> and F<sub>4</sub>, to colength 4–7 | 11 | Every count equals the theorem |

**Where the two censuses meet.** F<sub>q</sub>[[T<sup>a</sup>, T<sup>b</sup>]] = F<sub>q</sub>[[x, y]]/(y<sup>a</sup> − x<sup>b</sup>), and
y<sup>a</sup> − x<sup>b</sup> ≡ y<sup>a</sup> modulo 𝔪<sup>b</sup>. So through colength b, the V10 counts are those of the
fat line y<sup>a</sup> = 0. The sealed rank-2 counts for (3,4) and (3,5) equal the fat-line case of
Theorem 11.1 through colength b. At colength b + 1 they differ by exactly the V13 gap
(`tests/test_hjo_fat_node.py`).

```bash
python research/hjo_loom/build_fat_node.py --jobs 4 --check research/hjo_loom/fat_node_v1.json
```

## Where R<sup>N</sup> leaves the fat line — V13 (2026-12-28)

For coprime 2 ≤ a < b, every rank N and every q, with R = F<sub>q</sub>[[T<sup>a</sup>, T<sup>b</sup>]]:
Z<sub>m</sub>(R<sup>N</sup>) = Z<sub>m</sub>(fat line y<sup>a</sup> = 0) for m ≤ b, and

Z<sub>b+1</sub>(fat line) − Z<sub>b+1</sub>(R<sup>N</sup>) = q<sup>b+1−⌈(b+1)/a⌉+(N−1)b</sup> [N]<sub>q</sub>, with
[N]<sub>q</sub> = 1 + q + ⋯ + q<sup>N−1</sup>.

At colength b + 1, a quotient can tell y<sup>a</sup> = x<sup>b</sup> from y<sup>a</sup> = 0 only if it is cyclic,
F<sub>q</sub>[[x,y]]/I with I curvilinear. No such I contains y<sup>a</sup> − x<sup>b</sup>, because a does not divide b.
The I that contain y<sup>a</sup> are (y − g(x), x<sup>b+1</sup>) with ord g ≥ ⌈(b+1)/a⌉, and each is the
quotient of q<sup>(N−1)b</sup>[N]<sub>q</sub> submodules. The proof is in
[METHOD.md](METHOD.md#addendum-v5-2026-12-28-where-rn-leaves-the-fat-line). For (3,4) and N = 2
the gap is q⁷+q⁸; for (3,5) it is q⁹+q¹⁰.

**Proved here by hand, not machine-checked.** The argument is elementary. We have not searched
the literature for it, so it may well be known. `first_deviation_from_fat_line` computes it, and
`tests/test_hjo_fat_node.py` checks it in two ways. First, on all 42 sealed V9 and V10 series
that reach colength b + 1, against the fat-line formula of V14; the (5,6) row is past the
fat-node exponent cap. V14 also checks it symbolically, for every q. Second, in six cases with both sides enumerated, where no unproven theorem enters.

## The fat line in every rank — V14 (2026-12-28)

For the fat line y<sup>v</sup> = 0 in rank r and every q,
∑<sub>n</sub> Z<sub>n</sub> t<sup>n</sup> = ∏<sub>i&lt;v</sub> ∏<sub>k&lt;r</sub> 1/(1 − q<sup>ri+k</sup> t<sup>i+1</sup>). This is the u = 0 case
of Theorem 11.1 of arXiv:2610.34676, whose proof that paper defers to part II. The proof here is
short. Filter a submodule L by powers of y. The graded pieces are a chain of lattices
L<sub>0</sub> ⊆ ⋯ ⊆ L<sub>v−1</sub> in F<sub>q</sub>[[x]]<sup>r</sup>. Each L<sub>i</sub> is free, so rebuilding L from
the chain is never obstructed. Each chain then comes from exactly q<sup>r(c<sub>1</sub>+⋯+c<sub>v−1</sub>)</sup>
submodules, where c<sub>i</sub> is the colength of L<sub>i</sub>, and summing over chains gives the
product. The proof is in [METHOD.md](METHOD.md#addendum-v6-2026-12-28-the-fat-line-in-every-rank).

**Proved here by hand, not machine-checked.** The argument is elementary, and it may well be
known. As v → ∞ the product becomes the point count of the punctual Quot schemes of the plane.
A web search points to S. Mozgovoy, arXiv:1911.07561, for that formula, but we could not read
the paper from here, so we do not cite it as a source. `fat_line_series` computes the product
as polynomials in q. `tests/test_hjo_fat_node.py` checks the key step directly. In six small
cases it lists every submodule, with an enumerator that shares no code with the engine, and
groups them by their chain. Every possible chain occurs, and each group has exactly
q<sup>r(c<sub>1</sub>+⋯+c<sub>v−1</sub>)</sup> members; two wrong exponents fail this test. The sealed V12
rows with u = 0 also match the product.

**What it fixes.** V13 and V14 give N<sub>0</sub>–N<sub>b+1</sub> of R<sup>N</sup> for every q
(`free_module_low_coefficients`). Huang–Jiang Thms 1.2 and 1.5 and HJO Thm 1.3 then fix all of
N(t) whenever Nδ ≤ b + 2 (`free_module_polynomial`). With a ≤ 7, b < 30 and N ≤ 4 that happens
in 53 cases. In 50 of them the low coefficients reach past N<sub>Nδ−1</sub>. All 248 of those
extra coefficients agree with the published theorems as polynomials in q, which checks V13 and
V14 against them; three wrong gaps each fail this check. For a = 2 the result equals Huang–Jiang
Thm 1.6 in all 11 cases tested, at all seven fields. Beyond a = 2 and rank 1, the one case it
reaches is (3,4) at N = 2, above. The next, (3,5) at N = 2, needs N<sub>7</sub>, one coefficient
past colength b + 1.

## Limits

- Finite ranges only. Agreement on finitely many coefficients is evidence, not proof; the
  theorems are proved in the cited papers and formalized at
  [AxiomMath/HJO](https://github.com/AxiomMath/HJO) (revision observed `6a58dfa6`, not replayed).
- V7 and V8 stop at q ≤ 9, colength 8 and a fixed work cap. With seven fields, a count of
  degree 7 or more in q can never be RECOVERED from brute force here, whatever the cap, and
  no count whose bound N²δ + (N−1)m is 7 or more can be fixed by its points without the
  formula's degree.
- V7 does not test the GF(p<sup>k</sup>) tables (see V7 above). The full `--v2 --check`
  replay is not run in CI; the test file replays a cheap subset of V7 from scratch and
  rebuilds all of V8 from the sealed V7 rows.
- V6 compares partial sums of a convergent series with its predicted limit; it can only detect
  gross inconsistency.
- 2026-11-18 correction (Y. Huang, personal communication): the monotone-pruning precondition
  above was previously described as possibly-open; it is proved — Theorem 1.2 of
  [arXiv:2604.13238](https://arxiv.org/abs/2604.13238), stronger form, no containment hypothesis.
- V9 and V10 are finite: N ≤ 3, colength ≤ 12, q ≤ 9, and a cap of 80,000,000 steps per
  series. Rank 2 at a ≥ 3 reaches colength 8 over F<sub>2</sub> and 5 over F<sub>3</sub>. V10 and V11
  test consequences of theorems. They compare with no closed formula, because we know of no
  published one for a ≥ 3; V14 derives one for (3,4) at N = 2. Thm 1.2 and Thm 1.6 are stated motivically over an algebraically closed field. As
  in V5, the comparison is made at L = q.
- V12 compares only the cases of Theorem 11.1 whose Macdonald polynomial has one row (v = 1)
  or drops out (u = 0 or v = 0). With r ≥ 2, u ≥ 1 and v ≥ 2, it needs H̃<sub>(r<sup>v</sup>)</sub>
  with v rows. That is not implemented, and the code refuses it. Theorem 11.1 is stated in arXiv:2610.34676 with
  its proof deferred, so V12 tests a statement whose published proof we have not seen. V14
  proves its u = 0 case by hand.
- V13 and V14 are proofs by hand, checked numerically and symbolically but not machine-checked
  or refereed. The polynomial N(t) for (3,4) rank 2 rests on them and on the published theorems.
  It is a result of this folder, not of the sealed certificate, and has not been reviewed by the
  authors of those theorems.
- The torus knots of this mathematics are algebraic objects. Nothing here links them to the
  physical knots of khipus; the OKR work in `../okr_corpus/` is a separate study.
