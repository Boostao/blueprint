"""Boostao Blueprint plugin (go-wails): optional <= 1000 LOC soft-cap check for Go/TS/Svelte files."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any

TARGET_EXTENSIONS = frozenset({".go", ".ts", ".svelte"})
SKIP_SUFFIXES = (
    "_test.go",
    ".pb.go",
    ".gen.go",
    ".d.ts",
    ".test.ts",
    ".spec.ts",
    ".test.js",
    ".spec.js",
)
SKIP_DIR_SEGMENTS = frozenset({
    "wailsjs",
    "bindings",
    "locales",
    "i18n",
    "third_party",
    "vendor",
})
DEFAULT_PRUNE_DIRS = frozenset({
    ".git",
    "node_modules",
    "vendor",
    "third_party",
    "dist",
    "build",
    "bin",
    ".svelte-kit",
    ".venv",
    "venv",
    "__pycache__",
    "site",
    "wailsjs",
    "bindings",
    "locales",
    "i18n",
})
SIZE_OVERRIDE_RE = re.compile(r"size-override(?::\s*|\s+)\S+", re.IGNORECASE)


def _matches_prune(cand_rel: str, dir_name: str, prune_entries: set[str]) -> bool:
    for pat in prune_entries:
        if dir_name == pat or cand_rel == pat:
            return True
        if fnmatch.fnmatchcase(dir_name, pat) or fnmatch.fnmatchcase(cand_rel, pat):
            return True
    return False


def _should_skip_file(rel_posix: str, filename: str) -> bool:
    low_name = filename.lower()
    if any(low_name.endswith(suf) for suf in SKIP_SUFFIXES):
        return True
    if low_name.startswith("glossary."):
        return True
    parts = {p.lower() for p in rel_posix.split("/")[:-1]}
    if parts & SKIP_DIR_SEGMENTS:
        return True
    return False


def _is_generated_header(lines: list[str], header_window: int = 5) -> bool:
    top = "\n".join(lines[:header_window]).lower()
    return "code generated" in top and "do not edit" in top


def _has_size_override(lines: list[str], header_window: int = 30) -> bool:
    for line in lines[:header_window]:
        if SIZE_OVERRIDE_RE.search(line):
            return True
    return False


def _collect_files(
    repo_root: Path,
    repo_files: list[str] | None,
    prune_entries: set[str],
) -> list[str]:
    if repo_files:
        return sorted(repo_files)
    paths: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        rel_dir = Path(dirpath).relative_to(repo_root)
        kept: list[str] = []
        for d in sorted(dirnames):
            cand_rel = (rel_dir / d).as_posix() if rel_dir != Path(".") else d
            if _matches_prune(cand_rel, d, prune_entries):
                continue
            kept.append(d)
        dirnames[:] = kept
        for fname in sorted(filenames):
            paths.append((Path(dirpath) / fname).relative_to(repo_root).as_posix())
    return sorted(paths)


def check(context: dict[str, Any]) -> list[dict[str, Any]]:
    """Warn when Go/TS/Svelte source files exceed the LOC soft cap without a size-override header."""
    repo_root = Path(context["repo_root"])
    cfg = context.get("config", {})
    hyg = cfg.get("hygiene", {})
    max_loc = int(hyg.get("max_source_loc", 1000))
    severity = str(hyg.get("source_loc_severity", "warning")).lower()
    if severity not in ("warning", "error"):
        severity = "warning"

    prune_entries = set(DEFAULT_PRUNE_DIRS)
    for entry in cfg.get("paths", {}).get("prune_dirs", []):
        prune_entries.add(str(entry).strip("/"))

    raw_repo_files = context.get("repo_files")
    all_files = _collect_files(
        repo_root,
        raw_repo_files if isinstance(raw_repo_files, list) and raw_repo_files else None,
        prune_entries,
    )

    has_go_mod = any(PurePosixPath(p).name == "go.mod" for p in all_files)
    if not has_go_mod:
        return []

    findings: list[dict[str, Any]] = []
    for rel_posix in all_files:
        p_posix = PurePosixPath(rel_posix)
        if p_posix.suffix.lower() not in TARGET_EXTENSIONS:
            continue
        if _should_skip_file(rel_posix, p_posix.name):
            continue
        fpath = repo_root / rel_posix
        if not fpath.is_file():
            continue
        try:
            lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if _is_generated_header(lines):
            continue
        loc = len(lines)
        if loc > max_loc and not _has_size_override(lines):
            findings.append(
                {
                    "severity": severity,
                    "code": "code-size-cap",
                    "message": (
                        f"Source file has {loc} lines (soft cap <= {max_loc}). Split into smaller modules "
                        f"or document rationale with a 'size-override: <reason>' comment in the first 30 lines."
                    ),
                    "path": rel_posix,
                    "line": 1,
                }
            )
    return findings
