# Boostao Blueprint

**Zero-dependency OKF v0.3 knowledge scaffolding, multi-agent instructions, forensic repo harvesting, CI anti-drift checks, and a 3-theme static HTML knowledge viewer for polyglot repositories.**

Built by [Boostao IT Consultancy Ltd.](https://boostao.ca) on Python `>= 3.11` stdlib only — zero third-party runtime packages, zero Git submodules, and zero lockfile clutter.

---

## Why Blueprint

Repositories accumulate knowledge in scattered Markdown files and competing AI prompt configs (`AGENTS.md`, `CLAUDE.md`, Copilot, Cursor) that drift within weeks.

Boostao Blueprint delivers four lean primitives:
1. **Zero-Dirt Forensic Harvest (`blueprint harvest`)** — inspects stack/subdir signals, git history, and optional GitHub issues/PRs into `.blueprint-harvest/dossier.md` (auto-excluded via `.git/info/exclude`, zero personal paths) so agents document from evidence instead of guessing.
2. **Additive OKF v0.3 Scaffolding (`blueprint init` / `promote` / `add-trait`)** — 2 non-moving tiers (`core`, `system`) + 6 stackable orthogonal traits, sparse `okf.toml`, `.gitattributes` `linguist-vendored`, and zero-drift multi-agent entrypoints (`AGENTS.md`, `CLAUDE.md` -> `@AGENTS.md`, Copilot shim, single `okf-curator` skill).
3. **Standalone Vendored Hygiene (`scripts/check-okf.py`)** — runs offline with bare `python3` in CI or worktree-safe pre-commit hooks: gitignore-aware discovery, broken-link checks, personal path-leak guard, core `.env`/`.pem`/`.key` secret blocking, global `D-XX` uniqueness, `covers:` / `stale_after` staleness warnings, and custom plugins (`scripts/okf_checks.d/`).
4. **Stakeholder-First Static Viewer (`blueprint viewer`)** — compiles `okf/` into a single offline `site/okf/index.html` with the `:tao-blueprint:` mark, 3 Boostao themes (`blueprint`, `midnight`, `daylight`), 10-language syntax highlighting, pinned `Needs Sign-Off` decisions, base64-inlined local images, and `Copy AI Prompt`.

---

## 60-Second Quickstart

Run directly via [`uvx`](https://docs.astral.sh/uv/) with zero permanent install:

```bash
# 1. Harvest repository evidence (zero git status dirt via .git/info/exclude)
uvx --from git+https://github.com/Boostao/blueprint blueprint harvest .

# 2. Scaffold with auto-detected tier and traits (or pass --tier / --trait explicitly)
uvx --from git+https://github.com/Boostao/blueprint blueprint init . --auto

# 3. Verify OKF v0.3 hygiene offline (standalone vendored script)
python3 scripts/check-okf.py

# 4. Optional: build the self-contained HTML viewer (pass --vendor-viewer on init to vendor the script)
uvx --from git+https://github.com/Boostao/blueprint blueprint viewer .
```

**No `uv`? Bare Python 3.11+ fallback:**

```bash
python3 -m venv /tmp/bp && /tmp/bp/bin/pip install -q git+https://github.com/Boostao/blueprint
/tmp/bp/bin/blueprint harvest .
/tmp/bp/bin/blueprint init . --auto
python3 scripts/check-okf.py
/tmp/bp/bin/blueprint viewer .
```

Explicit tier and stackable traits (omit `--trait` for pure generic core):

```bash
# Minimal generic utility
uvx --from git+https://github.com/Boostao/blueprint blueprint init . --tier core

# Polyglot R package + Docker/Helm API + client deliverable
uvx --from git+https://github.com/Boostao/blueprint blueprint init . \
  --tier system \
  --trait r-pkg \
  --trait service-deploy \
  --trait client-delivery
```

---

## Point an AI Agent at Blueprint to Bootstrap Any Repo

Point Claude Code, Codex, Copilot, Cursor, or Antigravity at [`okf/index.md`](okf/index.md) (copy-pasteable **Starter Prompt**), [`AGENTS.md`](AGENTS.md), or [`.agents/skills/blueprint-bootstrap/SKILL.md`](.agents/skills/blueprint-bootstrap/SKILL.md).

The agent follows one unified evidence-first sequence (also embedded offline inside `dossier.md`):
1. **Harvest & Inspect:** Run `blueprint harvest .` and read `.blueprint-harvest/dossier.md` alongside real code and manifests.
2. **Targeted Gap Interview:** Ask 3–5 sharp questions only for what code/git cannot tell (audience/goal, hard invariants vs. personal taste, tier/traits, stray `.md` disposition, sibling local paths for gitignored `.agents.local.md`) and wait for answers.
3. **Init, Populate & Verify:** Run `blueprint init`, write grounded truth (zero fake `D-01: Adopted OKF` filler), and verify `python3 scripts/check-okf.py` exits `0`.

---

## Tiers & Composable Traits

Blueprint uses **2 non-moving tiers** and **6 orthogonal traits** ([full specification & detection rules](okf/present/traits_and_tiers.md)):

- **Tiers:**
  - **`core`** *(legacy aliases: `lite`, `package`)* — flat `okf/{index,decisions,playbook}.md`, `AGENTS.md`, `CLAUDE.md`, Copilot shim, `okf-curator` skill, sparse `okf.toml`, `scripts/check-okf.py`, `.gitattributes`.
  - **`system`** — purely additive on top of `core`: adds `okf/present/{architecture,domain}.md`, `okf/history/evolution.md`, `.agents.local.md.example`, and `.github/PULL_REQUEST_TEMPLATE.md` without moving existing files. Upgrade any `core` repo cleanly via `blueprint promote system`.
- **Stackable Traits (`--trait <name>` or `blueprint add-trait <name>`):**
  `r-pkg` · `go-wails` · `batch-data` · `cad-design` · `service-deploy` · `client-delivery`

---

## CLI Reference

Every subcommand accepts a unified positional `[path]` (default `.`, with `--root` supported as an alias):

```text
blueprint harvest [path]       [--output DIR] [--skip-gh] [--max-commits N] [--json]
blueprint init [path]          [--tier core|system] [--trait NAME ...] [--auto]
                               [--vendor-viewer] [--name STR] [--title STR] [--repo SLUG]
                               [--force] [--dry-run] [--json]
blueprint add-trait <trait> [path]
blueprint promote <tier> [path]
blueprint upgrade [path]       [--force] [--dry-run]
blueprint check [path]         [--diff-base REF] [--strict-freshness] [--json] [--github-annotations]
blueprint viewer [path]        [--output DIR] [--title STR]
blueprint hooks <action> [path]  install | remove | status (git worktree-safe)
blueprint doctor [path]        Python, git/gh, okf.toml, managed scripts, hooks, hygiene
blueprint --version
```

`blueprint upgrade` updates only header-stamped executable scripts under `scripts/` (`# blueprint:managed source=... version=... sha256=...`): unmodified scripts update cleanly in place, while customized scripts stay untouched with `<file>.blueprint.new` written beside them.

---

## Client Deliverable UX

- **Clone & go offline:** Plain Markdown + stdlib-only `scripts/check-okf.py` (marked `linguist-vendored` in `.gitattributes`) — zero submodules or Node/Hugo toolchains.
- **Stakeholder-first viewer:** Excludes `*/AGENTS.md` from client navigation, tucks CI metadata into a collapsed `Doc Info` drawer, pins `Needs Sign-Off` decisions with an amber badge, inlines local images as base64, and offers 3 Boostao themes (`blueprint`, `midnight`, `daylight`).
- **Artifact-first CI (`client-delivery`):** Ships `okf-viewer-artifact.yml` to build and attach `okf-viewer.html` on workflow runs without overwriting GitHub Pages or exposing private repos.

---

## Self-Dogfooding

`Boostao/blueprint` dogfoods its own **`system` tier** OKF v0.3 knowledge base and runs [`scripts/okf_checks.d/blueprint_self_sync.py`](scripts/okf_checks.d/blueprint_self_sync.py) on every CI build to verify parity between `src/blueprint/` and `scripts/check-okf.py`, `.agents/skills/okf-curator/SKILL.md`, and `CLAUDE.md`:

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
python3 scripts/check-okf.py
PYTHONPATH=src python3 -m blueprint viewer
```

### Knowledge Base
- [Manifest & Starter Prompt](okf/index.md) · [Architecture](okf/present/architecture.md) · [OKF v0.3 Spec](okf/present/okf_spec.md) · [Tiers & Traits](okf/present/traits_and_tiers.md) · [Decisions (`D-01`..`D-11`)](okf/decisions.md) · [Playbook](okf/playbook.md)

## License

[MIT](LICENSE) — Boostao IT Consultancy Ltd.
