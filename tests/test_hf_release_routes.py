# SPDX-License-Identifier: Apache-2.0
"""Recording providers exercise release routing, concurrent edits, and retries."""

import hashlib
import importlib.util
import json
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
    for _ in range(2):
        plan = publisher._release_plan(api, None)
        publisher._publish_nanos(api, None, lambda **kw: kw, plan)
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
