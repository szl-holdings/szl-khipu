# Legacy Khipu card: scoped offline release-plan contract

**HOLD — draft-only, no publisher or deployment.** The legacy model-type
`SZLHOLDINGS/szl-khipu-kernels` is a documentation-only record. It is not
the separate native `kernel/SZLHOLDINGS/szl-kernels`, a trained model,
the GitHub reference package, or the PyPI placeholder.

## Current evidence and the release boundary

- Source correction: [Khipu #208, merged 2026-12-25](https://github.com/szl-holdings/szl-khipu/pull/208)
  at `5be6cd2885f435f9800b3d0479f704a33e15e953`. Source card blob:
  `23bcd754bbec016be491cd305991696a22b40bcc`; SHA-256:
  `6bbe899851197832ce7035df7d1f4f80bf368c40476a8c2569a022c44efa14ce`.
- The [2026-12-25 re-observation](https://huggingface.co/SZLHOLDINGS/szl-khipu-kernels/tree/cf9f5aa1bb93c825f065ea9d062cb5dc0884a31d) pinned model revision `cf9f5aa1bb93c825f065ea9d062cb5dc0884a31d`
  (repo lastModified 2026-12-24T21:50:23Z, observed 2026-12-25T22:53:26Z; sha and
  lastModified unchanged since the 18:57:35Z observation), 12
  documentation/presentation files and README SHA-256 `99f3e023335a8736e7bb1ab8c4fb8d5321fd183fca53b2f939e5440b36baa77c`
  (7,543 bytes). It supersedes the 2026-12-24 observation at revision
  `a39337438ff39fd4cee4593c2a4bbd9303adc685` (README SHA-256 `22ebf83cdd6aacfe4b05549fed577594cf6214ba54260245f801f7dc91491609`, 6,999 bytes;
  that digest was re-verified against the pinned revision on 2026-12-25).
  A dated observation is not a fresh readback or approval. This draft
  does not contain a captured full file-metadata manifest at this revision.
  The old README bytes/provider inventories in tests are synthetic.
- Honest revision diff (a3933743 -> cf9f5aa1, computed 2026-12-25):
  exactly one appended block at the end of the body — a ## Status section plus
  the szl:card-only-note v1 2026-12-24 comment (10 lines, 544 bytes added,
  0 lines removed). The YAML frontmatter is byte-identical between the two
  revisions (license apache-2.0, library_name: kernels, the same eight tags);
  the library selectors the source change removes are present on both; no
  executable content was added or removed.
- The protected-main `publish-hf.yml` accepts an unfiltered main push.
  `scripts/publish_hf.py` writes four Nano targets, the legacy README,
  the model source and Space (including full-tree replacement/runtime
  revision update). Its legacy README helper lacks a parent-CAS/readback.
  A late error does not prove earlier targets were untouched.
- A11oy's `atelier-hub-publish.yml` and ownership registry still include
  this legacy model target. Forge's route review marked the ownership
  unresolved. The overlapping writer must be reconciled before any
  publication; no authority transfer is implied here.

This new module does **not** touch the current writers or workflow triggers.
It contains no network client, credential handling, upload, workflow dispatch,
apply mode, or branch mutation. **Do not merge the stack to protected main
until broad publication effects and writer ownership are separately reviewed
and admitted.** A green dry-run/test is not a green release.

## Input contract

Authorized maintainers may collect a new, independent read-only capture,
review it, and pass local JSON and the two exact README byte files to the
offline module. Do not include credentials. The capture must record the
same immutable source and target revision as the review and their independently
observed current ref/head. Every SHA must be lowercase, fully expanded.
The reviewed source can be the exact #208 draft ref for a preview, or protected
main for a later reviewed source-only preview. No preview grants write authority.

`request.json` must be a JSON object with exactly these fields:

| Field | Required value |
| --- | --- |
| schema | `szl.legacy-card-dry-run/v1` |
| scope | `DRY_RUN_ONLY` |
| source | object: `repository`, `path`, `ref`, `revision`, `readme_sha256`; fixed repo/path, exact 40-hex revision and 64-hex digest |
| target | object: `repo_type`, `repo_id`, `expected_parent`, `expected_old_readme_sha256`; exact model-type legacy target and previous revision |
| operations | exactly one object `{"operation":"replace","path":"README.md","sha256":"<new digest>","size":<new byte count>}` |
| reviewed_inventory | exact 12-file metadata map: each name to `{"blob_id":"<40-hex>","size":<integer bytes>,"lfs_sha256":null}`; LFS entries have a 64-hex digest |

Source path is `hf/szl-khipu-kernels/README.md`; source repository is
`szl-holdings/szl-khipu`. Allowed source refs are the exact #208 branch
(`refs/heads/docs/legacy-kernel-card-only-20261224`) and `refs/heads/main`.
Target type/id are `model`/`SZLHOLDINGS/szl-khipu-kernels` (case exact).

`evidence.json` must be a separate JSON object:

| Field | Required value |
| --- | --- |
| schema | `szl.legacy-card-readback-input/v1` |
| source | exact `repository`, `path`, `ref`, `revision`, `head`, `blob_id`, `mode`; source head/revision agree with reviewed source; mode is `100644`; blob identity matches actual supplied source bytes |
| target | exact `repo_type`, `repo_id`, `revision`, `head`, `inventory`; observed head/revision equal reviewed parent, provider file metadata matches reviewed inventory |

Request and evidence values are **not authenticated by this module**. The
capture process must independently resolve GitHub and Hub revision metadata,
download the pinned README bytes, capture all provider files with metadata,
and record the current heads. Supply the exact independent observations; do not
build a fake readback from the review file. The Git blob identifier checks
regular README bytes; SHA-256 separately binds the bytes. Missing fields,
unknown paths, additional operations, duplicate JSON or frontmatter keys,
and changes to unrelated file metadata are refused. A new file or unknown
metadata field requires a fresh independent review and explicit policy update,
not a quiet widening of the allowlist.

The allowed metadata change is narrowly constrained: remove
`library_name: kernels` and the `kernels` tag, retaining Apache-2.0,
all other reviewed tags including the classification and audit markers,
and the no-execution/distribution boundaries. The validator accepts only the
reviewed literal YAML subset. Unknown old metadata is HOLD, not a reason to
discard it. A raw library tag can independently select a Hub library, so both
selectors must be absent. A generic provider Jobs panel may still remain and is
not evidence of runnable artifacts.

## Offline validation

```bash
python scripts/plan_legacy_kernel_card.py \
  --request request.json --evidence evidence.json \
  --old-readme old.md --new-readme source.md
```

The command prints deterministic `DRY_RUN_VALIDATED_HOLD` with an exact
canonical plan digest, reviewed and expected-after inventories, immutable
identities and exactly one replacement. It has no apply argument.
`BLOCKED` is exit 2. The successful validation is exit 0 but **always HOLD**:
`provider_writes: 0`, `publication_authorized: false`,
`live_provider_state_verified: false`, and
`provider_render_verified: false`. A standalone synthetic helper also validates
a hypothetical post-write readback, still returning HOLD. It does not inspect
provider state or authorize a write. No environment token is read.

```bash
python -m unittest discover -s tests -p test_plan_legacy_kernel_card.py -v
```

Tests use synthetic old bytes and fixture metadata alongside the exact draft
source card. They reject wrong target/source/operation, stale heads, digest
drift, unreviewed paths, duplicate metadata, restored library selection,
executable examples, changed unrelated blobs/LFS identities and incorrect
hypothetical readback. No actual library import, training or kernel execution
occurs.

## Acceptance contract for a future, separately reviewed release lane

1. Reconcile both known competing writers and source ownership, review their
   exact protected-main workflow effects, and prove this one target is isolated
   before any merge can trigger a broader deployment.
2. Bind a fresh, reviewed protected-main source commit, exact Hub expected
   parent and full before manifest, old/new README SHA-256, a scoped approval and
   a separately reviewed writer. Recheck both heads immediately before
   submitting exactly one conditional README replacement at the expected parent.
   This draft contains no implementation of the mutation.
3. Record an acknowledged distinct immutable provider revision, independently
   read its complete manifest and README bytes, confirm the revision is current
   and source unchanged, and match all 11 non-README records exactly; verify no
   other target was touched. On stale parent or ambiguous mutation, stop and
   reconcile; no retry or rollback by assumption.
4. Independently render the Hub page, check the exact metadata selectors and
   document residual generic provider controls. Only actual observations count.
   No model runtime, PyPI distribution, native kernel or scientific claim follows.
5. A rollback would require a separate reviewed exact-parent conditional restore
   of the captured old bytes, only if head, source, and unmanaged inventory still
   match. Never rewrite history or overwrite unrelated drift.

Until those gates are met, the source plan and both PRs stay HOLD.
