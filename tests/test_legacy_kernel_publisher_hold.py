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
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, archive in NANOS.items():
                card = root / "hf" / name / "README.md"
                card.parent.mkdir(parents=True)
                card.write_bytes(b"synthetic card\n")
                artifact = root / "artifacts" / archive
                artifact.parent.mkdir(exist_ok=True)
                artifact.write_bytes(b"synthetic archive\n")
            (root / "artifacts/TRAINING_RECEIPT.json").write_bytes(b"{}\n")
            held = root / "hf/szl-khipu-kernels/README.md"
            held.parent.mkdir(parents=True)
            held.write_bytes(b"held source must not be published\n")
            observed = []

            def upload(**kwargs):
                self.assertNotEqual(kwargs["repo_id"].casefold(), HELD.casefold())
                observed.append((kwargs["repo_id"], kwargs["path_in_repo"], kwargs["repo_type"]))

            api = mock.Mock()
            api.upload_file.side_effect = upload
            provider = ModuleType("huggingface_hub")
            provider.HfApi = mock.Mock(return_value=api)
            provider.hf_hub_download = mock.Mock(side_effect=AssertionError("unexpected download"))
            output = io.StringIO()
            with (
                mock.patch.object(PUBLISH, "ROOT", root),
                mock.patch.dict(os.environ, {"HF_TOKEN": "synthetic-test-token"}, clear=True),
                mock.patch.dict(sys.modules, {"huggingface_hub": provider}),
                mock.patch.object(PUBLISH, "_publish_model_source") as model,
                mock.patch.object(PUBLISH, "_publish_space") as space,
                mock.patch("socket.create_connection", side_effect=AssertionError("network forbidden")),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(PUBLISH.main([]), 0)
            expected = {
                (f"SZLHOLDINGS/{name}", path, "model")
                for name, archive in NANOS.items()
                for path in ("README.md", archive, "TRAINING_RECEIPT.json")
            }
            self.assertEqual(set(observed), expected)
            self.assertEqual(len(observed), len(expected))
            model.assert_called_once_with(api, provider.hf_hub_download)
            space.assert_called_once()
            self.assertEqual(space.call_args.args[-1], "SZLHOLDINGS/szl-khipu")
            self.assertIn("HOLD: model/" + HELD, output.getvalue())
            api.create_repo.assert_not_called()
            api.upload_folder.assert_not_called()
            api.create_commit.assert_not_called()
            api.delete_repo.assert_not_called()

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
