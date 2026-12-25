# SPDX-License-Identifier: Apache-2.0
"""Bounded, immutable local artifact identity snapshot (no model execution)."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from szl_khipu.artifact_schema import NAMES, validate_archive
MAX_ARCHIVE = 16 * 1024 * 1024
MAX_MANIFEST = 64 * 1024
MODES = frozenset({"reference", "demo", "qualified"})
DIGEST = re.compile(r"[0-9a-f]{64}")


def _bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError("artifact bounds")
    return raw


def _unique(items):
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError("duplicate manifest field")
        value[key] = item
    return value


def _nonfinite(_):
    raise ValueError("invalid manifest constant")


@dataclass(frozen=True)
class ArtifactSnapshot:
    mode: str
    archives: Mapping[str, bytes]
    manifest_sha256: str | None = None
    error: str | None = None

    invalid_archives: frozenset[str] = frozenset()

    @property
    def ready(self) -> bool:
        return self.mode == "qualified" and self.error is None and set(self.archives) == set(NAMES)

    def status(self) -> dict:
        return {
            "ok": self.ready,
            "mode": self.mode,
            "artifact_identity_verified": self.ready,
            "manifest_sha256": self.manifest_sha256,
            "artifact_count": len(self.archives),
            "reason": self.error or ("ARTIFACT_BYTES_VERIFIED" if self.ready else "NON_QUALIFIED_MODE"),
            "archive_schema_verified": self.ready,
            "training_eval_verified": False,
            "proven_trust": False,
        }


def capture(mode: str, root: Path | None, expected_manifest: str = "") -> ArtifactSnapshot:
    """Read once at startup. No loader, training, inference, or mutable paths on request."""
    if mode not in MODES:
        return ArtifactSnapshot("invalid", MappingProxyType({}), error="INVALID_MODE")
    if root is None:
        return ArtifactSnapshot(mode, MappingProxyType({}), error="ARTIFACT_ROOT_REQUIRED")
    if mode == "qualified":
        if not DIGEST.fullmatch(expected_manifest):
            return ArtifactSnapshot(mode, MappingProxyType({}), error="MANIFEST_PIN_REQUIRED")
        try:
            raw = _bounded(root / "TRAINING_RECEIPT.json", MAX_MANIFEST)
            if hashlib.sha256(raw).hexdigest() != expected_manifest:
                raise ValueError("manifest digest")
            manifest = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
            records = manifest["artifacts"]
            if not isinstance(records, dict) or set(records) != set(NAMES):
                raise ValueError("artifact inventory")
            archives = {}
            for name in NAMES:
                digest = records[name]["sha256"]
                if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
                    raise ValueError("invalid artifact digest")
                data = _bounded(root / name, MAX_ARCHIVE)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("artifact digest mismatch")
                validate_archive(name, data)
                archives[name] = data
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            # No partial admission and no disclosure of local paths, input or secrets.
            return ArtifactSnapshot(mode, MappingProxyType({}), error="ARTIFACT_MANIFEST_OR_BYTES_INVALID")
        return ArtifactSnapshot(mode, MappingProxyType(archives), expected_manifest)
    archives = {}
    invalid_archives = set()
    for name in NAMES:
        try:
            data = _bounded(root / name, MAX_ARCHIVE)
            validate_archive(name, data)
            archives[name] = data
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            invalid_archives.add(name)
    return ArtifactSnapshot(mode, MappingProxyType(archives), invalid_archives=frozenset(invalid_archives))
