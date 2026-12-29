# SPDX-License-Identifier: Apache-2.0
# (c) 2026 Lutar, Stephen P. - SZL Holdings - ORCID 0009-0001-0110-4173
"""Copies the khipu data into a built package. Everything else about the build is in pyproject.toml.

The data has one home, research/okr_corpus. A checkout reads it there. An installed package has no
research folder, so okr_khipu looks for the same files next to itself.
"""
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

HOME = Path("research/okr_corpus")
DATA = ("okr_corpus_v1.json.gz", "okr_relations_v1.json", "LICENSE-OKR.txt")


class BuildWithData(build_py):
    def run(self):
        super().run()
        if not self.editable_mode:
            for name in DATA:
                self.copy_file(HOME / name, Path(self.build_lib) / "szl_khipu" / name)

    def get_source_files(self):  # what a source archive must carry so that it can be built in turn
        return [*super().get_source_files(), *(str(HOME / name) for name in DATA)]


setup(cmdclass={"build_py": BuildWithData})
