"""Synthetic evidence for the dry-run-only legacy README plan.

The actual draft source card is read locally; the old bytes and provider
inventory are fixtures, not live Hub evidence or credentials.
"""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "legacy_card_plan", ROOT / "scripts" / "plan_legacy_kernel_card.py")
assert SPEC is not None and SPEC.loader is not None
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)
SOURCE_SHA = "a" * 40
PARENT_SHA = "b" * 40
NEXT_SHA = "c" * 40


def make_fixture():
    new = (ROOT / plan.SOURCE_PATH).read_bytes()
    old = (new.replace(b"tags:\n", b"library_name: kernels\ntags:\n  - kernels\n", 1)
           + b"\nHistorical executable example (synthetic old-card fixture).\n")
    inv = {name: plan.readme_record(("fixture: " + name).encode("utf-8"))
           for name in plan.EXPECTED_FILES}
    inv[plan.PATH] = plan.readme_record(old)
    # Exercise preservation of LFS identities too; these are fabricated fixture values.
    inv["assets/szl-card-v1/hero-lattice.gif"]["lfs_sha256"] = "d" * 64
    req = {
        "schema": plan.SCHEMA, "scope": "DRY_RUN_ONLY",
        "source": {
            "repository": plan.REPOSITORY, "path": plan.SOURCE_PATH,
            "ref": "refs/heads/docs/legacy-kernel-card-only-20261224",
            "revision": SOURCE_SHA, "readme_sha256": plan.digest(new),
        },
        "target": {
            "repo_type": plan.REPO_TYPE, "repo_id": plan.REPO_ID,
            "expected_parent": PARENT_SHA, "expected_old_readme_sha256": plan.digest(old),
        },
        "operations": [{"operation": "replace", "path": plan.PATH,
                        "sha256": plan.digest(new), "size": len(new)}],
        "reviewed_inventory": copy.deepcopy(inv),
    }
    ev = {
        "schema": plan.EVIDENCE_SCHEMA,
        "source": {k: req["source"][k] for k in ("repository", "path", "ref", "revision")},
        "target": {"repo_type": plan.REPO_TYPE, "repo_id": plan.REPO_ID,
                   "revision": PARENT_SHA, "head": PARENT_SHA,
                   "inventory": copy.deepcopy(inv)},
    }
    ev["source"].update(head=SOURCE_SHA, mode="100644", blob_id=plan.blob_id(new))
    return req, ev, old, new


def replace_new(req, ev, new):
    req["source"]["readme_sha256"] = plan.digest(new)
    req["operations"][0].update(sha256=plan.digest(new), size=len(new))
    ev["source"]["blob_id"] = plan.blob_id(new)


def replace_old(req, ev, old):
    req["target"]["expected_old_readme_sha256"] = plan.digest(old)
    req["reviewed_inventory"][plan.PATH] = plan.readme_record(old)
    ev["target"]["inventory"][plan.PATH] = plan.readme_record(old)


