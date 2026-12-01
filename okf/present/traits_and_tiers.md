---
title: "Tiers & Composable Traits"
description: "2-tier non-moving OKF taxonomy, additive promotion, and the 6 stackable orthogonal capability traits."
status: active
verified_at: 2026-12-01
covers: ["src/blueprint/scaffold.py", "src/blueprint/harvest.py"]
tags: ["tiers", "traits", "scaffolding", "polyglot"]
---

# Tiers & Composable Traits

Boostao Blueprint separates **repository scale** (2 additive tiers, [`D-03`](../decisions.md), [`D-11`](../decisions.md)) from **stack & delivery capabilities** (6 orthogonal stackable traits, [`D-08`](../decisions.md)). Both work cleanly with zero traits for pure generic repos.

## 1. Two Additive Tiers (Zero Path Churn)

| Tier | Best For | Scaffolded Structure |
|---|---|---|
| **`core`** *(aliases: `lite`, `package`)* | Scripts, libraries, packages, services, CAD/design repos, single-surface tools | Flat `okf/{index,decisions,playbook}.md`, `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, `.github/workflows/okf-hygiene.yml`, `.agents/skills/okf-curator/SKILL.md`, sparse `okf.toml`, `scripts/check-okf.py`, `.gitattributes` |
| **`system`** | Multi-surface monorepos, flagship apps, full client deliverables (and `Boostao/blueprint` itself) | Everything in `core` **plus** `okf/present/{architecture,domain}.md`, `okf/history/evolution.md`, `.agents.local.md.example`, and `.github/PULL_REQUEST_TEMPLATE.md` |

### Additive Non-Moving Promotion (`blueprint promote system`)
Because `okf/index.md`, `okf/decisions.md`, and `okf/playbook.md` never change paths between `core` and `system`, `blueprint promote system` is 100% additive:
- Adds `okf/present/{architecture,domain}.md` and `okf/history/evolution.md` (plus `.agents.local.md.example` and `PULL_REQUEST_TEMPLATE.md`) without creating duplicate `decisions.md` or `playbook.md`.
- Links the new docs in `okf/index.md`, updates `project.tier = "system"` in `okf.toml`, and updates the delimited `<!-- blueprint:routing:start -->...<!-- blueprint:routing:end -->` block inside `AGENTS.md`.
- `okf/now.md` and `okf/log.md` are opt-in on both tiers; legacy `okf/00_index.md` repos are protected (`init` refuses unless `--force` and instructs an in-place migration).

## 2. Six Stackable Orthogonal Traits

Compose zero, one, or many traits via `--trait <name>` on `init` or later via `blueprint add-trait <name>` (which also updates the delimited `blueprint:traits` and `blueprint:validation` blocks in `AGENTS.md`):

| Trait | Detection Signals (`harvest.py`) | Capabilities Layered |
|---|---|---|
| **`r-pkg`** | `DESCRIPTION` (root or subdirs like `r/DESCRIPTION`), `NAMESPACE`, `*.R` | Places `.Rbuildignore` next to every detected `DESCRIPTION` directory, prunes `docs/` when `_pkgdown.yml` is present, allowlists `cran-comments.md`/`NEWS.md`/`LICENSE.md`, prunes `*.Rcheck`/`man`, and installs `r_namespace_parity.py` (checks `NAMESPACE` / `r/NAMESPACE` export parity in active non-decision/non-log docs) |
| **`go-wails`** | `go.mod` (root or subdirs like `app/go.mod`), `wails.json`, `Taskfile.yml`, `*.go`, Svelte/TS | Starter `Taskfile.yml` (if absent), Go/Wails/Svelte guardrails, and `code_hygiene.py` (discovers root or subdir `go.mod`, checks `<= 1000` LOC soft-cap honoring `size-override:`, skips `*_test.go`, `locales/`, `i18n/`, `glossary.*`, generated `bindings/`) |
| **`batch-data`** | `*.qmd`, `_quarto.yml`, `*.jl`, ETL `scripts/` (ignoring `inst/examples/`, `tests/`, `testdata/`) | Language-agnostic (R/Python/Julia/Quarto/shell) dry-run, idempotency, fixture, and schema guardrails plus indexed `okf/oracles/example_oracle.md` |
| **`cad-design`** | Hard CAD/EDA extensions (`.fcstd`, `.scad`, `.step`, `.stp`, `.stl`, `.dxf`, `.kicad_pro`, `.kicad_pcb`, `.3mf`) or explicit artwork/merch pipeline dirs (`merch`, `apparels`, `mugs`, `art`, `mockups`, `proofs`) | Indexed `okf/invariants_and_taste.md` (Hard Dimensional/BOM Invariants vs. Personal Taste), binary `.gitignore` patterns, proof-QA checklist, and `hygiene_overrides: {"filename_spaces_mode": "off"}` |
| **`service-deploy`** | `Dockerfile`, `docker-compose*.yml`, `Chart.yaml`, `helm/`, `k8s/`, `api/`, `Caddyfile`, `deploy/` | Indexed `okf/deploy_runbook.md` (Docker/Helm/API/secrets/healthchecks/rollback) and `service_deploy_hygiene.py` (warns on unpinned Dockerfile `:latest` tags and missing `.env.example`; `.env` secret blocking is built into core `check-okf.py`) |
| **`client-delivery`** | Explicit opt-in / delivery signals (never inferred solely from `viewer.enabled`) | Artifact-first `.github/workflows/okf-viewer-artifact.yml` (builds & uploads `okf-viewer.html` without clobbering Pages or leaking private repos), plain-language "Clone & Go with AI" README snippet, and client sign-off guardrails |

## 3. Trait Manifest Contract (`trait.json`)
Each trait under `src/blueprint/templates/traits/<name>/trait.json` declares:
- Ignore / allowlist / hygiene deltas (`gitignore_lines`, `rbuildignore_lines`, `allowed_exact_md`, `prune_dirs`, `hygiene_overrides`)
- Agent guidance (`agents_guardrails`, `validation_commands`) injected into `AGENTS.md` delimited blocks
- Indexed supplementary docs (`extra_files` with `link_in_index: true`) and header-stamped check plugins (`plugins` -> `scripts/okf_checks.d/*.py`)

Every tier + trait combination (including zero traits) is integration-tested to pass `python3 scripts/check-okf.py` with **0 errors** immediately after `blueprint init`.
