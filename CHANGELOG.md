# Changelog

All notable changes to `szl-khipu` are recorded here. PyPI currently serves **0.2.4**; 0.2.5 and 0.2.6 were tagged and released on GitHub but never reached PyPI, and `pyproject.toml` on main declares **0.2.7**. Publishing 0.2.7 is a separate, owner-approved step (wiring census B10). Nothing in this file is a publication claim.

## [0.2.7] - unreleased (pyproject on main)
- feat(console): `szl-khipu console`, a web page and server for testing rules on 619 real khipus. A rule is frozen before it is counted, a khipu's numbers are held back until someone asks for them on the record, and models are blind-tested against scrambled copies. `scripts/install_console.sh` installs or updates it as a user service on a tailnet, and goes back if the new version does not answer.
- docs(research): the first blind test, with its frozen designs, raw replies and scorer (`research/okr_blind_test`). Two models use the known sums on 8 real khipus, but add almost nothing to plain code.
- fix(console): a tagged Tailscale machine is nobody's login. The installer took a tagged server's own label for its owner, which locked the owner out.
- docs(research): the plan for a blind test on all 82 khipus that can be tested, fixed in `szl_khipu/console/study.py` and published before the first call. Its limits were written down while it ran, before any score.
- feat(console): the page shows how far that test is, and its result once all khipus are done.
- fix(console): when an update fails, the installer also brings back the older version's start line.
- fix(build): an installed package now carries the khipu records, so the console starts without a checkout.
- fix(okr): the value-rule audit reads the older label format in full and refuses files it cannot cover; the structure READMEs state what those datasets cannot show.
- fix(release): align package metadata and lock for v0.2.7 (#200, 767f835)
- ci(hygiene): wire the canonical repo-hygiene gate (6102259)
- docs(hygiene): add missing README sections and CITATION.cff (f04d378)
- build(deps): bump actions/setup-python (#201, 0fe7475)
- fix(bench): the selective-risk benchmark matches handles as whole names, so `khipu.handle.alpha.evil` no longer counts as `khipu.handle.alpha`; its published result is unchanged

## [0.2.6] - 2026-12-14 (GitHub release only; not on PyPI)
- chore(deps): add uv.lock so dependencies are resolved and pinned (56b7fdc)

## [0.2.5] - 2026-12-12 (GitHub release only; not on PyPI)
- fix: preserve byte-pinned evidence sources across checkouts (#196, 4f20905)
- feat (propose-only): DoRA/rsLoRA local ablation arms, abstain-F1 delta log (#197, 30e6416)
- feat (propose-only): tiled online-softmax kernel contract, fail-closed selective gate, ONNX backend adapter, YARQA equal-budget harness; additive, stdlib-only (#198, d4194fd)
- fix (propose-only): re-cut yarqa CPU receipt and reseal okr manifest; fail-closed drift fix (#195, e0fd052)
- security: gitleaks v3 baseline with all default rules active; workflow passes --config explicitly (7118c1f, 473e3a8)
- chore(security): estate standard security controls and release signing (ad4a622, 43e9a29)
- ops drains: #190, #193, #194 (a33f438, 7774a1f, b689a89)

## [0.2.4] - 2026-12-07
- Latest version on PyPI.
