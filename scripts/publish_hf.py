#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Publish exact, source-bound SZL KHIPU artifacts to Hugging Face."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
SOURCE_REPOSITORY = "szl-holdings/szl-khipu"
HF_REPOSITORY = "SZLHOLDINGS/szl-khipu"
LEGACY_KERNEL_CARD_REPOSITORY = "SZLHOLDINGS/szl-khipu-kernels"
WORKFLOW_NAME = "publish-hf"
WORKFLOW_PATH = ".github/workflows/publish-hf.yml"
DEFAULT_BRANCH = "main"
PUBLISH_EVENT_TYPE = "publish-hf"
ARTIFACT_PREFIX = "szl-khipu-hf-provenance-v3"
DEPLOYMENT_REVISION_VARIABLE = "SZL_DEPLOYED_HF_REVISION"
PROVENANCE_NAME = "hf-deployment-provenance.json"
DEPLOY_MANIFEST_NAME = "hf-deploy-manifest.json"
RECEIPT_NAME = "hf-deployment-receipt.json"
MODEL_BINDING_NAME = "MODEL_SOURCE_BINDING.json"
MODEL_RECEIPT_NAME = "hf-model-source-receipt.json"
MODEL_ROOT_FILES = ("README.md", "LICENSE", "pyproject.toml")
MODEL_CARD_SOURCE = "hf/szl-khipu/README.md"
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
ARTIFACT_NAME_PATTERN = re.compile(
    rf"^{re.escape(ARTIFACT_PREFIX)}-attempt-[1-9][0-9]*"
    r"-manifest-[0-9a-f]{64}-hf-[0-9a-f]{40}$"
)
RUNTIME_ROOT_FILES = (
    "server.py", "index.html", "energy.py", "szl-holo-v2.css", "szl-holo-v2.js",
)
RUNTIME_ROOT_DIRECTORIES = ("szl_khipu", "artifacts")
IGNORE = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyi",
    ".git*",
    ".venv",
    "venv",
    "*.egg-info",
    ".pytest_cache",
)


def _canonical_json(payload: dict) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _write_json(path: Path, payload: dict) -> bytes:
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded)
    return encoded


def _identity() -> dict:
    source_commit = os.environ.get("GITHUB_SHA", "").lower()
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if not SHA40.fullmatch(source_commit):
        raise RuntimeError("GITHUB_SHA must be an immutable 40-hex commit")
    if not run_id.isdigit() or int(run_id) <= 0:
        raise RuntimeError("GITHUB_RUN_ID must be a positive integer")
    if not run_attempt.isdigit() or int(run_attempt) <= 0:
        raise RuntimeError("GITHUB_RUN_ATTEMPT must be a positive integer")
    return {
        "source_repository": SOURCE_REPOSITORY,
        "source_commit": source_commit,
        "hf_repository": HF_REPOSITORY,
        "workflow_name": WORKFLOW_NAME,
        "workflow_run_id": int(run_id),
        "workflow_run_attempt": int(run_attempt),
        "artifact_name_prefix": ARTIFACT_PREFIX,
    }


def _deployment_artifact_name(
    run_attempt: int,
    manifest_sha256: str,
    hf_revision: str,
) -> str:
    """Return the immutable Actions-artifact identity for one publish attempt."""
    manifest_sha256 = str(manifest_sha256).lower()
    hf_revision = str(hf_revision).lower()
    if not isinstance(run_attempt, int) or run_attempt <= 0:
        raise RuntimeError("workflow run attempt must be a positive integer")
    if not SHA256.fullmatch(manifest_sha256):
        raise RuntimeError("manifest SHA256 must be 64 lowercase hex characters")
    if not SHA40.fullmatch(hf_revision):
        raise RuntimeError("Hugging Face revision must be an immutable 40-hex commit")
    return (
        f"{ARTIFACT_PREFIX}-attempt-{run_attempt}"
        f"-manifest-{manifest_sha256}-hf-{hf_revision}"
    )


def _publish_runtime_revision(api, repo_id: str, hf_revision: str) -> None:
    """Publish the deployed commit as an explicit Space runtime variable."""
    hf_revision = str(hf_revision).lower()
    if not SHA40.fullmatch(hf_revision):
        raise RuntimeError("runtime revision must be an immutable 40-hex commit")
    api.add_space_variable(
        repo_id=repo_id,
        key=DEPLOYMENT_REVISION_VARIABLE,
        value=hf_revision,
    )


def _append_github_output(path: Path, artifact_name: str) -> None:
    if not ARTIFACT_NAME_PATTERN.fullmatch(artifact_name):
        raise RuntimeError("refusing to emit a malformed deployment artifact name")
    with path.open("a", encoding="utf-8", newline="\n") as output:
        output.write(f"artifact_name={artifact_name}\n")


def _append_publication_output(path: Path, enabled: bool) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as output:
        output.write(f"publish_enabled={'true' if enabled else 'false'}\n")


