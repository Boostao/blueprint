---
title: "Architectural Decisions Register"
description: "Numbered D-01 through D-11 architectural decisions governing Boostao Blueprint v1.0."
status: active
verified_at: 2026-12-01
tags: ["decisions", "architecture", "governance"]
---

# Decisions Register

Canonical record of architectural decisions for `Boostao/blueprint`. Unique `D-XX` IDs are enforced globally across decision logs by `scripts/check-okf.py`.

```mermaid
flowchart TD
    D01["D-01: Stdlib CLI + Vendored Checker"] --> D07["D-07: CI Gates + Plugins"]
    D02["D-02: OKF v0.3 Wire Format"] --> D03["D-03 -> D-11: 2 Tiers (core / system)"]
    D02 --> D04["D-04 -> D-11: Decisions + Opt-In now.md"]
    D03 --> D08["D-08: Generic Core + 6 Traits"]
    D05["D-05: Two-Phase Harvest Bootstrap"] --> D06["D-06: Multi-Agent Zero-Drift"]
    D02 --> D09["D-09 -> D-11: 3-Theme Client Viewer"]
    D01 --> D10["D-10: English Core + Self-Dogfooding"]
    D07 --> D11["D-11: Pure-Signal Distillation Pass"]
```

---

### D-01: Hybrid Remote Python 3.11+ Stdlib CLI + Vendored Standalone Checker
- **Status:** Accepted (2026-12-01; refined by D-11)
- **Context:** Target repositories span R packages, Go/Wails desktop apps, Python services, Quarto/Julia pipelines, and CAD/design work. Git submodules break client handoffs, and third-party Python dependencies create install and CI churn.
- **Decision:** Deliver `blueprint` as a zero-dependency Python `>= 3.11` stdlib package invoked via `uvx --from git+https://github.com/Boostao/blueprint blueprint ...` (or a bare Python 3.11+ venv fallback), and vendor a self-contained `scripts/check-okf.py` directly into target repos. Under `D-11`, `scripts/build-okf-viewer.py` is opt-in (`--vendor-viewer`) and executable upgrades use inline `# blueprint:managed` headers instead of a lockfile.
- **Consequences:** Target repositories pass CI offline immediately after `git clone` with bare `python3`, zero submodules, and minimal vendored footprint.

---

### D-02: Unified OKF v0.3 Wire Format with Boostao Operational Discipline
- **Status:** Accepted (2026-12-01)
- **Context:** Legacy internal repositories used ad-hoc `okf/00_index.md` layouts with inconsistent metadata.
- **Decision:** Standardize on Open Knowledge Format (OKF) v0.3: root manifest at `okf/index.md` declaring `okf_version: "0.3"` with clean YAML frontmatter, paired with Boostao's operational discipline (strict allowlists, bounded docs, same-commit doc sync, and explicit legacy `okf/00_index.md` migration protection).
- **Consequences:** Any OKF v0.3-aware agent or viewer inspects every Boostao repository uniformly, while CI enforces real engineering invariants.

---

### D-03: Graduated Tier Model with Non-Destructive Promotion
- **Status:** Accepted (2026-12-01; simplified to 2 tiers by D-11)
- **Context:** Small utilities should not inherit heavy folder trees, while multi-surface platforms benefit from dedicated architecture, domain, and history files.
- **Decision:** Originally defined 3 tiers (`lite`, `package`, `system`); simplified in `D-11` to **2 additive tiers** — `core` (flat `okf/{index,decisions,playbook}.md`) and `system` (purely additive: adds `okf/present/{architecture,domain}.md` and `okf/history/evolution.md` without moving existing files). CLI accepts `lite` and `package` as backward-compatible aliases for `core`, and `blueprint promote system` upgrades non-destructively.
- **Consequences:** Zero path churn or duplicate files on promotion; repositories start lean and scale cleanly.

---

### D-04: Durable `D-XX` Decisions + GitHub Issues + Opt-In Bounded `now.md`
- **Status:** Accepted (2026-12-01; streamlined by D-11)
- **Context:** Unbounded status notes rot and cause merge conflicts across parallel branches and worktrees.
- **Decision:** Keep durable engineering truth in numbered `D-XX` entries in `okf/decisions.md` (global uniqueness enforced by CI), releases in `git log` / `CHANGELOG.md`, and active task tracking in GitHub Issues / PRs. Under `D-11`, `okf/now.md` and `okf/log.md` are **opt-in** (never scaffolded by default); whenever `okf/now.md` is created, `check-okf.py` enforces its `<= 120` line cap.
- **Consequences:** Eliminates chronic merge-conflict magnets while preserving a bounded handoff option for teams that want one.

---

