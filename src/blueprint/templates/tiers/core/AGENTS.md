# AGENTS.md — {{PROJECT_TITLE}}

## Purpose

Describe what `{{PROJECT_TITLE}}` builds, its primary users, and its core technical boundaries. Keep this file crisp (`< 24 KB`); push deep specifications into `okf/`.

## Knowledge Routing

Read [okf/index.md](okf/index.md) first, then follow the relevant document below:

<!-- blueprint:routing:start -->
| Need | Canonical Document |
| --- | --- |
| Knowledge map & starter prompt | [okf/index.md](okf/index.md) |
| Decisions (`D-XX`) & sign-offs | [okf/decisions.md](okf/decisions.md) |
| Setup, run, test & access handoff | [okf/playbook.md](okf/playbook.md) |
<!-- blueprint:routing:end -->

- OKF curation & wave-boundary protocol: [.agents/skills/okf-curator/SKILL.md](.agents/skills/okf-curator/SKILL.md)
- Local workstation paths & sibling repos: optional gitignored `.agents.local.md` (never commit personal home paths)

## Hard Invariants

- **In-place truth:** Update living docs under `okf/` in place when contracts or architecture change; use wave-boundary curation during parallel agent worktree runs.
- **Zero stray markdown:** Keep active docs inside `okf/` and historical snapshots under `archive/` (or `okf/history/`).
- **Zero secrets or personal paths:** Never commit `.env` files, private keys, or workstation home paths.
- **Single agent source of truth:** Keep `CLAUDE.md` (`@AGENTS.md`) and `.github/copilot-instructions.md` as thin pointers to this file.

## Stack Guardrails

<!-- blueprint:traits:start -->
{{TRAIT_GUARDRAILS}}
<!-- blueprint:traits:end -->

## Validation

```bash
# Add project-specific build/test commands here
```

<!-- blueprint:validation:start -->
```bash
python3 scripts/check-okf.py
{{TRAIT_VALIDATION}}
```
<!-- blueprint:validation:end -->