def _workflow_authority(output: Path) -> int:
    """Require server-owned default-branch context before any secret-bearing step."""
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    event_action = os.environ.get("AUTH_EVENT_ACTION", "")
    source_sha = os.environ.get("GITHUB_SHA", "").lower()
    workflow_sha = os.environ.get("GITHUB_WORKFLOW_SHA", "").lower()
    actor = os.environ.get("GITHUB_ACTOR", "")
    triggering_actor = os.environ.get("GITHUB_TRIGGERING_ACTOR", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    raw_payload = os.environ.get("AUTH_CLIENT_PAYLOAD", "")
    expected_ref = f"refs/heads/{DEFAULT_BRANCH}"
    expected_workflow_ref = (
        f"{SOURCE_REPOSITORY}/{WORKFLOW_PATH}@{expected_ref}"
    )

    if event_name == "push":
        if event_action:
            raise RuntimeError("push authority has an unexpected event action")
    elif event_name == "repository_dispatch":
        if event_action != PUBLISH_EVENT_TYPE:
            raise RuntimeError("repository dispatch event type is not allowlisted")
    else:
        raise RuntimeError("branch-selectable or unknown publication event rejected")
    if os.environ.get("GITHUB_REPOSITORY") != SOURCE_REPOSITORY:
        raise RuntimeError("workflow authority repository mismatch")
    if os.environ.get("AUTH_DEFAULT_BRANCH") != DEFAULT_BRANCH:
        raise RuntimeError("workflow authority default branch mismatch")
    if os.environ.get("GITHUB_REF") != expected_ref:
        raise RuntimeError("workflow authority ref is not the protected default branch")
    if not SHA40.fullmatch(source_sha) or workflow_sha != source_sha:
        raise RuntimeError("workflow authority source/workflow SHA mismatch")
    if os.environ.get("GITHUB_WORKFLOW") != WORKFLOW_NAME:
        raise RuntimeError("workflow authority name mismatch")
    if os.environ.get("GITHUB_WORKFLOW_REF") != expected_workflow_ref:
        raise RuntimeError("workflow authority path/ref mismatch")
    # Actor logins are provider-owned opaque identifiers. Enterprise Managed
    # Users legitimately contain underscores, so validate presence, bounded
    # length, and identity continuity without imposing consumer-side syntax.
    if (
        not actor
        or not triggering_actor
        or len(actor) > 100
        or len(triggering_actor) > 100
        or actor != triggering_actor
    ):
        raise RuntimeError("workflow authority actor mismatch")
    if not run_attempt.isdigit() or int(run_attempt) <= 0:
        raise RuntimeError("workflow authority run attempt is invalid")
    if len(raw_payload) > 4096:
        raise RuntimeError("repository dispatch client payload exceeds the bound")
    try:
        client_payload = json.loads(raw_payload or "null")
    except json.JSONDecodeError as exc:
        raise RuntimeError("repository dispatch client payload is invalid JSON") from exc
    if client_payload not in (None, {}):
        raise RuntimeError("repository dispatch client ref/script payload is forbidden")

    with output.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("authority_valid=true\n")
    print(
        "::notice::Validated protected default-branch authority "
        f"event={event_name} actor={actor} attempt={run_attempt} sha={source_sha}."
    )
    return 0


def _publication_policy(output: Path) -> int:
    """Require provider authority without contacting or importing the Hub."""
    token_available = bool(
        os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    )
    if token_available:
        _append_publication_output(output, True)
        print("::notice::Provider publication enabled after offline validation.")
        return 0
    event_name = os.environ.get("GITHUB_EVENT_NAME", "unknown")
    message = (
        "Provider publication is required for every accepted protected-main run, "
        "but HF_TOKEN / HF_ORG_TOKEN is not set; "
        f"event={event_name} is BLOCKED."
    )
    print(f"::error::{message}", file=sys.stderr)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8", newline="\n") as summary:
            summary.write("### Hugging Face publication\n\n")
            summary.write(f"**BLOCKED.** {message}\n")
    return 2


def _stage_space() -> Path:
    root_files = ("Dockerfile", "README.md", *RUNTIME_ROOT_FILES)
    missing = [name for name in root_files if not (ROOT / "space" / name).is_file()]
    if missing:
        raise RuntimeError(f"required Space source files are missing: {missing}")
    staging = Path(tempfile.mkdtemp(prefix="szl-khipu-space-"))
    try:
        for name in root_files:
            shutil.copy2(ROOT / "space" / name, staging / name)
        for name in RUNTIME_ROOT_DIRECTORIES:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, staging / name, ignore=IGNORE)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return staging


def _deployment_manifest(staging: Path) -> dict:
    runtime_paths = [
        staging / name
        for name in RUNTIME_ROOT_FILES
        if (staging / name).is_file()
    ]
    for name in RUNTIME_ROOT_DIRECTORIES:
        directory = staging / name
        if directory.is_dir():
            runtime_paths.extend(item for item in directory.rglob("*") if item.is_file())
    files = []
    for path in sorted(runtime_paths):
        content = path.read_bytes()
        files.append(
            {
                "path": path.relative_to(staging).as_posix(),
                "sha256": hashlib.sha256(content).hexdigest(),
                "size": len(content),
            }
        )
    core = {
        "schema": "szl.hf-deployment-tree/v3",
        **_identity(),
        "files": files,
    }
    return {
        **core,
        "tree_sha256": hashlib.sha256(_canonical_json(core)).hexdigest(),
    }


