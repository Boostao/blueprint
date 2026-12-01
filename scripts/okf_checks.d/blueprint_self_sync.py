#!/usr/bin/env python3
"""Boostao Blueprint self-dogfooding sync check plugin for scripts/check-okf.py.

Verifies parity between Blueprint's authoritative package sources under
`src/blueprint/` and the dogfooded copies checked into this repository:
  - scripts/check-okf.py body             == src/blueprint/check_okf.py
    (ignoring the 1-line `# blueprint:managed ...` header line)
  - .agents/skills/okf-curator/SKILL.md   == src/blueprint/templates/core/skills/okf-curator/SKILL.md
  - CLAUDE.md                             == src/blueprint/templates/core/CLAUDE.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Skills intentionally owned only inside Boostao/blueprint (never vendored downstream).
REPO_ONLY_SKILLS = frozenset({"blueprint-bootstrap"})


def _strip_managed_header(raw: bytes) -> bytes:
    """Strip a single `# blueprint:managed ...` line (line 0 or line 1 after shebang)."""
    lines = raw.splitlines(keepends=True)
    if len(lines) >= 2 and lines[0].startswith(b"#!") and lines[1].startswith(b"# blueprint:managed"):
        return b"".join([lines[0], *lines[2:]])
    if lines and lines[0].startswith(b"# blueprint:managed"):
        return b"".join(lines[1:])
    return raw


def _compare_pair(
    repo_root: Path,
    source_rel: str,
    vendored_rel: str,
    *,
    ignore_managed_header: bool = False,
    remediation: str | None = None,
) -> list[dict[str, Any]]:
    src_path = repo_root / source_rel
    dst_path = repo_root / vendored_rel
    findings: list[dict[str, Any]] = []
    fix_hint = remediation or f"copy directly from {source_rel} (`cp {source_rel} {vendored_rel}`)"

    if not src_path.is_file():
        findings.append(
            {
                "severity": "error",
                "code": "self-sync-missing-source",
                "message": f"Authoritative source file missing: {source_rel}",
                "path": source_rel,
            }
        )
        return findings

    if not dst_path.is_file():
        findings.append(
            {
                "severity": "error",
                "code": "self-sync-missing",
                "message": f"Dogfooded file {vendored_rel} is missing ({fix_hint}).",
                "path": vendored_rel,
            }
        )
        return findings

    src_bytes = src_path.read_bytes()
    dst_bytes = dst_path.read_bytes()
    if ignore_managed_header:
        src_bytes = _strip_managed_header(src_bytes)
        dst_bytes = _strip_managed_header(dst_bytes)

    if src_bytes != dst_bytes:
        findings.append(
            {
                "severity": "error",
                "code": "self-sync-drift",
                "message": f"{vendored_rel} has drifted from {source_rel} ({fix_hint}).",
                "path": vendored_rel,
            }
        )
    return findings


def check(context: dict[str, Any]) -> list[dict[str, Any]]:
    """Verify Boostao/blueprint's dogfooded files stay in sync with src/blueprint/."""
    repo_root = Path(context["repo_root"]).resolve()
    findings: list[dict[str, Any]] = []

    # 1. Header-stamped executable checker script (synced via `blueprint upgrade --force`)
    findings.extend(
        _compare_pair(
            repo_root,
            "src/blueprint/check_okf.py",
            "scripts/check-okf.py",
            ignore_managed_header=True,
            remediation="sync via `PYTHONPATH=src python3 -m blueprint upgrade --force`",
        )
    )

    # 2. User-owned root CLAUDE.md shim (copied directly from template)
    findings.extend(
        _compare_pair(
            repo_root,
            "src/blueprint/templates/core/CLAUDE.md",
            "CLAUDE.md",
            remediation="copy directly from `src/blueprint/templates/core/CLAUDE.md` (`cp src/blueprint/templates/core/CLAUDE.md CLAUDE.md`)",
        )
    )

    # 3. Core vendored skills (.agents/skills/<name>/SKILL.md — expected: okf-curator)
    src_skills_dir = repo_root / "src" / "blueprint" / "templates" / "core" / "skills"
    dst_skills_dir = repo_root / ".agents" / "skills"

    if not src_skills_dir.is_dir():
        findings.append(
            {
                "severity": "error",
                "code": "self-sync-missing-source",
                "message": "Authoritative skills directory missing: src/blueprint/templates/core/skills",
                "path": "src/blueprint/templates/core/skills",
            }
        )
        return findings

    source_skill_names = sorted(
        p.parent.name for p in src_skills_dir.glob("*/SKILL.md") if p.is_file()
    )
    if not source_skill_names:
        findings.append(
            {
                "severity": "error",
                "code": "self-sync-missing-source",
                "message": "No SKILL.md files found under src/blueprint/templates/core/skills/",
                "path": "src/blueprint/templates/core/skills",
            }
        )

    for skill_name in source_skill_names:
        src_rel = f"src/blueprint/templates/core/skills/{skill_name}/SKILL.md"
        dst_rel = f".agents/skills/{skill_name}/SKILL.md"
        findings.extend(
            _compare_pair(
                repo_root,
                src_rel,
                dst_rel,
                remediation=f"copy directly from `{src_rel}` (`cp {src_rel} {dst_rel}`)",
            )
        )

    # Flag stale/orphaned skills not backed by templates/core/skills/ or REPO_ONLY_SKILLS
    if dst_skills_dir.is_dir():
        allowed_skills = set(source_skill_names) | set(REPO_ONLY_SKILLS)
        for vendored_skill in sorted(dst_skills_dir.glob("*/SKILL.md")):
            skill_name = vendored_skill.parent.name
            if skill_name not in allowed_skills:
                dst_rel = f".agents/skills/{skill_name}/SKILL.md"
                findings.append(
                    {
                        "severity": "error",
                        "code": "self-sync-orphan-skill",
                        "message": (
                            f"Stale skill {dst_rel} has no matching template under "
                            f"src/blueprint/templates/core/skills/{skill_name}/SKILL.md"
                        ),
                        "path": dst_rel,
                    }
                )

    return findings
