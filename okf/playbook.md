---
title: "Engineering Playbook"
description: "Contributor workflows, self-sync protocol, CI verification, and release checklist for Boostao/blueprint."
status: active
verified_at: 2026-12-01
covers: ["pyproject.toml", ".github/workflows/**", "scripts/okf_checks.d/blueprint_self_sync.py"]
tags: ["playbook", "ci", "testing", "self-sync", "release"]
---

# Engineering Playbook

Operational runbook for developing, verifying, self-syncing, and releasing `Boostao/blueprint`.

## 1. Prerequisites & Local Execution
- **Python:** `>= 3.11` stdlib only (`pyproject.toml` `dependencies = []`).
- **Optional:** `uv` / `uvx` for wheel builds and ephemeral CLI smoke tests; `gh` CLI for authenticated GitHub harvest tests.
- Run from the working tree without installing:
  ```bash
  PYTHONPATH=src python3 -m blueprint --version
  PYTHONPATH=src python3 -m blueprint --help
  ```
- Ephemeral packaging check (with `uv` or bare Python venv):
  ```bash
  uvx --from . blueprint --version
  # Bare Python fallback:
  python3 -m venv /tmp/bp-smoke && /tmp/bp-smoke/bin/pip install -q . && /tmp/bp-smoke/bin/blueprint --version && rm -rf /tmp/bp-smoke
  ```

## 2. Standard Verification Gate
Run before every commit or PR (mirrors [`.github/workflows/ci.yml`](../.github/workflows/ci.yml)):

```bash
# 1. Full stdlib unit & integration suite
python3 -m unittest discover -s tests -p 'test_*.py' -v

# 2. OKF v0.3 hygiene + Blueprint self-sync plugin
python3 scripts/check-okf.py

# 3. Static HTML viewer build check (emits gitignored site/okf/index.html)
PYTHONPATH=src python3 -m blueprint viewer
```

Optional PR-diff freshness and environment diagnostics:
```bash
python3 scripts/check-okf.py --diff-base origin/main
PYTHONPATH=src python3 -m blueprint doctor
```

## 3. Vendored Self-Sync Protocol (`D-10`, `D-11`)
`Boostao/blueprint` dogfoods its own vendored checker and core skill. Whenever you edit an authoritative source below, sync its dogfooded copy in the **same commit**:

| Authoritative Source | Dogfooded Target | Sync Mechanism |
|---|---|---|
| `src/blueprint/check_okf.py` | `scripts/check-okf.py` | `PYTHONPATH=src python3 -m blueprint upgrade --force` (keeps `# blueprint:managed` header) |
| `src/blueprint/templates/core/skills/okf-curator/SKILL.md` | `.agents/skills/okf-curator/SKILL.md` | Copy verbatim |
| `src/blueprint/templates/core/CLAUDE.md` | `CLAUDE.md` | Copy verbatim (`@AGENTS.md\n`) |

[`scripts/okf_checks.d/blueprint_self_sync.py`](../scripts/okf_checks.d/blueprint_self_sync.py) fails `scripts/check-okf.py` on any drift, missing file, or stale skill under `.agents/skills/` (while preserving Blueprint's repo-only `blueprint-bootstrap` skill). Note that `scripts/build-okf-viewer.py` is not vendored in Blueprint itself; CI runs `PYTHONPATH=src python3 -m blueprint viewer` directly.

## 4. Same-Commit & Wave-Boundary Curation
- Update affected `okf/present/*.md` docs in the same PR when changing CLI flags, `okf.toml` keys, frontmatter rules, tiers, or traits, and bump `verified_at`.
- During parallel multi-agent worktree waves, let code workers focus on implementation and reconcile shared `okf/` docs cleanly at the wave boundary to avoid merge conflicts.
- Record durable architecture shifts as the next sequential `D-XX` entry in [decisions.md](decisions.md).

## 5. Safe Read-Only Harvest Dry-Runs
When testing `blueprint harvest` against external local repositories:
- Always pass `--output /tmp/<scratch-dir>` and delete `/tmp/<scratch-dir>` afterward so target repositories remain untouched.
- Never commit personal paths or private client details into `Boostao/blueprint`.

## 6. CI & GitHub Pages
- [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs `unittest`, `scripts/check-okf.py` (`fetch-depth: 0` for `covers:` PR diffs), `PYTHONPATH=src python3 -m blueprint viewer`, and `--version` on Python `3.11` and `3.13`.
- [`.github/workflows/okf-pages.yml`](../.github/workflows/okf-pages.yml) publishes Blueprint's own interactive knowledge base to GitHub Pages on pushes to `main`.

## 7. Release Checklist
1. Bump `version` in [`pyproject.toml`](../pyproject.toml), `src/blueprint/__init__.py`, and `[blueprint].version` in [`okf.toml`](../okf.toml).
2. Re-sync `scripts/check-okf.py` (`PYTHONPATH=src python3 -m blueprint upgrade --force`) and confirm `python3 scripts/check-okf.py` exits `0`.
3. Run full verification (`unittest`, `check-okf.py`, `blueprint viewer`, `blueprint doctor`, `uv build --wheel` with zero warnings).
4. Tag `vX.Y.Z` and publish the GitHub Release.
