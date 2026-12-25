from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SERVER = _load("szl_khipu_space_server", ROOT / "space" / "server.py")
PUBLISH = _load("szl_khipu_publish_hf", ROOT / "scripts" / "publish_hf.py")
SOURCE_SHA = "a" * 40
HF_SHA = "c" * 40
IDENTITY_ENV = {
    "GITHUB_SHA": SOURCE_SHA,
    "GITHUB_RUN_ID": "123",
    "GITHUB_RUN_ATTEMPT": "2",
}


class SpaceSourceBindingTests(unittest.TestCase):
    def fixture(self, directory: str):
        root = Path(directory)
        (root / "server.py").write_text("print('bound')\n", encoding="utf-8")
        (root / "index.html").write_text("<h1>bound</h1>\n", encoding="utf-8")
        with mock.patch.dict(os.environ, IDENTITY_ENV, clear=True):
            manifest = PUBLISH._deployment_manifest(root)
        manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
        metadata = {
            "schema": "szl.hf-build-info/v3",
            **{
                key: manifest[key]
                for key in (
                    "source_repository",
                    "source_commit",
                    "hf_repository",
                    "workflow_name",
                    "workflow_run_id",
                    "workflow_run_attempt",
                    "artifact_name_prefix",
                )
            },
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "tree_sha256": manifest["tree_sha256"],
        }
        provenance = root / "hf-deployment-provenance.json"
        build_info = root / "build-info.json"
        provenance.write_bytes(manifest_bytes)
        build_info.write_text(json.dumps(metadata), encoding="utf-8")
        artifact_name = SERVER._deployment_artifact_name(metadata, HF_SHA)
        return root, provenance, build_info, metadata, artifact_name

    def resolve(
        self,
        *,
        mutate=None,
        github_error: Exception | None = None,
        running_revision: str | None = HF_SHA,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root, provenance, build_info, metadata, artifact_name = self.fixture(directory)
            if mutate is not None:
                mutate(root, provenance, build_info, metadata)
            github = (
                mock.Mock(side_effect=github_error)
                if github_error is not None
                else mock.Mock(return_value=(artifact_name, "b" * 64))
            )
            with (
                mock.patch.object(SERVER, "ROOT", root),
                mock.patch.object(SERVER, "BUILD_INFO", build_info),
                mock.patch.object(SERVER, "PROVENANCE", provenance),
                mock.patch.object(SERVER, "_github_evidence", github),
                mock.patch.object(
                    SERVER,
                    "_running_hf_revision",
                    return_value=running_revision,
                ),
            ):
                return SERVER._source_document("szl.build-info/v1")

    def test_provider_json_rejects_duplicate_and_nonfinite_evidence(self):
        samples = {
            "duplicate_root": (b'{"state":"READY","state":"BLOCKED"}', "duplicate"),
            "duplicate_nested": (b'{"source":{"commit":"a","commit":"b"}}', "duplicate"),
            "nan": (b'{"attempt":NaN}', "non-finite"),
            "infinity": (b'{"attempt":Infinity}', "non-finite"),
            "negative_infinity": (b'{"attempt":-Infinity}', "non-finite"),
        }
        with mock.patch.object(SERVER, "_url_bytes") as fetch:
            fetch.return_value = b'{"status":"READY","attempt":2}'
            self.assertEqual(SERVER._url_json("https://api.github.com/example")["attempt"], 2)
            for name, (raw, reason) in samples.items():
                with self.subTest(case=name):
                    fetch.return_value = raw
                    with self.assertRaisesRegex(ValueError, reason):
                        SERVER._url_json("https://api.github.com/example")

    def test_manifest_rejects_ambiguous_json_after_byte_digest_matches(self):
        for name, raw in {
            "duplicate": b'{"schema":"szl.hf-deployment-tree/v3","schema":"other"}',
            "nonfinite": b'{"schema":"szl.hf-deployment-tree/v3","size":NaN}',
        }.items():
            with self.subTest(case=name):
                metadata = {"manifest_sha256": hashlib.sha256(raw).hexdigest()}
                with self.assertRaisesRegex(ValueError, "duplicate|non-finite"):
                    SERVER._validated_manifest(metadata, raw)

    def test_build_info_refuses_ambiguous_json(self):
        with tempfile.TemporaryDirectory() as directory:
            info = Path(directory) / "build-info.json"
            info.write_bytes(b'{"schema":"szl.hf-build-info/v3","schema":"shadow"}')
            with mock.patch.object(SERVER, "BUILD_INFO", info):
                document, error = SERVER._source_document("szl.build-info/v1")
            self.assertEqual(document["state"], "UNKNOWN")
            self.assertIn("duplicate evidence JSON field", error)

    def test_exact_source_attempt_artifact_tree_and_hf_revision_are_bound(self):
        payload, error = self.resolve()
        self.assertIsNone(error)
        self.assertEqual(payload["state"], "SOURCE_BOUND_DEPLOYMENT")
        self.assertEqual(payload["source"]["commit"], SOURCE_SHA)
        self.assertEqual(payload["deployment"]["hf_revision"], HF_SHA)
        self.assertEqual(payload["deployment"]["workflow_run_attempt"], 2)
        self.assertIn("-attempt-2-", payload["deployment"]["artifact_name"])
        self.assertIn(
            f"-manifest-{payload['deployment']['manifest_sha256']}-hf-{HF_SHA}",
            payload["deployment"]["artifact_name"],
        )
        self.assertEqual(payload["deployment"]["artifact_sha256"], "b" * 64)
        self.assertRegex(payload["deployment"]["runtime_tree_sha256"], r"^[0-9a-f]{64}$")

    def test_missing_malformed_or_divergent_evidence_fails_closed(self):
        mutations = [
            lambda _root, _provenance, build, _metadata: build.unlink(),
            lambda _root, _provenance, build, metadata: build.write_text(
                json.dumps({**metadata, "source_commit": "main"}), encoding="utf-8"
            ),
            lambda _root, _provenance, build, metadata: build.write_text(
                json.dumps({**metadata, "artifact_name_prefix": "forged"}), encoding="utf-8"
            ),
            lambda root, _provenance, _build, _metadata: (root / "server.py").write_text(
                "print('tampered')\n", encoding="utf-8"
            ),
            lambda _root, provenance, _build, _metadata: provenance.write_text(
                "{}\n", encoding="utf-8"
            ),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                payload, error = self.resolve(mutate=mutation)
                self.assertEqual(payload["state"], "UNKNOWN")
                self.assertIsNotNone(error)

        payload, error = self.resolve(github_error=ValueError("forged artifact metadata"))
        self.assertEqual(payload["state"], "UNKNOWN")
        self.assertIn("forged artifact metadata", error)

        payload, error = self.resolve(running_revision=None)
        self.assertEqual(payload["state"], "UNKNOWN")
        self.assertIn("revision is unavailable", error)

    def test_mutable_hf_head_is_never_substituted_for_runtime_evidence(self):
        variable = SERVER.DEPLOYMENT_REVISION_VARIABLE
        for environment in ({}, {variable: "malformed"}, {"SPACE_COMMIT": HF_SHA}):
            with self.subTest(environment=environment):
                with (
                    mock.patch.dict(os.environ, environment, clear=True),
                    mock.patch.object(SERVER, "_url_json") as lookup,
                ):
                    self.assertIsNone(SERVER._running_hf_revision())
                    lookup.assert_not_called()
        with mock.patch.dict(os.environ, {variable: HF_SHA.upper()}, clear=True):
            self.assertEqual(SERVER._running_hf_revision(), HF_SHA)

    def test_publisher_sets_the_runtime_revision_variable(self):
        self.assertEqual(
            PUBLISH.DEPLOYMENT_REVISION_VARIABLE,
            SERVER.DEPLOYMENT_REVISION_VARIABLE,
        )
        api = mock.Mock()
        PUBLISH._publish_runtime_revision(
            api,
            "SZLHOLDINGS/szl-khipu",
            HF_SHA.upper(),
        )
        api.add_space_variable.assert_called_once_with(
            repo_id="SZLHOLDINGS/szl-khipu",
            key="SZL_DEPLOYED_HF_REVISION",
            value=HF_SHA,
        )

        api.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "immutable"):
            PUBLISH._publish_runtime_revision(
                api,
                "SZLHOLDINGS/szl-khipu",
                "main",
            )
        api.add_space_variable.assert_not_called()

    def test_public_metadata_binds_exact_attempt_manifest_and_hf_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            _root, _provenance, _build, metadata, artifact_name = self.fixture(directory)
            artifact_digest = "d" * 64
            run = {
                "id": 123,
                "run_attempt": 2,
                "head_sha": SOURCE_SHA,
                "head_branch": "main",
                "event": "repository_dispatch",
                "name": "publish-hf",
                "path": ".github/workflows/publish-hf.yml",
                "status": "completed",
                "conclusion": "success",
                "repository": {"full_name": "szl-holdings/szl-khipu"},
            }
            artifacts = {
                "artifacts": [
                    {
                        "id": 456,
                        "name": artifact_name,
                        "expired": False,
                        "digest": f"sha256:{artifact_digest}",
                        "workflow_run": {
                            "id": 123,
                            "head_branch": "main",
                            "head_sha": SOURCE_SHA,
                        },
                    }
                ]
            }
            with (
                mock.patch.object(SERVER, "_url_json", side_effect=[run, artifacts]) as lookup,
                mock.patch.object(SERVER, "_url_bytes") as raw_download,
            ):
                resolved_name, digest = SERVER._github_evidence(metadata, HF_SHA)
            self.assertEqual(resolved_name, artifact_name)
            self.assertEqual(digest, artifact_digest)
            self.assertEqual(
                lookup.call_args_list[0].args[0],
                "https://api.github.com/repos/szl-holdings/szl-khipu/actions/runs/123/attempts/2",
            )
            self.assertIn(f"name={artifact_name}", lookup.call_args_list[1].args[0])
            self.assertNotIn("/zip", lookup.call_args_list[1].args[0])
            raw_download.assert_not_called()

            push_run = {**run, "event": "push"}
            with mock.patch.object(
                SERVER,
                "_url_json",
                side_effect=[push_run, artifacts],
            ):
                self.assertEqual(
                    SERVER._github_evidence(metadata, HF_SHA),
                    (artifact_name, artifact_digest),
                )

            corruptions = []
            wrong_attempt = copy.deepcopy(run)
            wrong_attempt["run_attempt"] = 3
            corruptions.append((wrong_attempt, artifacts))
            failed_run = copy.deepcopy(run)
            failed_run["conclusion"] = "failure"
            corruptions.append((failed_run, artifacts))
            wrong_head = copy.deepcopy(run)
            wrong_head["head_sha"] = "e" * 40
            corruptions.append((wrong_head, artifacts))
            wrong_workflow = copy.deepcopy(run)
            wrong_workflow["path"] = ".github/workflows/other.yml"
            corruptions.append((wrong_workflow, artifacts))
            for stale_event in ("workflow_dispatch", "pull_request_target"):
                wrong_event = copy.deepcopy(run)
                wrong_event["event"] = stale_event
                corruptions.append((wrong_event, artifacts))
            expired = copy.deepcopy(artifacts)
            expired["artifacts"][0]["expired"] = True
            corruptions.append((run, expired))
            wrong_name = copy.deepcopy(artifacts)
            wrong_name["artifacts"][0]["name"] = artifact_name.replace(HF_SHA, "e" * 40)
            corruptions.append((run, wrong_name))
            wrong_artifact_head = copy.deepcopy(artifacts)
            wrong_artifact_head["artifacts"][0]["workflow_run"]["head_sha"] = "e" * 40
            corruptions.append((run, wrong_artifact_head))
            malformed_digest = copy.deepcopy(artifacts)
            malformed_digest["artifacts"][0]["digest"] = "sha256:not-a-digest"
            corruptions.append((run, malformed_digest))

            for corrupt_run, corrupt_artifacts in corruptions:
                with self.subTest(run=corrupt_run, artifacts=corrupt_artifacts):
                    with (
                        mock.patch.object(
                            SERVER,
                            "_url_json",
                            side_effect=[corrupt_run, corrupt_artifacts],
                        ),
                        self.assertRaises(ValueError),
                    ):
                        SERVER._github_evidence(metadata, HF_SHA)

    def test_publisher_and_runtime_build_the_same_injection_safe_artifact_name(self):
        manifest_digest = "b" * 64
        metadata = {
            "workflow_run_attempt": 17,
            "manifest_sha256": manifest_digest,
        }
        expected = (
            f"{PUBLISH.ARTIFACT_PREFIX}-attempt-17"
            f"-manifest-{manifest_digest}-hf-{HF_SHA}"
        )
        self.assertEqual(
            PUBLISH._deployment_artifact_name(17, manifest_digest, HF_SHA),
            expected,
        )
        self.assertEqual(SERVER._deployment_artifact_name(metadata, HF_SHA), expected)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "github-output"
            PUBLISH._append_github_output(output, expected)
            self.assertEqual(output.read_text(encoding="utf-8"), f"artifact_name={expected}\n")
            with self.assertRaisesRegex(RuntimeError, "malformed"):
                PUBLISH._append_github_output(output, expected + "\nforged=true")

        malformed = [
            (0, manifest_digest, HF_SHA),
            (1, "not-a-digest", HF_SHA),
            (1, manifest_digest, "main"),
        ]
        for attempt, manifest_sha, hf_sha in malformed:
            with self.subTest(values=(attempt, manifest_sha, hf_sha)):
                with self.assertRaises(RuntimeError):
                    PUBLISH._deployment_artifact_name(attempt, manifest_sha, hf_sha)

    def test_attested_payload_and_runtime_image_file_set_are_aligned(self):
        with tempfile.TemporaryDirectory() as directory:
            staging = Path(directory) / "staging"
            runtime = Path(directory) / "runtime-app"
            staging.mkdir()
            runtime.mkdir()
            for name in PUBLISH.RUNTIME_ROOT_FILES:
                (staging / name).write_text(f"{name}\n", encoding="utf-8")
            (staging / "Dockerfile").write_text("build-only\n", encoding="utf-8")
            (staging / "README.md").write_text("build-only\n", encoding="utf-8")
            package = staging / "szl_khipu"
            package.mkdir()
            (package / "kernel.py").write_text("kernel\n", encoding="utf-8")
            artifacts = staging / "artifacts"
            artifacts.mkdir()
            (artifacts / "receipt.json").write_text("{}\n", encoding="utf-8")

            with mock.patch.dict(os.environ, IDENTITY_ENV, clear=True):
                manifest = PUBLISH._deployment_manifest(staging)
            for name in PUBLISH.RUNTIME_ROOT_FILES:
                shutil.copy2(staging / name, runtime / name)
            for name in PUBLISH.RUNTIME_ROOT_DIRECTORIES:
                shutil.copytree(staging / name, runtime / name)
            evidence_root = runtime / "szl_khipu"
            build_info = evidence_root / "build-info.json"
            provenance = evidence_root / "hf-deployment-provenance.json"
            build_info.write_text("{}\n", encoding="utf-8")
            provenance.write_text("{}\n", encoding="utf-8")
            with (
                mock.patch.object(SERVER, "BUILD_INFO", build_info),
                mock.patch.object(SERVER, "PROVENANCE", provenance),
            ):
                runtime_records = SERVER._payload_records(runtime)
            self.assertEqual(runtime_records, manifest["files"])
            paths = {record["path"] for record in manifest["files"]}
            self.assertNotIn("Dockerfile", paths)
            self.assertNotIn("README.md", paths)
            self.assertNotIn("szl_khipu/build-info.json", paths)
            self.assertNotIn("szl_khipu/hf-deployment-provenance.json", paths)

        dockerfile = (ROOT / "space" / "Dockerfile").read_text(encoding="utf-8")
        for name in (*PUBLISH.RUNTIME_ROOT_FILES, *PUBLISH.RUNTIME_ROOT_DIRECTORIES):
            self.assertIn(f"COPY --chown=appuser:appuser {name} ./{name}", dockerfile)
        self.assertNotIn("COPY Dockerfile", dockerfile)
        self.assertNotIn("COPY README.md", dockerfile)

    def test_manifest_digest_changes_with_the_runtime_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "server.py").write_text("one\n", encoding="utf-8")
            (root / "Dockerfile").write_text("FROM python:3.12\n", encoding="utf-8")
            (root / "README.md").write_text("build metadata\n", encoding="utf-8")
            with mock.patch.dict(os.environ, IDENTITY_ENV, clear=True):
                before = PUBLISH._deployment_manifest(root)
                (root / "server.py").write_text("two\n", encoding="utf-8")
                after = PUBLISH._deployment_manifest(root)
            self.assertEqual([item["path"] for item in before["files"]], ["server.py"])
            self.assertNotEqual(before["tree_sha256"], after["tree_sha256"])

    def test_offline_validation_and_publication_policy_are_fail_honest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            provenance = root / "provenance.json"
            output = root / "github-output"
            summary = root / "summary.md"
            with mock.patch.dict(os.environ, IDENTITY_ENV, clear=True):
                self.assertEqual(
                    PUBLISH.main(["--prepare-provenance", str(provenance)]),
                    0,
                )
                self.assertEqual(
                    PUBLISH.main(["--validate-provenance", str(provenance)]),
                    0,
                )

            push_environment = {
                "GITHUB_EVENT_NAME": "push",
                "GITHUB_STEP_SUMMARY": str(summary),
            }
            with mock.patch.dict(os.environ, push_environment, clear=True):
                self.assertEqual(
                    PUBLISH.main(
                        ["--publication-policy", "--github-output", str(output)]
                    ),
                    2,
                )
            self.assertFalse(output.exists())
            self.assertIn("BLOCKED", summary.read_text(encoding="utf-8"))

            output.unlink(missing_ok=True)
            with mock.patch.dict(
                os.environ,
                {"GITHUB_EVENT_NAME": "repository_dispatch"},
                clear=True,
            ):
                self.assertEqual(
                    PUBLISH.main(
                        ["--publication-policy", "--github-output", str(output)]
                    ),
                    2,
                )
            self.assertFalse(output.exists())

            with mock.patch.dict(
                os.environ,
                {"GITHUB_EVENT_NAME": "repository_dispatch", "HF_TOKEN": "present"},
                clear=True,
            ):
                self.assertEqual(
                    PUBLISH.main(
                        ["--publication-policy", "--github-output", str(output)]
                    ),
                    0,
                )
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "publish_enabled=true\n",
            )

            provenance.write_text("{}\n", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, IDENTITY_ENV, clear=True),
                self.assertRaisesRegex(RuntimeError, "does not match"),
            ):
                PUBLISH.main(["--validate-provenance", str(provenance)])

    def test_publish_workflow_gates_every_provider_side_effect(self):
        workflow = (ROOT / ".github/workflows/publish-hf.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("--validate-provenance", workflow)
        self.assertIn("--publication-policy", workflow)
        self.assertIn("--validate-workflow-authority", workflow)
        self.assertIn("Require provider publication", workflow)
        self.assertIn("never a green skip", workflow)
        self.assertNotIn("workflow_dispatch", workflow)
        self.assertNotIn("pull_request_target", workflow)
        self.assertIn("repository_dispatch:\n    types: [publish-hf]", workflow)
        self.assertLess(
            workflow.index("Validate protected default-branch workflow authority"),
            workflow.index("HF_TOKEN:"),
        )
        self.assertEqual(
            workflow.count("if: steps.publication.outputs.publish_enabled == 'true'"),
            3,
        )
        self.assertLess(
            workflow.index("--validate-provenance"),
            workflow.index("Install provider dependencies"),
        )

    def test_workflow_authority_rejects_branch_and_client_payload_substitution(self):
        source_sha = "a" * 40
        output_name = "github-output"
        authority = {
            "GITHUB_EVENT_NAME": "repository_dispatch",
            "AUTH_EVENT_ACTION": "publish-hf",
            "GITHUB_REPOSITORY": "szl-holdings/szl-khipu",
            "AUTH_DEFAULT_BRANCH": "main",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_SHA": source_sha,
            "GITHUB_WORKFLOW": "publish-hf",
            "GITHUB_WORKFLOW_REF": (
                "szl-holdings/szl-khipu/.github/workflows/publish-hf.yml"
                "@refs/heads/main"
            ),
            "GITHUB_WORKFLOW_SHA": source_sha,
            # Enterprise Managed User logins contain an underscore before
            # the enterprise shortcode and remain valid provider identities.
            "GITHUB_ACTOR": "trusted_actor_enterprise",
            "GITHUB_TRIGGERING_ACTOR": "trusted_actor_enterprise",
            "GITHUB_RUN_ATTEMPT": "1",
            "AUTH_CLIENT_PAYLOAD": "{}",
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / output_name
            with mock.patch.dict(os.environ, authority, clear=True):
                self.assertEqual(
                    PUBLISH.main(
                        [
                            "--validate-workflow-authority",
                            "--github-output",
                            str(output),
                        ]
                    ),
                    0,
                )
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "authority_valid=true\n",
            )

            output.unlink()
            push_authority = {
                **authority,
                "GITHUB_EVENT_NAME": "push",
                "AUTH_EVENT_ACTION": "",
                "AUTH_CLIENT_PAYLOAD": "null",
            }
            with mock.patch.dict(os.environ, push_authority, clear=True):
                self.assertEqual(
                    PUBLISH.main(
                        [
                            "--validate-workflow-authority",
                            "--github-output",
                            str(output),
                        ]
                    ),
                    0,
                )
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                "authority_valid=true\n",
            )

            corruptions = [
                {"GITHUB_EVENT_NAME": "workflow_dispatch"},
                {"AUTH_EVENT_ACTION": "publish-other"},
                {"GITHUB_REF": "refs/heads/attacker"},
                {
                    "GITHUB_WORKFLOW_REF": (
                        "szl-holdings/szl-khipu/.github/workflows/publish-hf.yml"
                        "@refs/heads/attacker"
                    )
                },
                {"GITHUB_WORKFLOW_SHA": "b" * 40},
                {"GITHUB_TRIGGERING_ACTOR": "different-actor"},
                {"GITHUB_RUN_ATTEMPT": "0"},
                {"AUTH_CLIENT_PAYLOAD": '{"ref":"refs/heads/attacker"}'},
                {"AUTH_CLIENT_PAYLOAD": '{"script_path":"scripts/evil.py"}'},
                {
                    "AUTH_CLIENT_PAYLOAD": (
                        '{"workflow_path":".github/workflows/evil.yml"}'
                    )
                },
            ]
            for corruption in corruptions:
                with self.subTest(corruption=corruption):
                    output.unlink(missing_ok=True)
                    environment = {**authority, **corruption}
                    with (
                        mock.patch.dict(os.environ, environment, clear=True),
                        self.assertRaises(RuntimeError),
                    ):
                        PUBLISH.main(
                            [
                                "--validate-workflow-authority",
                                "--github-output",
                                str(output),
                            ]
                        )
                    self.assertFalse(output.exists())

    def test_deploy_manifest_requires_exact_github_sha_and_ignores_git(self):
        provenance = {
            "schema": "szl.hf-deployment-tree/v3",
            "source_repository": "szl-holdings/szl-khipu",
            "source_commit": SOURCE_SHA,
            "hf_repository": "SZLHOLDINGS/szl-khipu",
            "workflow_name": "publish-hf",
            "workflow_run_id": 123,
            "workflow_run_attempt": 2,
            "artifact_name_prefix": PUBLISH.ARTIFACT_PREFIX,
            "tree_sha256": "ab" * 32,
        }
        with (
            mock.patch.dict(os.environ, IDENTITY_ENV, clear=True),
            mock.patch.object(
                PUBLISH.subprocess,
                "run",
                side_effect=AssertionError("git consulted"),
            ),
        ):
            manifest = PUBLISH._hub_deploy_manifest(provenance, "cd" * 32)
        self.assertEqual(manifest["schema"], "szl.hf-deploy-manifest/v1")
        self.assertEqual(manifest["source_revision"], SOURCE_SHA)
        self.assertEqual(manifest["source_commit"], SOURCE_SHA)
        self.assertNotIn("hf_revision", manifest)
        self.assertNotIn("ref", manifest)

        refused = [
            {},
            {**IDENTITY_ENV, "GITHUB_SHA": "main"},
            {**IDENTITY_ENV, "GITHUB_SHA": ""},
        ]
        for environment in refused:
            with self.subTest(environment=environment):
                with (
                    mock.patch.dict(os.environ, environment, clear=True),
                    self.assertRaises(RuntimeError),
                ):
                    PUBLISH._hub_deploy_manifest(provenance, "cd" * 32)

        drifted = {**provenance, "source_commit": "b" * 40}
        with (
            mock.patch.dict(os.environ, IDENTITY_ENV, clear=True),
            self.assertRaisesRegex(RuntimeError, "GITHUB_SHA"),
        ):
            PUBLISH._hub_deploy_manifest(drifted, "cd" * 32)

    def test_space_publish_emits_root_manifest_without_fabricating_revision(self):
        hf_revision = "d" * 40
        captured = {}

        def upload_folder(**kwargs):
            folder = Path(kwargs["folder_path"])
            raw = (folder / "hf-deploy-manifest.json").read_bytes()
            deployed = json.loads(raw.decode("utf-8"))
            build_info = json.loads(
                (folder / "szl_khipu" / "build-info.json").read_text(encoding="utf-8")
            )
            provenance = (folder / "szl_khipu" / "hf-deployment-provenance.json").read_bytes()
            captured["deployed"] = deployed
            captured["raw"] = raw
            captured["build_info"] = build_info
            captured["provenance_sha256"] = hashlib.sha256(provenance).hexdigest()
            captured["kwargs"] = kwargs
            api.list_repo_files.return_value = [".gitattributes"] + [
                p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()
            ]
            captured["attested"] = {
                item["path"] for item in PUBLISH._deployment_manifest(folder)["files"]
            }
            return mock.Mock(oid=hf_revision.upper())

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            provenance_path = root / "hf-deployment-provenance.json"
            receipt_path = root / "hf-deployment-receipt.json"
            output = root / "github-output"
            api = mock.Mock()
            api.upload_folder.side_effect = upload_folder
            api.space_info.return_value.sha = hf_revision
            with mock.patch.dict(os.environ, IDENTITY_ENV, clear=True):
                PUBLISH.prepare_provenance(provenance_path)
                receipt = PUBLISH._publish_space(
                    api,
                    provenance_path,
                    receipt_path,
                    str(output),
                    "SZLHOLDINGS/szl-khipu",
                    parent_commit="b" * 40,
                )
            stored = json.loads(receipt_path.read_text(encoding="utf-8"))
            github_output = output.read_text(encoding="utf-8")

        self.assertEqual(captured["kwargs"]["repo_id"], "SZLHOLDINGS/szl-khipu")
        self.assertEqual(captured["kwargs"]["repo_type"], "space")
        self.assertEqual(captured["kwargs"]["parent_commit"], "b" * 40)
        self.assertNotIn("delete_patterns", captured["kwargs"])
        api.list_repo_files.assert_called_once_with(
            PUBLISH.HF_REPOSITORY, repo_type="space", revision=hf_revision)
        self.assertEqual(stored["previous_hf_revision"], "b" * 40)
        deployed = captured["deployed"]
        self.assertEqual(deployed["source_revision"], SOURCE_SHA)
        self.assertEqual(deployed["provenance_sha256"], captured["provenance_sha256"])
        self.assertNotIn("hf_revision", deployed)
        self.assertNotIn(hf_revision, captured["raw"].decode("utf-8"))
        self.assertNotIn("hf-deploy-manifest.json", captured["attested"])
        self.assertNotIn("szl_khipu/hf-deploy-manifest.json", captured["attested"])
        self.assertEqual(
            captured["build_info"]["deploy_manifest_sha256"],
            hashlib.sha256(captured["raw"]).hexdigest(),
        )
        self.assertEqual(captured["build_info"]["manifest_sha256"], captured["provenance_sha256"])
        self.assertEqual(receipt["hf_revision"], hf_revision)
        self.assertEqual(stored["deploy_manifest_sha256"], captured["build_info"]["deploy_manifest_sha256"])
        self.assertEqual(stored["hf_revision"], hf_revision)
        self.assertIn(f"-hf-{hf_revision}", github_output)
        dockerfile = (ROOT / "space" / "Dockerfile").read_text(encoding="utf-8")
        self.assertNotIn("hf-deploy-manifest.json", dockerfile)
        api.add_space_variable.assert_called_once_with(
            repo_id="SZLHOLDINGS/szl-khipu",
            key="SZL_DEPLOYED_HF_REVISION",
            value=hf_revision,
        )

    def test_runtime_keeps_fail_closed_when_build_info_names_deploy_manifest(self):
        def bind(_root, _provenance, build, metadata):
            build.write_text(
                json.dumps(
                    {
                        **metadata,
                        "deploy_manifest_path": "hf-deploy-manifest.json",
                        "deploy_manifest_sha256": "e" * 64,
                    }
                ),
                encoding="utf-8",
            )

        payload, error = self.resolve(mutate=bind)
        self.assertIsNone(error)
        self.assertEqual(payload["state"], "SOURCE_BOUND_DEPLOYMENT")
        self.assertEqual(payload["source"]["commit"], SOURCE_SHA)

        def corrupt(_root, _provenance, build, metadata):
            build.write_text(
                json.dumps(
                    {
                        **metadata,
                        "deploy_manifest_path": "hf-deploy-manifest.json",
                        "deploy_manifest_sha256": "e" * 64,
                        "source_commit": "main",
                    }
                ),
                encoding="utf-8",
            )

        payload, error = self.resolve(mutate=corrupt)
        self.assertEqual(payload["state"], "UNKNOWN")
        self.assertIsNotNone(error)


if __name__ == "__main__":
    unittest.main()
