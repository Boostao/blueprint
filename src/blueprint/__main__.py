"""Allow running via `python3 -m blueprint`."""

from __future__ import annotations

from blueprint.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
