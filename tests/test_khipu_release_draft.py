"""Exercise the release signer offline. No credentials, writes to GitHub or live signing."""
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
SPEC = importlib.util.spec_from_file_location(
    "khipu_release_draft", GITHUB / "scripts/khipu_release_draft.py"
)
signer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(signer)
HEAD = "a" * 40
TAG = "v0.2.7"


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(chdir(self.work))
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_REPOSITORY": signer.REPO,
            "GITHUB_REF": "refs/tags/" + TAG,
            "GITHUB_REF_NAME": TAG,
            "GITHUB_SHA": HEAD,
        }, clear=True))
        self.project("0.2.7")
        self.calls = []
        self.releases = []
        self.content = {}
        self.remote_head = HEAD
        self.checkout = HEAD
        self.enterContext(patch.object(signer, "command", side_effect=self.command))

    def project(self, version):
        Path("pyproject.toml").write_text(
            f'[project]\nname="szl-khipu"\nversion="{version}"\n', encoding="utf-8"
        )

    def command(self, *args):
        self.calls.append(args)
        if args == ("git", "rev-parse", "HEAD"):
            return self.checkout.encode()
        if args[:2] == ("cosign", "sign-blob"):
            Path(args[args.index("--output-signature") + 1]).write_bytes(b"signature")
            Path(args[args.index("--output-certificate") + 1]).write_bytes(b"certificate")
            return b""
        if args[:2] == ("cosign", "verify-blob"):
            identity = f"https://github.com/{signer.REPO}/.github/workflows/release-sign.yml"
            self.assertIn(f"{identity}@refs/tags/{TAG}", args)
            self.assertIn("https://token.actions.githubusercontent.com", args)
            if Path(args[args.index("--signature") + 1]).read_bytes() != b"signature":
                raise subprocess.CalledProcessError(1, "cosign")
            return b""
        if args[:3] == ("gh", "release", "create"):
            self.assertIn("--draft", args)
            self.assertIn("--verify-tag", args)
            self.assertEqual(args[3], TAG)
            self.assertEqual(args[args.index("--target") + 1], HEAD)
            self.assertEqual(self.releases, [])
            assets = []
            for i, path in enumerate(map(Path, args[-3:]), 1):
                data = path.read_bytes()
                self.content[i] = data
                assets.append({"id": i, "name": path.name, "state": "uploaded", "size": len(data)})
            self.releases.append({"tag_name": TAG, "draft": True, "assets": assets})
            return b""
        if args[:2] == ("gh", "api"):
            prefix = f"repos/{signer.REPO}/"
            path = args[2].removeprefix(prefix)
            if path == f"git/ref/tags/{TAG}":
                return json.dumps({"ref": "refs/tags/" + TAG,
                                   "object": {"type": "tag", "sha": "b" * 40}})
            if path == "git/tags/" + "b" * 40:
                return json.dumps({"object": {"type": "commit", "sha": self.remote_head}})
            if path == "releases?per_page=100":
                self.assertEqual(args[3:], ("--paginate", "--slurp"))
                return json.dumps([[{"tag_name": "v0.2.4"}], self.releases])
            if path.startswith("releases/assets/"):
                self.assertIn("Accept: application/octet-stream", args)
                return self.content[int(path.split("/")[-1])]
        raise AssertionError(f"unexpected invocation {args}")

    def test_sign_before_create_then_read_back(self):
        signer.stage(self.work)
        operations = [a[:2] for a in self.calls if a[:2] != ("gh", "api")]
        self.assertEqual(operations, [
            ("git", "rev-parse"), ("cosign", "sign-blob"), ("cosign", "verify-blob"),
            ("gh", "release"), ("cosign", "verify-blob"),
        ])
        self.assertEqual(len([a for a in self.calls if "releases/assets/" in a[2]]), 3)

    def test_historical_tags_with_old_package_version(self):
        self.project("0.2.4")
        for tag in ("v0.2.5", "v0.2.6"):
            with self.subTest(tag=tag), patch.dict(os.environ, {
                "GITHUB_REF": "refs/tags/" + tag, "GITHUB_REF_NAME": tag,
            }), self.assertRaises(SystemExit):
                signer.stage(self.work)
        self.assertEqual(self.calls, [])

    def test_lightweight_tag_and_changed_upload(self):
        old_api = signer.api

        def lightweight(path, *options):
            if path.startswith("git/ref/"):
                return {"ref": "refs/tags/" + TAG, "object": {"type": "commit", "sha": HEAD}}
            response = old_api(path, *options)
            if path.startswith("releases?") and self.releases:
                self.content[2] = b"incorrect"
            return response

        with patch.object(signer, "api", side_effect=lightweight):
            with self.assertRaisesRegex(SystemExit, "readback mismatch"):
                signer.stage(self.work)

    def test_signing_failure_prevents_upload(self):
        with patch.object(signer, "verify", side_effect=subprocess.CalledProcessError(1, "cosign")):
            with self.assertRaises(subprocess.CalledProcessError):
                signer.stage(self.work)
        self.assertEqual(self.releases, [])

    def test_release_appearing_during_signing_stops_creation(self):
        with patch.object(signer, "lookup", side_effect=[None, {"tag_name": TAG}]):
            with self.assertRaisesRegex(SystemExit, "appeared"):
                signer.stage(self.work)
        self.assertEqual(self.releases, [])

    def test_wrong_repository(self):
        with patch.dict(os.environ, GITHUB_REPOSITORY="example/other"), self.assertRaises(SystemExit):
            signer.stage(self.work)
        self.assertEqual(self.calls, [])

    def test_branch_dispatch_rejected(self):
        with patch.dict(os.environ, GITHUB_REF="refs/heads/main"), self.assertRaises(SystemExit):
            signer.stage(self.work)
        self.assertEqual(self.calls, [])

    def test_checkout_must_match_event(self):
        self.checkout = "f" * 40
        with self.assertRaises(SystemExit):
            signer.stage(self.work)
        self.assertEqual(len(self.calls), 1)

    def test_remote_tag_moved_after_signing(self):
        with patch.object(signer, "verify", side_effect=lambda *_: setattr(self, "remote_head", "c" * 40)):
            with self.assertRaises(SystemExit):
                signer.stage(self.work)
        self.assertEqual(self.releases, [])

    def test_access_error_is_not_absence(self):
        with patch.object(signer, "lookup", side_effect=subprocess.CalledProcessError(1, "gh")):
            with self.assertRaises(subprocess.CalledProcessError):
                signer.stage(self.work)
        self.assertEqual(self.releases, [])

    def test_ambiguous_release(self):
        self.releases = [{"tag_name": TAG}] * 2
        with self.assertRaises(SystemExit):
            signer.stage(self.work)
        self.assertFalse(any(a[:2] == ("gh", "release") for a in self.calls))

    def test_published_release_only_verified(self):
        signer.stage(self.work)
        self.releases[0]["draft"] = False
        self.calls.clear()
        signer.stage(self.work)
        self.assertFalse(any(a[:2] == ("gh", "release") for a in self.calls))
        self.assertTrue(any(a[:2] == ("cosign", "verify-blob") for a in self.calls))

    def test_partial_release_never_overwritten(self):
        signer.stage(self.work)
        self.releases[0]["assets"].pop()
        self.calls.clear()
        with self.assertRaises(SystemExit):
            signer.stage(self.work)
        self.assertFalse(any(a[:2] == ("gh", "release") for a in self.calls))

    def test_existing_signature_failure(self):
        signer.stage(self.work)
        self.content[2] = b"incorrect"
        with self.assertRaises(subprocess.CalledProcessError):
            signer.stage(self.work)

    def test_wrong_manifest_head(self):
        signer.stage(self.work)
        self.content[1] = self.content[1].replace(HEAD.encode(), b"f" * 40)
        with self.assertRaisesRegex(SystemExit, "identity"):
            signer.stage(self.work)

    def test_workflow_separates_signing_and_publication(self):
        def workflow(name):
            return yaml.load((GITHUB / f"workflows/{name}.yml").read_text(), Loader=yaml.BaseLoader)

        steps = workflow("release-sign")["jobs"]["release"]["steps"]
        self.assertEqual(steps[-1]["run"], "python3 -I .github/scripts/khipu_release_draft.py")
        self.assertFalse(any("gh release create" in step.get("run", "") for step in steps))
        publisher = workflow("publish-pypi")
        self.assertEqual(publisher["on"]["release"]["types"], ["published"])
        self.assertEqual(publisher["jobs"]["publish"]["if"], "github.event_name == 'release'")
