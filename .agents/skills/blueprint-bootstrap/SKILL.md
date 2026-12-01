---
name: blueprint-bootstrap
description: Two-phase workflow to bootstrap or retrofit any repository with Boostao Blueprint (OKF v0.3) via zero-dirt forensic harvesting, targeted gap interview, scaffolding, and verified knowledge population.
---

# Boostao Blueprint Bootstrap Skill

> This skill lives exclusively inside `Boostao/blueprint` and is **never** vendored into downstream repositories.

## Hard Rules

1. **Evidence before prose.** Never invent architecture, endpoints, CLI flags, schemas, or invariants that are not confirmed in code, git history, or user answers.
2. **Never silently move, overwrite, or delete user docs.** Always confirm stray-markdown actions first.
3. **Zero fake meta-filler.** Never seed `D-01: Adopted OKF v0.3` or Blueprint boilerplate into a project's decisions, history, or README.
4. **Zero personal path leaks.** Local sibling repos or host paths belong in gitignored `.agents.local.md`, never in tracked files.
5. **End green.** Finish only when `python3 scripts/check-okf.py` exits `0` with zero errors (and no unresolved `template-placeholder` warnings).

## Unified 6-Step Bootstrap Flow

### 1. Harvest Evidence (Zero Repo Dirt)
Run forensic harvesting before proposing structure or touching any file:

```bash
# Preferred (zero permanent install):
uvx --from git+https://github.com/Boostao/blueprint blueprint harvest .

# Bare Python 3.11+ fallback (no uv):
python3 -m venv /tmp/bp-venv && /tmp/bp-venv/bin/pip install -q git+https://github.com/Boostao/blueprint
/tmp/bp-venv/bin/blueprint harvest .
```

- Pass `--skip-gh` when offline, unauthenticated, or on a local-only repo.
- `harvest` writes `.blueprint-harvest/dossier.md` (auto-excluded via `.git/info/exclude`, zero `git status` dirt, zero personal absolute paths).

### 2. Read the Dossier & Real Code
Read `.blueprint-harvest/dossier.md` alongside actual entrypoints, package manifests, CI workflows, tests, and existing docs.
- Note the recommended tier (`core` vs `system`) and stackable traits (`r-pkg`, `go-wails`, `batch-data`, `cad-design`, `service-deploy`, `client-delivery`, or zero traits for pure generic core).
- If legacy `okf/00_index.md` exists, plan an in-place migration to OKF v0.3 `okf/index.md` (`blueprint init` refuses legacy `00_index.md` unless `--force`).

### 3. Ask 3–5 Sharp Gap Questions (Wait for Answers)
Ask ONE concise batch covering only what code and git history cannot answer:
1. **Audience & Goal:** Who owns or receives this repo (internal team, client handoff, public OSS) and what is its core purpose?
2. **Hard Invariants vs. Personal Taste:** Which constraints are non-negotiable (safety, compliance, schemas, dimensions/BOM) versus flexible style?
3. **Tier, Traits & Stray Docs:** Confirm the proposed tier/traits and what to do with any unindexed `.md` files (fold into `okf/`, archive in `archive/`, allowlist in `okf.toml`, or delete).
4. **Local Refs & Open Decisions:** Any sibling repos/datasets for gitignored `.agents.local.md`, or pending architectural/client decisions to log?

Wait for user replies before running `init` or moving files.

### 4. Run `blueprint init`
Scaffold the confirmed tier and traits:

```bash
uvx --from git+https://github.com/Boostao/blueprint blueprint init . --tier <core|system> [--trait <name> ...]
```

- **`core`:** Lean flat `okf/` (`index.md`, `decisions.md`, `playbook.md`), `AGENTS.md`, `CLAUDE.md`, Copilot shim, single `okf-curator` skill, sparse `okf.toml`, `scripts/check-okf.py`, `.gitattributes`.
- **`system`:** Purely additive on top of `core` — adds `okf/present/{architecture,domain}.md`, `okf/history/evolution.md`, `.agents.local.md.example`, and `.github/PULL_REQUEST_TEMPLATE.md` without moving `decisions.md` or `playbook.md`.
- Pass `--vendor-viewer` only if the repo explicitly needs an offline vendored `scripts/build-okf-viewer.py` (default keeps repos lean; `blueprint viewer` runs from the CLI and `client-delivery` builds a CI artifact).

### 5. Populate Verified OKF Truth
Replace all template stubs with grounded facts:
- **`AGENTS.md`** (`< 24 KB`): real mission, routing table, verified build/test commands, and hard invariants. User-authored routing rows and build/test commands are preserved non-destructively by future `blueprint promote` and `blueprint add-trait` delimited-block merges.
- **`okf.toml`**: verify `[project].repo` is a real `<org>/<repo>` slug (or omit `repo` if the repo has no remote — never leave a placeholder slug). Only list project-specific deltas in `[paths]` (lists union onto built-in defaults automatically).
- **`okf/index.md`** (`okf_version: "0.3"`, `<= 10 KB`): links every `okf/` doc plus a project-specific `Starter Prompt` code block.
- **`okf/decisions.md`**: real `### D-01:`..`D-XX:` engineering/client decisions (omit fake Blueprint meta-decisions).
- **`okf/playbook.md`**: verified prerequisites, run/test commands, and access/secrets/data handoff table.
- **`okf/present/*.md`** (`system`): use concise frontmatter (`title`, `status`) and narrow public-contract `covers:` globs (never blanket `src/**`).
- Keep `okf/now.md` and `okf/log.md` omitted unless the team explicitly opts in.

### 6. Verify & Hand Off
```bash
python3 scripts/check-okf.py
```
Resolve all errors and `template-placeholder` warnings. If the user wants a browseable HTML deliverable, run `uvx --from git+https://github.com/Boostao/blueprint blueprint viewer .` (or `python3 scripts/build-okf-viewer.py` if `--vendor-viewer` was used).
