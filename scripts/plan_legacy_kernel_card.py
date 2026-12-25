#!/usr/bin/env python3
"""Offline, deterministic legacy model-card release plan; never publishes.

Inputs are independently captured review/readback evidence, not credentials.
This validator cannot authenticate supplied evidence or grant release authority.
Every validated result remains HOLD, including hypothetical post-write readback.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

REPOSITORY = "szl-holdings/szl-khipu"
SOURCE_PATH = "hf/szl-khipu-kernels/README.md"
REPO_TYPE = "model"
REPO_ID = "SZLHOLDINGS/szl-khipu-kernels"
PATH = "README.md"
SOURCE_REFS = {
    "refs/heads/main",
    "refs/heads/docs/legacy-kernel-card-only-20261224",
}
SCHEMA = "szl.legacy-card-dry-run/v1"
EVIDENCE_SCHEMA = "szl.legacy-card-readback-input/v1"
STATE = "DRY_RUN_VALIDATED_HOLD"
MAX_CARD_BYTES = 100_000
MAX_JSON_BYTES = 1_000_000
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
# Dated 2026-12-25 re-observed inventory at cf9f5aa1bb93c825f065ea9d062cb5dc0884a31d (supersedes the 2026-12-24 observation at a39337438ff39fd4cee4593c2a4bbd9303adc685).
# A changed path set must be independently reviewed, not silently accepted.
EXPECTED_FILES = frozenset({
    ".gitattributes", "LICENSE", "NOTICE", PATH, "RESURRECTION_RECEIPT.json",
    "assets/banner.svg",
    "assets/szl-card-v1/badge-github.svg",
    "assets/szl-card-v1/badge-receipts.svg",
    "assets/szl-card-v1/badge-stdbench.svg",
    "assets/szl-card-v1/benchmarks.png",
    "assets/szl-card-v1/hero-lattice.gif",
    "assets/szl-card-v1/hero-lattice.png",
})
CARD_TAGS = frozenset({
    "governed-ai", "khipu", "lambda-gate", "yarqa", "numpy",
    "szl-kind:card-only", "szl-audit:2026-12-21",
})


class PlanError(ValueError):
    """A static plan-contract failure reason (never includes evidence bytes)."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise PlanError(reason)


def exact_keys(obj, keys, reason: str) -> None:
    require(type(obj) is dict and set(obj) == set(keys), reason)


def is_sha40(value) -> bool:
    return isinstance(value, str) and SHA40.fullmatch(value) is not None


def is_sha256(value) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def blob_id(raw: bytes) -> str:
    # Git object identity, not a security signature. SHA256 independently binds bytes.
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\x00" + raw,
                        usedforsecurity=False).hexdigest()