### D-05: Two-Phase Evidence-First Agent Bootstrap
- **Status:** Accepted (2026-12-01; flow unified by D-11)
- **Context:** Cold agent documentation prompts hallucinate architecture and risk silently deleting user docs.
- **Decision:** Enforce a deterministic evidence-first sequence owned by `Boostao/blueprint`'s `blueprint-bootstrap` skill and embedded offline in `dossier.md`:
  1. Run `blueprint harvest .` -> writes `.blueprint-harvest/dossier.md` (auto-excluded via `.git/info/exclude`, zero repo dirt, zero personal paths).
  2. Read the dossier and real code, then ask 3–5 sharp gap questions and wait for confirmation.
  3. Run `blueprint init`, populate grounded OKF truth (zero fake Blueprint filler), and verify `python3 scripts/check-okf.py`.
- **Consequences:** Bootstrapped knowledge bases reflect verified repository state and never pollute `git status` before user consent.

---

### D-06: Multi-Agent Zero-Drift Entrypoints and Personal Path-Leak Guard
- **Status:** Accepted (2026-12-01; streamlined to 1 vendored skill by D-11)
- **Context:** Teams and clients use Claude Code, Codex, Antigravity, Cursor, Gemini CLI, and GitHub Copilot. Parallel rule files drift, and personal filesystem paths leak host details.
- **Decision:** Maintain `AGENTS.md` (`< 24 KB`, with delimited Blueprint routing/trait/validation blocks) as single source of truth; link Claude via verbatim `@AGENTS.md` in `CLAUDE.md`; link Copilot via `.github/copilot-instructions.md`; vendor only ONE terse skill (`.agents/skills/okf-curator/SKILL.md`); ignore gitignored `.agents.local.md` / `CLAUDE.local.md` in `check-okf.py` while failing CI on personal home paths in tracked docs; allow standard client AI configs (`GEMINI.md`, `.cursor/rules`, `.claude`).
- **Consequences:** Every coding agent reads identical rules with zero duplication, zero false positives on local override files, and zero machine-specific leaks.

---

### D-07: Hard Structural CI Gates, Warn-by-Default Staleness, Opt-In Hooks, and Plugin API
- **Status:** Accepted (2026-12-01; refined by D-11)
- **Context:** Structural doc bugs and leaked secrets must block merges, while staleness nudges should stay constructive and domain-specific checks belong outside core.
- **Decision:** Split `scripts/check-okf.py` enforcement into:
  - **Hard CI errors:** stray markdown outside allowlist, missing `okf/index.md` or `title`, broken relative links, rule/index/now budgets, global duplicate `D-XX` IDs, personal path leaks, tracked `.env`/`.pem`/`.key` secrets (`tracked-env-secret`), and banned tokens (exempting `decisions.md`/`log.md`).
  - **Warn by default (`--strict-freshness` to promote freshness warnings):** `stale_after`, PR-diff `covers:`, `filename_spaces_mode = "warn"`, and unedited `template-placeholder` residue.
  - **Opt-in worktree-safe pre-commit hooks:** `blueprint hooks install|status|remove` via `git rev-parse --git-common-dir`.
  - **Extensible plugins:** `scripts/okf_checks.d/*.py` implementing `def check(context: dict) -> list[dict]`.
- **Consequences:** High-signal CI protection with zero Day-1 ceremony or worktree breakage.

---

### D-08: Pure Generic Core + 6 Stackable Orthogonal Traits
- **Status:** Accepted (2026-12-01)
- **Context:** Real repositories combine stacks freely (e.g. R package + Go/Wails desktop app + Docker/Helm API + client deliverable).
- **Decision:** Keep core Blueprint 100% stack-agnostic (works cleanly with zero traits) and compose orthogonal capabilities via `--trait` / `blueprint add-trait`: `r-pkg`, `go-wails`, `batch-data`, `cad-design`, `service-deploy`, and `client-delivery`.
- **Consequences:** Polyglot repos compose any trait subset cleanly without template forks, and `add-trait` updates `AGENTS.md` delimited blocks in place.

---

### D-09: Client-First Deliverable UX and Standalone 3-Theme Static HTML Viewer
- **Status:** Accepted (2026-12-01; polished by D-11)
- **Context:** Client stakeholders need a clean, readable deliverable rather than raw Markdown or CI plumbing, without adding Node/Hugo/MkDocs toolchains.
- **Decision:** Ship `src/blueprint/viewer.py` (standalone Python 3.11+ stdlib, invocable via `blueprint viewer` or optional `--vendor-viewer` as `scripts/build-okf-viewer.py`) producing a single offline `index.html` featuring the `:tao-blueprint:` mark, 3 Boostao Developer Theme Pack themes (`blueprint`, `midnight`, `daylight`), 10-language syntax highlighting, stakeholder-first navigation (excluding `*/AGENTS.md`, neutral `Verified` date pill, collapsed `Doc Info` drawer), prominent `Decisions` with pinned amber `Needs Sign-Off` cards, `Copy AI Prompt`, base64-inlined local images (`<= 2 MB`), offline Mermaid source caption, and toggleable footer attribution. For `client-delivery`, default CI to an artifact-first workflow (`okf-viewer-artifact.yml`) rather than overwriting GitHub Pages.
- **Consequences:** Deliverables open cleanly via email, CI artifacts, `file://`, or GitHub Pages without exposing developer scaffolding noise.

