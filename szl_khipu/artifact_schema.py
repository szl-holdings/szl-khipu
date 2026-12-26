# SPDX-License-Identifier: Apache-2.0
"""Validate the four Nano archive formats before a snapshot can serve inference."""

import io
import math
import struct
import zipfile
import zlib

import numpy as np

from szl_khipu.train import mini_embed, receipt_agent, tiny_khipu

_SCHEMAS = {
    "tiny_khipu.npz": {"E": (tiny_khipu.V, tiny_khipu.D), "W": (2, tiny_khipu.D),
                       "b": (2,), "Wc": (tiny_khipu.D,)},
    "receipt_agent.npz": {"W1": (16, receipt_agent.FEATURE_DIM), "b1": (16,),
                          "W2": (8, 16), "b2": (8,), "W3": (receipt_agent.N_CLASSES, 8),
                          "b3": (receipt_agent.N_CLASSES,)},
    "moons.npz": {"W1": (8, 2), "b1": (8,), "W2": (2, 8), "b2": (2,)},
    "mini_embed.npz": {"table": (mini_embed.V, mini_embed.D), "V": (), "D": ()},
}
NAMES = tuple(_SCHEMAS)
_HEADER_LIMIT = 1024


def _member(raw: bytes, expected_shape: tuple[int, ...], key: str) -> None:
    stream = io.BytesIO(raw)
    version = np.lib.format.read_magic(stream)
    readers = {(1, 0): np.lib.format.read_array_header_1_0,
               (2, 0): np.lib.format.read_array_header_2_0}
    if version not in readers:
        raise ValueError("unsupported NumPy archive version")
    shape, _fortran, dtype = readers[version](stream, max_header_size=_HEADER_LIMIT)
    scalar = key in {"V", "D"}
    if shape != expected_shape or dtype.kind not in ("iu" if scalar else "f") or dtype.itemsize > 8:
        raise ValueError("incompatible tensor shape or type")
    if len(raw) - stream.tell() != math.prod(shape) * dtype.itemsize:
        raise ValueError("tensor byte length mismatch")
    values = np.frombuffer(raw, dtype=dtype, offset=stream.tell())
    if not np.isfinite(values).all():
        raise ValueError("non-finite tensor")
    if scalar and int(values[0]) != {"V": mini_embed.V, "D": mini_embed.D}[key]:
        raise ValueError("embedding dimensions mismatch")


def validate_archive(name: str, data: bytes) -> None:
    schema = _SCHEMAS[name]
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) != len(schema) or {i.filename for i in infos} != {k + ".npy" for k in schema}:
                raise ValueError("unexpected tensor inventory")
            for key, shape in schema.items():
                info = archive.getinfo(key + ".npy")
                maximum = 16 + _HEADER_LIMIT + math.prod(shape) * 8
                if info.file_size > maximum or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ValueError("tensor bounds or encoding")
                with archive.open(info) as member:
                    raw = member.read(maximum + 1)
                if len(raw) != info.file_size or len(raw) > maximum:
                    raise ValueError("tensor length mismatch")
                _member(raw, shape, key)
    except (OSError, RuntimeError, EOFError, struct.error, zlib.error, zipfile.BadZipFile) as exc:
        raise ValueError("invalid archive") from exc