def canonical(raw) -> bytes:
    return json.dumps(raw, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def bounded_card(raw: bytes) -> None:
    require(type(raw) is bytes and 0 < len(raw) <= MAX_CARD_BYTES,
            "README bytes missing or out of bounds")


def validate_inventory(inventory):
    require(type(inventory) is dict and set(inventory) == EXPECTED_FILES,
            "provider inventory must match reviewed documentation-only paths exactly")
    result = {}
    for name in sorted(inventory):
        entry = inventory[name]
        exact_keys(entry, {"blob_id", "size", "lfs_sha256"},
                   "provider file metadata missing, ambiguous, or extraneous")
        require(is_sha40(entry["blob_id"]), "provider blob ID missing or invalid")
        require(type(entry["size"]) is int and entry["size"] >= 0,
                "provider file size missing or invalid")
        require(entry["lfs_sha256"] is None or is_sha256(entry["lfs_sha256"]),
                "provider LFS digest invalid")
        result[name] = dict(entry)
    require(result[PATH]["lfs_sha256"] is None, "README must be a regular Git blob")
    return result


def readme_record(raw: bytes) -> dict:
    bounded_card(raw)
    return {"blob_id": blob_id(raw), "size": len(raw), "lfs_sha256": None}


def metadata(raw: bytes) -> tuple[dict, str]:
    """Parse only the reviewed literal YAML subset; fail closed on ambiguity."""
    bounded_card(raw)
    content = raw.decode("utf-8")
    require("\x00" not in content, "NUL in README")
    lines = content.splitlines()
    require(bool(lines) and lines[0] == "---", "frontmatter missing")
    try:
        close = lines.index("---", 1)
    except ValueError:
        raise PlanError("frontmatter terminator missing") from None
    fields = {}
    current = None
    for line in lines[1:close]:
        if line in ("license: apache-2.0", "library_name: kernels", "tags:"):
            key, _, value = line.partition(":")
            require(key not in fields, "duplicate frontmatter field")
            current = key
            fields[key] = [] if key == "tags" else value.strip()
            continue
        item = re.fullmatch(r"(?:  )?- ([A-Za-z0-9_:\-]+)", line)
        require(item is not None and current == "tags", "unreviewed frontmatter syntax/field")
        tag = item.group(1)
        require(tag not in fields["tags"], "duplicate frontmatter tag")
        fields["tags"].append(tag)
    return fields, "\n".join(lines[close + 1:])


def validate_metadata_delta(old: bytes, new: bytes) -> None:
    previous, _ = metadata(old)
    proposed, body = metadata(new)
    exact_keys(previous, {"license", "library_name", "tags"},
               "unexpected reviewed metadata; refresh review, do not drop fields")
    exact_keys(proposed, {"license", "tags"}, "unreviewed new metadata")
    require(previous["license"] == proposed["license"] == "apache-2.0",
            "license change not admitted")
    require(previous["library_name"] == "kernels", "legacy library identity changed")
    require(set(previous["tags"]) == CARD_TAGS | {"kernels"},
            "reviewed tags differ; cannot remove unreviewed metadata")
    require(set(proposed["tags"]) == CARD_TAGS,
            "only the kernels tag may be dropped; retain audit/license/reference tags")
    for phrase in ("CARD_ONLY", "no weights or executable source", "PLACEHOLDER",
                   "Different repository ID and API",
                   "Do not use its automatically generated load, fine-tune, batch inference, or deployment controls"):
        require(phrase in body, "source lacks explicit no-execution/distribution boundary")
    require(not re.search(r"(?i)\b(?:get_kernel|from_pretrained|snapshot_download)\s*\(", body),
            "source contains an executable loader example")
    require(not re.search(r"(?i)\btrust_remote_code\s*=", body),
            "source contains remote-code opt-in")
    require(re.findall(r"(?m)^\s*(?:\x60\x60\x60|~~~)([^\n]*)$", body) == ["bibtex", ""],
            "only a literal citation fence is admitted")


def validate_plan(request: dict, evidence: dict, old: bytes, new: bytes) -> dict:
    """Verify caller-supplied read-only captures and derive exactly one operation.

    A returned plan is an offline preview, not admission, authentication, a live
    provider read, a publication receipt, or proof that any writer is isolated.
    """
    exact_keys(request, {"schema", "scope", "source", "target", "operations",
                         "reviewed_inventory"}, "plan fields/scope missing or extraneous")
    require(request["schema"] == SCHEMA, "unsupported plan schema")
    require(request["scope"] == "DRY_RUN_ONLY", "only explicit dry-run scope is admitted")
    exact_keys(request["source"], {"repository", "path", "ref", "revision",
                                   "readme_sha256"}, "source scope incomplete")
    src = request["source"]
    require(src["repository"] == REPOSITORY and src["path"] == SOURCE_PATH
            and isinstance(src["ref"], str) and src["ref"] in SOURCE_REFS, "unreviewed source repository/path/ref")
    require(is_sha40(src["revision"]) and is_sha256(src["readme_sha256"]),
            "immutable source SHA/digest required")
    exact_keys(request["target"], {"repo_type", "repo_id", "expected_parent",
                                   "expected_old_readme_sha256"}, "target scope incomplete")
    dst = request["target"]
    require(dst["repo_type"] == REPO_TYPE and dst["repo_id"] == REPO_ID,
            "only exact legacy model repository admitted")
    require(is_sha40(dst["expected_parent"]) and is_sha256(dst["expected_old_readme_sha256"]),
            "immutable expected parent and reviewed old README digest required")
    bounded_card(old)
    bounded_card(new)
    require(digest(old) == dst["expected_old_readme_sha256"], "reviewed old README digest mismatch")
    require(digest(new) == src["readme_sha256"], "reviewed source README digest mismatch")
    require(old != new, "no-op is not a publication plan")
    operation = {"operation": "replace", "path": PATH, "sha256": digest(new),
                 "size": len(new)}
    require(request["operations"] == [operation],
            "only one exact README replacement is admissible")
    # JSON bool equals int in Python; check size type independently.
    require(type(request["operations"][0]["size"]) is int, "invalid operation size")

    exact_keys(evidence, {"schema", "source", "target"}, "readback evidence missing or extraneous")
    require(evidence["schema"] == EVIDENCE_SCHEMA, "unsupported readback schema")
    actual_src = evidence["source"]
    exact_keys(actual_src, {"repository", "path", "ref", "revision", "head",
                            "blob_id", "mode"}, "source readback incomplete")
    require(all(actual_src[k] == src[k] for k in ("repository", "path", "ref", "revision"))
            and actual_src["head"] == src["revision"], "stale or wrong source readback")
    require(actual_src["mode"] == "100644" and actual_src["blob_id"] == blob_id(new),
            "source must be an exact regular Git blob")
    actual_dst = evidence["target"]
    exact_keys(actual_dst, {"repo_type", "repo_id", "revision", "head", "inventory"},
               "target readback incomplete")
    require(actual_dst["repo_type"] == REPO_TYPE and actual_dst["repo_id"] == REPO_ID,
            "target readback identity mismatch")
    require(actual_dst["revision"] == actual_dst["head"] == dst["expected_parent"],
            "stale or wrong target parent")
    reviewed = validate_inventory(request["reviewed_inventory"])
    observed = validate_inventory(actual_dst["inventory"])
    require(reviewed == observed, "provider files changed since exact review")
    require(observed[PATH] == readme_record(old), "provider README metadata/bytes disagree")
    validate_metadata_delta(old, new)
    after = {name: dict(entry) for name, entry in observed.items()}
    after[PATH] = readme_record(new)
    core = {
        "schema": SCHEMA, "state": STATE, "scope": "DRY_RUN_ONLY",
        "source": dict(src), "target": dict(dst), "operations": [operation],
        "reviewed_inventory": reviewed, "expected_after_inventory": after,
        "unmanaged_paths": sorted(EXPECTED_FILES - {PATH}),
        "provider_writes": 0, "publication_authorized": False,
        "live_provider_state_verified": False, "provider_render_verified": False,
        "hold_reasons": [
            "COMPETING_WRITER_OWNERSHIP_UNRESOLVED",
            "PROTECTED_MAIN_BROAD_PUBLISHER_NOT_ISOLATED",
            "INDEPENDENT_AUTHORIZED_READBACK_AND_RELEASE_REVIEW_REQUIRED",
        ],
    }
    return {**core, "plan_sha256": digest(canonical(core))}


def validate_hypothetical_readback(request: dict, evidence: dict, old: bytes,
                                  new: bytes, after: dict, after_bytes: bytes) -> dict:
    """Validate a supplied hypothetical readback without ever reporting success."""
    plan = validate_plan(request, evidence, old, new)
    exact_keys(after, {"repo_type", "repo_id", "revision", "head", "inventory",
                       "source_head"}, "post-write readback incomplete")
    require(after["repo_type"] == REPO_TYPE and after["repo_id"] == REPO_ID,
            "post-write target identity mismatch")
    require(is_sha40(after["revision"]) and after["head"] == after["revision"]
            and after["revision"] != plan["target"]["expected_parent"],
            "post-write immutable revision missing, unchanged or stale")
    require(after["source_head"] == plan["source"]["revision"],
            "source changed during hypothetical write")
    require(validate_inventory(after["inventory"]) == plan["expected_after_inventory"],
            "post-write inventory differs from one-file plan")
    require(after_bytes == new, "post-write README bytes differ")
    return {
        "schema": SCHEMA, "state": "HYPOTHETICAL_READBACK_VALIDATED_HOLD",
        "plan_sha256": plan["plan_sha256"], "hypothetical_revision": after["revision"],
        "provider_writes": 0, "publication_authorized": False,
        "live_provider_state_verified": False, "provider_render_verified": False,
    }


def read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "input exceeds size limit")
    return raw


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def read_json(path: Path):
    return json.loads(read_bounded(path, MAX_JSON_BYTES), object_pairs_hook=unique_object)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--old-readme", required=True, type=Path)
    parser.add_argument("--new-readme", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        plan = validate_plan(read_json(args.request), read_json(args.evidence),
                             read_bounded(args.old_readme, MAX_CARD_BYTES),
                             read_bounded(args.new_readme, MAX_CARD_BYTES))
    except (ValueError, TypeError, OSError, KeyError) as exc:
        # Only our own static reason strings are safe to surface.
        reason = str(exc) if isinstance(exc, PlanError) else "invalid or unreadable input"
        print(json.dumps({"state": "BLOCKED", "provider_writes": 0,
                          "publication_authorized": False, "reason": reason}))
        return 2
    print(json.dumps(plan, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
