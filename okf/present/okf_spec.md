---
title: "OKF v0.3 Spec & Hygiene Contract"
description: "Git-aware discovery, slimmed YAML frontmatter schema, core secret protection, freshness rules, and plugin API."
status: active
verified_at: 2026-12-01
covers: ["src/blueprint/check_okf.py", "okf.toml"]
tags: ["okf", "spec", "frontmatter", "hygiene", "plugins"]
---

# OKF v0.3 Spec & Hygiene Contract

Authoritative reference for Boostao's OKF v0.3 wire format and automated checks implemented in [`src/blueprint/check_okf.py`](../../src/blueprint/check_okf.py) (vendored as `scripts/check-okf.py`).

## 1. Git-Aware Discovery & Polyglot Defaults
- **Gitignore-respecting walk:** Inside git repositories, `check_okf.py` collects markdown from `git ls-files` union `git ls-files --others --exclude-standard`. Unstaged non-ignored `.md` files are still caught, while `.gitignore`-listed paths (`.agents.local.md`, `CLAUDE.local.md`, `.blueprint-harvest/`, `site/okf/`) are never falsely flagged. `.agents.local.md` and `CLAUDE.local.md` are also skipped outside git.
- **Glob pruning (`fnmatch`):** `paths.prune_dirs` supports glob patterns (e.g. `*.Rcheck`) as well as nested repo-relative paths (e.g. `src/blueprint/templates`).
- **Auto-pruned pkgdown output:** If `_pkgdown.yml` or `_pkgdown.yaml` exists at root or inside a subdirectory (e.g. `pkg/_pkgdown.yaml` or `pkgdown/_pkgdown.yml`), the corresponding `docs/` output directory is pruned automatically.
- **Polyglot & multi-tool allowlists:** `allow_subdir_readmes = true` allows `**/README.md`, `**/NEWS.md`, and `**/ORIGIN.md` inside subdirectories (`r/README.md`, `api/README.md`, `frontend/README.md`). Standard AI tool configs (`GEMINI.md`, `.cursor/rules`, `.claude`) and scoped `*/AGENTS.md` are allowed by default.
- **Sparse additive `okf.toml`:** `[paths]` list keys (`allowed_exact_md`, `allowed_md_dirs`, `prune_dirs`, `historical_prefixes`) **union** cleanly onto `DEFAULT_CONFIG` defaults (preserving order, deduplicated) so declaring `prune_dirs = ["src/blueprint/templates"]` or `allowed_exact_md = ["CODE_OF_CONDUCT.md"]` in [`okf.toml`](../../okf.toml) never wipes out built-in defaults. Set `[paths] replace_defaults = true` to opt out and replace defaults verbatim.

## 2. Root Manifest (`okf/index.md`) & Slimmed Frontmatter
Every Blueprint repository provides `okf/index.md` (`<= 10240` bytes) linking all `.md` files under `okf/` (BFS across linked sub-indexes; legacy `okf/00_index.md` fails with `legacy-index`). The stdlib YAML parser accepts both indented and standard 0-indent block lists (`tags:` followed by `- item`).

Frontmatter ceremony is intentionally lean (`D-11`):

| Field | Root `okf/index.md` | Leaf OKF Docs | Validation Rule |
|---|---|---|---|
| `okf_version` | **Required** (`"0.3"`) | Optional | Hard error (`okf-version`) if missing or not `0.3*` |
| `title` | **Required** | **Required** | Hard error (`frontmatter-field`) if missing |
| `description` | Recommended (warn if missing) | Optional | Non-blocking; surfaced as default viewer subtitle on `index.md` |
| `status` | Optional | Recommended (warn if missing) | Canonical: `active \| proposed \| frozen` (also accepts `stable`, `draft`, `archived`, `deprecated`, `living`); hard error only if an invalid value is supplied |
| `type` | Optional | Optional | Validated for non-empty string if present |
| `verified_at` | Optional | Optional | ISO date `YYYY-MM-DD` validated when present (`frontmatter-date`) |
| `stale_after` | Optional | Optional | Duration `<N><d\|w\|m\|y>` validated when present (`frontmatter-duration`) |
| `covers` | Optional | Optional | Narrow repo-relative globs (`*`, `?`, `**`, trailing `/`) for PR-diff staleness |
| `tags` | Optional | Optional | Keywords surfaced by the static viewer |

