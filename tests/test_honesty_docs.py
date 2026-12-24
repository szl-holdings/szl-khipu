"""Honesty lock: cards never paint proven_trust true, joules, or a 1.5B train in this tree."""

from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED = [
    (ROOT / "README.md", "Conjecture 1"),
    (ROOT / "README.md", "energy UNAVAILABLE"),
    (ROOT / "README.md", "Not 1.5B"),
    (ROOT / "CARD.md", "proven_trust"),
    (ROOT / "CARD.md", "UNAVAILABLE"),
    (ROOT / "LICENSE", "Copyright 2026 SZL Holdings"),
    (ROOT / "CODEOWNERS", "@stephenlutar2-hash"),
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class HonestyDocs(unittest.TestCase):
    def test_no_proven_trust_true(self) -> None:
        for path in ROOT.rglob("*.md"):
            if any(p in path.parts for p in (".venv", "node_modules", "__pycache__", "atelier-space", "atelier")):
                continue
            text = _read(path)
            self.assertNotRegex(
                text,
                r"proven_trust\s*[:=]\s*true",
                msg=f"{path} paints proven_trust true",
            )

    def test_required_phrases(self) -> None:
        for path, phrase in REQUIRED:
            self.assertIn(phrase, _read(path), f"{path} missing {phrase!r}")

    def test_readme_frontmatter(self) -> None:
        text = _read(ROOT / "README.md")
        self.assertTrue(text.startswith("---\n"))
        self.assertIn("license: apache-2.0", text)
        self.assertIn("library_name: numpy", text)
        self.assertIn("governed-ai", text)
        self.assertIn("Knot the run. Hash the proof. Fail closed.", text)

    def test_space_yaml(self) -> None:
        text = _read(ROOT / "spaces" / "README.md")
        self.assertIn("title: SZL KHIPU", text)
        self.assertIn("emoji:", text)
        self.assertIn("sdk: gradio", text)
        version = re.search(r"^sdk_version: (\d+\.\d+\.\d+)$", text, re.MULTILINE)
        self.assertIsNotNone(version)
        sdk_version = version.group(1)
        self.assertGreaterEqual(tuple(map(int, sdk_version.split("."))), (6, 27, 0))
        self.assertEqual(int(sdk_version.split(".")[0]), 6)
        self.assertIn(f"gradio=={sdk_version}", _read(ROOT / "spaces" / "requirements.txt").splitlines())
        project = tomllib.loads(_read(ROOT / "pyproject.toml"))
        self.assertEqual(project["project"]["optional-dependencies"]["gradio"], ["gradio>=6.27.0,<7"])
        self.assertIn("app_file: app.py", text)

    def test_space_holographic_chrome(self) -> None:
        text = _read(ROOT / "spaces" / "app.py")
        # SZL KANCHAY founder tokens replace the legacy hologram hex (#05070d / #3af4c8 / #e8c074).
        self.assertIn("var(--bg)", text)
        self.assertIn("var(--accent)", text)
        self.assertIn("chip-conjecture", text)
        self.assertIn('SZL_DIR = ROOT / "szl_khipu" / "szl"', text)
        self.assertIn("footer { display: none", text)
        self.assertIn("Conjecture 1", text)
        self.assertIn("energy UNAVAILABLE", text)
        self.assertIn("system fonts", text.lower())
        self.assertNotIn("proven_trust=true", text)
        self.assertIn("evaluate_anatomy", text)
        self.assertIn("five-organ", text.lower())

    def test_readme_names_anatomy(self) -> None:
        text = _read(ROOT / "README.md")
        self.assertIn("evaluate_anatomy", text)
        self.assertIn("szl-holdings/anatomy", text)
        self.assertIn("Not a Three.js rehost", text)

    def test_readme_runtime_and_pricing_boundary(self) -> None:
        text = _read(ROOT / "README.md")
        self.assertNotIn("governed agent change management** in production", text)
        self.assertIn("does not itself prove or authorize a production deployment", text)
        self.assertNotIn("docs/pricing", text)
        self.assertIn("Pricing + SKUs:** not maintained in this repository", text)

    def test_pyproject(self) -> None:
        text = _read(ROOT / "pyproject.toml")
        self.assertIn('name = "szl-khipu"', text)
        # The release gate binds the tag to [project].version only; a bump that
        # misses szl_khipu.__version__ would ship a wheel that misreports itself.
        import szl_khipu

        declared = tomllib.loads(text)["project"]["version"]
        self.assertRegex(declared, r"^\d+\.\d+\.\d+$")
        self.assertEqual(szl_khipu.__version__, declared)
        lock = tomllib.loads(_read(ROOT / "uv.lock"))
        package = [row for row in lock["package"] if row["name"] == "szl-khipu"]
        self.assertEqual(len(package), 1)
        self.assertEqual(package[0]["version"], declared)
        self.assertIn('requires-python = ">=3.11"', text)
        self.assertIn("numpy>=1.26", text)
        self.assertIn("gradio", text)
        self.assertIn("torch", text)
        self.assertIn("Apache-2.0", text)
        self.assertIn('szl-khipu = "szl_khipu.cli:main"', text)
        self.assertIn("Stephen P. Lutar Jr. / SZL Holdings", text)
        self.assertIn("0009-0001-0110-4173", text)
        for kw in ('"governed-ai"', '"khipu"', '"lambda-gate"', '"yarqa"', '"receipts"'):
            self.assertIn(kw, text)

    def _assert_legacy_kernel_card_documentation_only(self, text: str) -> None:
        # This is an evidence-only legacy model ID, not a native kernel release.
        # Restrict frontmatter to the exact reviewed, non-library metadata.
        # HF can infer a library from a tag even if library_name is absent.
        parts = text.split("---\n", 2)
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[0], "")
        expected_header = (
            "license: apache-2.0\n"
            "tags:\n"
            "  - governed-ai\n"
            "  - khipu\n"
            "  - lambda-gate\n"
            "  - yarqa\n"
            "  - numpy\n"
            "  - szl-kind:card-only\n"
            "  - szl-audit:2026-12-21\n"
        )
        self.assertEqual(parts[1], expected_header)
        body = parts[2]
        for phrase in (
            "CARD_ONLY", "no weights or executable source",
            "Do not use its automatically generated load, fine-tune, batch inference, or deployment controls",
            "First-class kernel release qualification for this exact slug is UNKNOWN",
            "proven_trust=false", "Conjecture 1 OPEN", "CUDA", "UNAVAILABLE",
            "uploads only this card", "package API parity",
            "PLACEHOLDER", "Different repository ID and API",
            "No remote execution example is provided",
            "not an executable test", "a39337438ff39fd4cee4593c2a4bbd9303adc685",
            "https://pypi.org/project/szl-khipu-kernels/0.1.0/",
            "https://huggingface.co/kernels/SZLHOLDINGS/szl-kernels",
            "https://github.com/szl-holdings/szl-khipu/tree/0287737a526df48f5182f8e8a5f5e4bb2fbaea27",
            "de8cb70313269b135cf6ea2a9a842d3a39426dd0",
        ):
            self.assertIn(phrase, body)
        self.assertNotRegex(body, r"(?i)\b(?:get_kernel|from_pretrained|snapshot_download)\s*\(")
        self.assertNotRegex(body, r"(?i)\btrust_remote_code\s*=")
        self.assertNotRegex(body, r"(?im)^\s*(?:GET|POST)\s+/api/")
        self.assertNotRegex(body, r"(?i)<\s*script\b")
        # The only allowed fenced block is the citation, not executable code.
        fences = re.findall(r"(?m)^\s*(?:```|~~~)([^\n]*)$", body)
        self.assertEqual(fences, ["bibtex", ""])
        self.assertNotIn("LIVE", body)
        self.assertNotIn("Field leader", body)

    def test_kernel_card_is_documentation_only(self) -> None:
        text = _read(ROOT / "hf" / "szl-khipu-kernels" / "README.md")
        self._assert_legacy_kernel_card_documentation_only(text)

    def test_kernel_card_rejects_misleading_metadata_and_execution(self) -> None:
        text = _read(ROOT / "hf" / "szl-khipu-kernels" / "README.md")
        mutations = {
            "library field": text.replace("tags:\n", "library_name: kernels\ntags:\n", 1),
            "library tag": text.replace("tags:\n", "tags:\n  - kernels\n", 1),
            "missing audit classification": text.replace("  - szl-kind:card-only\n", "", 1),
            "loader call": text + '\nget_kernel("SZLHOLDINGS/szl-khipu-kernels")\n',
            "remote-code opt-in": text + "\ntrust_remote_code=True\n",
            "executable block": text + "\n```python\nprint('not a card')\n```\n",
            "missing warning": text.replace("Do not use its automatically generated load, fine-tune, batch inference, or deployment controls", ""),
            "missing native identity boundary": text.replace("Different repository ID and API", ""),
            "missing dated inventory": text.replace("a39337438ff39fd4cee4593c2a4bbd9303adc685", "unknown"),
        }
        for name, mutated in mutations.items():
            with self.subTest(name=name):
                self.assertNotEqual(text, mutated)
                with self.assertRaises(AssertionError):
                    self._assert_legacy_kernel_card_documentation_only(mutated)

    def test_tiny_and_agent_cards(self) -> None:
        tiny = _read(ROOT / "hf" / "TinyKhipu-Nano" / "README.md")
        agent = _read(ROOT / "hf" / "ReceiptAgent-Nano" / "README.md")
        moons = _read(ROOT / "hf" / "Moons-Nano" / "README.md")
        embed = _read(ROOT / "hf" / "MiniEmbed-Nano" / "README.md")
        self.assertTrue("NAVIGATE" in tiny and "ABSTAIN" in tiny)
        self.assertTrue("Not 1.5B" in tiny)
        self.assertTrue("4-way" in agent or "kernel is truth" in agent.lower())
        self.assertTrue("kernel is truth" in agent.lower() or "HARD_DENY" in agent)
        self.assertTrue("2→8→2" in moons or "2-8-2" in moons)
        self.assertTrue("Not 1.5B" in moons or "1.5B" in moons)
        self.assertTrue("V=64" in embed or "64 × 12" in embed or "64x12" in embed.lower())
        self.assertTrue("Not neural" in embed or "not a neural" in embed.lower())
        self.assertTrue("3290" in embed or "64 × 12" in embed)

    def test_never_claims_joules_measured(self) -> None:
        blob = "\n".join(
            _read(p)
            for p in ROOT.rglob("*.md")
            if not any(x in p.parts for x in (".venv", "node_modules", "atelier-space", "atelier"))
        )
        self.assertIsNone(re.search(r"energy_j\s*[:=]\s*[1-9]", blob))
        self.assertIn("never a fabricated joule", blob.lower())


if __name__ == "__main__":
    unittest.main()
