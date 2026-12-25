# Legacy model card publication boundary

`model/SZLHOLDINGS/szl-khipu-kernels` is a documentation-only record with
unresolved release ownership. It is excluded from the automatic Khipu
publisher. A package, runtime or Space source release cannot overwrite its
README or publish another file there through the publisher's `_put` helper.
The helper refuses the target before reading a file or calling the provider.
The normal release log reports this target as HOLD, not as uploaded.

## Source evidence

At A11oy protected main
[`919a77af12c27dad1d0bcec2785dbe4fda8fab48`](https://github.com/szl-holdings/a11oy/tree/919a77af12c27dad1d0bcec2785dbe4fda8fab48),
[`atelier-hub-publish.yml`](https://github.com/szl-holdings/a11oy/blob/919a77af12c27dad1d0bcec2785dbe4fda8fab48/.github/workflows/atelier-hub-publish.yml)
already excludes this target. Its
[`hf-hub-ownership.json`](https://github.com/szl-holdings/a11oy/blob/919a77af12c27dad1d0bcec2785dbe4fda8fab48/publishing/hf-hub-ownership.json)
records `writer: none` and `CARD_ONLY / HOLD`. This Khipu change closes the
remaining automatic README write in `scripts/publish_hf.py`; it does not
transfer ownership to either repository or change the current Hub content.

[Khipu #209](https://github.com/szl-holdings/szl-khipu/pull/209) provides an
offline, one-target release-plan validator. Its validation is not a publisher
or a release authorization. Historical claims that A11oy still writes the
legacy card should be assessed against the exact current source above.

## Other release scopes

The four Nano model uploads, canonical software-model projection, and Space
projection keep their existing behavior. This narrow change does not resolve
other card-owner overlaps, qualify weights or evaluations, or provide an
atomic transaction across those targets. Their existing source, review,
publication and immutable-readback gates still apply. Nothing in this change
dispatches the workflow, modifies provider credentials or changes visibility.

## Future card-only release

Before restoring a writer for this legacy target, review a separate release
path that binds exact immutable source, current Hub parent, old/new README
digests and the full unmanaged inventory. It must perform only a conditional
README replacement, then independently verify the returned immutable revision,
README bytes and unchanged other files. A stale or ambiguous result must stop
without an automatic retry. Confirm both known publisher sources still exclude
the target before granting that one-target authority. A broad protected-main
push is not that release path.

## Regression evidence

`tests/test_legacy_kernel_publisher_hold.py` executes the actual publisher entry
point with synthetic files and a recording provider. It rejects any legacy
target call while checking the unchanged twelve Nano file uploads and the
software-model/Space calls. Direct helper tests reject the held target across
case variants and both explicit/default model types before filesystem/provider
access. Tests never contact the Hub.

The new tests reproduce the previous automatic legacy upload on the baseline
and pass after the removal and target guard. Existing software-model and Space
source-binding tests remain release gates. Reverting this change re-enables
the unconditional legacy write and is not a safe operational rollback.
