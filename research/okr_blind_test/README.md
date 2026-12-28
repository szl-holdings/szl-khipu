<!-- SPDX-License-Identifier: Apache-2.0
(c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173 -->

# First blind test: can models use the sums in real khipus?

Status: **MEASURED** on 2026-12-28, on 8 of the 619 khipus in the pinned Open Khipu Repository records.

Code hid 33 numbers on 8 khipus. Two models filled them in twice: on the real khipu, and on a copy with its numbers
shuffled. They were not told which was which.

| Contestant | Khipus | Right on real | Right on scrambled | Wrong guesses | Chance of this lead |
| --- | --- | --- | --- | --- | --- |
| Kimi | 8 | 14 of 33 | 0 of 33 | 42 of 66 | 1 in 64 |
| Nemotron | 7 | 11 of 28 | 0 of 28 | 39 of 56 | 1 in 32 |
| Plain code, fixed before the test | 8 | 8 of 33 | 0 of 33 | 7 of 66 | 1 in 32 |
| Plain code, improved after it | 8 | 13 of 33 | 0 of 33 | 11 of 66 | 1 in 64 |

The last column is the chance of a lead at least this large if each khipu's real and scrambled copies were swapped at
random.

## What it shows

- **Both models used the sums.** One visible sum is enough to work out 13 of the 33 hidden numbers. Kimi found all 13.
  Nemotron found all 11 on the seven khipus where both of its answers came back.
- **They added almost nothing to plain code.** The improved code also finds all 13. Kimi found one number that no single
  visible sum gives, on KH0079: a top cord that adds up the two groups after it.
- **They did not notice when there was nothing to find.** On the scrambled copies no hidden number can be worked out, and
  the prompt says to leave those blank. Kimi gave a wrong number for 27 of 33, and Nemotron for 24 of 28. The improved
  code did so for 4 of 33.

## What it does not show

- **Not a discovery.** The prompt names the two kinds of sum, which are long known (Ascher and Ascher, *Code of the
  Quipu*, 1981). The test asks whether a model can use them.
- **Not a reading of any khipu.** It tests arithmetic in recorders' transcriptions.
- **A small test.** Eight khipus, one call per task. Both models were tested, so each has its own chance of luck.
- **Two of the eight khipus were weak tests.** Many of their numbers are alike, so the scrambled copy stayed close to the
  real khipu: on KH0408 only 9 of its 33 numbers above zero changed, on KH0109 40 of 59. The console now leaves such
  stretches out. Without these two, Kimi leads by 12 to 0 (1 in 32), Nemotron by 9 to 0 (1 in 16) and the plain code fixed
  before the test by 7 to 0 (1 in 16). This was noticed after the test.
- **Recall was made hard, not impossible.** Names were left out, and every number was multiplied by a secret factor. The
  prompt told the models that the numbers had been multiplied. The console's current prompt does not.
- **The improved code is not a blind result.** It was written after these answers were seen. It learns from the visible
  cords whether top cords add up the group before them or the group after.
- **The order of events is our own statement.** The digests show that the files have not changed since. No outside
  service stamped when they were written.

## How it was run

1. **Design 1 failed.** 28 of its 32 replies hit a 12,000-token limit before giving an answer. It was never scored.
2. **Design 2** kept the same khipus and raised the limits. Khipus, prompts, scoring and the main measure were fixed before
   any call (`design2.json`). Its new settings were tried only on KH0229, which is not one of the eight. It says that
   remembering a khipu "does not help", which is too strong: see above.
3. **One amendment.** The service refused all 16 Nemotron calls, because the limit asked for was above what it allows.
   `design2b.json` lowers that limit and changes nothing else. It was written before any answer was scored.
4. **One reply was cut off**: Nemotron on the real KH0358. That khipu does not count for Nemotron. Nothing was retried.

Both models ran in Ollama's cloud at temperature 0, Kimi with low thinking and Nemotron with its own default.

## Files

| File | What it is |
| --- | --- |
| `design1.json` | The first design, which failed. |
| `design2.json`, `design2b.json` | The design that was used, and its one amendment. |
| `task_v2.py` | The code that made and scored the tasks, exactly as frozen. The console now uses a later version. |
| `replies2.jsonl`, `replies2b.jsonl` | Every reply, as received. The models' thinking text was not kept. |
| `score.py` | Checks the digests, rebuilds the 16 tasks from the corpus and scores the replies. |
| `result.json` | What `score.py` gives. |

## Check it yourself

```
python3 research/okr_blind_test/score.py
```

It needs only Python and this repository, and takes about a second.

Khipu data: Open Khipu Repository, DOI https://doi.org/10.5281/zenodo.18025748, MIT licence.