## 3. Hard Errors vs. Constructive Warnings

### Hard Structural & Security Errors
| Code | Rule |
|---|---|
| `stray-markdown` | Non-ignored `.md` file outside `okf.toml` allowlists / defaults |
| `missing-rule` / `rule-budget` | Required rule files exist; rule files & scoped `*/AGENTS.md` `< 24000` bytes |
| `missing-index` / `legacy-index` / `index-budget` / `unindexed-okf-doc` | `okf/index.md` exists, `<= 10240` bytes, links all `okf/**/*.md` |
| `now-budget` | Opt-in `okf/now.md` (when present) MUST stay `<= 120` lines |
| `broken-link` | Relative Markdown links outside fenced/inline code resolve to existing files (percent-encoded targets like `%20` are URL-decoded before resolution) |
| `personal-path-leak` | Rejects `/home/<real>/`, `/Users/<real>/`, `C:\Users\<real>\` in active tracked docs (safe placeholders `<user>`, `user`, `alice`, `bob`, `runner`, `ubuntu` allowed) |
| `tracked-env-secret` | Core guard (`forbid_tracked_secrets = true`): blocks tracked `.env`, `.env.*` (except `*.example`, `*.sample`, `*.template`, `*.dist`), `*.pem`, and `*.key` outside `tests/` / `testdata/` |
| `duplicate-decision-id` | Heading IDs `## D-01`..`#### D-99` MUST be **globally unique** across all `decisions.md` / `decisions_and_gaps.md` files |
| `banned-token` | Custom regexes in `hygiene.banned_tokens` (exempts `decisions.md`, `decisions_and_gaps.md`, `log.md`, and `historical_prefixes` so recording historical renames never breaks CI) |

Docs under `paths.historical_prefixes` (`archive/`, `okf/history/`, `okf/01_history/`, `okf/01_history_and_evolution/`) are exempt from active link, leak, banned-token, and staleness checks.

### Non-Blocking Warnings by Default
- **`stale-doc` / `covers-drift`:** Triggered when `verified_at` + `stale_after` expires or when `--diff-base <ref>` / `GITHUB_BASE_REF` modifies files matching a doc's `covers:` globs without touching the doc. Pass `--strict-freshness` to promote to errors.
- **`filename-space`:** Controlled by `hygiene.filename_spaces_mode` (`"warn"` default; accepts `"off"`, `"warn"`, `"error"`, plus backward-compatible `forbid_filename_spaces = false`).
- **`template-placeholder`:** Warns when active OKF docs still contain unedited template stubs (replacement HTML comments, placeholder org slugs, or unpopulated status markers) or when `okf.toml` leaves a placeholder org slug in `repo`.

## 4. Output Modes & Plugin API
- Supports human output, `--github-annotations` (auto-enabled under `GITHUB_ACTIONS=true`), and `--json`.
- Auto-loads every non-underscore `.py` file in `paths.plugins_dir` (`scripts/okf_checks.d/`) exposing:
  ```python
  def check(context: dict) -> list[dict]: ...
  ```
  `context` provides `repo_root`, `config`, `okf_dir`, `all_md_files`, `active_md_files`, `okf_docs`, `changed_files`, and git-aware `repo_files` (respecting `.gitignore` and `fnmatch` `prune_dirs`). Reference plugin: [`scripts/okf_checks.d/blueprint_self_sync.py`](../../scripts/okf_checks.d/blueprint_self_sync.py).
