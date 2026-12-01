# Copilot Instructions — {{PROJECT_TITLE}}

Treat [AGENTS.md](../AGENTS.md) as the single source of truth for repository architecture, invariants, and workflow rules.
Read [okf/index.md](../okf/index.md) before modifying non-trivial code; do not duplicate rules into this file.

## Quick Verification

```bash
{{TRAIT_VALIDATION}}
python3 scripts/check-okf.py
```
