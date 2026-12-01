# GitHub Copilot Instructions — Boostao Blueprint

Follow [`AGENTS.md`](../AGENTS.md) as the single source of truth (do not duplicate rules here).

- Knowledge base manifest: [`okf/index.md`](../okf/index.md)
- Keep `src/blueprint/` and `scripts/` strictly Python >= 3.11 stdlib only.
- Verify changes with `python3 -m unittest discover -s tests -p 'test_*.py'` and `python3 scripts/check-okf.py`.
