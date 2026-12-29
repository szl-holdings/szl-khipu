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
  prompt told the models that the numbers had been multiplied. The console's current prompt does not. Either way the factor
  can be worked out, because every number shares it.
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

# The next test: all 82 khipus

Status: **RUNNING** since 2026-12-29T14:05:27Z. This plan was published before the first call, in commit `c0efb7d`. No result exists
yet. What was [found after the start](#found-after-the-start) is at the end.

82 of the 619 khipus have enough places for sums and numbers that differ enough to make a scrambled copy. Kimi and Nemotron
get each of them once, real and scrambled, with the same prompt and settings as in the console. The rules below are fixed in
[study.py](../../szl_khipu/console/study.py), which runs the test and scores it.

**Two questions for each model**

1. Does it get more hidden numbers right on the real khipus than on the scrambled copies? Measure: right answers on the real copies
   minus right answers on the scrambled ones.
2. Is it better or worse than plain code? Measure: right minus wrong answers over both copies, against the same number for plain
   code on the same tables. The prompt tells the models that a wrong number counts against them and a blank does not.

**How chance is worked out.** Exactly, by swapping whole khipus: real with scrambled for question 1, model with plain code for question 2
(both directions count). The usual 5% is shared by the four answers, so each needs a chance of 1.25% or less.

**What is decided in advance**

- **75 khipus give the main result.** The other seven were in the first test, whose answers were known when the plain code was
  improved. They are reported apart.
- **KH0049 and KH0362 count as one**, because they carry many of the same numbers (`research/okr_readings`, section 6).
- **The order** follows a digest of each khipu's number. Nobody picks what comes next.
- **The first complete answer counts.** A khipu is asked again only when the service was at fault: a usage limit, an error or
  no answer from the model server, or another model answering. It then waits behind the others.
- **A model that fails has given no number.** A reply that is cut off, empty or unreadable stands as a failure. The khipu stays in, with
  every hidden number blank for that model.
- **The test ends when all 82 are done**, never because of a score. Nothing about right or wrong is shown before. If it ends earlier, it
  has no main result, and the number done is reported.
- **Every failure, repeat and interruption is listed** with the result.

**Why the plan cannot be fitted to the result.** The id of the commit that holds this plan is the first entry of the test's record. Each secret
factor, shuffle and choice of hidden numbers follows from the entry before it. So no table could exist before the plan did. The digest of
that first entry is posted on the pull request when the test starts, so another run could not take its place unseen. The record and the
replies will be published whole. They are still our own files: a digest shows a later change, not who wrote them.

**Cost.** 328 calls. About 4.6 hours if they take as long as in the first test, where Kimi needed 6 seconds a call and Nemotron
100 (MODELED).

```
python3 -m szl_khipu.console.study run --data <folder> --plan <commit id of this plan>
python3 -m szl_khipu.console.study score --data <folder>
```

`run` asks real models and uses up calls. `score` asks nobody: it needs this repository, NumPy and the folder.

## Found after the start

Written on 2026-12-29 between 14:12 and 14:37 UTC, when 2 to 6 of the 82 khipus were done and no score had been worked out. The rules
above have not changed.

- **Question 1 has little chance of a yes.** On the 75 khipus only about 8 of 234 hidden numbers follow from a visible sum, and about 4
  on the scrambled copies (average of 300 random draws, MODELED). A solver that finds all of them would pass the 1.25% bar in only 7
  of 300 simulated tests. So "not shown" will not mean that a model cannot use sums. The first test, on khipus that do have them, is the
  better guide to that. What this test can measure is how many numbers a model fills in where nothing supports one.
- **The secret factor can be worked out.** Every number shares it, so it is their greatest common divisor. A model that knows the published
  records by heart could then recognise a khipu, and that would help on the real copies only. The score now counts apart the right
  answers that no visible sum gives.
- **One posted digest does not rule out a second run.** Somebody could copy the folder after its first entry, run it twice and publish the
  better one. So the newest digest is also posted on the pull request, several times while the test runs.
- **Failures were not checked against the replies, and not every stop is on the record.** The score now refuses a failure that its stored
  reply does not show. A stop between two khipus leaves no entry, so any such stop is listed by hand from the service's log.

The first point came from trying the finished page on made-up answers. The others came from an AI reviewer. The plan's own version of
the code must still give the same two answers, and both versions are run at the end.

**A second reading** by another AI reviewer added the points below. They were written between 14:57 and 14:59 UTC, with 10 of 82 khipus done and still
no score worked out. The numbers are from 500 simulated tests (MODELED).

- **A silent model can beat plain code.** Plain code guesses wrong on these tables: its right minus wrong was below zero in all 500 tests.
  A model that leaves every number blank scores zero, and the plan's rule called it better than plain code in 75% of them. So this is added:
  we call a model better than plain code only if its own right minus wrong is also above zero, by the same swap and the same 1.25%. The
  answer of the plan's rule is shown as well.
- **A yes to question 1 would not point to sums.** Copying the nearest cord of the same colour passed in 38 of the 500 tests, finding every
  sum in 8. A yes will be read together with the count of right answers that no visible sum gives.
- **An error page can count against a model.** If the service sends an error page or an empty body as if it were an answer, the plan's rule
  takes it for an unreadable reply of the model. Every unreadable reply is kept, and will be shown for what it is.
- **An answer in the wrong shape counts as blank.** A reply that holds numbers under other names than the ones asked for is read as blanks,
  not as a failure. The number of such replies will be given.
- **A stop loses the khipu being asked.** If the run ends when one model has answered both tables and the other has not, both get new tables
  later, and the first answers are gone. Such a khipu is listed as cut off.
- **Each seed also takes a random number drawn on the server.** The plan did not say so. Someone could draw many and keep the tables that suit
  them. The digests posted while the test runs leave little time for that, but do not rule it out.

Khipu data: Open Khipu Repository, DOI https://doi.org/10.5281/zenodo.18025748, MIT licence.
