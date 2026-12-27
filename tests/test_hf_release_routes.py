# SPDX-License-Identifier: Apache-2.0
"""Recording providers exercise release routing, concurrent edits, and retries."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_routes", ROOT / "scripts/publish_hf.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
OLD = "a" * 40
NEW = "b" * 40
PARENT = "c" * 40
COMMIT = "d" * 40


def provider():
    api = mock.Mock(token=False)
    api.auth_check.return_value = None
    api.repo_info.return_value.sha = PARENT
    return api


def test_runtime_only_and_shared_card_have_zero_nano_writes(monkeypatch):
    for changed in (b"", b"hf/szl-khipu-kernels/README.md\0"):
        monkeypatch.setattr(publisher, "_source_range", lambda: (OLD, NEW))
        monkeypatch.setattr(publisher, "_git", lambda *args: changed)
        api, download = provider(), mock.Mock()
        plan = publisher._release_plan(api, download)
        assert len(plan) == 7 and api.repo_info.call_count == 7
        summary = publisher._plan_summary(plan)
        assert sum(row["operation"] == "canonical" for row in summary) == 2
        assert sum(row["operation"] == "preserve" for row in summary) == 5
        publisher._publish_nanos(api, download, mock.Mock(), plan)
        api.create_commit.assert_not_called()
        api.upload_folder.assert_not_called()
        download.assert_not_called()


def test_changed_file_is_atomic_and_retry_converges(monkeypatch):
    monkeypatch.setattr(publisher, "_source_range", lambda: (OLD, NEW))
    monkeypatch.setattr(publisher, "_git", lambda *args: b"artifacts/moons.npz\0")
    monkeypatch.setattr(publisher, "_nano_blob", lambda revision, _: revision.encode())
    monkeypatch.setenv("GITHUB_SHA", NEW)
    heads = {"current": PARENT}
    contents = {PARENT: OLD.encode()}
    target = "SZLHOLDINGS/Moons-Nano"
    api = provider()
    api.repo_info.side_effect = lambda **kw: SimpleNamespace(sha=heads["current"] if kw["repo_id"] == target else PARENT)
    def read(api, _, repo, name, rev, cache):
        assert repo == target and name == "moons.npz"
        return contents[rev]
    monkeypatch.setattr(publisher, "_remote_bytes", read)
    def commit(**kwargs):
        assert kwargs["repo_id"] == target
        assert kwargs["parent_commit"] == heads["current"]
        assert kwargs["operations"] == [{"path_in_repo": "moons.npz", "path_or_fileobj": NEW.encode()}]
        contents[COMMIT] = NEW.encode()
        heads["current"] = COMMIT
        return SimpleNamespace(oid=COMMIT)
    api.create_commit.side_effect = commit
    for attempt in range(2):
        plan = publisher._release_plan(api, None)
        verified = publisher._publish_nanos(api, None, lambda **kw: kw, plan)
        assert verified == ([] if attempt else [{
            "repo_id": target, "previous_hf_revision": PARENT, "hf_revision": COMMIT,
            "sha256": {"moons.npz": hashlib.sha256(NEW.encode()).hexdigest()},
        }])
    assert api.create_commit.call_count == 1
    contents[COMMIT] = b"independent provider edit"
    with pytest.raises(RuntimeError, match="independent provider edit"):
        publisher._release_plan(api, None)
    assert api.create_commit.call_count == 1


def test_invalid_seventh_parent_aborts_before_writes(monkeypatch):
    api = provider()
    api.repo_info.side_effect = [SimpleNamespace(sha=PARENT)] * 6 + [SimpleNamespace(sha="mutable")]
    monkeypatch.setattr(publisher, "_source_range", lambda: (None, NEW))
    with pytest.raises(RuntimeError, match="invalid provider parent"):
        publisher._release_plan(api, mock.Mock())
    api.create_commit.assert_not_called()
    api.upload_folder.assert_not_called()


@pytest.fixture
def route(monkeypatch):
    api = provider()
    module = SimpleNamespace(HfApi=mock.Mock(return_value=api), hf_hub_download=mock.Mock(),
                             CommitOperationAdd=mock.Mock())
    monkeypatch.setitem(sys.modules, "huggingface_hub", module)
    monkeypatch.setenv("HF_TOKEN", "synthetic")
    monkeypatch.setenv("GITHUB_SHA", NEW)
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setattr(publisher, "_source_range", lambda: (None, NEW))
    monkeypatch.setattr(publisher, "_nano_blob", lambda rev, name: (ROOT / name).read_bytes())
    monkeypatch.setattr(publisher, "_canonical_deletions", lambda *a: [])
    return api


@pytest.mark.parametrize("failure", ["denied", "exception", "no-backend", "unexpected"])
def test_last_write_access_failure_prevents_all_operations(route, failure, capsys):
    err = RuntimeError("must never echo provider secret")
    err.response = SimpleNamespace(status_code=403)
    if failure == "no-backend":
        del route.auth_check
    else:
        route.auth_check.side_effect = [None, {"denied": False, "exception": err, "unexpected": {}}[failure]]
    with pytest.raises(RuntimeError, match="no writes attempted") as raised:
        publisher.main([])
    captured = capsys.readouterr()
    assert "must never echo" not in str(raised.value) + captured.out + captured.err
    if failure == "exception":
        assert "HTTP 403" in str(raised.value)
    assert route.repo_info.call_count == 7
    route.create_commit.assert_not_called()
    route.upload_folder.assert_not_called()
    route.add_space_variable.assert_not_called()


@pytest.mark.parametrize("flag", ["--preflight", "--check-hub-access"])
def test_dry_modes_never_upload(route, flag):
    assert publisher.main([flag]) == 0
    assert route.auth_check.call_count == (2 if flag == "--check-hub-access" else 0)
    assert route.repo_info.call_count == 7
    route.create_commit.assert_not_called()
    route.upload_folder.assert_not_called()
    route.add_space_variable.assert_not_called()


def test_permissions_match_only_planned_mutations(route):
    plan = publisher._release_plan(route, None)
    target = "SZLHOLDINGS/Moons-Nano"
    plan[("model", target)] = (PARENT, {"README.md": b"approved change"})
    publisher._check_write_access(route, plan)
    assert route.auth_check.call_args_list == [
        mock.call(repo_id=target, repo_type="model", write=True),
        mock.call(repo_id=publisher.HF_REPOSITORY, repo_type="model", write=True),
        mock.call(repo_id=publisher.HF_REPOSITORY, repo_type="space", write=True),
    ]
    plan[("model", publisher.LEGACY_CARD_REPO)] = (PARENT, {"README.md": b"held"})
    with pytest.raises(RuntimeError, match="invalid Hub release scope"):
        publisher._check_write_access(route, plan)


@pytest.mark.parametrize("fault", ["archive", "trust", "energy", "duplicate", "staged", "provenance"])
def test_source_or_staging_mismatch_blocks_before_first_write(route, monkeypatch, tmp_path, fault):
    manifest = tmp_path / "provenance.json"
    publisher.prepare_provenance(manifest)
    contents = {p.name: p.read_bytes() for p in (ROOT / "artifacts").glob("*") if p.is_file()}
    receipt = "TRAINING_RECEIPT.json"
    data = json.loads(contents[receipt])
    if fault == "archive":
        contents["moons.npz"] = b"wrong"
    elif fault == "duplicate":
        contents[receipt] = b'{"energy_j": null,' + contents[receipt][1:]
    elif fault == "staged":
        contents[receipt] += b" "
    elif fault == "provenance":
        manifest.write_text("{}")
    else:
        data["energy_j" if fault == "energy" else "proven_trust"] = 1
        contents[receipt] = json.dumps(data).encode()
    monkeypatch.setattr(publisher, "_nano_blob", lambda rev, name: contents[Path(name).name])
    with pytest.raises(RuntimeError, match="receipt|provenance"):
        publisher.main(["--provenance-file", str(manifest)])
    route.create_commit.assert_not_called()
    route.upload_folder.assert_not_called()
    route.add_space_variable.assert_not_called()


@pytest.mark.parametrize("scenario", ["outside", "unowned", "stale", "edited", "missing"])
def test_canonical_preflight_preserves_unmanaged_and_detects_drift(monkeypatch, tmp_path, scenario):
    api = provider()
    data = b"prior canonical bytes"
    sha = hashlib.sha256(data).hexdigest()
    old_oid = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data,
                           usedforsecurity=False).hexdigest()
    staging = tmp_path / "stage"
    staging.mkdir()
    if scenario == "missing":
        (staging / "szl_khipu").mkdir()
        (staging / "szl_khipu/old.py").write_bytes(data)
    monkeypatch.setattr(publisher, "_stage_model_source", lambda: (staging, {}))
    manifest = tmp_path / "parent.json"
    member = "szl_khipu/old.py"
    records = [{"path": member, "sha256": sha}] if scenario in ("stale", "edited", "missing") else []
    manifest.write_text(json.dumps({"schema": "szl.hf-model-software-source/v1",
        "source_repository": publisher.SOURCE_REPOSITORY, "hf_repository": publisher.HF_REPOSITORY,
        "source_commit": OLD, "files": records}))
    remote = [SimpleNamespace(path="outside-scope.txt", lfs=None, blob_id=old_oid)]
    if scenario in ("stale", "edited", "unowned"):
        remote.append(SimpleNamespace(path=member, lfs=None, blob_id="1"*40 if scenario == "edited" else old_oid))
    api.list_repo_tree.return_value = remote
    monkeypatch.setattr(publisher, "_git", lambda *args: data)
    def inspect():
        return publisher._canonical_deletions(api, lambda **kw: manifest, "model", PARENT, NEW)
    if scenario in ("edited", "unowned", "missing"):
        with pytest.raises(RuntimeError):
            inspect()
    else:
        assert inspect() == ([member] if scenario == "stale" else [])
    api.upload_folder.assert_not_called()


def test_source_range_rejects_forced_push_or_spoofed_head(monkeypatch, tmp_path):
    event = tmp_path / "event.json"
    monkeypatch.setattr(publisher, "_identity", lambda: {"source_commit": NEW})
    monkeypatch.setattr(publisher, "_git", lambda *args: NEW.encode())
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    good = {"before": OLD, "after": NEW, "ref": "refs/heads/main", "forced": False}
    for change in ({"forced": True}, {"after": OLD}, {"before": "0"*40}, {"ref": "refs/heads/other"}):
        event.write_text(json.dumps({**good, **change}))
        with pytest.raises(RuntimeError, match="ambiguous"):
            publisher._source_range()
    event.write_text(json.dumps(good))
    assert publisher._source_range() == (OLD, NEW)


def test_publisher_only_change_skips_release_without_skipping_offline_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(publisher, "_source_range", lambda: (OLD, NEW))
    def git(*args):
        inputs = args[args.index("--") + 1:]
        assert {"szl_khipu", "space", "artifacts"} <= set(inputs)
        assert "hf/szl-khipu-kernels/README.md" not in inputs and "scripts/publish_hf.py" not in inputs
        return b""
    monkeypatch.setattr(publisher, "_git", git)
    output = tmp_path / "github-output"
    publisher._requires_release(output)
    assert output.read_text() == "release_required=false\n"
    workflow = (ROOT / ".github/workflows/publish-hf.yml").read_text()
    assert "--release-required" in workflow and "steps.route.outputs.release_required == 'true'" in workflow
    monkeypatch.setattr(publisher, "_source_range", lambda: (None, NEW))
    publisher._requires_release(output)
    assert output.read_text().endswith("release_required=true\n")