def prepare_provenance(output: Path) -> dict:
    staging = _stage_space()
    try:
        manifest = _deployment_manifest(staging)
        _write_json(output, manifest)
        return manifest
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _hub_deploy_manifest(provenance: dict, provenance_sha256: str) -> dict:
    """Bind the census file to GITHUB_SHA. The Hub revision does not exist yet.

    This file is part of the commit ``upload_folder`` returns. Writing that
    revision here would invent it. Git HEAD and branch refs are not consulted.
    """
    if not isinstance(provenance, dict):
        raise RuntimeError("deployment provenance must be an object")
    if provenance.get("schema") != "szl.hf-deployment-tree/v3":
        raise RuntimeError("deployment provenance schema is not the attested tree")
    identity = _identity()
    source_revision = str(provenance.get("source_commit") or "").lower()
    if not SHA40.fullmatch(source_revision):
        raise RuntimeError("deploy manifest requires an immutable source commit")
    if source_revision != identity["source_commit"]:
        raise RuntimeError("refusing deploy manifest that is not the exact GITHUB_SHA")
    for field in (
        "source_repository",
        "hf_repository",
        "workflow_name",
        "workflow_run_id",
        "workflow_run_attempt",
    ):
        if provenance.get(field) != identity[field]:
            raise RuntimeError(f"deploy manifest {field} mismatch")
    provenance_sha256 = str(provenance_sha256).lower()
    tree_sha256 = str(provenance.get("tree_sha256") or "").lower()
    if not SHA256.fullmatch(provenance_sha256) or not SHA256.fullmatch(tree_sha256):
        raise RuntimeError("deploy manifest digests must be 64 lowercase hex characters")
    return {
        "schema": "szl.hf-deploy-manifest/v1",
        "source_repository": identity["source_repository"],
        "source_commit": source_revision,
        "source_revision": source_revision,
        "source_paths": ["artifacts", "space", "szl_khipu"],
        "workflow_name": identity["workflow_name"],
        "workflow_path": WORKFLOW_PATH,
        "workflow_run_id": identity["workflow_run_id"],
        "workflow_run_attempt": identity["workflow_run_attempt"],
        "destination": {
            "repo_id": identity["hf_repository"],
            "repo_type": "space",
        },
        "provenance_path": f"szl_khipu/{PROVENANCE_NAME}",
        "provenance_schema": provenance["schema"],
        "provenance_sha256": provenance_sha256,
        "tree_sha256": tree_sha256,
    }


def _attach_space_evidence(
    staging: Path,
    provenance: dict,
    provenance_bytes: bytes,
) -> dict:
    """Write runtime evidence and the root census manifest before upload."""
    evidence_root = staging / "szl_khipu"
    evidence_root.mkdir(parents=True, exist_ok=True)
    provenance_sha256 = hashlib.sha256(provenance_bytes).hexdigest()
    deploy = _hub_deploy_manifest(provenance, provenance_sha256)
    if "hf_revision" in deploy:
        raise RuntimeError("refusing to fabricate a Hub revision in the deploy manifest")
    deploy_path = staging / DEPLOY_MANIFEST_NAME
    if deploy_path.exists() or (evidence_root / DEPLOY_MANIFEST_NAME).exists():
        raise RuntimeError("refusing to replace an existing deploy manifest")
    deploy_bytes = _write_json(deploy_path, deploy)
    if b'"hf_revision"' in deploy_bytes:
        raise RuntimeError("deploy manifest embedded a Hub revision")
    (evidence_root / PROVENANCE_NAME).write_bytes(provenance_bytes)
    deploy_manifest_sha256 = hashlib.sha256(deploy_bytes).hexdigest()
    build_info = {
        "schema": "szl.hf-build-info/v3",
        **_identity(),
        "manifest_sha256": provenance_sha256,
        "tree_sha256": provenance["tree_sha256"],
        "deploy_manifest_path": DEPLOY_MANIFEST_NAME,
        "deploy_manifest_sha256": deploy_manifest_sha256,
    }
    _write_json(evidence_root / "build-info.json", build_info)
    return {
        "manifest_sha256": provenance_sha256,
        "deploy_manifest_sha256": deploy_manifest_sha256,
        "build_info": build_info,
    }


