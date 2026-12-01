---
title: "Boostao Blueprint Architecture"
description: "Package layout, module boundaries, CLI surface, header-stamped upgrades, and static viewer design."
status: active
verified_at: 2026-12-01
covers: ["src/blueprint/cli.py", "src/blueprint/check_okf.py", "pyproject.toml"]
tags: ["architecture", "cli", "vendoring", "viewer"]
---

# Architecture

`Boostao/blueprint` is a zero-dependency Python `>= 3.11` package (`boostao-blueprint`, [`pyproject.toml`](../../pyproject.toml)) built around two strictly standalone modules (`check_okf.py` and `viewer.py`) and a lean scaffolding/harvesting CLI ([`D-01`](../decisions.md), [`D-11`](../decisions.md)).

## Package & Repository Layout

```text
Boostao/blueprint/
├── pyproject.toml                   # Packaging metadata (dependencies = [], `blueprint` CLI script)
├── okf.toml                         # Sparse self-dogfooded OKF v0.3 config (prunes templates & site/okf)
├── .gitattributes                   # Marks scripts/check-okf.py linguist-vendored
├── AGENTS.md                        # Dual-route entrypoint (Route A: bootstrap; Route B: contribute)
├── CLAUDE.md                        # Verbatim `@AGENTS.md` shim
├── .agents.local.md.example         # Local machine override template
├── .agents/skills/
│   ├── blueprint-bootstrap/SKILL.md # Repo-local onboarding skill (NEVER vendored downstream)
│   └── okf-curator/SKILL.md         # Synced copy of templates/core/skills/okf-curator/SKILL.md
├── okf/                             # Dogfooded system-tier OKF v0.3 knowledge base
├── scripts/
│   ├── check-okf.py                 # Header-stamped vendored copy of src/blueprint/check_okf.py
│   └── okf_checks.d/
│       └── blueprint_self_sync.py   # Verifies parity with src/blueprint/
├── src/blueprint/
│   ├── __init__.py                  # __version__, BLUEPRINT_REPO, OKF_SPEC_VERSION
│   ├── __main__.py                  # `python3 -m blueprint` launcher
│   ├── cli.py                       # Unified argparse CLI dispatcher (positional `[path]` everywhere)
│   ├── scaffold.py                  # init, add-trait, promote, upgrade, hooks, doctor
│   ├── harvest.py                   # Zero-dirt forensic repo/git/gh harvester & recommender
│   ├── check_okf.py                 # STANDALONE OKF v0.3 hygiene & plugin engine (no blueprint.* imports)
│   ├── viewer.py                    # STANDALONE 3-theme static HTML viewer (no blueprint.* imports)
│   └── templates/
│       ├── core/                    # Universal shims, workflows, README, single `okf-curator` skill
│       ├── tiers/{core,system}/     # 2 non-moving additive tiers
│       └── traits/{r-pkg,go-wails,batch-data,cad-design,service-deploy,client-delivery}/
└── tests/                           # Stdlib unittest suite
```

## Module Boundaries

```mermaid
flowchart TB
    CLI["cli.py (unified [path] CLI)"]
    CLI --> SCAFFOLD["scaffold.py (init, add-trait, promote, upgrade, hooks, doctor)"]
    CLI --> HARVEST["harvest.py (forensic dossier + subdir/stack detection)"]
    CLI --> CHECK["check_okf.py (STANDALONE hygiene + plugin runner)"]
    CLI --> VIEWER["viewer.py (STANDALONE 3-theme static HTML viewer)"]

    SCAFFOLD --> TEMPLATES["templates/ (core, tiers/core, tiers/system, 6 traits)"]
    SCAFFOLD -. stamps & vendors .-> CHECK
    SCAFFOLD -. optional --vendor-viewer .-> VIEWER
    SCAFFOLD --> HARVEST
    SCAFFOLD --> CHECK
```

| Module | Public Entrypoints | Standalone Rule |
|---|---|---|
| `src/blueprint/cli.py` | `main(argv=None) -> int` | Uses `blueprint.*` |
| `src/blueprint/scaffold.py` | `init_repo`, `add_trait`, `promote_repo`, `upgrade_repo`, `manage_hooks`, `doctor_repo` | Uses `blueprint.*` + `templates/` |
| `src/blueprint/harvest.py` | `harvest_repo`, `detect_stack_and_recommendations`, `main(argv)` | Stdlib only; zero dirt via `.git/info/exclude` |
| `src/blueprint/check_okf.py` | `check_hygiene`, `load_config`, `parse_yaml_frontmatter`, `main(argv)` | **Strictly standalone** — zero `blueprint.*` imports |
| `src/blueprint/viewer.py` | `build_viewer`, `main(argv)` | **Strictly standalone** — zero `blueprint.*` imports |