class LegacyCardPlan(unittest.TestCase):
    def test_exact_deterministic_plan_is_always_hold(self):
        req, ev, old, new = make_fixture()
        before_req, before_ev = copy.deepcopy(req), copy.deepcopy(ev)
        with patch("socket.socket", side_effect=AssertionError("network must not be used")), \
             patch("subprocess.run", side_effect=AssertionError("commands must not be run")):
            a = plan.validate_plan(req, ev, old, new)
            b = plan.validate_plan(req, ev, old, new)
        self.assertEqual(a, b)
        self.assertEqual(a["state"], plan.STATE)
        self.assertEqual(a["provider_writes"], 0)
        self.assertFalse(a["publication_authorized"])
        self.assertFalse(a["live_provider_state_verified"])
        self.assertFalse(a["provider_render_verified"])
        self.assertEqual(len(a["operations"]), 1)
        self.assertEqual(a["operations"][0]["path"], "README.md")
        self.assertEqual(len(a["unmanaged_paths"]), 11)
        self.assertEqual(a["expected_after_inventory"]["README.md"], plan.readme_record(new))
        for name in a["unmanaged_paths"]:
            self.assertEqual(a["expected_after_inventory"][name], a["reviewed_inventory"][name])
        core = {k: v for k, v in a.items() if k != "plan_sha256"}
        self.assertEqual(a["plan_sha256"], plan.digest(plan.canonical(core)))
        self.assertEqual(req, before_req)
        self.assertEqual(ev, before_ev)

    def test_request_scope_and_identity_fail_closed(self):
        mutations = {
            "absent scope": lambda r, e: r.pop("scope"),
            "apply scope": lambda r, e: r.update(scope="APPLY"),
            "null scope": lambda r, e: r.update(scope=None),
            "extra request field": lambda r, e: r.update(token="not-allowed"),
            "wrong target ID": lambda r, e: r["target"].update(repo_id="SZLHOLDINGS/szl-kernels"),
            "wrong target type": lambda r, e: r["target"].update(repo_type="kernel"),
            "wrong source repository": lambda r, e: r["source"].update(repository="szl-holdings/a11oy"),
            "wrong source path": lambda r, e: r["source"].update(path="README.md"),
            "wrong source ref": lambda r, e: r["source"].update(ref="refs/heads/other"),
            "mutable source": lambda r, e: r["source"].update(revision="main"),
            "mutable target parent": lambda r, e: r["target"].update(expected_parent="main"),
            "wrong old digest": lambda r, e: r["target"].update(expected_old_readme_sha256="e"*64),
            "wrong new digest": lambda r, e: r["source"].update(readme_sha256="e"*64),
            "extra operation": lambda r, e: r["operations"].append({"operation":"replace","path":"LICENSE"}),
            "wrong operation path": lambda r, e: r["operations"][0].update(path="LICENSE"),
            "wrong operation kind": lambda r, e: r["operations"][0].update(operation="delete"),
            "extra operation key": lambda r, e: r["operations"][0].update(apply=True),
            "wrong operation digest": lambda r, e: r["operations"][0].update(sha256="e"*64),
            "bool size": lambda r, e: r["operations"][0].update(size=True),
            "missing evidence schema": lambda r, e: e.pop("schema"),
            "wrong evidence repo": lambda r, e: e["target"].update(repo_id="SZLHOLDINGS/szl-kernels"),
            "wrong evidence type": lambda r, e: e["target"].update(repo_type="kernel"),
            "stale head": lambda r, e: e["target"].update(head="f"*40),
            "wrong revision": lambda r, e: e["target"].update(revision="f"*40),
            "stale source head": lambda r, e: e["source"].update(head="f"*40),
            "wrong source revision": lambda r, e: e["source"].update(revision="f"*40),
            "wrong source blob": lambda r, e: e["source"].update(blob_id="f"*40),
            "symlink source": lambda r, e: e["source"].update(mode="120000"),
        }
        for name, mutation in mutations.items():
            with self.subTest(name=name):
                req, ev, old, new = make_fixture()
                mutation(req, ev)
                with self.assertRaises(plan.PlanError):
                    plan.validate_plan(req, ev, old, new)

    def test_inventory_protects_entire_reviewed_path_set(self):
        mutations = {
            "unreviewed path": lambda i: i.update({"module.py": plan.readme_record(b"fixture")}),
            "missing LICENSE": lambda i: i.pop("LICENSE"),
            "missing README": lambda i: i.pop("README.md"),
            "missing provider blob": lambda i: i["LICENSE"].pop("blob_id"),
            "invalid provider size": lambda i: i["LICENSE"].update(size=True),
            "invalid provider LFS": lambda i: i["LICENSE"].update(lfs_sha256="not-a-digest"),
            "README LFS": lambda i: i["README.md"].update(lfs_sha256="d"*64),
            "README mismatched blob": lambda i: i["README.md"].update(blob_id="f"*40),
        }
        for name, mutation in mutations.items():
            with self.subTest(name=name):
                req, ev, old, new = make_fixture()
                # Even matching reviewed and observed invalid inventories cannot pass.
                mutation(req["reviewed_inventory"])
                mutation(ev["target"]["inventory"])
                with self.assertRaises(plan.PlanError):
                    plan.validate_plan(req, ev, old, new)
        req, ev, old, new = make_fixture()
        ev["target"]["inventory"]["LICENSE"]["blob_id"] = "f"*40
        with self.assertRaisesRegex(plan.PlanError, "changed since exact review"):
            plan.validate_plan(req, ev, old, new)

    def test_metadata_only_allowed_delta_and_no_execution(self):
        mutation_pairs = {
            "source restores library field": (True, lambda b: b.replace(b"tags:\n", b"library_name: kernels\ntags:\n", 1)),
            "source restores library tag": (True, lambda b: b.replace(b"tags:\n", b"tags:\n  - kernels\n", 1)),
            "source drops audit tag": (True, lambda b: b.replace(b"  - szl-kind:card-only\n", b"", 1)),
            "source adds tag": (True, lambda b: b.replace(b"tags:\n", b"tags:\n  - other\n", 1)),
            "source duplicates tag": (True, lambda b: b.replace(b"tags:\n", b"tags:\n  - numpy\n", 1)),
            "source changes license": (True, lambda b: b.replace(b"license: apache-2.0", b"license: mit", 1)),
            "source adds field": (True, lambda b: b.replace(b"tags:\n", b"pipeline_tag: text-generation\ntags:\n", 1)),
            "source loses warning": (True, lambda b: b.replace(b"Do not use its automatically generated load, fine-tune, batch inference, or deployment controls", b"")),
            "source adds loader": (True, lambda b: b + b'\nget_kernel("fake")\n'),
            "source adds remote code": (True, lambda b: b + b"\ntrust_remote_code=True\n"),
            "source adds runnable fence": (True, lambda b: b + b"\n\x60\x60\x60python\nprint('bad')\n\x60\x60\x60\n"),
            "old loses audit tag": (False, lambda b: b.replace(b"  - szl-kind:card-only\n", b"", 1)),
            "old additional metadata": (False, lambda b: b.replace(b"tags:\n", b"new_field: extra\ntags:\n", 1)),
            "old duplicate key": (False, lambda b: b.replace(b"tags:\n", b"license: apache-2.0\ntags:\n", 1)),
        }
        for name, (source, mutation) in mutation_pairs.items():
            with self.subTest(name=name):
                req, ev, old, new = make_fixture()
                if source:
                    new = mutation(new)
                    replace_new(req, ev, new)
                else:
                    old = mutation(old)
                    replace_old(req, ev, old)
                with self.assertRaises(plan.PlanError):
                    plan.validate_plan(req, ev, old, new)

    def test_readback_contract_never_claims_publication(self):
        req, ev, old, new = make_fixture()
        expected = plan.validate_plan(req, ev, old, new)
        after = {"repo_type": plan.REPO_TYPE, "repo_id": plan.REPO_ID,
                 "revision": NEXT_SHA, "head": NEXT_SHA,
                 "inventory": expected["expected_after_inventory"],
                 "source_head": SOURCE_SHA}
        result = plan.validate_hypothetical_readback(req, ev, old, new, after, new)
        self.assertEqual(result["state"], "HYPOTHETICAL_READBACK_VALIDATED_HOLD")
        self.assertFalse(result["publication_authorized"])
        self.assertFalse(result["live_provider_state_verified"])
        self.assertFalse(result["provider_render_verified"])
        bad_readbacks = {
            "unrelated blob changed": lambda a: a["inventory"]["LICENSE"].update(blob_id="f"*40),
            "unrelated LFS changed": lambda a: a["inventory"]["assets/szl-card-v1/hero-lattice.gif"].update(lfs_sha256="f"*64),
            "extra file": lambda a: a["inventory"].update({"weights.bin": plan.readme_record(b"x")}),
            "wrong README blob": lambda a: a["inventory"]["README.md"].update(blob_id="f"*40),
            "unchanged parent": lambda a: a.update(revision=PARENT_SHA, head=PARENT_SHA),
            "mutable revision": lambda a: a.update(revision="main", head="main"),
            "stale head": lambda a: a.update(head="f"*40),
            "wrong repo": lambda a: a.update(repo_id="SZLHOLDINGS/szl-kernels"),
            "stale source": lambda a: a.update(source_head="f"*40),
        }
        for name, mutation in bad_readbacks.items():
            with self.subTest(name=name):
                bad = copy.deepcopy(after)
                mutation(bad)
                with self.assertRaises(plan.PlanError):
                    plan.validate_hypothetical_readback(req, ev, old, new, bad, new)
        with self.assertRaisesRegex(plan.PlanError, "bytes differ"):
            plan.validate_hypothetical_readback(req, ev, old, new, after, b"wrong")

    def test_cli_reads_only_bounded_inputs_no_apply(self):
        req, ev, old, new = make_fixture()
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            (p / "request.json").write_text(json.dumps(req), encoding="utf-8")
            (p / "evidence.json").write_text(json.dumps(ev), encoding="utf-8")
            (p / "old.md").write_bytes(old)
            (p / "new.md").write_bytes(new)
            args = ["--request", str(p / "request.json"), "--evidence", str(p / "evidence.json"),
                    "--old-readme", str(p / "old.md"), "--new-readme", str(p / "new.md")]
            with redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(plan.main(args), 0)
            self.assertEqual(json.loads(stdout.getvalue())["state"], plan.STATE)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
                plan.main(args + ["--apply"])
            self.assertEqual(failure.exception.code, 2)
            (p / "request.json").write_text('{"scope":"DRY_RUN_ONLY","scope":"APPLY"}', encoding="utf-8")
            with redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(plan.main(args), 2)
            self.assertEqual(json.loads(stdout.getvalue())["state"], "BLOCKED")
            self.assertEqual(json.loads(stdout.getvalue())["reason"], "duplicate JSON key")


if __name__ == "__main__":
    unittest.main()