def _publish_space(
    api,
    provenance_path: Path,
    receipt_path: Path,
    github_output: str | None,
    repo_id: str,
    parent: str, deletions: list[str], download, *, nano_updates=(),
) -> dict:
    """Upload one Space commit that already contains the census manifest."""
    if repo_id != HF_REPOSITORY:
        raise RuntimeError("Space publication target is not the governed repository")
    staging = _stage_space()
    try:
        manifest, manifest_bytes = _validated_provenance(staging, provenance_path)
        evidence = _attach_space_evidence(staging, manifest, manifest_bytes)
        deploy_path = staging / DEPLOY_MANIFEST_NAME
        deployed = json.loads(deploy_path.read_text(encoding="utf-8"))
        if deployed.get("source_revision") != manifest["source_commit"]:
            raise RuntimeError("deploy manifest is not bound to the immutable source commit")
        if "hf_revision" in deployed:
            raise RuntimeError("refusing to upload a deploy manifest that names a Hub revision")
        attested = {item["path"] for item in manifest["files"]}
        if DEPLOY_MANIFEST_NAME in attested or f"szl_khipu/{DEPLOY_MANIFEST_NAME}" in attested:
            raise RuntimeError("deploy manifest must stay outside the attested runtime tree")
        print("uploading hologram space", repo_id, flush=True)
        commit_info = api.upload_folder(
            folder_path=str(staging),
            repo_id=repo_id,
            repo_type="space",
            commit_message="source-bound hologram + package",
            parent_commit=parent,
            delete_patterns=deletions,
        )
        hf_revision = str(getattr(commit_info, "oid", "")).lower()
        if not SHA40.fullmatch(hf_revision):
            raise RuntimeError("Hugging Face upload did not return an immutable commit")
        if json.loads(deploy_path.read_text(encoding="utf-8")).get("hf_revision"):
            raise RuntimeError("upload revision leaked into the committed deploy manifest")
        artifact_name = _deployment_artifact_name(
            manifest["workflow_run_attempt"],
            evidence["manifest_sha256"],
            hf_revision,
        )
        names = {p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()}
        observed = set(api.list_repo_files(repo_id, repo_type="space", revision=hf_revision))
        if not names.issubset(observed) or set(deletions).intersection(observed):
            raise RuntimeError("Space file set differs from staged release")
        with tempfile.TemporaryDirectory(prefix="khipu-space-readback-") as cache:
            for name in sorted(names):
                local = download(repo_id=repo_id, repo_type="space", filename=name,
                                 revision=hf_revision, token=api.token, cache_dir=cache)
                if Path(local).read_bytes() != (staging / name).read_bytes():
                    raise RuntimeError(f"Space byte mismatch: {name}")
        if _provider_parent(api, "space", repo_id) != hf_revision:
            raise RuntimeError("Space head changed during readback")
        _publish_runtime_revision(api, repo_id, hf_revision)
        if _provider_parent(api, "space", repo_id) != hf_revision:
            raise RuntimeError("Space head changed while publishing the runtime revision")
        receipt = {
            "schema": "szl.hf-deployment-receipt/v3",
            **_identity(),
            "artifact_name": artifact_name,
            "manifest_sha256": evidence["manifest_sha256"],
            "tree_sha256": manifest["tree_sha256"],
            "hf_revision": hf_revision,
            "deploy_manifest_path": DEPLOY_MANIFEST_NAME,
            "deploy_manifest_sha256": evidence["deploy_manifest_sha256"],
            "previous_hf_revision": parent,
            "verified_nano_updates": list(nano_updates),
        }
        _write_json(receipt_path, receipt)
        if github_output:
            _append_github_output(Path(github_output), artifact_name)
        print(
            "uploaded source-bound hologram",
            repo_id,
            hf_revision,
            artifact_name,
            flush=True,
        )
        return receipt
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _validated_provenance(staging: Path, path: Path) -> tuple[dict, bytes]:
    try:
        encoded = path.read_bytes()
        supplied = json.loads(encoded.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"deployment provenance unavailable: {exc}") from exc
    expected = _deployment_manifest(staging)
    if supplied != expected:
        raise RuntimeError("deployment provenance does not match the exact staged tree")
    return supplied, encoded


def validate_provenance(path: Path) -> dict:
    staging = _stage_space()
    try:
        manifest, _encoded = _validated_provenance(staging, path)
        return manifest
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _put(api, repo: str, local: Path, dest: str, kind: str | None, message: str) -> None:
    # The legacy model is documentation-only and has no admitted writer.
    # Reject before checking local files so even a missing source cannot hide
    # a forbidden target behind the historical "skip missing" behavior.
    # Hugging Face treats a missing repo_type as the model repository type.
    if kind in (None, "model") and repo.casefold() == LEGACY_KERNEL_CARD_REPOSITORY.casefold():
        raise RuntimeError("LEGACY_KERNEL_CARD_HOLD: automatic publication is not authorized")
    if not local.is_file():
        print("skip missing", local, file=sys.stderr)
        return
    print("uploading", dest, "->", repo, flush=True)
    api.upload_file(
        path_or_fileobj=str(local),
        path_in_repo=dest,
        repo_id=repo,
        repo_type=kind,
        commit_message=message,
    )
    print("uploaded", dest, "->", repo, flush=True)


def _git(*arguments: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(ROOT), *arguments],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ).stdout


