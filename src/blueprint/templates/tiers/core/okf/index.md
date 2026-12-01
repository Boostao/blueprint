---
okf_version: "0.3"
title: "{{PROJECT_TITLE}}"
description: "Canonical knowledge map, invariants, and onboarding guide for {{PROJECT_TITLE}}."
---

# {{PROJECT_TITLE}}

Canonical entry point for `{{PROJECT_TITLE}}`. Keep this manifest concise (`<= 10 KB`) and link every document under `okf/`.

## Knowledge Map

| Document | Purpose |
| --- | --- |
| [decisions.md](decisions.md) | Numbered architectural decisions (`D-XX`), trade-offs, and stakeholder sign-offs |
| [playbook.md](playbook.md) | Prerequisites, setup/run/test commands, secrets/access handoff, and conventions |

- Agent & contributor instructions: [AGENTS.md](../AGENTS.md)

## Starter Prompt

```text
You are working on {{PROJECT_TITLE}}. Before proposing or making changes:
1. Read in order: `AGENTS.md`, `okf/index.md`, `okf/decisions.md`, `okf/playbook.md` (and `okf/present/` docs if present).
2. Respect all Hard Invariants in `AGENTS.md` and accepted `D-XX` decisions — ask before changing locked contracts, schemas, or scope.
3. Keep changes minimal, tested, and verified: run the project test suite and `python3 scripts/check-okf.py` before finishing.

Task: <describe your task here>
```
