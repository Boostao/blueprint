---
title: "Playbook"
status: active
---

# Playbook — {{PROJECT_TITLE}}

## Prerequisites

<!-- Replace with verified runtime versions, package managers, and system dependencies -->

- Python `3.11+` (for zero-dependency repository checks in `scripts/check-okf.py`).

## Setup, Run & Test

```bash
# Add verified install, run, and test commands for {{PROJECT_TITLE}}
python3 scripts/check-okf.py
{{TRAIT_VALIDATION}}
```

## Access, Secrets & External Data Handoff

Record where credentials, admin access, and out-of-band datasets live so a new maintainer can take over cleanly (never commit raw secrets or personal workstation paths):

| Resource | Owner / System | Access / Retrieval Method | Notes |
| --- | --- | --- | --- |
| Runtime secrets / env vars | Secret manager / CI vars | Document keys in `.env.example` | Never commit `.env` |
| Cloud / CI / DNS admin | Repository owner | Grant role-based access at handoff | Rotate tokens on transfer |
| External datasets / fixtures | Shared storage / archive | Document fetch command or mount path | Keep local paths in `.agents.local.md` |

## Repository Conventions

- Follow [AGENTS.md](../AGENTS.md) for hard invariants and stack guardrails.
- Log significant architecture, contract, or scope changes in [decisions.md](decisions.md).