---

### D-10: English-Only Core and Full Self-Dogfooding
- **Status:** Accepted (2026-12-01; updated by D-11)
- **Context:** Keeping Blueprint's own repository dogfooded under its own checks proves the standard on every commit.
- **Decision:** Keep all Blueprint CLI output, templates, skills, and core docs in concise English (target repos may author domain docs in any language). Enforce self-dogfooding on `Boostao/blueprint` (`system` tier) via `scripts/okf_checks.d/blueprint_self_sync.py`, verifying `scripts/check-okf.py` (ignoring its `# blueprint:managed` header), `.agents/skills/okf-curator/SKILL.md`, and `CLAUDE.md` against `src/blueprint/`.
- **Consequences:** Every PR continuously tests the exact checker, skill, and conventions downstream repositories inherit.

---

### D-11: Pure-Signal Distillation Pass
- **Status:** Accepted (2026-12-01)
- **Context:** Three independent Round-1 methodology reviews (client handoff stranger test, Day 2–180 dev-flow audit against battle-tested polyglot repos, and live zero-to-one onboarding stress tests across real R, Julia, Go/Wails, and Python repos) surfaced Day-1 file bloat, `promote` path-splitting bugs, `.agents.local.md` false failures, `cad-design`/`batch-data` heuristic false positives, and stakeholder chrome noise in the viewer.
- **Decision:** Distill Blueprint v1.0.0 to pure signal:
  1. **2 additive tiers (`core`, `system`) with non-moving paths:** keep `okf/{index,decisions,playbook}.md` fixed across tiers; `system` purely adds `present/{architecture,domain}.md` and `history/evolution.md`; accept `lite`/`package` as CLI aliases.
  2. **1 vendored skill (`okf-curator`):** keep `blueprint-bootstrap` strictly inside `Boostao/blueprint`; prune redundant `decision-record` and `session-handoff` skills.
  3. **Header-stamped executable-only upgrades:** delete `.agents/blueprint-lock.json`; stamp managed scripts under `scripts/` with `# blueprint:managed source=... version=... sha256=...` (CRLF-normalized hashing); make `scripts/build-okf-viewer.py` opt-in via `--vendor-viewer`; mark vendored scripts `linguist-vendored eol=lf` in `.gitattributes`.
  4. **Opt-in `now.md` & `log.md`, sparse additive `okf.toml`, zero fake filler:** stop scaffolding `now.md`/`log.md` and fake `D-01: Adopted OKF` entries; union `[paths]` lists in `okf.toml` onto `DEFAULT_CONFIG` (`replace_defaults = true` to opt out) so `okf.toml` stores only true deltas; merge `AGENTS.md` delimited blocks non-destructively; require only `title` in leaf frontmatter.
  5. **Git-aware `check-okf.py` + core secret guard:** respect `.gitignore` and skip `.agents.local.md`/`CLAUDE.local.md`, fix `fnmatch` `*.Rcheck` and root/subdir `_pkgdown.yml`/`_pkgdown.yaml` `docs/` pruning, allow `**/README.md`, decode URL-encoded relative links, accept 0-indent YAML lists, pass git-aware `repo_files` to plugins, promote `tracked-env-secret` to core, check global `D-XX` uniqueness, exempt `decisions.md`/`log.md` from `banned_tokens`, warn on `filename-space` and `template-placeholder` markers (across active OKF docs and `okf.toml`).
  6. **Accurate polyglot harvesting & worktree-safe CLI:** fix `cad-design`/`batch-data`/`client-delivery` heuristics, respect `okf.toml`, write `.blueprint-harvest/` with zero repo dirt via `.git/info/exclude` and zero personal paths, place `.Rbuildignore` next to subdir `DESCRIPTION`, unify positional `[path]` across CLI subcommands, and resolve hooks via `--git-common-dir`.
  7. **Stakeholder-first viewer & artifact-first client delivery:** exclude `*/AGENTS.md`, default subtitle to `index.md` description, tuck CI plumbing into collapsed `Doc Info`, pin `Needs Sign-Off` decisions, inline local images, and ship `okf-viewer-artifact.yml` for `client-delivery`.
- **Consequences:** Smaller initial footprint, zero merge-conflict churn, clean polyglot monorepo support, and an immediately credible deliverable for both non-developer clients and future maintainers.
