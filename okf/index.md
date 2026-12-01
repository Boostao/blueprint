---
okf_version: "0.3"
title: "Boostao Blueprint — Knowledge Base"
description: "Zero-dependency OKF v0.3 scaffolding, forensic harvesting, CI hygiene, and static viewer for polyglot repos."
status: active
verified_at: 2026-12-01
tags: ["okf", "blueprint", "manifest"]
---

# Boostao Blueprint — Knowledge Base (`okf/`)

`Boostao/blueprint` is Boostao's Python >= 3.11 stdlib-only toolkit for structuring polyglot repositories with **OKF v0.3** knowledge bases, zero-drift multi-agent instructions, forensic harvesting, CI anti-drift gates, and a stakeholder-first static HTML viewer.

This repository dogfoods its own **`system` tier** layout (`okf.toml`), verified by [`scripts/check-okf.py`](../scripts/check-okf.py) and [`scripts/okf_checks.d/blueprint_self_sync.py`](../scripts/okf_checks.d/blueprint_self_sync.py).

## Document Map

### Governance & Operations
- [Decisions Register (`decisions.md`)](decisions.md) — `D-01` through `D-11` architectural decisions and the Pure-Signal Distillation Pass
- [Engineering Playbook (`playbook.md`)](playbook.md) — dev commands, self-sync workflow, CI gates, and release checklist

### Present-State Specifications
- [Architecture (`present/architecture.md`)](present/architecture.md) — module boundaries, CLI surface, header-stamped upgrades, and viewer architecture
- [OKF v0.3 Spec & Hygiene Contract (`present/okf_spec.md`)](present/okf_spec.md) — git-aware discovery, frontmatter contract, core secret guard, staleness checks, and plugin API
- [Tiers & Composable Traits (`present/traits_and_tiers.md`)](present/traits_and_tiers.md) — 2-tier model (`core` / additive `system`) and the 6 stackable capability traits

## Unified Bootstrap Flow

```mermaid
flowchart LR
    H["1. blueprint harvest"] --> D[".blueprint-harvest/dossier.md"]
    D --> I["2. Read Code + 3-5 Gap Questions"]
    I --> S["3. blueprint init --tier core|system"]
    S --> K["4. Populate AGENTS.md + okf/"]
    K --> C["5. python3 scripts/check-okf.py"]
    K --> V["Optional: blueprint viewer -> HTML"]
```

## Starter Prompt for Bootstrapping Any Repository

Copy and paste this prompt into Claude Code, Codex, Copilot, Cursor, or Antigravity inside a target repository:

```text
Bootstrap this repository with Boostao Blueprint (OKF v0.3):

1. Evidence first (never guess specs):
   Run `uvx --from git+https://github.com/Boostao/blueprint blueprint harvest .`
   (No `uv`? Use a throwaway venv: `python3 -m venv /tmp/bp && /tmp/bp/bin/pip install -q git+https://github.com/Boostao/blueprint && /tmp/bp/bin/blueprint harvest .`)
2. Read `.blueprint-harvest/dossier.md` alongside the real codebase, manifests, tests, and existing docs (the dossier also embeds an offline bootstrap checklist).
3. Ask me 3-5 sharp gap questions ONLY for what code and git history cannot tell you (audience/goal, hard invariants vs. personal taste, proposed tier/traits, stray `.md` disposition, and any sibling paths for gitignored `.agents.local.md`). Wait for my answers before scaffolding or moving files.
4. Run `blueprint init . --tier <core|system> [--trait <name> ...]` with the confirmed tier and traits.
5. Populate `AGENTS.md` and `okf/**` with verified project truth (no fake `D-01: Adopted OKF` filler; narrow `covers:` globs).
6. Run `python3 scripts/check-okf.py` until it exits 0 with zero errors and no unresolved placeholder warnings.
```