def _stage_model_source() -> tuple[Path, dict]:
    """Stage only the maintained software scope from immutable Git blobs.

    The Hub model repository also contains historical artifacts. They remain
    untouched and outside this package parity claim.
    """
    identity = _identity()
    source = identity["source_commit"]
    if _git("rev-parse", "HEAD").decode().strip() != source:
        raise RuntimeError("model publication source must equal checked-out HEAD")
    tree = _git("rev-parse", f"{source}^{{tree}}").decode().strip()
    records = _git("ls-tree", "-rz", "--full-tree", source, "--",
                   *MODEL_ROOT_FILES, "szl_khipu", MODEL_CARD_SOURCE).split(b"\0")
    staging = Path(tempfile.mkdtemp(prefix="szl-khipu-model-"))
    try:
        files = []
        total = 0
        for record in filter(None, records):
            metadata, raw_path = record.split(b"\t", 1)
            mode, kind, blob = metadata.decode("ascii").split()
            source_path = raw_path.decode("utf-8")
            if source_path == "README.md":
                continue
            name = "README.md" if source_path == MODEL_CARD_SOURCE else source_path
            path = PurePosixPath(name)
            if (mode not in ("100644", "100755") or kind != "blob"
                    or path.is_absolute() or ".." in path.parts or "\\" in name
                    or ":" in name or "__pycache__" in path.parts
                    or name.endswith((".pyc", ".pyo"))
                    or not (name in MODEL_ROOT_FILES or name.startswith("szl_khipu/"))):
                raise RuntimeError(f"unsafe model source entry: {name}")
            size = int(_git("cat-file", "-s", blob))
            total += size
            if size > 8 * 1024 * 1024 or total > 32 * 1024 * 1024:
                raise RuntimeError("model software mirror exceeds the bounded size")
            content = _git("cat-file", "blob", blob)
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            files.append({"path": name, "source_path": source_path, "git_blob": blob, "size": len(content),
                          "sha256": hashlib.sha256(content).hexdigest()})
        required = {*MODEL_ROOT_FILES, "szl_khipu/__init__.py",
                    "szl_khipu/train/receipt_agent.py"}
        if not required.issubset({item["path"] for item in files}):
            raise RuntimeError("required canonical model package source is missing")
        manifest = {
            "schema": "szl.hf-model-software-source/v1",
            **identity,
            "source_tree": tree,
            "repo_type": "model",
            "scope": [*MODEL_ROOT_FILES, "szl_khipu/"],
            "unmanaged_hub_files": "preserved; not attested",
            "trained_checkpoint_claimed": False,
            "files": sorted(files, key=lambda item: item["path"]),
        }
        _write_json(staging / MODEL_BINDING_NAME, manifest)
        return staging, manifest
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _publish_model_source(api, download, parent: str, deletions: list[str]) -> dict:
    """Atomically update the package, then verify every byte at the returned SHA."""
    staging, manifest = _stage_model_source()
    try:
        if not SHA40.fullmatch(parent):
            raise RuntimeError("model parent revision is not immutable")
        result = api.upload_folder(
            repo_id=HF_REPOSITORY, repo_type="model", folder_path=str(staging),
            parent_commit=parent,
            commit_message=f"mirror canonical software {manifest['source_commit']}",
            delete_patterns=deletions,
        )
        revision = str(getattr(result, "oid", "")).lower()
        if not SHA40.fullmatch(revision):
            raise RuntimeError("model upload did not return an immutable commit")
        expected = {item["path"] for item in manifest["files"]} | {MODEL_BINDING_NAME}
        observed = set(api.list_repo_files(
            HF_REPOSITORY, repo_type="model", revision=revision))
        managed = {name for name in observed if name.startswith("szl_khipu/")
                   or name in MODEL_ROOT_FILES or name == MODEL_BINDING_NAME}
        if managed != expected:
            raise RuntimeError("model software file set differs from canonical source")
        with tempfile.TemporaryDirectory(prefix="szl-khipu-model-readback-") as directory:
            for name in sorted(expected):
                resolved = download(
                    repo_id=HF_REPOSITORY, repo_type="model", filename=name,
                    revision=revision, token=api.token, local_dir=directory,
                )
                if Path(resolved).read_bytes() != (staging / name).read_bytes():
                    raise RuntimeError(f"model software byte mismatch: {name}")
        if str(api.model_info(HF_REPOSITORY).sha).lower() != revision:
            raise RuntimeError("model head changed during immutable readback")
        receipt = {
            "schema": "szl.hf-model-software-receipt/v1",
            **_identity(), "repo_type": "model", "hf_revision": revision,
            "previous_hf_revision": parent, "source_tree": manifest["source_tree"],
            "manifest_sha256": hashlib.sha256(
                (staging / MODEL_BINDING_NAME).read_bytes()).hexdigest(),
            "verified_file_count": len(expected), "byte_parity_verified": True,
            "scope": manifest["scope"], "trained_checkpoint_claimed": False,
            "unmanaged_hub_files": manifest["unmanaged_hub_files"],
        }
        _write_json(Path(MODEL_RECEIPT_NAME), receipt)
        print("verified canonical model software", revision, flush=True)
        return receipt
    finally:
        shutil.rmtree(staging, ignore_errors=True)


NANO_ARCHIVES = {
    "TinyKhipu-Nano": "tiny_khipu.npz",
    "ReceiptAgent-Nano": "receipt_agent.npz",
    "Moons-Nano": "moons.npz",
    "MiniEmbed-Nano": "mini_embed.npz",
}
LEGACY_CARD_REPO = "SZLHOLDINGS/szl-khipu-kernels"


def _source_range() -> tuple[str | None, str]:
    source = _identity()["source_commit"]
    if _git("rev-parse", "HEAD").decode().strip() != source:
        raise RuntimeError("publisher checkout differs from source commit")
    event = os.environ.get("GITHUB_EVENT_NAME")
    if event == "repository_dispatch":
        # Dispatch replays only the canonical software and Space binding.
        return None, source
    if event != "push":
        raise RuntimeError("unsupported provider publication event")
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    before = payload.get("before")
    if (not isinstance(before, str) or not SHA40.fullmatch(before) or
            before == "0" * 40 or payload.get("after") != source or
            payload.get("ref") != "refs/heads/main" or payload.get("forced") is not False):
        raise RuntimeError("ambiguous protected push range")
    _git("merge-base", "--is-ancestor", before, source)
    return before, source


def _requires_release(output: Path) -> None:
    before, source = _source_range()
    inputs = [*MODEL_ROOT_FILES, MODEL_CARD_SOURCE, "szl_khipu", "space", "artifacts",
              *(f"hf/{slug}/README.md" for slug in NANO_ARCHIVES)]
    required = before is None or bool(_git("diff", "--no-renames", "--name-only", "-z",
                                           before, source, "--", *inputs))
    with output.open("a", encoding="utf-8") as stream:
        stream.write(f"release_required={str(required).lower()}\n")
    print("Provider release required." if required else
          "No managed deployment inputs changed. No provider release on this push.")


