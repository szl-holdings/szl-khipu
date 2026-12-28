#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Offline checks for frontier_entry stages: no network, no GPU; the Hub and subprocesses are stubbed."""
import importlib, json, os, sys, tempfile, types
from unittest import TestCase, main, mock

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "frontier_openprob")


class FakeApi:
    def __init__(self, *a, **k): self.uploads = []; self.folders = []; self.folder_error = None
    def create_repo(self, *a, **k): pass
    def file_exists(self, *a, **k): return False
    def upload_file(self, path_or_fileobj, path_in_repo, **k): self.uploads.append((path_in_repo, path_or_fileobj))
    def upload_folder(self, **k):
        if self.folder_error: raise self.folder_error
        self.folders.append(k.get("path_in_repo"))


def fake_hub(snapshot_dir):
    hub = types.ModuleType("huggingface_hub"); api = FakeApi()
    hub.HfApi = lambda *a, **k: api
    hub.snapshot_download = lambda *a, **k: snapshot_dir
    return hub, api


def import_isolated(name):
    """Import a module from HERE without leaving it, or HERE, in sys.modules / sys.path."""
    sys.path.insert(0, HERE)
    try:
        sys.modules.pop(name, None)
        return importlib.import_module(name)
    finally:
        sys.path.remove(HERE)
        sys.modules.pop(name, None)


def done(api):
    return [json.loads(b) for p, b in api.uploads if p.endswith("/DONE.json")]


class EntryStages(TestCase):
    def run_stage(self, stage, snapshot_dir, train_rc=0, folder_error=None):
        hub, api = fake_hub(snapshot_dir)
        api.folder_error = folder_error
        mod = import_isolated("frontier_entry")
        calls = []
        env = {"FRONTIER_STAGE": stage, "FT_REPO": "org/adapter", "FRONTIER_RUN": "e600", "HF_TOKEN": "x"}
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), mock.patch.dict(os.environ, env), \
                mock.patch.object(mod.subprocess, "call", lambda cmd, **k: calls.append((cmd, k.get("env") or {})) or (train_rc if str(cmd[-1]).endswith("train_frontier.py") else 0)):
            mod.main()
        return api, calls

    def test_eval_stage_scores_hub_adapter_without_training(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "final"))
            with open(os.path.join(d, "final", "adapter_config.json"), "w") as fh:
                fh.write("{}")
            api, calls = self.run_stage("eval", d)
        scripts = [os.path.basename(c[0][1]) for c in calls if len(c[0]) > 1 and str(c[0][1]).endswith(".py")]
        self.assertNotIn("train_frontier.py", scripts)
        evals = [e for c, e in calls if str(c[1]).endswith("frontier_eval.py")]
        self.assertEqual(len(evals), 1)
        self.assertEqual(evals[0]["EV_ADAPTER_DIR"], os.path.join(d, "final"))
        self.assertEqual(done(api), [{"status": "MEASURED", "eval_rc": 0, "at": done(api)[0]["at"]}])
        self.assertTrue(all(p.startswith("eval/frontier-v1-e600/") for p, _ in api.uploads))

    def test_eval_stage_blocks_when_adapter_missing(self):
        with tempfile.TemporaryDirectory() as d:
            api, calls = self.run_stage("eval", d)
        self.assertFalse(any(str(c[1]).endswith("frontier_eval.py") for c, _ in calls))
        self.assertEqual(done(api), [{"status": "BLOCKED", "reason": "ADAPTER_NOT_FOUND final"}])

    def test_train_stage_still_trains_then_evaluates(self):
        api, calls = self.run_stage("train", "/nonexistent")
        order = [os.path.basename(str(c[1])) for c, _ in calls if str(c[1]).endswith(".py") and "probe" not in str(c[1])]
        self.assertEqual(order, ["train_frontier.py", "frontier_eval.py"])
        evals = [e for c, e in calls if str(c[1]).endswith("frontier_eval.py")]
        self.assertEqual(evals[0]["EV_ADAPTER_DIR"], "/tmp/ft/final")


    def test_upload_retry_goes_to_final_and_then_evaluates(self):
        api, calls = self.run_stage("train", "/nonexistent", train_rc=4)
        self.assertEqual(api.folders, ["final"])
        self.assertTrue(any(str(c[1]).endswith("frontier_eval.py") for c, _ in calls))
        self.assertEqual(done(api)[0]["status"], "MEASURED")

    def test_failed_upload_retry_blocks_without_measuring(self):
        api, calls = self.run_stage("train", "/nonexistent", train_rc=4, folder_error=RuntimeError("hub down"))
        self.assertFalse(any(str(c[1]).endswith("frontier_eval.py") for c, _ in calls))
        self.assertEqual(done(api), [{"status": "BLOCKED", "reason": "ADAPTER_UPLOAD_FAILED"}])


class CrashMarker(TestCase):
    def test_crash_writes_blocked_marker(self):
        hub, api = fake_hub("/nonexistent")
        mod = import_isolated("frontier_entry")
        env = {"FRONTIER_STAGE": "eval", "FT_REPO": "org/adapter", "FRONTIER_RUN": "e600", "HF_TOKEN": "x"}
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), mock.patch.dict(os.environ, env):
            mod.record_crash()
        self.assertEqual(api.uploads[0][0], "eval/frontier-v1-e600/DONE.json")
        self.assertEqual(json.loads(api.uploads[0][1]), {"status": "BLOCKED", "reason": "ENTRY_CRASH"})

    def test_crash_without_repo_writes_nothing(self):
        hub, api = fake_hub("/nonexistent")
        mod = import_isolated("frontier_entry")
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), mock.patch.dict(os.environ, {"FRONTIER_STAGE": "prep"}, clear=False):
            os.environ.pop("FT_REPO", None)
            mod.record_crash()
        self.assertEqual(api.uploads, [])


class MaxNewTokens(TestCase):
    def test_ev_max_new_overrides_default(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ABSTEVAL_OUT": d, "EV_MAX_NEW": "600"}):
            mod = import_isolated("run_eval")
            self.assertEqual(mod.MAX_NEW, 600)


if __name__ == "__main__":
    main()


class NoLeak(TestCase):
    def test_stubs_do_not_leak(self):
        EntryStages("test_train_stage_still_trains_then_evaluates").run_stage("train", "/nonexistent")
        self.assertNotIn("frontier_entry", sys.modules)
        hub = sys.modules.get("huggingface_hub")
        self.assertFalse(hub is not None and isinstance(getattr(hub, "HfApi", None), type(lambda: 0)))
