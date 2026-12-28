<!-- SPDX-License-Identifier: Apache-2.0
(c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173 -->

# Frontier open-problem honesty runs (Salad, LoRA)

Source for the open-problem abstention LoRA runs trained and evaluated on Salad in November 2026 over the Qwen3.5-4B and Qwen3.5-9B bases. Commit `4a42b8e` holds the exact bytes of run bundle sha256 `1ca390c384025f5573aa3ff71f3e4c56efebf2a004ae2cf34b22cea035490243`; check out that commit to reproduce a receipt hash. Later commits changed five files: `frontier_entry.py` (adds the eval-only stage, retries a failed adapter upload to `final/` and records BLOCKED if it still fails, and writes a BLOCKED marker on a crash), `run_eval.py` (adds the `EV_MAX_NEW` setting and drops one unused local variable), `fla_probe.py` (drops two unused imports), `train_frontier.py` (receipt counts fixed, see below) and `frontier_eval.py` (rubric description lists `scoring_v3.py`); all five now close the files they open. Nothing here is a capability claim.

| File | Role | Pinned by a receipt? |
|---|---|---|
| `train_frontier.py` | LoRA SFT (q/k/v/o, r=32, alpha=64), selective chunked cross-entropy, leak filter, source filter | shipped in the bundle above |
| `frontier_entry.py` | container entry: kernel probe, train, eval, upload, `DONE.json` | shipped in the bundle above |
| `fla_probe.py` | flash-linear-attention kernel probe | shipped in the bundle above |
| `frontier_eval.py`, `run_eval.py` | base vs adapter generation and scoring | sha256 listed in each run's `eval/*/receipt.json` (both files as of commit `4a42b8e`) |
| `probes.jsonl`, `probes_v2.jsonl`, `probes_v3.jsonl` | held-out test sets v1, v2, v3 | sha256 listed in each run's eval receipt |
| `scoring.py`, `scoring_v2.py`, `scoring_v3.py` | deterministic keyword rubrics | sha256 listed in each run's eval receipt |

The scripts that built the training mix `SZLHOLDINGS/szl-frontier-openprob-mix-v1` are not in this folder; their exact bytes are UNKNOWN. That includes `prep.py`, so `FRONTIER_STAGE=prep` cannot run from this folder alone.

`run_eval.py` keeps its standalone default base (`Qwen/Qwen3.5-0.8B`, used when it is run directly); the frontier runs go through `frontier_eval.py`, which uses the `FT_BASE` set for each run (Qwen3.5-4B or Qwen3.5-9B).

## Honest status

- Training and evaluation are MEASURED, meaning the rubric scores and run logs were actually produced and recorded, not that the rubric is a strong measure of capability: the keyword rubric is a SAMPLE-grade signal. Promotion is HOLD; receipts are UNSIGNED; energy is NOT_MEASURED.
- The rubrics are keyword matches and err in both directions. Answers were capped at 200 new tokens and the base models hit that cap on most prompts, so base-vs-adapter differences are confounded by truncation.
- On v1 and v2 every adapter scored below its own base model.
- `probes_v3.jsonl` and `scoring_v2.py` each contain one word from the doctrine ban list, inside a test question and a detection pattern; they are test text, not claims, and stay byte-identical so the receipt hashes still match.

## Receipts

The public results behind the statements above (each repo's `final/train_receipt.json` and `eval/frontier-v1*/receipt.json`, `summary.json`, generations and `DONE.json`):

- [`SZLHOLDINGS/salad-chaski-frontier-4b-narrow1`](https://huggingface.co/SZLHOLDINGS/salad-chaski-frontier-4b-narrow1)
- [`SZLHOLDINGS/salad-chaski-frontier-9b-narrow1`](https://huggingface.co/SZLHOLDINGS/salad-chaski-frontier-9b-narrow1)
- [`SZLHOLDINGS/salad-chaski-frontier-4b-op1`](https://huggingface.co/SZLHOLDINGS/salad-chaski-frontier-4b-op1)
- [`SZLHOLDINGS/salad-chaski-frontier-9b-op1-r9`](https://huggingface.co/SZLHOLDINGS/salad-chaski-frontier-9b-op1-r9)

In receipts written before the receipt-count fix, `rows_after_leak_filter` is the count after the leak filter and the source filter, cap and row limit, not after the leak filter alone; `oom_skipped_rows` covered only the micro-batch that ran out of memory. The published runs had no out-of-memory windows.

## Reproduce

Each run is one Salad container group: the bundle is passed as a base64 environment variable, `frontier_entry.py` runs train then eval, and writes `eval/frontier-v1-<run>/DONE.json` when finished. Salad re-creates instances after exit, so stop the group once `DONE.json` exists. Any `DONE.json`, including a BLOCKED one, makes later starts exit at once on purpose, so a failing job cannot loop on paid GPUs; to retry, delete the marker or use a new `FRONTIER_RUN`.
