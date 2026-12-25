# SPDX-License-Identifier: Apache-2.0
"""Run against a built wheel in an isolated installation with unrelated sibling files."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main(wheel_dir):
    wheels = list(Path(wheel_dir).glob("szl_khipu-*.whl"))
    if len(wheels) != 1:
        raise RuntimeError("expected exactly one Khipu wheel")
    with tempfile.TemporaryDirectory(prefix="khipu-wheel-") as temp:
        install = Path(temp) / "site-packages"
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-index",
                        "--target", str(install), str(wheels[0])], check=True)
        unrelated = install / "artifacts"
        unrelated.mkdir()
        shutil.copyfile(ROOT / "artifacts/moons.npz", unrelated / "moons.npz")
        code = """
import pathlib, sys
sys.path.insert(0, sys.argv[1])
from szl_khipu import http_app
if not pathlib.Path(http_app.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1])):
    raise AssertionError("wrong package imported")
status, metadata = http_app.artifact_readiness()
if status != 503 or metadata["artifact_count"] != int(sys.argv[2]):
    raise AssertionError(metadata)
try:
    result = http_app.api_infer({"kind": "moons"})
except http_app.RequestRejected as error:
    if sys.argv[2] != "0" or error.status != 503:
        raise
else:
    if sys.argv[2] != "1" or result["weights"]["mode"] != "reference":
        raise AssertionError("unconfigured wheel used a sibling archive")
"""
        env = {k: v for k, v in os.environ.items() if not k.startswith("SZL_KHIPU_")}
        for value, expected in ((None, 0), ("", 0), (str(unrelated), 1)):
            scenario = env.copy()
            if value is not None:
                scenario["SZL_KHIPU_ARTIFACT_ROOT"] = value
            subprocess.run([sys.executable, "-I", "-c", code, str(install), str(expected)],
                           cwd=temp, env=scenario, check=True)


if __name__ == "__main__":
    main(sys.argv[1])
