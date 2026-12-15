---
title: Khipu Proof Loom
emoji: 🪢
colorFrom: blue
colorTo: yellow
sdk: gradio
sdk_version: 6.33.0
python_version: '3.11'
app_file: app.py
pinned: false
license: apache-2.0
short_description: Real khipu arithmetic and X^a=Y^b theorems, exact in 3D
---
# Khipu Proof Loom

Exact, pure-Python research lab for arithmetic in Andean khipu records and for X^a = Y^b theorems, rendered in 3D. The two kinds of knots are never conflated.

| | |
|---|---|
| **Artifact** | Research application and source |
| **Status** | Results as stated below, each with its method and null |
| **Organization** | [SZL Holdings](https://huggingface.co/SZLHOLDINGS) · [GitHub](https://github.com/szl-holdings) |

[Source](https://github.com/szl-holdings/szl-khipu) · [Open Khipu Repository](https://github.com/khipulab/open-khipu-repository)

Authoritative source: [szl-holdings/szl-khipu](https://github.com/szl-holdings/szl-khipu).
Application source is Python only; Gradio packages the browser-side WebGL viewer.
Two kinds of knots are studied side by side and are **never conflated**.

## 1. Ancestral arithmetic — real Inka-style khipus

619 khipu records from the [Open Khipu Repository](https://github.com/khipulab/open-khipu-repository)
(`data/khipu.db` @ `4039ca51f4de`, MIT, [doi:10.5281/zenodo.18025748](https://doi.org/10.5281/zenodo.18025748))
are rebuilt as 3D digital twins from their recorded positions, lengths, colours and knots.
Knot values use the Locke decimal reading; missing or damaged values are never read as zero.
Four exact sum relations are searched with rules fixed before any corpus count, and each is
tested against a within-khipu permutation null (1,000 permutations, seed 1981).

MEASURED on the pinned records: **top cords equal the exact sum of the pendant groups beneath
them 54 times, against 4.96 expected by chance (10.9×, p ≤ 0.001)** — robust to a stricter
null, to dropping the strongest khipu and to excluding Incahuasi. Subsidiary sums are carried by
one khipu, in-group sum cords mostly by Incahuasi, and sums of other groups are at chance level;
the app shows all four honestly. **Provenance coverage:** 173 of the 619 records have no recorded
provenance and 48 say "Unknown"; 25 of the 54 top-cord sums come from 5 of those unsourced
khipus. A post-hoc check restricted to the 398 identified-provenance records still finds 29 against
2.9 expected (p ≤ 0.001) — a stress test, not an independent or prospective replication. This is
arithmetic structure consistent with Ascher & Ascher
(1981). It is **not** a decipherment of khipu narrative and makes no claim about non-numeric
khipu content.

## 2. HJO Loom — the 2026 X^a = Y^b Rogers–Ramanujan theorems

Exact integer replays, from the papers' definitions, of
[Huang–Lau–Ono, arXiv:2609.20567](https://arxiv.org/abs/2609.20567) and
[Huang–Jiang–Oblomkov, arXiv:2608.16086](https://arxiv.org/abs/2608.16086):
Z<sub>a,b</sub> = P<sub>a,b</sub>; the finite identity F<sub>N</sub> = (q;q)<sub>N</sub>C<sub>c,≤N</sub>
with cylindric partitions counted directly; the rational-Catalan filter count; and a brute-force
census of R-submodules of F<sub>q</sub>[[T]]<sup>N</sup> (q = 2, 3; ranks 1 and 2) that matches
the HJO motive formula at every colength tested. A sealed certificate covers all 17 coprime
pairs with a + b ≤ 13. These are finite checks of published theorems: nothing new is proved,
the [AxiomMath/HJO](https://github.com/AxiomMath/HJO) Lean certificate is **not** replayed here,
and no historical link between torus knots and khipu knots is asserted.

### HJO Cylindric Lab (inside the HJO Loom tab)

A second, separately written instrument uses **exact definitions** from Axiom Math's HJO Lean
challenge at commit `6a58dfa6ab98bd35d841cb2cf8fd9081f62fad03`, with byte-verified
`Challenge/Basic.lean` (SHA-256 `dc96a4b2f1bdeda0027968924ba480f8fc0e29e34eb56fb6cfbdbce2e235b48e`).
The challenge contains five intentional `sorry` placeholders in theorem statements; they are not
proofs, and this Space does not execute Lean. On request, `/hjo_profile` computes the balanced
profile and bounded cylindric-partition coefficients with two independent enumerators that must
agree (2 ≤ a ≤ 4, a < b ≤ 9, gcd = 1, N ≤ 3, degree ≤ 8). It does not compute the HJO rank-N
polynomial; the main HJO Loom checks above do that separately.

## 3. Classic Proof Loom and Conjecture Crucible

The original Rogers–Ramanujan finite witness and the optional, default-OFF Sequence Scout
(1,573-hypothesis symbolic CPU fit; synthetic coefficients; not neural training).

**Conjecture Crucible** tests user-proposed Rogers–Ramanujan *partition-product* identities:
enter a modulus (2–12), sorted nonzero residues (1–4 classes) and a finite limit (1–256), then
click the checker. Two independent exact reference methods (classical q-series and gap
partitions) must agree before the proposed product is compared. The live `/falsify` API returns
a human-readable result and an unsigned, domain-separated SHA-256 JSON receipt; an incorrect
hypothesis yields the first finite counterexample. **A hypothesis matching all 257 coefficients
through n=256 is not proved for all n.** It does not test the HJO torus-knot family (see the HJO
Loom tab), Lean replay, or historical khipus.

## Resource and admission envelope

- One shared CPU execution lane (`concurrency_limit=1`) for all six expensive callbacks
  (`khipu`, `hjo`, `hjo_profile`, `recompute`, `discover`, `falsify`); the public queue admits
  at most 32 pending items. The publisher requires all six, queued, plus three 3D viewers, on
  the RUNNING Space before it reports a deployment.
  Brute-force counts stop at a fixed work budget and report `NOT_RUN_BUDGET` — never a match.
- Every source and data file is SHA-256 pinned in `SOURCE.json` and re-checked at boot; the
  corpus, relations report and certificate are verified again on load.
- Gradio request-cache objects older than two hours are cleaned hourly
  (`delete_cache=(3600, 7200)`). Generated GLB scenes are content-addressed, read back before
  serving, and live in process-lifetime temporary directories.
- Each run is appended to a session-local SHA-256 hash chain. It is unsigned: digest integrity
  is not a signature, identity or scientific qualification.
- The public API is callable without login. Queue bounds are not identity-aware rate limiting.

## Licences

Application code: Apache-2.0 (SZL Holdings). OKR data: MIT, "Copyright (c) 2022 Open Khipu
Repository Team" — see `LICENSE-OKR.txt`. Mathematics: cited papers above.

This app does **not** train or query neural/LLM weights, prove infinite identities, replay the
external Lean formalization, decipher khipus, or claim production or scientific qualification.
