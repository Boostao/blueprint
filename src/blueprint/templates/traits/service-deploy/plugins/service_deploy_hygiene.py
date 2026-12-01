"""Boostao Blueprint plugin (service-deploy): Dockerfile :latest and missing .env.example warnings."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path, PurePosixPath
import re
from typing import Any

ENV_TEMPLATE_NAMES = frozenset({
    ".env.example",
    ".env.sample",
    ".env.template",
    "env.example",
    "env.sample",
    "env.template",
})
DEFAULT_PRUNE_DIRS = frozenset({
    ".git",
    "node_modules",
    "dist",
    "build",
    "bin",
    "__pycache__",
    ".venv",
    "venv",
    ".svelte-kit",
    ".blueprint-harvest",
    "site",
    "vendor",
})
FROM_LINE_RE = re.compile(
    r"^\s*FROM\s+(?:(?:--[^\s]+)\s+)*([^\s]+)(?:\s+AS\s+([A-Za-z0-9._-]+))?",
    re.IGNORECASE,
)


def _matches_prune(cand_rel: str, dir_name: str, prune_entries: set[str]) -> bool:
    for pat in prune_entries:
        if dir_name == pat or cand_rel == pat:
            return True
        if fnmatch.fnmatchcase(dir_name, pat) or fnmatch.fnmatchcase(cand_rel, pat):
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


def _is_dockerfile(rel_posix: str) -> bool:
    name = PurePosixPath(rel_posix).name
    return name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile")


def _is_service_manifest(rel_posix: str) -> bool:
    name = PurePosixPath(rel_posix).name
    low = name.lower()
    if _is_dockerfile(rel_posix):
        return True
    if name in ("Chart.yaml", "Caddyfile"):
        return True
    if low.startswith(("docker-compose", "compose")) and low.endswith((".yml", ".yaml")):
        return True
    return False


def _check_dockerfile(repo_root: Path, rel_posix: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    fpath = repo_root / rel_posix
    if not fpath.is_file():
        return findings
    try:
        lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return findings

    defined_stages: set[str] = set()
    for lineno, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = FROM_LINE_RE.match(line)
        if not m:
            continue
        image = m.group(1)
        stage_alias = m.group(2)

        low_img = image.lower()
        is_prior_stage = low_img in defined_stages
        if stage_alias:
            defined_stages.add(stage_alias.lower())

        if is_prior_stage or low_img == "scratch":
            continue
        if image.startswith("$") or "${" in image:
            continue
        if "@sha256:" in low_img:
            continue

        last_segment = image.rsplit("/", 1)[-1]
        if low_img.endswith(":latest"):
            findings.append(
                {
                    "severity": "warning",
                    "code": "dockerfile-latest-tag",
                    "message": f"Dockerfile base image '{image}' uses unpinned ':latest' tag; pin an explicit version or digest.",
                    "path": rel_posix,
                    "line": lineno,
                }
            )
        elif ":" not in last_segment:
            findings.append(
                {
                    "severity": "warning",
                    "code": "dockerfile-latest-tag",
                    "message": f"Dockerfile base image '{image}' has no explicit tag (implicitly ':latest'); pin an explicit version or digest.",
                    "path": rel_posix,
                    "line": lineno,
                }
            )
    return findings


def check(context: dict[str, Any]) -> list[dict[str, Any]]:
    """Warn on unpinned Dockerfile :latest base images or service manifests missing a .env.example template."""
    repo_root = Path(context["repo_root"])
    cfg = context.get("config", {})
    prune_entries = set(DEFAULT_PRUNE_DIRS)
    for entry in cfg.get("paths", {}).get("prune_dirs", []):
        prune_entries.add(str(entry).strip("/"))

    raw_repo_files = context.get("repo_files")
    all_files = _collect_files(
        repo_root,
        raw_repo_files if isinstance(raw_repo_files, list) and raw_repo_files else None,
        prune_entries,
    )
    findings: list[dict[str, Any]] = []

    # 1. Dockerfile unpinned :latest / untagged base images
    for rel_posix in all_files:
        if _is_dockerfile(rel_posix):
            findings.extend(_check_dockerfile(repo_root, rel_posix))

    # 2. Missing .env.example / env.example when service/deploy manifests exist
    manifests = [p for p in all_files if _is_service_manifest(p)]
    has_env_template = any(PurePosixPath(p).name.lower() in ENV_TEMPLATE_NAMES for p in all_files)
    if manifests and not has_env_template:
        findings.append(
            {
                "severity": "warning",
                "code": "missing-env-example",
                "message": (
                    f"Service manifest '{manifests[0]}' found without a committed '.env.example' (or 'env.example') template "
                    f"(document required runtime environment variables without live secrets)."
                ),
                "path": manifests[0],
            }
        )

    return findings