## CLI Command Surface

All subcommands accept a unified positional `[path]` (default `.`) alongside `--root` as a backward-compatible alias:

| Subcommand | Purpose |
|---|---|
| `blueprint harvest [path]` | Inspect tree, stack/subdir signals, git history, optional `gh` metadata; write `.blueprint-harvest/dossier.md` (`--json` adds `dossier.json`) |
| `blueprint init [path]` | Scaffold sparse `okf.toml`, `core` or `system` tier (`lite`/`package` aliases), traits, `scripts/check-okf.py`, `.gitattributes` (`--auto`, `--vendor-viewer`, `--force`, `--dry-run`) |
| `blueprint add-trait <trait> [path]` | Layer a trait post-init; updates `okf.toml`, ignores, plugins, `okf/index.md`, and delimited `AGENTS.md` trait/validation blocks |
| `blueprint promote <tier> [path]` | Non-moving additive upgrade (`core -> system`); adds missing `present/` & `history/` docs, links them, and updates `AGENTS.md` routing block |
| `blueprint upgrade [path]` | Update header-stamped managed scripts in `scripts/` safely (`--force`, `--dry-run`) |
| `blueprint check [path]` | Run OKF v0.3 hygiene, secret guard, staleness (`--diff-base`, `--strict-freshness`), plugins, `--json`, `--github-annotations` |
| `blueprint viewer [path]` | Build standalone 3-theme `:tao-blueprint:` HTML knowledge base (`site/okf/index.html`) |
| `blueprint hooks <install\|remove\|status> [path]` | Manage worktree-safe `# blueprint:pre-commit-hook` block in `<git-common-dir>/hooks/pre-commit` |
| `blueprint doctor [path]` | Report Python, git/`gh`, `okf.toml`, header-stamped script status, hooks, and `check_hygiene()` |

## Header-Stamped Executable-Only Upgrades (`D-11`)
Target repositories carry **zero lockfile plumbing** (no `.agents/blueprint-lock.json`):
- **Managed executables:** `scripts/check-okf.py`, optional `scripts/build-okf-viewer.py` (`--vendor-viewer`), and trait plugins under `scripts/okf_checks.d/*.py` carry a single header directly below the shebang:
  ```python
  # blueprint:managed source=<src> version=<ver> sha256=<body_sha256>
  ```
- **User-owned forever:** `AGENTS.md`, `CLAUDE.md`, `.github/*`, `.agents/skills/okf-curator/SKILL.md`, and `okf/**` are scaffold-once and never overwritten by `upgrade`.
- **Safe `blueprint upgrade`:** compares the on-disk body SHA-256 against the header's `sha256`:
  - Clean match (or `--force`): updates in place, re-stamps the header, and bumps `[blueprint].version` in `okf.toml`.
  - User-modified (mismatch without `--force`): leaves the file intact and writes `<file>.blueprint.new` alongside it.
- **GitHub Linguist hygiene:** `init` marks vendored checker/viewer scripts `linguist-vendored` in `.gitattributes` so small R/Go/Julia/CAD repos keep accurate repository language statistics.

## Static HTML Viewer Architecture (`viewer.py`)
`src/blueprint/viewer.py` emits a single self-contained `index.html` usable over `file://`, email/CI artifacts, or GitHub Pages:
- **Brand & Themes:** embeds the `:tao-blueprint:` SVG mark/favicon, 3 Boostao Developer Theme Pack palettes (`blueprint`, `midnight`, `daylight`), and a lean 10-language syntax highlighter.
- **Stakeholder-first UX:** excludes `*/AGENTS.md` from navigation and search; defaults subtitle to `okf/index.md` `description`; displays a neutral `Verified YYYY-MM-DD` pill and tucks CI metadata (`type`, `stale_after`, file path, `covers:`) inside a collapsed `Doc Info` disclosure.
- **Decisions & Sign-Offs:** highlights `Decisions` with an amber `Needs Sign-Off (N)` badge and pins pending client sign-off cards to the top, normalized into canonical buckets (`All`, `Needs Sign-Off`, `Accepted`, `Proposed`, `Deferred`, `Superseded`).
- **Offline Portability:** base64-inlines local relative images (`<= 2 MB`), renders a clear offline caption (`Offline mode — diagram source (Mermaid)`) when Mermaid CDN is unreachable, and provides a secondary `Copy AI Prompt` toolbar button with safe `file://` clipboard fallback.

## Related Specifications
- [OKF v0.3 Spec & Hygiene Contract](okf_spec.md)
- [Tiers & Composable Traits](traits_and_tiers.md)
- [Architectural Decisions Register](../decisions.md)
