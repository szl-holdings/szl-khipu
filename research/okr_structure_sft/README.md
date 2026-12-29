<!-- SPDX-License-Identifier: Apache-2.0
(c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173 -->

# OKR structure SFT v3 / eval v2 (canonical reading)

`build_structure_sft.py` rebuilds the SZL OKR-structure training set and its held-out
evaluation set from the digest-pinned public corpus
`research/okr_corpus/okr_corpus_v1.json.gz`. It uses only the standard library and
the `szl_khipu` package. The JSONL files are not committed; the sealed manifest
`structure_v3_manifest.json` records their sha256, and `--check` rebuilds them and
compares.

```bash
python -I research/okr_structure_sft/build_structure_sft.py --check
python -I research/okr_structure_sft/build_structure_sft.py --out /tmp/structure_v3
```

## Why it was rebuilt

The previous sets (`khipu-structure-sft-v2`, `khipu-structure-eval-v1`, both public on
the Hub when checked on 2026-12-28) had two labelling defects:

- Long knots counted `knot_value_type × NUM_TURNS`, which squares a units long knot
  (see `research/okr_value_rule`). `S100, S100, S10, S10, L2` was labelled 224; its
  canonical value is 222.
- Knotless pendants with a broken or cut end were written as 0. Their knots may be
  lost, so their value is unknown.

## Rules (all values from `szl_khipu.okr_khipu.cord_value`)

- Cord value: sum of each knot's recorded decimal contribution; UNKNOWN, never 0, when a
  knot value is missing or a knotless cord is broken or cut.
- Split: a khipu is held out when `int(sha256(str(KHIPU_ID)), 16) % 10 == 0`, the
  previous sets' rule. 61 of the 611 khipus with pendant cords are held out.
- Pendant cords are CORD_LEVEL 1 cords in `(ordinal, id)` order; "cord n" is the n-th.
- `okr-cipher-qa`: the first pendants with a known value and at least one knot, up to 3
  per training khipu and 5 per held-out khipu. Knots are written as type plus recorded
  value (`S100`, `L2`, `E1`).
- `okr-pendant-sum-qa`: all pendant values in order and their sum, only when every value
  is known and there are at most 60 pendants.
- `okr-structure-qa`: a summary; knot and colour counts are over pendant cords, and
  unknown pendant values are reported as unknown.
- `okr-cord-sequence` (training only): every pendant as
  `c<n>[len=…,col=…,val=…,k=…]`, with `?` for unknown values.

## Counts (MEASURED, sealed in the manifest)

| Set | Rows | Khipus | cipher | pendant-sum | summary | sequence |
|---|---:|---:|---:|---:|---:|---:|
| `khipu_structure_sft_v3.jsonl` | 2,857 | 550 | 1,566 | 191 | 550 | 550 |
| `khipu_structure_eval_v2.jsonl` | 366 | 61 | 282 | 23 | 61 | 0 |

The held-out cipher rows cover 59 of the 61 held-out khipus, the same 59 as before.
KH0560 and KH0596 have no knotted pendant of known value. Cords with an unknown value
are skipped, so some rows move on to the next cord. The pendant-sum tier is much
smaller than before because most khipus have at least one pendant with an unknown value.

## Do not read a cipher score as khipu reading (MEASURED 2026-12-28)

- 223 of the 282 held-out cipher questions list exactly the same knots as a training
  question. Counting the cords listed in training sequence rows, 259 do. Only 23 are new.
- The 282 rows hold 117 different knot lists, and 114 rows are a single knot.
- Two matched khipu pairs sit on both sides of the split: KH0470 with KH0192, and KH0303
  with KH0304 (`research/okr_readings`, section 6).
- 37 of the 282 cords are broken or cut, so their totals are the surviving knots only.
- Sequence rows are not capped: the longest is 52,370 characters and 98 of 550 pass 4,096,
  so a trainer with a short window cuts them.

Report any score on the 23 new rows separately, or use the blind test in
`szl_khipu/console`, which hides numbers on real khipus and on scrambled twins. A split
that keeps matched khipus together is studied in `research/kfg_catalog_audit/grouped`.
Fixing these points needs a new dataset version, which is not built here.

## Limits

- Open Khipu Repository data is MIT-licensed, Copyright (c) 2022 Open Khipu Repository
  Team. The full notice is `research/okr_corpus/LICENSE-OKR.txt` and must travel with any copy.
- The previous builder is not in version control; prompts and summaries were rewritten
  from its published rows. The primary cord structure code is dropped because the
  pinned corpus does not carry it.
- Exploratory training data. Not decipherment. Digests are integrity checks, not
  signatures.


## Training-kit byte identity (issue #185; source-only HOLD)

The historical Hub kit is not canonical trainer source. Materialize the four
files at dataset revision f90a6d9d5bac23ead623e00f69af161faf85bdb3 into an
operator-controlled, non-concurrently-mutated directory, not a symlink cache.

    python -I research/okr_structure_sft/verify_training_kit.py /path/to/snapshot

The checker is offline, bounded and standard-library only; it never imports,
installs or executes the kit. Exit 3 means all four pinned digests matched but
training remains HOLD. Exit 2 means verification failed. Digests pin observed
Hub bytes, not signatures, the entire dataset tree, trainer authorship,
checkpoint lineage or dispatch authority. This is not a hostile-filesystem
sandbox.

The historical job.sh globally installs packages and invokes training and
evaluation with writable Hub targets; it is not an approved replacement
launcher. PEP 668 compatibility requires a reviewed disposable virtual
environment and an exact image digest. Pin the complete transitive dependency
set with wheel hashes, including compatibility with the image's Torch/CUDA;
verify imports, pip check and checkpoint serialization/restore in a bounded
canary before paid dispatch. Do not override the externally-managed marker or
run the historical script merely because its bytes match. See
https://packaging.python.org/en/latest/specifications/externally-managed-environments/
and https://docs.python.org/3/library/venv.html.

The prior A100 run canceled at step 338/2000 remains non-resumable absent
verified checkpoint, optimizer, scheduler and RNG lineage. The existing
single-writer owner must verify the remaining budget, lease, immutable
base/dataset/recipe, rights and release freeze before a separately admitted
20-step canary.