def _nano_blob(revision: str, name: str) -> bytes:
    entry = _git("ls-tree", "-z", revision, "--", name).split(b"\0")
    if len(entry) != 2 or not entry[0].startswith(b"100644 blob "):
        raise RuntimeError(f"expected a regular Nano source blob: {name}")
    meta, path = entry[0].split(b"\t", 1)
    oid = meta.split()[2].decode("ascii")
    if path.decode("utf-8") != name or int(_git("cat-file", "-s", oid)) > 16 * 1024 * 1024:
        raise RuntimeError(f"invalid or oversized Nano source: {name}")
    return _git("cat-file", "blob", oid)


def _provider_parent(api, kind: str, repo: str) -> str:
    parent = api.repo_info(repo_id=repo, repo_type=kind).sha
    if not isinstance(parent, str) or not SHA40.fullmatch(parent):
        raise RuntimeError(f"invalid provider parent for {kind}/{repo}")
    return parent


def _remote_bytes(api, download, repo: str, path: str, parent: str, cache: str) -> bytes:
    file = download(repo_id=repo, repo_type="model", filename=path, revision=parent,
                    token=api.token, cache_dir=cache)
    with Path(file).open("rb") as stream:
        content = stream.read(16 * 1024 * 1024 + 1)
    if len(content) > 16 * 1024 * 1024:
        raise RuntimeError(f"remote Nano file exceeds bound: {repo}/{path}")
    return content


def _release_plan(api, download):
    """Observe all seven targets before any write; a shared card is always read-only."""
    before, source = _source_range()
    changed = set()
    if before:
        changed = {p.decode("utf-8") for p in _git("diff", "--no-renames", "--name-only",
                       "-z", before, source, "--", "hf", "artifacts").split(b"\0") if p}
    plan = {}
    with tempfile.TemporaryDirectory(prefix="khipu-provider-preflight-") as cache:
        for slug, archive in NANO_ARCHIVES.items():
            repo = f"SZLHOLDINGS/{slug}"
            parent = _provider_parent(api, "model", repo)
            files = {}
            routes = {f"hf/{slug}/README.md": "README.md", f"artifacts/{archive}": archive,
                      "artifacts/TRAINING_RECEIPT.json": "TRAINING_RECEIPT.json"}
            for local, remote in routes.items():
                if local not in changed:
                    continue
                old = _nano_blob(before, local)
                new = _nano_blob(source, local)
                observed = _remote_bytes(api, download, repo, remote, parent, cache)
                if observed == new:
                    continue
                if observed != old:
                    raise RuntimeError(f"independent provider edit blocks {repo}/{remote}")
                files[remote] = new
            plan[("model", repo)] = (parent, files)
        for kind, repo in (("model", LEGACY_CARD_REPO), ("model", HF_REPOSITORY),
                           ("space", HF_REPOSITORY)):
            plan[(kind, repo)] = (_provider_parent(api, kind, repo), {})
    return plan


def _plan_summary(plan):
    return [{"type": kind, "repository": repo, "parent": parent,
             "operation": "canonical" if repo == HF_REPOSITORY else "update" if files else "preserve",
             "paths": sorted(files)}
            for (kind, repo), (parent, files) in plan.items()]


def _check_write_access(api, plan):
    """Validate only destinations this release will mutate. Never touch the held card."""
    targets = {(kind, HF_REPOSITORY) for kind in ("model", "space")}
    nanos = {("model", f"SZLHOLDINGS/{slug}") for slug in NANO_ARCHIVES}
    expected = targets | nanos | {("model", LEGACY_CARD_REPO)}
    if set(plan) != expected or plan[("model", LEGACY_CARD_REPO)][1]:
        raise RuntimeError("invalid Hub release scope, no writes attempted")
    targets.update(key for key in nanos if plan[key][1])
    for kind, repo in sorted(targets):
        try:
            response = api.auth_check(repo_id=repo, repo_type=kind, write=True)
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status}" if type(status) is int else "unverified"
            raise RuntimeError(
                f"Hub write access failed for {kind}/{repo} ({detail}), no writes attempted"
            ) from None
        # The pinned hub client returns None on success and raises on denial.
        if response is not None:
            raise RuntimeError(f"Hub write access unverified for {kind}/{repo}, no writes attempted")


