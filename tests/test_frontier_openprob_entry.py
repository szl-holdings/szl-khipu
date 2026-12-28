#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Offline checks for frontier_entry stages: no network, no GPU; the Hub and subprocesses are stubbed."""
import importlib, json, os, sys, tempfile, types
from unittest import TestCase, main, mock

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "frontier_openprob")


class FakeApi:
    def __init__(self, *a, **k): self.uploads = []
    def create_repo(self, *a, **k): pass
    def file_exists(self, *a, **k): return False
    def upload_file(self, path_or_fileobj, path_in_repo, **k): self.uploads.append((path_in_repo, path_or_fileobj))
    def upload_folder(self, **k): pass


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
    def run_stage(self, stage, snapshot_dir):
        hub, api = fake_hub(snapshot_dir)
        mod = import_isolated("frontier_entry")
        calls = []
        env = {"FRONTIER_STAGE": stage, "FT_REPO": "org/adapter", "FRONTIER_RUN": "e600", "HF_TOKEN": "x"}
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), mock.patch.dict(os.environ, env), \
                mock.patch.object(mod.subprocess, "call", lambda cmd, **k: calls.append((cmd, k.get("env") or {})) or 0):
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


class MaxNewTokens(TestCase):
    def test_ev_max_new_overrides_default(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ABSTEVAL_OUT": d, "EV_MAX_NEW": "600"}):
            mod = import_isolated("run_eval")
            self.assertEqual(mod.MAX_NEW, 600)
            mod.LOGF.close()


if __name__ == "__main__":
    main()


class NoLeak(TestCase):
    def test_stubs_do_not_leak(self):
        EntryStages("test_train_stage_still_trains_then_evaluates").run_stage("train", "/nonexistent")
        self.assertNotIn("frontier_entry", sys.modules)
        hub = sys.modules.get("huggingface_hub")
        self.assertFalse(hub is not None and isinstance(getattr(hub, "HfApi", None), type(lambda: 0)))
