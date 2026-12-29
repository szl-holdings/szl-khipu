# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Support matrix: a variant is supported only from build evidence that verifies.

Variant names follow the Hugging Face kernels build layout,
``build/<framework><version>-<backend>-<arch>-<os>`` (for example
``torch210-cpu-x86_64-linux`` or ``torch214-cu130-x86_64-linux``), and build
evidence is that variant's ``metadata.json`` plus the bytes of its files.

A variant with no evidence is UNAVAILABLE. A NumPy CPU run is recorded as the
reference path and never stands in for a torch or GPU variant. Energy is
UNAVAILABLE unless a real measurement is supplied.
"""
from __future__ import annotations

import hashlib
import math
import re

VARIANT = re.compile(
    r"(?P<framework>torch)(?P<version>\d{2,3})-(?P<backend>cpu|cu\d{2,3}|rocm\d{2,3}|metal|xpu)"
    r"-(?P<arch>x86_64|aarch64|arm64)-(?P<os>linux|darwin|windows)\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
STAMP = re.compile(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
METADATA_REQUIRED = ("id", "name", "version", "license", "backend", "digest")
BACKEND_TYPES = {"cpu": "cpu", "cu": "cuda", "rocm": "rocm", "metal": "metal", "xpu": "xpu"}
# States a variant can have. Only SUPPORTED means "built, bytes verified, reproducible".
STATES = ("SUPPORTED", "UNAVAILABLE", "REFUSED_INVALID_EVIDENCE", "REFUSED_DIGEST_MISMATCH",
          "NOT_REPRODUCIBLE")


def _refuse(variant, state, reason):
    return {"variant": variant, "state": state, "reason": reason, "files": 0,
            "artifact_sha256": None, "provenance": None}


def _provenance(value):
    """Return (ok, summary). Reproducible only if every recorded source tree is clean."""
    if not isinstance(value, dict) or not value:
        return False, None
    summary = {}
    for name in sorted(value):
        part = value[name]
        if (not isinstance(part, dict) or type(part.get("dirty")) is not bool
                or not isinstance(part.get("commit"), str) or not SHA40.fullmatch(part["commit"])):
            return False, None
        summary[name] = {"commit": part["commit"], "dirty": part["dirty"]}
    return not any(part["dirty"] for part in summary.values()), summary


def assess_variant(variant, evidence=None, files=None, kernel=None):
    """Decide one variant from its ``metadata.json`` (``evidence``) and file bytes (``files``).

    ``files`` maps each path inside the variant directory to its bytes, read by
    the caller from the actual build output. Nothing is fetched here. When ``kernel``
    is given, metadata naming a different kernel is refused.
    """
    match = VARIANT.fullmatch(variant) if isinstance(variant, str) else None
    if match is None:
        return _refuse(str(variant), "REFUSED_INVALID_EVIDENCE", "variant name is not in the kernels layout")
    if evidence is None and files is None:
        return _refuse(variant, "UNAVAILABLE", "no build evidence supplied")
    if not isinstance(evidence, dict) or not isinstance(files, dict) or not files:
        return _refuse(variant, "REFUSED_INVALID_EVIDENCE", "metadata and file bytes are both required")
    if any(key not in evidence for key in METADATA_REQUIRED):
        return _refuse(variant, "REFUSED_INVALID_EVIDENCE", "metadata.json lacks a required field")
    if kernel is not None and str(evidence["name"]).replace("_", "-") != kernel:
        return _refuse(variant, "REFUSED_INVALID_EVIDENCE", "metadata names a different kernel")
    backend = evidence["backend"]
    prefix = re.match(r"[a-z]+", match["backend"])[0]
    if not isinstance(backend, dict) or backend.get("type") != BACKEND_TYPES[prefix]:
        return _refuse(variant, "REFUSED_INVALID_EVIDENCE", "metadata backend does not match the variant name")
    digest = evidence["digest"]
    if (not isinstance(digest, dict) or not digest
            or any(not isinstance(v, str) or not SHA256.fullmatch(v) for v in digest.values())):
        return _refuse(variant, "REFUSED_INVALID_EVIDENCE", "metadata digest is not a sha256 map")
    if set(digest) != set(files):
        return _refuse(variant, "REFUSED_DIGEST_MISMATCH", "built files and declared digests differ in paths")
    for path in sorted(digest):
        data = files[path]
        if not isinstance(data, (bytes, bytearray)) or hashlib.sha256(data).hexdigest() != digest[path]:
            return _refuse(variant, "REFUSED_DIGEST_MISMATCH", "file bytes do not match the declared digest")
    listing = "".join(f"{digest[path]}  {path}\n" for path in sorted(digest))
    artifact = hashlib.sha256(listing.encode("utf-8")).hexdigest()
    clean, provenance = _provenance(evidence.get("provenance"))
    if provenance is None:
        out = _refuse(variant, "NOT_REPRODUCIBLE", "no build provenance with a full commit and dirty flag")
    elif not clean:
        out = _refuse(variant, "NOT_REPRODUCIBLE", "provenance records a dirty source tree")
    else:
        out = {"variant": variant, "state": "SUPPORTED",
               "reason": "file digests verified and provenance clean"}
    out.update(files=len(digest), artifact_sha256=artifact, provenance=provenance)
    return out


def energy_state(measurement=None):
    """MEASURED only for a real record with raw positive samples; otherwise UNAVAILABLE.

    A zero or negative sample is refused. It is never clamped and kept.
    """
    if measurement is None:
        return {"state": "UNAVAILABLE", "reason": "no energy measurement supplied"}
    keys = {"samples_joules", "method", "device", "observed_at", "source_file_sha256"}
    if not isinstance(measurement, dict) or set(measurement) != keys:
        return {"state": "REFUSED", "reason": "energy record has unexpected or missing fields"}
    samples = measurement["samples_joules"]
    if (not isinstance(samples, list) or not samples
            or any(type(s) is not float or not math.isfinite(s) or s <= 0.0 for s in samples)):
        return {"state": "REFUSED", "reason": "energy samples must be raw, finite and positive"}
    if any(not isinstance(measurement[k], str) or not measurement[k]
           for k in ("method", "device")) or not STAMP.fullmatch(str(measurement["observed_at"])):
        return {"state": "REFUSED", "reason": "energy record lacks its method, device or UTC time"}
    if not SHA256.fullmatch(str(measurement["source_file_sha256"])):
        return {"state": "REFUSED", "reason": "energy record is not bound to source bytes"}
    ordered = sorted(samples)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2.0
    return {"state": "MEASURED", "samples": len(samples), "median_joules": repr(median),
            "method": measurement["method"], "device": measurement["device"],
            "observed_at": measurement["observed_at"],
            "source_file_sha256": measurement["source_file_sha256"]}


def matrix(kernel, declared, *, reference_environment=None, evidence=None, files=None, energy=None):
    """Assess every declared variant of one kernel.

    ``declared`` is the list of variant names the kernel intends to support.
    ``evidence`` and ``files`` map a variant name to its metadata and bytes.
    ``reference_environment`` is ``qualify.environment()`` from an actual run.
    """
    evidence, files = evidence or {}, files or {}
    if len(set(declared)) != len(declared) or set(evidence) - set(declared) or set(files) - set(declared):
        raise ValueError("evidence was supplied for a variant that is not declared")
    variants = [assess_variant(name, evidence.get(name), files.get(name), kernel) for name in sorted(declared)]
    supported = [v for v in variants if v["state"] == "SUPPORTED"]
    reference = ({"path": "numpy-cpu", "state": "UNAVAILABLE", "reason": "no reference run recorded"}
                 if reference_environment is None else
                 dict(reference_environment, path="numpy-cpu", state="RECORDED"))
    if supported:
        state = "VARIANTS_SUPPORTED"
    elif reference["state"] == "RECORDED":
        state = "REFERENCE_PATH_ONLY"
    else:
        state = "UNAVAILABLE"
    artifact = None
    if supported:
        artifact = {"identity": "MEASURED",
                    "variants": {v["variant"]: v["artifact_sha256"] for v in supported}}
    return {"kernel": kernel, "state": state, "reference_path": reference, "variants": variants,
            "energy": energy_state(energy), "artifact": artifact}
