# SPDX-License-Identifier: Apache-2.0
"""The automatic release must never mutate the held legacy model repository."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
import unittest.mock as mock


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("held_card_publisher", ROOT / "scripts/publish_hf.py")
PUBLISH = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PUBLISH)
HELD = "SZLHOLDINGS/szl-khipu-kernels"
NANOS = {
    "TinyKhipu-Nano": "tiny_khipu.npz",
    "ReceiptAgent-Nano": "receipt_agent.npz",
    "Moons-Nano": "moons.npz",
    "MiniEmbed-Nano": "mini_embed.npz",
}


class LegacyKernelPublisherHoldTests(unittest.TestCase):
    def test_actual_main_preserves_other_scopes_without_touching_held_repository(self):
        # Publication is now scoped to reviewed inputs (#212). The automatic
        # entry point must still observe the held legacy card, report it HOLD,
        # and never write it, while canonical model and Space publication remain.
        source = "b" * 40
        parent = "c" * 40
        observed = []

        def record(kind):
            def _call(**kwargs):
                repo = kwargs.get("repo_id", "")
                self.assertNotEqual(str(repo).casefold(), HELD.casefold())
                observed.append((kind, repo, kwargs.get("repo_type")))
                result = mock.Mock()
                result.oid = "d" * 40
                return result
            return _call

        api = mock.Mock()
        api.token = False
        api.auth_check.return_value = None
        api.repo_info.return_value.sha = parent
        api.upload_file.side_effect = record("upload_file")
        api.upload_folder.side_effect = record("upload_folder")
        api.create_commit.side_effect = record("create_commit")
        provider = ModuleType("huggingface_hub")
        provider.HfApi = mock.Mock(return_value=api)
        provider.hf_hub_download = mock.Mock(side_effect=AssertionError("unexpected download"))
        provider.CommitOperationAdd = mock.Mock(side_effect=lambda **kwargs: kwargs)
        output = io.StringIO()
        with (
            mock.patch.dict(os.environ, {
                "HF_TOKEN": "synthetic-test-token",
                "GITHUB_SHA": source,
                "GITHUB_RUN_ID": "1",
                "GITHUB_RUN_ATTEMPT": "1",
            }, clear=True),
            mock.patch.dict(sys.modules, {"huggingface_hub": provider}),
            mock.patch.object(PUBLISH, "_source_range", return_value=(None, source)),
            mock.patch.object(PUBLISH, "_nano_blob", side_effect=lambda rev, name: (ROOT / name).read_bytes()),
            mock.patch.object(PUBLISH, "_canonical_deletions", return_value=[]),
            mock.patch.object(PUBLISH, "_publish_model_source") as model,
            mock.patch.object(PUBLISH, "_publish_space") as space,
            mock.patch("socket.create_connection", side_effect=AssertionError("network forbidden")),
            tempfile.TemporaryDirectory() as workdir,
            contextlib.redirect_stdout(output),
        ):
            manifest = Path(workdir) / "provenance.json"
            PUBLISH.prepare_provenance(manifest)
            self.assertEqual(PUBLISH.main(["--provenance-file", str(manifest)]), 0)
        self.assertEqual(api.auth_check.call_args_list, [
            mock.call(repo_id=PUBLISH.HF_REPOSITORY, repo_type=kind, write=True)
            for kind in ("model", "space")
        ])
        self.assertEqual(observed, [])
        model.assert_called_once()
        space.assert_called_once()
        self.assertEqual(space.call_args.args[4], "SZLHOLDINGS/szl-khipu")
        printed = output.getvalue()
        self.assertIn("HOLD: model/" + HELD, printed)
        self.assertIn('"repository": "SZLHOLDINGS/szl-khipu-kernels"', printed)
        self.assertIn('"operation": "preserve"', printed)
        observed_repos = [call.kwargs.get("repo_id") for call in api.repo_info.call_args_list]
        self.assertIn(HELD, observed_repos)
        api.create_repo.assert_not_called()
        api.upload_folder.assert_not_called()
        api.create_commit.assert_not_called()
        api.delete_repo.assert_not_called()
        api.upload_file.assert_not_called()

    def test_put_rejects_held_target_before_filesystem_or_provider_access(self):
        for repo in (HELD, HELD.lower(), HELD.upper()):
            for kind in (None, "model"):
                for destination in ("README.md", "weights.npz"):
                    with self.subTest(repo=repo, kind=kind, destination=destination):
                        api, local = mock.Mock(), mock.Mock()
                        with self.assertRaisesRegex(RuntimeError, "LEGACY_KERNEL_CARD_HOLD"):
                            PUBLISH._put(api, repo, local, destination, kind, "must refuse")
                        local.is_file.assert_not_called()
                        api.upload_file.assert_not_called()

    def test_unrelated_model_upload_retains_its_existing_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            card = Path(directory) / "README.md"
            card.write_bytes(b"synthetic\n")
            api = mock.Mock()
            with contextlib.redirect_stdout(io.StringIO()):
                PUBLISH._put(api, "SZLHOLDINGS/Moons-Nano", card, "README.md", "model", "card")
            api.upload_file.assert_called_once_with(
                path_or_fileobj=str(card), path_in_repo="README.md",
                repo_id="SZLHOLDINGS/Moons-Nano", repo_type="model", commit_message="card",
            )


if __name__ == "__main__":
    unittest.main()