def _unique_record(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise RuntimeError("duplicate field in historical training receipt")
    return record


def _check_nano_sources(source, manifest=None):
    """Bind the four synthetic fixtures to committed and staged receipt bytes."""
    name = "artifacts/TRAINING_RECEIPT.json"
    raw = _nano_blob(source, name)
    receipt = json.loads(raw, object_pairs_hook=_unique_record)
    records = receipt.get("artifacts") if isinstance(receipt, dict) else None
    if (not isinstance(records, dict) or set(records) != set(NANO_ARCHIVES.values())
            or receipt.get("proven_trust") is not False or "energy_j" not in receipt
            or receipt["energy_j"] is not None or receipt.get("energy_status") != "UNAVAILABLE"):
        raise RuntimeError("invalid historical training receipt")
    digests = {name: hashlib.sha256(raw).hexdigest()}
    for archive, record in records.items():
        path = f"artifacts/{archive}"
        content = _nano_blob(source, path)
        digest = hashlib.sha256(content).hexdigest()
        if not content or not isinstance(record, dict) or record.get("sha256") != digest:
            raise RuntimeError(f"historical receipt digest mismatch for {archive}")
        digests[path] = digest
    if manifest is not None:
        staged = {item["path"]: item["sha256"] for item in manifest["files"]}
        if any(staged.get(path) != digest for path, digest in digests.items()):
            raise RuntimeError("Space fixtures differ from committed training receipt or archives")


def _publish_nanos(api, download, add, plan):
    """Publish only Git-reviewed Nano file changes against their preflight parent."""
    verified = []
    with tempfile.TemporaryDirectory(prefix="khipu-nano-readback-") as cache:
        for slug in NANO_ARCHIVES:
            repo = f"SZLHOLDINGS/{slug}"
            parent, files = plan[("model", repo)]
            if not files:
                continue
            result = api.create_commit(repo_id=repo, repo_type="model", parent_commit=parent,
                operations=[add(path_in_repo=name, path_or_fileobj=data) for name, data in files.items()],
                commit_message=f"Khipu approved Nano delta {os.environ['GITHUB_SHA']}")
            revision = getattr(result, "oid", None)
            if not isinstance(revision, str) or not SHA40.fullmatch(revision):
                raise RuntimeError(f"missing Nano revision for {repo}")
            for name, data in files.items():
                if _remote_bytes(api, download, repo, name, revision, cache) != data:
                    raise RuntimeError(f"immutable Nano readback failed: {repo}/{name}")
            if _provider_parent(api, "model", repo) != revision:
                raise RuntimeError(f"Nano head changed during readback: {repo}")
            verified.append({
                "repo_id": repo, "previous_hf_revision": parent, "hf_revision": revision,
                "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
            })
    return verified


def _matches_provider_blob(entry, data):
    if entry.lfs:
        return entry.lfs.sha256 == hashlib.sha256(data).hexdigest()
    header = b"blob " + str(len(data)).encode("ascii") + b"\0"
    return entry.blob_id == hashlib.sha1(header + data, usedforsecurity=False).hexdigest()


def _canonical_deletions(api, download, kind, parent, source):
    """Verify prior managed bytes and permit only exact old canonical paths to be retired."""
    space = kind == "space"
    prefixes = ("artifacts/", "szl_khipu/") if space else ("szl_khipu/",)
    binding = f"szl_khipu/{PROVENANCE_NAME}" if space else MODEL_BINDING_NAME
    schema = "szl.hf-deployment-tree/v3" if space else "szl.hf-model-software-source/v1"
    generated = {binding, "szl_khipu/build-info.json", DEPLOY_MANIFEST_NAME} if space else {binding}
    entries = {item.path: item for item in api.list_repo_tree(
        HF_REPOSITORY, repo_type=kind, revision=parent, recursive=True) if hasattr(item, "blob_id")}
    with tempfile.TemporaryDirectory(prefix="khipu-source-binding-") as cache:
        file = download(repo_id=HF_REPOSITORY, repo_type=kind, filename=binding,
                        revision=parent, token=api.token, cache_dir=cache)
        with Path(file).open("rb") as stream:
            raw = stream.read(1_048_577)
        if len(raw) > 1_048_576:
            raise RuntimeError("prior source binding exceeds size limit")
        manifest = json.loads(raw)
    previous = manifest.get("source_commit")
    if (manifest.get("schema") != schema or manifest.get("source_repository") != SOURCE_REPOSITORY or
            manifest.get("hf_repository") != HF_REPOSITORY or not isinstance(previous, str) or
            not SHA40.fullmatch(previous)):
        raise RuntimeError("unknown prior canonical source")
    _git("merge-base", "--is-ancestor", previous, source)
    records = {item["path"]: item["sha256"] for item in manifest["files"]}
    prior_source = {item["path"]: item.get("source_path", item["path"]) for item in manifest["files"]}
    if len(records) != len(manifest["files"]):
        raise RuntimeError("duplicate prior source binding entries")
    # The Space runtime manifest excludes these two Docker build inputs.
    if space:
        records.update({"Dockerfile": None, "README.md": None})
    roots = {"Dockerfile", "README.md", *RUNTIME_ROOT_FILES} if space else set(MODEL_ROOT_FILES)
    staged = _stage_space() if space else _stage_model_source()[0]
    try:
        desired = {p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file()}
        managed = {p for p in entries if p in roots or p.startswith(prefixes)} - generated
        deletions = []
        conflicts = []
        for name in sorted(managed | set(records)):
            if (not name.startswith(prefixes) and name not in roots) or ".." in PurePosixPath(name).parts:
                raise RuntimeError(f"unexpected managed path: {name}")
            if name not in records:
                if name not in desired or not _matches_provider_blob(entries[name], (staged / name).read_bytes()):
                    conflicts.append(f"unowned path {name}")
                continue
            if name not in entries:
                if name in desired:
                    conflicts.append(f"provider deletion {name}")
                continue
            git_path = f"space/{name}" if space and name in roots else name
            if not space and prior_source[name] != name:
                if name != "README.md" or prior_source[name] != MODEL_CARD_SOURCE:
                    raise RuntimeError(f"unexpected prior source mapping: {name}")
                git_path = MODEL_CARD_SOURCE
            old = _git("cat-file", "blob", f"{previous}:{git_path}")
            if records[name] is not None and hashlib.sha256(old).hexdigest() != records[name]:
                raise RuntimeError(f"prior binding differs from Git source: {name}")
            if not _matches_provider_blob(entries[name], old):
                if name in desired and _matches_provider_blob(entries[name], (staged / name).read_bytes()):
                    continue
                conflicts.append(f"independent provider edit {name}")
                continue
            if name not in desired:
                if not re.fullmatch(r"[a-zA-Z0-9_./-]+", name):
                    raise RuntimeError("provider deletion path is not literal")
                deletions.append(name)
        if conflicts:
            raise RuntimeError(", ".join(conflicts))
        return deletions
    finally:
        shutil.rmtree(staged)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--prepare-provenance",
        metavar="PATH",
        help="write the exact staged-tree manifest and exit without a Hub mutation",
    )
    mode.add_argument(
        "--validate-provenance",
        metavar="PATH",
        help="verify a staged-tree manifest and exit without a Hub mutation",
    )
    mode.add_argument(
        "--validate-model-source", action="store_true",
        help="verify immutable canonical model package staging without Hub access",
    )
    mode.add_argument(
        "--publication-policy",
        action="store_true",
        help="check required provider authority without contacting the Hub",
    )
    mode.add_argument(
        "--validate-workflow-authority",
        action="store_true",
        help="reject non-default-branch publication authority and exit",
    )
    mode.add_argument("--release-required", action="store_true",
                      help="evaluate the complete protected push range without provider access")
    mode.add_argument("--preflight", action="store_true",
                      help="read all seven destination heads and report planned changes")
    mode.add_argument("--check-hub-access", action="store_true",
                      help="verify write access for planned destinations without any uploads")
    parser.add_argument("--provenance-file", default=PROVENANCE_NAME)
    parser.add_argument("--receipt-file", default=RECEIPT_NAME)
    parser.add_argument(
        "--github-output",
        metavar="PATH",
        help="append the deterministic post-publish artifact name to a GitHub output file",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.release_required:
        if not args.github_output:
            raise RuntimeError("--release-required requires --github-output")
        _requires_release(Path(args.github_output))
        return 0
    if args.validate_model_source:
        staging, manifest = _stage_model_source()
        shutil.rmtree(staging)
        print("validated immutable model software", manifest["source_tree"])
        return 0
    if args.prepare_provenance:
        manifest = prepare_provenance(Path(args.prepare_provenance))
        print("prepared staged deployment tree", manifest["tree_sha256"])
        return 0
    if args.validate_provenance:
        manifest = validate_provenance(Path(args.validate_provenance))
        print("validated staged deployment tree", manifest["tree_sha256"])
        return 0
    if args.publication_policy:
        if not args.github_output:
            raise RuntimeError("--publication-policy requires --github-output")
        return _publication_policy(Path(args.github_output))
    if args.validate_workflow_authority:
        if not args.github_output:
            raise RuntimeError("--validate-workflow-authority requires --github-output")
        return _workflow_authority(Path(args.github_output))

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if not token and not args.preflight:
        print("HF_TOKEN unset — Hub publish blocked. GitHub remains the source.", file=sys.stderr)
        return 2
    from huggingface_hub import CommitOperationAdd, HfApi, hf_hub_download

    org = os.environ.get("HF_ORG", "SZLHOLDINGS")
    if org != "SZLHOLDINGS":
        raise RuntimeError("HF_ORG must remain the governed SZLHOLDINGS target")
    api = HfApi(token=token if token else False)
    plan = _release_plan(api, hf_hub_download)
    source = _identity()["source_commit"]
    parents = {kind: plan[(kind, HF_REPOSITORY)][0] for kind in ("model", "space")}
    deletions = {}
    blocks = {}
    for kind, parent in parents.items():
        try:
            deletions[kind] = _canonical_deletions(api, hf_hub_download, kind, parent, source)
        except RuntimeError as exc:
            blocks[kind] = str(exc)
    print(json.dumps({"targets": _plan_summary(plan), "canonical_deletions": deletions,
                      "blocked": blocks}, sort_keys=True), flush=True)
    # A source/runtime release must not overwrite the held legacy card. A later
    # card-only release needs its own reviewed source, parent and readback.
    print(f"HOLD: model/{LEGACY_KERNEL_CARD_REPOSITORY} is not published", flush=True)
    if blocks:
        raise RuntimeError("canonical provider preflight blocked; no writes attempted")
    if args.preflight:
        _check_nano_sources(source)
        return 0
    _check_write_access(api, plan)
    if args.check_hub_access:
        _check_nano_sources(source)
        print("Hub access verified for planned writes. No uploads attempted.")
        return 0
    provenance = validate_provenance(Path(args.provenance_file))
    _check_nano_sources(source, provenance)
    updates = _publish_nanos(api, hf_hub_download, CommitOperationAdd, plan)
    _publish_model_source(api, hf_hub_download, parents["model"], deletions["model"])
    _publish_space(api, Path(args.provenance_file).resolve(), Path(args.receipt_file).resolve(),
                   args.github_output, HF_REPOSITORY, parents["space"], deletions["space"],
                   hf_hub_download, nano_updates=updates)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
