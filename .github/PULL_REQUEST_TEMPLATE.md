## Summary
- Behavior change, motivation, and any breaking changes or risks:

## Verification
- [ ] `python3 -m unittest discover -s tests -p 'test_*.py'` passes
- [ ] `python3 scripts/check-okf.py` passes (0 errors, including `blueprint_self_sync.py`)
- [ ] `PYTHONPATH=src python3 -m blueprint viewer` builds `site/okf/index.html` cleanly
- [ ] Updated affected `okf/` docs (and synced `scripts/check-okf.py` / `okf-curator/SKILL.md` / `CLAUDE.md` if sources changed)
