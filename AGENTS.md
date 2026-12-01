# Boostao Blueprint — Agent Instructions

`Boostao/blueprint` is a zero-dependency Python >= 3.11 stdlib toolkit for OKF v0.3 knowledge scaffolding, forensic repo harvesting, CI hygiene checks, and a standalone static HTML viewer.

Choose the route that matches your task:

---

## Route A — Bootstrapping *Another* Repository with Boostao Blueprint

1. **Read the bootstrap skill:** [`.agents/skills/blueprint-bootstrap/SKILL.md`](.agents/skills/blueprint-bootstrap/SKILL.md)
2. **Harvest evidence first** (zero repo dirt via `.git/info/exclude`; never invent specs):
   ```bash
   uvx --from git+https://github.com/Boostao/blueprint blueprint harvest .
   ```
   *(No `uv`? Install into a throwaway venv: `python3 -m venv /tmp/bp && /tmp/bp/bin/pip install -q git+https://github.com/Boostao/blueprint && /tmp/bp/bin/blueprint harvest .`)*
3. **Read `.blueprint-harvest/dossier.md` and the codebase**, ask **3–5 sharp gap questions**, and wait for answers.
4. **Scaffold** (`core` or additive `system` + optional stackable `--trait` flags):
   ```bash
   uvx --from git+https://github.com/Boostao/blueprint blueprint init . --tier <core|system> [--trait <name> ...]
   ```
5. **Populate `AGENTS.md` and `okf/**`** with verified project truth (zero Blueprint filler) and verify `python3 scripts/check-okf.py` exits `0`.

References: [OKF v0.3 Spec](okf/present/okf_spec.md) · [Tiers & Traits](okf/present/traits_and_tiers.md)

---

## Route B — Contributing to `Boostao/blueprint` Itself

`Boostao/blueprint` dogfoods its own **`system` tier** OKF v0.3 knowledge base.

### Read Order
1. [Knowledge Base Manifest](okf/index.md) — doc map and bootstrap starter prompt
2. [Architecture](okf/present/architecture.md) — module boundaries, header-stamped upgrades, and CLI surface
3. [Decisions Register](okf/decisions.md) — `D-01`..`D-11` architectural invariants
4. [Engineering Playbook](okf/playbook.md) — dev commands, self-sync protocol, and release checklist

### Local Overrides
- Gitignored `.agents.local.md` (see [`.agents.local.md.example`](.agents.local.md.example)) holds machine-local sibling paths and notes. Never commit personal filesystem paths (`/home/<user>/`, `/Users/<user>/`, `C:\Users\<user>\`).

### Non-Negotiable Invariants
- **Python >= 3.11 stdlib only:** Zero third-party runtime dependencies in `src/blueprint/` and `scripts/`.
- **Standalone scripts:** `src/blueprint/check_okf.py` and `src/blueprint/viewer.py` MUST NOT import from `blueprint.*`.
- **Self-sync parity:** Changes to `src/blueprint/check_okf.py`, `src/blueprint/templates/core/skills/okf-curator/SKILL.md`, or `src/blueprint/templates/core/CLAUDE.md` MUST be synced to `scripts/check-okf.py`, `.agents/skills/okf-curator/SKILL.md`, and `CLAUDE.md` in the same commit (enforced by [`scripts/okf_checks.d/blueprint_self_sync.py`](scripts/okf_checks.d/blueprint_self_sync.py)).
- **Same-commit OKF discipline:** Update affected `okf/` docs in place; keep `okf/index.md <= 10 KB` and `AGENTS.md < 24 KB`; stay inside `okf.toml` allowlists.
- **English-only core:** CLI output, templates, skills, and core docs remain English-only (`D-10`).

### Skills in This Repository
- [`blueprint-bootstrap`](.agents/skills/blueprint-bootstrap/SKILL.md) — repo-local onboarding protocol (never vendored into downstream repos)
- [`okf-curator`](.agents/skills/okf-curator/SKILL.md) — same-commit OKF v0.3 curation, `D-XX` recording, and wave-boundary curation

### Required Verification Before Commit / PR
```bash
python3 -m unittest discover -s tests -p 'test_*.py'
python3 scripts/check-okf.py
PYTHONPATH=src python3 -m blueprint viewer
```
