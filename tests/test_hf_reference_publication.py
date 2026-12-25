# SPDX-License-Identifier: Apache-2.0
"""Offline tests of the complete governed publication entry point and its negative paths."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("references", ROOT / "scripts/publish_hf.py")
PUB = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PUB)
SOURCE = "e" * 40
PARENT = "a" * 40
REVISION = "b" * 40
TARGETS = [
    ("model", f"SZLHOLDINGS/{name}") for name in (
        "TinyKhipu-Nano", "ReceiptAgent-Nano", "Moons-Nano", "MiniEmbed-Nano",
        "szl-khipu-kernels", "szl-khipu",
    )
] + [("space", "SZLHOLDINGS/szl-khipu")]


@pytest.fixture
def hub(monkeypatch, tmp_path):
    api = Mock(token="test-only")
    api.repo_info.return_value.sha = PARENT
    api.model_info.return_value.sha = REVISION
    api.list_repo_files.side_effect = lambda repo, repo_type, revision: (
        [".gitattributes", "assets/banner.svg", "RESURRECTION_RECEIPT.json", "szl_khipu/a.py"]
        if repo_type == "model" else [".gitattributes", "server.py", "README.md"]
    )
    files = {}

    def upload(**kwargs):
        assert len(api.auth_check.call_args_list) == len(TARGETS)
        assert api.repo_info.call_count == len(TARGETS)
        assert kwargs["repo_type"] == "model"
        assert kwargs["parent_commit"] == PARENT
        assert "delete_patterns" not in kwargs
        folder = Path(kwargs["folder_path"])
        repo = kwargs["repo_id"]
        assert repo not in files
        files[repo] = {p.name: p.read_bytes() for p in folder.iterdir()}
        assert sorted(files[repo]) == kwargs["allow_patterns"]
        return SimpleNamespace(oid=REVISION)

    def download(**kwargs):
        assert kwargs["revision"] == REVISION
        assert kwargs["repo_type"] == "model"
        assert kwargs["force_download"] is True
        target = Path(kwargs["local_dir"]) / kwargs["filename"]
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(files[kwargs["repo_id"]][kwargs["filename"]])
        return target

    api.upload_folder.side_effect = upload
    sdk = SimpleNamespace(HfApi=Mock(return_value=api), hf_hub_download=Mock(side_effect=download))
    monkeypatch.setitem(sys.modules, "huggingface_hub", sdk)
    monkeypatch.setenv("HF_TOKEN", api.token)
    monkeypatch.setenv("HF_ORG", "SZLHOLDINGS")
    monkeypatch.setenv("GITHUB_SHA", SOURCE)
    monkeypatch.setenv("GITHUB_RUN_ID", "1")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setattr(PUB, "validate_provenance", Mock(return_value={"files": [{"path": "server.py"}]}))
    package = tmp_path / "staged-model"
    package.mkdir()
    model = {"files": [{"path": "szl_khipu/a.py"}]}
    monkeypatch.setattr(PUB, "_stage_model_source", Mock(return_value=(package, model)))
    monkeypatch.setattr(PUB, "_publish_model_source", Mock())
    monkeypatch.setattr(PUB, "_publish_space", Mock())
    return api, sdk, files


@pytest.fixture
def frozen(monkeypatch):
    """Minimal Git plumbing fixture; includes a digest for each committed archive."""
    blobs = {}
    for name, archive in PUB.REFERENCE_MODELS.items():
        blobs[f"hf/{name}/README.md"] = name.encode()
        if archive:
            blobs[f"artifacts/{archive}"] = archive.encode()
    metadata = {Path(k).name: {"sha256": hashlib.sha256(v).hexdigest()}
                for k, v in blobs.items() if k.endswith(".npz")}
    blobs["artifacts/TRAINING_RECEIPT.json"] = json.dumps({
        "artifacts": metadata, "proven_trust": False, "energy_j": None, "energy_status": "UNAVAILABLE",
    }).encode()

    def git(cmd, *args):
        if cmd == "rev-parse":
            return SOURCE.encode()
        if cmd == "ls-tree":
            assert args[1] == SOURCE
            return b"".join(f"100644 blob {i} {len(data)}\t{name}\0".encode()
                            for i, (name, data) in enumerate(blobs.items()))
        assert cmd == "cat-file" and args[0] == "blob"
        return list(blobs.values())[int(args[1])]

    monkeypatch.setattr(PUB, "_git", git)
    return blobs


def test_check_access_is_read_only_execution(hub):
    api, sdk, _ = hub
    assert PUB.main(["--check-hub-access"]) == 0
    assert api.auth_check.call_args_list == [
        call(repo_id=repo, repo_type=kind, write=True) for kind, repo in TARGETS
    ]
    assert {item[0] for item in api.method_calls} == {"auth_check", "repo_info"}
    sdk.hf_hub_download.assert_not_called()
    PUB._publish_model_source.assert_not_called()
    PUB._publish_space.assert_not_called()


@pytest.mark.parametrize("target", [0, 5, 6])
def test_denied_or_missing_destination_prevents_every_write(hub, frozen, target):
    api, _, _ = hub
    failure = RuntimeError("never echo provider message or test-only token")
    failure.response = SimpleNamespace(status_code=401)
    api.auth_check.side_effect = [None] * target + [failure]
    with pytest.raises(RuntimeError, match="HTTP 401") as result:
        PUB.main([])
    assert "test-only" not in str(result.value)
    assert TARGETS[target][1] in str(result.value)
    api.upload_folder.assert_not_called()
    api.upload_file.assert_not_called()
    PUB._publish_model_source.assert_not_called()
    PUB._publish_space.assert_not_called()


def test_unpinned_space_parent_prevents_earlier_model_writes(hub, frozen):
    api, _, _ = hub
    api.repo_info.side_effect = [SimpleNamespace(sha=PARENT)] * 6 + [SimpleNamespace(sha="main")]
    with pytest.raises(RuntimeError, match="immutable parent"):
        PUB.main([])
    api.upload_folder.assert_not_called()


def test_invalid_package_cannot_partially_publish_reference_files(hub, frozen):
    api, _, _ = hub
    PUB._stage_model_source.side_effect = RuntimeError("invalid canonical package")
    with pytest.raises(RuntimeError, match="invalid canonical package"):
        PUB.main([])
    assert api.method_calls == []


@pytest.mark.parametrize("kind,unexpected", [
    ("space", "old.py"), ("space", "assets/custom.html"), ("model", "szl_khipu/stale.py"),
    ("model", "szl_khipu"), ("model", "README.md/child"),
])
def test_unexpected_paths_hold_the_entire_batch_without_deletes(hub, frozen, kind, unexpected):
    api, _, _ = hub
    api.list_repo_files.side_effect = lambda repo, repo_type, revision: (
        [unexpected] if repo_type == kind else [".gitattributes"]
    )
    with pytest.raises(RuntimeError, match=f"unexpected {kind} paths"):
        PUB.main([])
    api.upload_folder.assert_not_called()
    api.delete_file.assert_not_called()
    PUB._publish_model_source.assert_not_called()
    PUB._publish_space.assert_not_called()


def test_provider_inventory_failure_blocks_first_publication(hub, frozen):
    api, _, _ = hub
    api.list_repo_files.side_effect = None
    api.list_repo_files.return_value = None
    with pytest.raises(RuntimeError, match="invalid model file inventory"):
        PUB.main([])
    api.upload_folder.assert_not_called()


@pytest.mark.parametrize("field,value", [
    ("proven_trust", "false"), ("proven_trust", 0), ("proven_trust", None),
    ("energy_j", "missing"), ("energy_status", "MEASURED"),
])
def test_malformed_or_missing_receipt_metadata_blocks_publication(hub, frozen, field, value):
    api, _, _ = hub
    label = "artifacts/TRAINING_RECEIPT.json"
    receipt = json.loads(frozen[label])
    if value == "missing":
        del receipt[field]
    else:
        receipt[field] = value
    frozen[label] = json.dumps(receipt).encode()
    with pytest.raises(RuntimeError, match="invalid reference training receipt"):
        PUB.main([])
    assert api.method_calls == []


@pytest.mark.parametrize("fault", ["missing", "tamper", "receipt"])
def test_missing_or_mismatched_fixture_fails_before_provider_access(hub, frozen, fault):
    api, _, _ = hub
    if fault == "missing":
        del frozen["hf/szl-khipu-kernels/README.md"]
    elif fault == "tamper":
        frozen["artifacts/mini_embed.npz"] = b"changed"
    else:
        frozen["artifacts/TRAINING_RECEIPT.json"] = b"{}"
    with pytest.raises(RuntimeError, match="missing required|receipt"):
        PUB.main([])
    assert api.method_calls == []


def test_bundles_are_verified_before_software_or_space(hub, frozen):
    api, sdk, files = hub
    assert PUB.main([]) == 0
    assert api.upload_folder.call_count == 5
    assert api.list_repo_files.call_args_list == [
        call(PUB.HF_REPOSITORY, repo_type=kind, revision=PARENT) for kind in ("model", "space")
    ]
    assert sdk.hf_hub_download.call_count == 13
    api.upload_file.assert_not_called()
    assert set(files) == {repo for _, repo in TARGETS[:5]}
    PUB._publish_model_source.assert_called_once()
    PUB._publish_space.assert_called_once()
    assert PUB._publish_space.call_args.kwargs["parent_commit"] == PARENT
    kwargs = PUB._publish_model_source.call_args.kwargs
    assert kwargs["parent_commit"] == PARENT
    assert not kwargs["prepared"][0].exists()
    assert len(kwargs["references"]) == 5
    for record in kwargs["references"]:
        repo = record["repo_id"]
        assert record["hf_revision"] == REVISION
        assert record["previous_hf_revision"] == PARENT
        assert record["sha256"] == {
            name: hashlib.sha256(data).hexdigest() for name, data in files[repo].items()
        }
        name = repo.split("/")[-1]
        assert files[repo]["README.md"] == frozen[f"hf/{name}/README.md"]
        if name == "szl-khipu-kernels":
            assert record["scope"] == "CARD_ONLY"
            assert set(files[repo]) == {"README.md"}
        else:
            assert record["scope"] == "SYNTHETIC_FIXTURE"
            archive = PUB.REFERENCE_MODELS[name]
            assert files[repo][archive] == frozen[f"artifacts/{archive}"]
            assert files[repo]["TRAINING_RECEIPT.json"] == frozen["artifacts/TRAINING_RECEIPT.json"]


@pytest.mark.parametrize("fault", ["tamper", "head", "oid", "conflict"])
def test_readback_failure_or_parent_conflict_stops_next_destination(hub, frozen, fault, tmp_path):
    api, sdk, _ = hub
    if fault == "tamper":
        path = tmp_path / "readback"
        path.write_bytes(b"altered")
        sdk.hf_hub_download.side_effect = lambda **kwargs: path
    elif fault == "head":
        api.model_info.return_value.sha = "d" * 40
    elif fault == "oid":
        api.upload_folder.side_effect = lambda **kwargs: SimpleNamespace(oid="main")
    else:
        api.upload_folder.side_effect = RuntimeError("parent conflict")
    with pytest.raises(RuntimeError, match="byte mismatch|head changed|immutable commit|parent conflict"):
        PUB.main([])
    assert api.upload_folder.call_count == 1
    PUB._publish_model_source.assert_not_called()
    PUB._publish_space.assert_not_called()
