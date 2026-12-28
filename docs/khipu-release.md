# Sign and publish a Khipu package

1. Review the release commit on protected main. Confirm its `pyproject.toml`
   version is new on PyPI and the distribution checks passed. A successful
   pull request build only checks the package.
2. An authorized maintainer creates the matching `v<version>` tag. The
   `release-sign` workflow checks the tag, commit and package identity, signs
   the manifest, creates a draft and verifies the uploaded files. It only
   reads an existing release. If a draft is incomplete or stale, stop for
   owner review. A rerun cannot replace those assets.
3. Before approval, check the exact tag, commit, manifest and signature again.
   Drafts are editable. If anything changed, withhold publication. A maintainer
   publishes the approved draft in GitHub Releases. Using the signing job's
   [workflow token](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow)
   for publication would suppress the downstream release event.
4. Verify the `release.published` run of `publish-pypi.yml`, including its
   protected `pypi` job. Match both distributions, hashes and PyPI provenance
   to the approved tag and commit. Retain the release-gate receipt and run URL.
   If the uploaded files are absent, record the release as incomplete and
   investigate that run before retrying. Leave historical tags untouched.

Hugging Face publication runs separately on pushes to main. Coordinate the
merge with the Hub publisher owner. Signing and PyPI verification make no
claim about the running Space or the hosted models.
