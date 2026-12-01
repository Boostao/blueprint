#!/usr/bin/env python3
"""Boostao Blueprint — Fast, deterministic forensic repository harvester.

Standalone Python 3.11+ stdlib module. Extracts repository stack signals, 2-tier
(`core` | `system`) and composable trait recommendations, git history/churn,
optional GitHub metadata via `gh` CLI, okf.toml-aligned Markdown/workflow
inventory, and 3-5 targeted Knowledge Gaps into a zero-dirt `dossier.md`
(plus `dossier.json` only when requested).
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import fnmatch
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tomllib
from typing import Any

if sys.version_info < (3, 11):  # pragma: no cover
    sys.stderr.write("harvest.py requires Python 3.11+ (stdlib tomllib).\n")
    raise SystemExit(2)

SCHEMA_VERSION = 2
ALL_TIERS: tuple[str, ...] = ("core", "system")
ALL_TRAITS: tuple[str, ...] = ("r-pkg", "go-wails", "batch-data", "cad-design", "service-deploy", "client-delivery")

DEFAULT_PRUNE_DIRS: frozenset[str] = frozenset({
    ".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv",
    ".blueprint-harvest", ".svelte-kit", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".tox", ".eggs", ".Rproj.user", "*.Rcheck", "site/okf",
})
LOCAL_IGNORED_MD: frozenset[str] = frozenset({".agents.local.md", "CLAUDE.local.md"})
STANDARD_ALLOWED_EXACT_MD: frozenset[str] = frozenset({
    "README.md", "CONTRIBUTING.md", "SECURITY.md", "ROADMAP.md",
    "CHANGELOG.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
})
SUBDIR_ALLOWED_MD_NAMES: frozenset[str] = frozenset({"README.md", "NEWS.md", "ORIGIN.md"})
R_PKG_EXTRA_ALLOWED_MD: frozenset[str] = frozenset({"NEWS.md", "LICENSE.md", "cran-comments.md"})
STANDARD_ALLOWED_MD_DIRS: tuple[str, ...] = (
    "okf", "archive", ".github", ".agents/skills", ".cursor/rules", ".claude",
)

CAD_HARD_EXTENSIONS: frozenset[str] = frozenset({
    ".fcstd", ".scad", ".step", ".stp", ".stl", ".kicad_pro",
    ".kicad_sch", ".kicad_pcb", ".dxf", ".3mf", ".f3d",
})
# Explicit merch/artwork production dirs ONLY (never generic "cad" or chart output dirs)
SVG_ARTWORK_DIR_HINTS: frozenset[str] = frozenset({
    "merch", "apparels", "apparel", "mugs", "art", "artwork", "mockups", "proofs",
    "stickers", "posters", "badges", "laser", "cnc", "vinyl", "engrave", "engraving",
})
SVG_EXCLUDE_DIRS: frozenset[str] = frozenset({
    "frontend", "web", "public", "static", "site", "docs", "docs-src",
    "man", "pkgdown", "vignettes", "output", "outputs",
})
SERVICE_DEPLOY_DIRS: frozenset[str] = frozenset({"helm", "k8s", "kubernetes", "api", "deploy"})
BATCH_PIPELINE_DIRS: frozenset[str] = frozenset({"pipelines", "etl", "notebooks", "oracles"})
CLIENT_DELIVERY_DIRS: frozenset[str] = frozenset({"deliverables", "client", "handoff", "handover"})
BATCH_SCRIPT_EXTENSIONS: frozenset[str] = frozenset({".r", ".py", ".jl", ".sh", ".sql", ".qmd"})
OKF_INTERNAL_SCRIPTS: frozenset[str] = frozenset({"check-okf.py", "check-okf-hygiene.py", "build-okf-viewer.py"})
TASKFILE_NAMES: frozenset[str] = frozenset({"Taskfile.yml", "Taskfile.yaml", "Taskfile.dist.yml", "Taskfile.dist.yaml"})

EXTENSION_LANGUAGE_MAP: dict[str, str] = {
    ".r": "r", ".rmd": "r", ".go": "go", ".py": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".svelte": "svelte",
    ".jl": "julia", ".qmd": "quarto", ".sql": "sql", ".sh": "shell", ".bash": "shell",
    ".ps1": "powershell", ".rs": "rust", ".c": "c", ".h": "c",
    ".cpp": "cpp", ".hpp": "cpp", ".cc": "cpp", ".scad": "openscad",
    ".rb": "ruby", ".java": "java", ".php": "php",
}

GITHUB_REMOTE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"^https?://(?:[^/@]+@)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"),
    re.compile(r"^git@github\.com:([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"),
    re.compile(r"^ssh://(?:[^/@]+@)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$"),
)
CREDENTIAL_URL_RE = re.compile(r"^(https?://)([^/@\s]+)@")
PERSONAL_PATH_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+/"),
    re.compile(r"[A-Za-z]:[\\/]Users[\\/][A-Za-z0-9._-]+[\\/]"),
)
H1_RE = re.compile(r"^\s*#\s+(.+?)\s*$")
WORKFLOW_NAME_RE = re.compile(r"^name\s*:\s*(.+?)\s*$")
COMPOSE_FILE_RE = re.compile(r"^(?:docker-)?compose(?:\.[A-Za-z0-9._-]+)?\.ya?ml$")
DEFAULT_SUBPROCESS_TIMEOUT = 15


def _safe_read_text(path: Path, max_bytes: int = 131072) -> str:
    try:
        with path.open("rb") as fh:
            return fh.read(max_bytes).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _sanitize_personal_paths(text: str) -> str:
    for pat in PERSONAL_PATH_RES:
        text = pat.sub("~/", text)
    return text


def _sanitize_remote_url(url: str) -> str:
    return _sanitize_personal_paths(CREDENTIAL_URL_RE.sub(r"\1", url.strip()))


def _parse_github_repo(url: str) -> str | None:
    cleaned = url.strip()
    for pat in GITHUB_REMOTE_RES:
        if m := pat.match(cleaned):
            return m.group(1)
    return None


def _validate_repo_root(repo_root: Path) -> Path:
    root = Path(repo_root).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Repository root does not exist: {repo_root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Repository root is not a directory: {repo_root}")
    return root


def _load_okf_toml(repo_root: Path) -> dict[str, Any]:
    """Load optional okf.toml rules so harvest aligns with check_okf.py."""
    cfg: dict[str, Any] = {
        "exists": False, "tier": None, "traits": [],
        "prune_dirs": set(), "allowed_exact_md": set(), "allowed_md_dirs": [],
        "allow_subdir_readmes": True, "allow_scoped_agents_md": True,
    }
    toml_path = repo_root / "okf.toml"
    if not toml_path.is_file():
        return cfg
    cfg["exists"] = True
    try:
        raw = tomllib.loads(_safe_read_text(toml_path, max_bytes=65536))
    except (tomllib.TOMLDecodeError, ValueError):
        return cfg

    if isinstance(proj := raw.get("project"), dict):
        if isinstance(proj.get("tier"), str):
            cfg["tier"] = proj["tier"].strip()
        if isinstance(proj.get("traits"), list):
            cfg["traits"] = [str(x).strip() for x in proj["traits"] if str(x).strip()]
    if isinstance(paths := raw.get("paths"), dict):
        if isinstance(paths.get("prune_dirs"), list):
            cfg["prune_dirs"] = {str(x).strip("/") for x in paths["prune_dirs"] if str(x).strip("/")}
        if isinstance(paths.get("allowed_exact_md"), list):
            cfg["allowed_exact_md"] = {str(x).strip("/") for x in paths["allowed_exact_md"] if str(x).strip("/")}
        if isinstance(paths.get("allowed_md_dirs"), list):
            cfg["allowed_md_dirs"] = [str(x).strip("/") for x in paths["allowed_md_dirs"] if str(x).strip("/")]
    if isinstance(hyg := raw.get("hygiene"), dict):
        if "allow_subdir_readmes" in hyg:
            cfg["allow_subdir_readmes"] = bool(hyg["allow_subdir_readmes"])
        if "allow_scoped_agents_md" in hyg:
            cfg["allow_scoped_agents_md"] = bool(hyg["allow_scoped_agents_md"])
    return cfg


def _should_prune_dir(rel_posix: str, dir_name: str, prune_patterns: set[str]) -> bool:
    norm = rel_posix.strip("/")
    for pat in prune_patterns:
        target = norm if "/" in pat else dir_name
        if target == pat or fnmatch.fnmatchcase(target, pat):
            return True
    return False


def _has_pkgdown_in_dir(cur_dir: Path) -> bool:
    return any(
        (cur_dir / rel).is_file()
        for rel in ("_pkgdown.yml", "_pkgdown.yaml", "pkgdown/_pkgdown.yml", "pkgdown/_pkgdown.yaml")
    )


def _walk_repository(
    repo_root: Path,
    *,
    okf_cfg: dict[str, Any] | None = None,
    extra_prune_rel: set[str] | None = None,
) -> dict[str, Any]:
    """Single deterministic walk honoring default, pkgdown, and okf.toml prune rules."""
    prune_patterns: set[str] = set(DEFAULT_PRUNE_DIRS)
    if okf_cfg:
        prune_patterns.update(okf_cfg.get("prune_dirs", set()))
    if extra_prune_rel:
        prune_patterns.update(p.strip("/") for p in extra_prune_rel if p.strip("/"))

    files: list[tuple[str, Path, int]] = []
    dirs: list[str] = []
    top_level_dirs: list[str] = []
    top_level_files: list[str] = []
    pkgdown_dirs: list[str] = []

    for dirpath, dirnames, filenames in os.walk(repo_root, followlinks=False):
        cur_path = Path(dirpath)
        rel_dir = cur_path.relative_to(repo_root)
        is_root = rel_dir == Path(".")

        has_pkgdown_here = _has_pkgdown_in_dir(cur_path)
        if has_pkgdown_here:
            pkgdown_dirs.append("." if is_root else rel_dir.as_posix())

        kept: list[str] = []
        for d in sorted(dirnames):
            if has_pkgdown_here and d == "docs":
                continue
            cand_rel = d if is_root else (rel_dir / d).as_posix()
            if _should_prune_dir(cand_rel, d, prune_patterns):
                continue
            kept.append(d)
            dirs.append(cand_rel)
            if is_root:
                top_level_dirs.append(d)
        dirnames[:] = kept

        for fname in sorted(filenames):
            fpath = cur_path / fname
            rel_posix = fname if is_root else (rel_dir / fname).as_posix()
            if is_root:
                top_level_files.append(fname)
            try:
                size = fpath.stat().st_size if not fpath.is_symlink() else 0
            except OSError:
                size = 0
            files.append((rel_posix, fpath, size))

    files.sort(key=lambda item: item[0])
    dirs.sort()
    return {
        "files": files, "dirs": dirs,
        "top_level_dirs": sorted(top_level_dirs),
        "top_level_files": sorted(top_level_files),
        "pkgdown_dirs": sorted(set(pkgdown_dirs)),
    }


def _parse_r_description(path: Path, rel_posix: str) -> dict[str, str]:
    meta: dict[str, str] = {"path": rel_posix}
    for line in _safe_read_text(path, max_bytes=32768).splitlines():
        if ":" in line and not line[0].isspace():
            k, v = line.split(":", 1)
            if k.strip() in ("Package", "Title", "Version"):
                meta[k.strip().lower()] = v.strip()
    return meta


def _parse_go_mod(path: Path, rel_posix: str) -> dict[str, Any]:
    text = _safe_read_text(path, max_bytes=65536)
    module_name, go_version = "", ""
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("module ") and not module_name:
            module_name = s[7:].strip()
        elif s.startswith("go ") and not go_version:
            go_version = s[3:].strip()
    return {"path": rel_posix, "module": module_name, "go_version": go_version, "has_wails": "wailsapp/wails" in text}


def _parse_package_json(path: Path, rel_posix: str) -> dict[str, Any]:
    meta: dict[str, Any] = {"path": rel_posix, "name": "", "has_svelte": False, "has_wails": False, "scripts": []}
    try:
        data = json.loads(_safe_read_text(path, max_bytes=131072))
    except (json.JSONDecodeError, ValueError):
        return meta
    if not isinstance(data, dict):
        return meta
    meta["name"] = str(data.get("name", ""))
    deps: dict[str, Any] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        if isinstance(sub := data.get(key), dict):
            deps.update(sub)
    dep_keys = {k.lower() for k in deps}
    meta["has_svelte"] = "svelte" in dep_keys or any(k.startswith("@sveltejs/") for k in dep_keys)
    meta["has_wails"] = any(k.startswith("@wailsio/") or "wails" in k for k in dep_keys)
    if isinstance(scripts := data.get("scripts"), dict):
        meta["scripts"] = sorted(str(k) for k in scripts)
    return meta


def _parse_pyproject_toml(path: Path, rel_posix: str) -> dict[str, Any]:
    meta: dict[str, Any] = {"path": rel_posix, "name": "", "version": "", "requires_python": "", "scripts": []}
    try:
        raw = tomllib.loads(_safe_read_text(path, max_bytes=131072))
    except (tomllib.TOMLDecodeError, ValueError):
        return meta
    if isinstance(proj := raw.get("project"), dict):
        meta["name"] = str(proj.get("name", ""))
        meta["version"] = str(proj.get("version", ""))
        meta["requires_python"] = str(proj.get("requires-python", ""))
        if isinstance(scripts := proj.get("scripts"), dict):
            meta["scripts"] = sorted(str(k) for k in scripts)
    return meta


def _is_ignored_batch_path(rel_posix: str) -> bool:
    dir_parts = [p.lower() for p in PurePosixPath(rel_posix).parts[:-1]]
    if any(p in ("tests", "testdata") for p in dir_parts):
        return True
    return any(dir_parts[i] == "inst" and dir_parts[i + 1] == "examples" for i in range(len(dir_parts) - 1))


def _is_artwork_svg_path(rel_posix: str) -> bool:
    dir_parts = [p.lower() for p in PurePosixPath(rel_posix).parts[:-1]]
    return bool(dir_parts) and not any(d in SVG_EXCLUDE_DIRS for d in dir_parts) and any(d in SVG_ARTWORK_DIR_HINTS for d in dir_parts)


def _is_allowed_markdown(rel_posix: str, okf_cfg: dict[str, Any], *, is_r_pkg: bool) -> bool:
    name = PurePosixPath(rel_posix).name
    if rel_posix in LOCAL_IGNORED_MD or name in LOCAL_IGNORED_MD:
        return True
    allowed_exact = set(STANDARD_ALLOWED_EXACT_MD) | set(okf_cfg.get("allowed_exact_md", set()))
    if is_r_pkg:
        allowed_exact |= R_PKG_EXTRA_ALLOWED_MD
    if rel_posix in allowed_exact:
        return True
    if okf_cfg.get("allow_scoped_agents_md", True) and name == "AGENTS.md":
        return True
    if okf_cfg.get("allow_subdir_readmes", True) and name in SUBDIR_ALLOWED_MD_NAMES:
        return True
    for prefix in list(STANDARD_ALLOWED_MD_DIRS) + list(okf_cfg.get("allowed_md_dirs", [])):
        norm = prefix.strip("/")
        if norm and (rel_posix == norm or rel_posix.startswith(norm + "/")):
            return True
    return False


def _categorize_markdown(rel_posix: str, okf_cfg: dict[str, Any], *, is_r_pkg: bool) -> str:
    name = PurePosixPath(rel_posix).name
    if rel_posix.startswith("okf/"):
        return "okf"
    if (
        name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
        or rel_posix == ".github/copilot-instructions.md"
        or rel_posix.startswith((".agents/skills/", ".cursor/rules/", ".claude/"))
    ):
        return "agents"
    if rel_posix.startswith(".github/"):
        return "github"
    if rel_posix.startswith("archive/"):
        return "archive"
    return "standard" if _is_allowed_markdown(rel_posix, okf_cfg, is_r_pkg=is_r_pkg) else "stray"


def _run_cmd(
    args: list[str],
    *,
    cwd: Path,
    timeout: int = DEFAULT_SUBPROCESS_TIMEOUT,
    stdin_text: str | None = None,
) -> tuple[int | None, str, str, str | None]:
    try:
        proc = subprocess.run(
            args, cwd=str(cwd), input=stdin_text, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr, None
    except FileNotFoundError:
        return None, "", "", f"Executable not found: {args[0]}"
    except subprocess.TimeoutExpired:
        return None, "", "", f"Command timed out after {timeout}s: {' '.join(args[:4])}"
    except OSError as exc:
        return None, "", "", f"OS error running {args[0]}: {exc}"


def _resolve_git_common_dir(repo_root: Path, timeout: int = DEFAULT_SUBPROCESS_TIMEOUT) -> Path | None:
    if shutil.which("git") is None:
        return None
    rc, top_out, _, _ = _run_cmd(["git", "rev-parse", "--show-toplevel"], cwd=repo_root, timeout=timeout)
    if rc != 0 or not top_out.strip():
        return None
    try:
        if Path(top_out.strip()).resolve() != repo_root:
            return None
    except OSError:
        return None
    rc2, common_out, _, _ = _run_cmd(["git", "rev-parse", "--git-common-dir"], cwd=repo_root, timeout=timeout)
    if rc2 != 0 or not common_out.strip():
        return None
    raw = Path(common_out.strip())
    return raw.resolve() if raw.is_absolute() else (repo_root / raw).resolve()


def _ensure_git_info_exclude(repo_root: Path, entry: str = ".blueprint-harvest/") -> bool:
    """Ensure entry exists in <git-common-dir>/info/exclude so harvest leaves zero git dirt."""
    common_dir = _resolve_git_common_dir(repo_root)
    if common_dir is None:
        return False
    exclude_path = common_dir / "info" / "exclude"
    try:
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude_path.read_text(encoding="utf-8", errors="replace") if exclude_path.is_file() else ""
        lines = {ln.strip() for ln in existing.splitlines() if ln.strip() and not ln.strip().startswith("#")}
        if entry in lines or entry.rstrip("/") in lines:
            return True
        prefix = "" if (not existing or existing.endswith("\n")) else "\n"
        with exclude_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{prefix}{entry}\n")
        return True
    except OSError:
        return False


def _filter_gitignored_paths(repo_root: Path, rel_paths: list[str]) -> set[str]:
    if not rel_paths or _resolve_git_common_dir(repo_root, timeout=5) is None:
        return set()
    rc, out, _, _ = _run_cmd(
        ["git", "check-ignore", "--stdin"], cwd=repo_root, timeout=5, stdin_text="\n".join(rel_paths) + "\n",
    )
    return {ln.strip() for ln in out.splitlines() if ln.strip()} if rc in (0, 1) and out else set()


def _analyze_walk(repo_root: Path, walk_data: dict[str, Any], okf_cfg: dict[str, Any]) -> dict[str, Any]:
    """Compute stack signals, subdir manifests, and 2-tier + trait recommendations."""
    files: list[tuple[str, Path, int]] = walk_data["files"]
    dirs: list[str] = walk_data["dirs"]
    pkgdown_dirs: list[str] = walk_data.get("pkgdown_dirs", [])
    dir_set = set(dirs)

    ext_counts: Counter[str] = Counter()
    lang_counts: Counter[str] = Counter()
    manifests: list[str] = []

    r_manifests: list[str] = []
    r_files: list[str] = []
    r_pkg_meta: list[dict[str, str]] = []
    go_manifests: list[str] = []
    go_files: list[str] = []
    go_mod_meta: list[dict[str, Any]] = []
    js_manifests: list[str] = []
    js_files: list[str] = []
    node_pkg_meta: list[dict[str, Any]] = []
    py_manifests: list[str] = []
    py_files: list[str] = []
    py_proj_meta: list[dict[str, Any]] = []
    batch_manifests: list[str] = []
    batch_files: list[str] = []
    scripts_code_files: list[str] = []
    cad_files: list[str] = []
    svg_files: list[str] = []
    artwork_svg_files: list[str] = []
    deploy_manifests: list[str] = []
    agents_md_files: list[str] = []
    all_md_paths: list[str] = []

    has_wails_json = has_taskfile = has_svelte_config = has_data_files = False
    has_claude_md = has_copilot_instructions = has_okf_v03_index = has_okf_legacy_index = False
    has_other_pkg_manifest = False

    deploy_dirs = [d for d in dirs if len(PurePosixPath(d).parts) <= 2 and PurePosixPath(d).name.lower() in SERVICE_DEPLOY_DIRS]
    batch_dirs = [d for d in dirs if len(PurePosixPath(d).parts) <= 2 and PurePosixPath(d).name.lower() in (BATCH_PIPELINE_DIRS | {"scripts"})]
    client_dirs = [d for d in dirs if len(PurePosixPath(d).parts) <= 2 and PurePosixPath(d).name.lower() in CLIENT_DELIVERY_DIRS]
    five_pillar_dirs = [d for d in dirs if d.startswith("okf/") and re.match(r"^okf/0[1-5]_", d)]

    for rel_posix, fpath, _size in files:
        p = PurePosixPath(rel_posix)
        fname, fname_low, suffix_low = p.name, p.name.lower(), p.suffix.lower()
        if fname in LOCAL_IGNORED_MD:
            continue

        if suffix_low:
            ext_counts[suffix_low] += 1
        if lang := EXTENSION_LANGUAGE_MAP.get(suffix_low):
            lang_counts[lang] += 1
        if suffix_low in (".csv", ".tsv", ".parquet", ".feather", ".arrow", ".rds", ".rda", ".rdata"):
            has_data_files = True

        # R
        if fname in ("DESCRIPTION", "NAMESPACE", "_pkgdown.yml", "_pkgdown.yaml") or fname_low.endswith(".rproj"):
            r_manifests.append(rel_posix)
            manifests.append(rel_posix)
            if fname == "DESCRIPTION":
                r_pkg_meta.append(_parse_r_description(fpath, rel_posix))
        if suffix_low in (".r", ".rmd"):
            r_files.append(rel_posix)

        # Go / Wails
        if fname == "go.mod":
            go_manifests.append(rel_posix)
            manifests.append(rel_posix)
            go_mod_meta.append(_parse_go_mod(fpath, rel_posix))
        elif fname == "wails.json":
            go_manifests.append(rel_posix)
            manifests.append(rel_posix)
            has_wails_json = True
        elif fname in TASKFILE_NAMES:
            go_manifests.append(rel_posix)
            manifests.append(rel_posix)
            has_taskfile = True
        if suffix_low == ".go":
            go_files.append(rel_posix)

        # JS / TS / Svelte
        if fname == "package.json":
            js_manifests.append(rel_posix)
            manifests.append(rel_posix)
            node_pkg_meta.append(_parse_package_json(fpath, rel_posix))
        elif fname_low.startswith("svelte.config."):
            js_manifests.append(rel_posix)
            manifests.append(rel_posix)
            has_svelte_config = True
        elif fname in ("tsconfig.json", "vite.config.ts", "vite.config.js", "vite.config.mjs"):
            js_manifests.append(rel_posix)
        if suffix_low in (".js", ".jsx", ".ts", ".tsx", ".svelte", ".mjs", ".cjs"):
            js_files.append(rel_posix)

        # Python & other manifests
        if fname == "pyproject.toml":
            py_manifests.append(rel_posix)
            manifests.append(rel_posix)
            py_proj_meta.append(_parse_pyproject_toml(fpath, rel_posix))
        elif fname in ("requirements.txt", "setup.py", "setup.cfg", "Pipfile") or (fname.startswith("requirements-") and fname.endswith(".txt")):
            py_manifests.append(rel_posix)
            manifests.append(rel_posix)
        if suffix_low == ".py":
            py_files.append(rel_posix)
        if fname in ("Cargo.toml", "Gemfile", "pom.xml", "composer.json", "CMakeLists.txt"):
            manifests.append(rel_posix)
            has_other_pkg_manifest = True

        # Batch / Data / Quarto / Julia (ignore inst/examples/, tests/, testdata/)
        if not _is_ignored_batch_path(rel_posix):
            if fname in ("_quarto.yml", "_quarto.yaml", "Project.toml", "Snakefile", "dvc.yaml", "dbt_project.yml", "_targets.R", "targets.R"):
                batch_manifests.append(rel_posix)
                manifests.append(rel_posix)
            if suffix_low in (".qmd", ".jl", ".ipynb"):
                batch_files.append(rel_posix)
            if rel_posix.startswith("scripts/") and not rel_posix.startswith("scripts/okf_checks.d/"):
                if suffix_low in BATCH_SCRIPT_EXTENSIONS and fname not in OKF_INTERNAL_SCRIPTS:
                    scripts_code_files.append(rel_posix)

        # CAD / Design
        if suffix_low in CAD_HARD_EXTENSIONS:
            cad_files.append(rel_posix)
        elif suffix_low == ".svg":
            svg_files.append(rel_posix)
            if _is_artwork_svg_path(rel_posix):
                artwork_svg_files.append(rel_posix)

        # Service / Deploy
        if (
            fname == "Dockerfile" or fname.startswith("Dockerfile.") or fname_low.endswith(".dockerfile")
            or COMPOSE_FILE_RE.match(fname_low)
            or fname in ("Chart.yaml", "Caddyfile", "nginx.conf", "Procfile", "fly.toml", "render.yaml", "plumber.R")
        ):
            deploy_manifests.append(rel_posix)
            manifests.append(rel_posix)

        # Docs / OKF
        if fname == "AGENTS.md":
            agents_md_files.append(rel_posix)
        elif rel_posix == "CLAUDE.md":
            has_claude_md = True
        elif rel_posix == ".github/copilot-instructions.md":
            has_copilot_instructions = True
        elif rel_posix == "okf.toml":
            manifests.append(rel_posix)
        elif rel_posix == "okf/index.md":
            has_okf_v03_index = True
        elif rel_posix == "okf/00_index.md":
            has_okf_legacy_index = True
        if suffix_low == ".md":
            all_md_paths.append(rel_posix)

    r_pkg_dirs = sorted({PurePosixPath(m).parent.as_posix() for m in r_manifests if PurePosixPath(m).name == "DESCRIPTION"})
    go_mod_dirs = sorted({PurePosixPath(m).parent.as_posix() for m in go_manifests if PurePosixPath(m).name == "go.mod"})
    has_pkgdown = bool(pkgdown_dirs)

    has_go_mod = bool(go_mod_dirs)
    wails_in_go_mod = any(m["has_wails"] for m in go_mod_meta)
    wails_in_pkg_json = any(m["has_wails"] for m in node_pkg_meta)
    svelte_detected = has_svelte_config or any(m["has_svelte"] for m in node_pkg_meta) or lang_counts.get("svelte", 0) > 0
    has_frontend_pkg = any(
        ("frontend" in PurePosixPath(m).parts or "web" in PurePosixPath(m).parts)
        for m in js_manifests if PurePosixPath(m).name == "package.json"
    )
    wails_detected = has_wails_json or wails_in_go_mod or wails_in_pkg_json
    r_pkg_detected = bool(r_pkg_dirs) or (any(PurePosixPath(m).name == "NAMESPACE" for m in r_manifests) and bool(r_files))
    go_wails_detected = wails_detected or (has_go_mod and (has_taskfile or svelte_detected or has_frontend_pkg))

    has_app_or_pkg = (
        r_pkg_detected or has_go_mod or has_wails_json or bool(py_manifests)
        or any(PurePosixPath(m).name == "package.json" for m in js_manifests)
        or has_other_pkg_manifest or bool(deploy_manifests)
    )
    non_scripts_batch_dirs = [d for d in batch_dirs if PurePosixPath(d).name != "scripts"]
    batch_data_detected = (
        bool(batch_manifests) or bool(batch_files) or bool(non_scripts_batch_dirs)
        or (bool(scripts_code_files) and not has_app_or_pkg)
    )
    artwork_svg_pipeline = bool(artwork_svg_files)
    cad_design_detected = bool(cad_files) or artwork_svg_pipeline
    service_deploy_detected = bool(deploy_manifests) or bool(deploy_dirs)
    client_delivery_detected = ("client-delivery" in okf_cfg.get("traits", [])) or bool(client_dirs)

    candidate_stray = [p for p in all_md_paths if not _is_allowed_markdown(p, okf_cfg, is_r_pkg=r_pkg_detected)]
    gitignored_stray = _filter_gitignored_paths(repo_root, candidate_stray)
    stray_md_files = sorted(p for p in candidate_stray if p not in gitignored_stray)

    trait_rationales: dict[str, str] = {}
    if r_pkg_detected:
        trait_rationales["r-pkg"] = f"Detected R package manifest(s) ({', '.join(r_manifests[:4])}) and {len(r_files)} R source file(s)."
    if go_wails_detected:
        reasons = [r for r, flag in (
            ("wails.json", has_wails_json), ("wailsapp/wails in go.mod", wails_in_go_mod),
            ("Taskfile.yml", has_taskfile), ("frontend UI", has_frontend_pkg or svelte_detected),
        ) if flag] or ["go.mod"]
        trait_rationales["go-wails"] = f"Detected Go/Wails desktop stack ({', '.join(reasons)}; {len(go_files)} *.go file(s))."
    if batch_data_detected:
        ev = [x for x in (
            f"manifests: {', '.join(batch_manifests[:3])}" if batch_manifests else "",
            f"{len(batch_files)} Quarto/Julia/notebook file(s)" if batch_files else "",
            f"dirs: {', '.join(non_scripts_batch_dirs[:3])}" if non_scripts_batch_dirs else "",
        ) if x]
        if scripts_code_files and not ev:
            ev.append(f"{len(scripts_code_files)} script(s) under scripts/")
        if has_data_files and (scripts_code_files or batch_files):
            ev.append("tabular/data artifacts present")
        trait_rationales["batch-data"] = f"Detected batch/data/reporting workflow ({'; '.join(ev)})."
    if cad_design_detected:
        cad_ev = []
        if cad_files:
            exts = sorted({PurePosixPath(f).suffix.lower() for f in cad_files})
            cad_ev.append(f"{len(cad_files)} CAD/EDA file(s) ({', '.join(exts[:5])})")
        if artwork_svg_pipeline:
            cad_ev.append(f"{len(artwork_svg_files)} artwork/merch *.svg file(s)")
        trait_rationales["cad-design"] = f"Detected CAD/hardware/design assets ({'; '.join(cad_ev)})."
    if service_deploy_detected:
        dep_ev = [x for x in (
            f"manifests: {', '.join(deploy_manifests[:4])}" if deploy_manifests else "",
            f"dirs: {', '.join(deploy_dirs[:4])}" if deploy_dirs else "",
        ) if x]
        trait_rationales["service-deploy"] = f"Detected service/deployment infrastructure ({'; '.join(dep_ev)})."
    if client_delivery_detected:
        cli_ev = [x for x in (
            "okf.toml traits" if "client-delivery" in okf_cfg.get("traits", []) else "",
            f"dirs: {', '.join(client_dirs[:3])}" if client_dirs else "",
        ) if x]
        trait_rationales["client-delivery"] = f"Detected client-delivery handoff signals ({'; '.join(cli_ev)})."

    recommended_traits = [t for t in ALL_TRAITS if t in trait_rationales]

    major_runtime = [t for t in recommended_traits if t in ("r-pkg", "go-wails", "service-deploy")]
    total_code = sum(lang_counts.values())
    distinct_stacks = sum(bool(x) for x in (
        r_pkg_detected, has_go_mod or go_files, js_manifests or svelte_detected,
        py_manifests or len(py_files) >= 3, has_other_pkg_manifest,
    ))
    has_system_okf = (
        len(five_pillar_dirs) >= 2
        or ("okf/present" in dir_set and "okf/history" in dir_set)
        or okf_cfg.get("tier") == "system"
    )
    if (
        has_system_okf or len(major_runtime) >= 2
        or (go_wails_detected and (has_frontend_pkg or svelte_detected or len(go_files) >= 10))
        or (distinct_stacks >= 3 and total_code >= 80)
    ):
        recommended_tier = "system"
        t_reasons = [r for r, flag in (
            ("existing 5-pillar okf/ structure", len(five_pillar_dirs) >= 2),
            ("existing system okf/ layout", len(five_pillar_dirs) < 2 and "okf/present" in dir_set and "okf/history" in dir_set),
            ("configured as system tier in okf.toml", okf_cfg.get("tier") == "system" and len(five_pillar_dirs) < 2),
            (f"multi-surface traits ({', '.join(major_runtime)})", len(major_runtime) >= 2),
            ("Go/Wails desktop application architecture", go_wails_detected),
            (f"{distinct_stacks} polyglot stacks across {total_code} code files", distinct_stacks >= 3 and total_code >= 80),
        ) if flag]
        tier_rationale = (
            f"Multi-surface application or monorepo ({'; '.join(t_reasons)}); "
            "`system` tier adds `okf/present/*` and `okf/history/evolution.md`."
        )
    else:
        recommended_tier = "core"
        tier_rationale = (
            "Focused package, service, script, CAD, or general repository; "
            "`core` tier (`okf/{index,decisions,playbook}.md`) keeps overhead lean "
            "(promote additively to `system` later via `blueprint promote system`)."
        )

    legacy_migration = has_okf_legacy_index and not has_okf_v03_index
    signals: dict[str, Any] = {
        "r": {
            "detected": r_pkg_detected or bool(r_files), "package_detected": r_pkg_detected,
            "manifests": sorted(r_manifests), "pkg_dirs": r_pkg_dirs,
            "has_pkgdown": has_pkgdown, "pkgdown_dirs": pkgdown_dirs,
            "file_count": len(r_files), "sample_files": r_files[:15],
        },
        "go_wails": {
            "detected": has_go_mod or bool(go_files) or has_wails_json or has_taskfile,
            "wails_detected": wails_detected, "taskfile_detected": has_taskfile,
            "manifests": sorted(go_manifests), "go_mod_dirs": go_mod_dirs,
            "file_count": len(go_files), "sample_files": go_files[:15],
        },
        "js_ts_svelte": {
            "detected": bool(js_manifests) or bool(js_files), "svelte_detected": svelte_detected,
            "manifests": sorted(js_manifests), "file_count": len(js_files), "sample_files": js_files[:15],
        },
        "python": {
            "detected": bool(py_manifests) or bool(py_files), "manifests": sorted(py_manifests),
            "file_count": len(py_files), "sample_files": py_files[:15],
        },
        "batch_data": {
            "detected": batch_data_detected, "manifests": sorted(batch_manifests),
            "dirs": sorted(set(batch_dirs)), "file_count": len(batch_files) + len(scripts_code_files),
            "sample_files": (batch_files + scripts_code_files)[:15],
        },
        "cad_design": {
            "detected": cad_design_detected, "artwork_svg_pipeline": artwork_svg_pipeline,
            "cad_files": cad_files[:30], "cad_file_count": len(cad_files),
            "svg_file_count": len(svg_files), "artwork_svg_files": artwork_svg_files[:20],
        },
        "service_deploy": {
            "detected": service_deploy_detected, "manifests": sorted(deploy_manifests),
            "dirs": sorted(set(deploy_dirs)),
        },
        "docs_okf": {
            "agents_md": sorted(agents_md_files), "claude_md": has_claude_md,
            "copilot_instructions": has_copilot_instructions, "okf_toml": bool(okf_cfg.get("exists")),
            "okf_v03_index": has_okf_v03_index, "okf_legacy_index": has_okf_legacy_index,
            "legacy_migration_needed": legacy_migration, "markdown_count": len(all_md_paths),
            "stray_markdown_count": len(stray_md_files), "stray_markdown_files": stray_md_files,
        },
    }

    return {
        "repo_name": repo_root.name,
        "stats": {
            "total_files": len(files), "total_dirs": len(dirs),
            "top_level_dirs": walk_data["top_level_dirs"], "top_level_files": walk_data["top_level_files"],
            "extensions": dict(sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:25]),
        },
        "languages": [lang for lang, _ in sorted(lang_counts.items(), key=lambda kv: (-kv[1], kv[0]))],
        "manifests": sorted(set(manifests)),
        "r_pkg_dirs": r_pkg_dirs,
        "go_mod_dirs": go_mod_dirs,
        "has_pkgdown": has_pkgdown,
        "pkgdown_dirs": pkgdown_dirs,
        "manifest_metadata": {
            "r_packages": r_pkg_meta, "go_modules": go_mod_meta,
            "node_packages": node_pkg_meta, "python_projects": py_proj_meta,
        },
        "signals": signals,
        "tier": recommended_tier,
        "recommended_tier": recommended_tier,
        "tier_rationale": tier_rationale,
        "traits": recommended_traits,
        "recommended_traits": recommended_traits,
        "trait_rationales": trait_rationales,
        "legacy_okf_migration": legacy_migration,
    }


def detect_stack_and_recommendations(repo_root: Path) -> dict[str, Any]:
    """Walk repo_root, detect stack/subdir manifests, and recommend tier + traits."""
    root = _validate_repo_root(repo_root)
    okf_cfg = _load_okf_toml(root)
    return _analyze_walk(root, _walk_repository(root, okf_cfg=okf_cfg), okf_cfg)


def extract_git_info(
    repo_root: Path,
    *,
    max_commits: int = 40,
    timeout: int = DEFAULT_SUBPROCESS_TIMEOUT,
) -> dict[str, Any]:
    """Extract git branches, tags, recent commits, contributors, and churn gracefully."""
    root = _validate_repo_root(repo_root)
    base: dict[str, Any] = {
        "is_git_repo": False, "status": "not_a_git_repo", "error": None,
        "current_branch": None, "head_commit": None, "is_dirty": None, "dirty_count": 0,
        "remotes": [], "github_repo": None, "branches": [], "recent_tags": [],
        "total_commits": 0, "commits": [], "contributors": [],
        "top_churn_files": [], "top_churn_dirs": [],
    }
    if shutil.which("git") is None:
        base.update(status="git_unavailable", error="git CLI not found in PATH")
        return base

    rc, top_out, _, run_err = _run_cmd(["git", "rev-parse", "--show-toplevel"], cwd=root, timeout=timeout)
    if run_err:
        base.update(status="error", error=run_err)
        return base
    if rc != 0 or not top_out.strip():
        return base
    try:
        if Path(top_out.strip()).resolve() != root:
            return base
    except OSError:
        return base

    base["is_git_repo"] = True
    base["status"] = "ok"

    rc, out, _, _ = _run_cmd(["git", "remote", "-v"], cwd=root, timeout=timeout)
    if rc == 0:
        seen: dict[str, str] = {}
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) >= 2 and parts[0] not in seen:
                seen[parts[0]] = _sanitize_remote_url(parts[1])
        base["remotes"] = [{"name": k, "url": v} for k, v in sorted(seen.items())]
        ordered_urls = [seen[k] for k in ("origin", "upstream") if k in seen] + [
            v for k, v in sorted(seen.items()) if k not in ("origin", "upstream")
        ]
        for url in ordered_urls:
            if parsed := _parse_github_repo(url):
                base["github_repo"] = parsed
                break

    rc, out, _, _ = _run_cmd(["git", "status", "--porcelain"], cwd=root, timeout=timeout)
    if rc == 0:
        dirty = [ln for ln in out.splitlines() if ln.strip()]
        base["dirty_count"], base["is_dirty"] = len(dirty), bool(dirty)

    rc, out, _, _ = _run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, timeout=timeout)
    if rc == 0 and out.strip():
        base["current_branch"] = "HEAD (detached)" if out.strip() == "HEAD" else out.strip()
    else:
        rc2, out2, _, _ = _run_cmd(["git", "symbolic-ref", "--short", "HEAD"], cwd=root, timeout=timeout)
        if rc2 == 0 and out2.strip():
            base["current_branch"] = out2.strip()

    rc, head_out, _, _ = _run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=root, timeout=timeout)
    if rc != 0 or not head_out.strip():
        base["status"] = "no_commits"
        return base
    base["head_commit"] = head_out.strip()

    rc, count_out, _, _ = _run_cmd(["git", "rev-list", "--count", "HEAD"], cwd=root, timeout=timeout)
    if rc == 0 and count_out.strip().isdigit():
        base["total_commits"] = int(count_out.strip())

    rc, br_out, _, _ = _run_cmd(["git", "branch", "-a", "--format=%(refname)\x1f%(refname:short)"], cwd=root, timeout=timeout)
    if rc == 0:
        bset = set()
        for ln in br_out.splitlines():
            if not ln.strip():
                continue
            full_ref, _, short_ref = ln.partition("\x1f")
            short_ref = (short_ref or full_ref).strip()
            if short_ref and not full_ref.strip().endswith("/HEAD") and short_ref not in ("HEAD", "(HEAD detached)"):
                bset.add(short_ref)
        base["branches"] = sorted(bset)[:50]

    rc, tag_out, _, _ = _run_cmd(
        ["git", "for-each-ref", "--sort=-creatordate", "--count=20", "--format=%(refname:short)\x1f%(creatordate:short)\x1f%(subject)", "refs/tags"],
        cwd=root, timeout=timeout,
    )
    if rc == 0:
        base["recent_tags"] = [
            {"tag": p[0].strip(), "date": p[1].strip() if len(p) > 1 else "", "subject": p[2].strip() if len(p) > 2 else ""}
            for ln in tag_out.splitlines() if ln.strip() for p in [ln.split("\x1f", 2)]
        ]

    if max_commits > 0:
        rc, log_out, _, _ = _run_cmd(
            ["git", "log", f"-n{max_commits}", "--date=short", "--format=%h\x1f%ad\x1f%an\x1f%s"],
            cwd=root, timeout=timeout,
        )
        if rc == 0:
            base["commits"] = [
                {
                    "hash": p[0].strip(), "date": p[1].strip() if len(p) > 1 else "",
                    "author": p[2].strip() if len(p) > 2 else "", "subject": p[3].strip() if len(p) > 3 else "",
                }
                for ln in log_out.splitlines() if ln.strip() for p in [ln.split("\x1f", 3)]
            ]

    rc, sl_out, _, _ = _run_cmd(["git", "shortlog", "-sn", "--no-merges", "HEAD"], cwd=root, timeout=timeout)
    if rc != 0 or not sl_out.strip():
        rc, sl_out, _, _ = _run_cmd(["git", "shortlog", "-sn", "HEAD"], cwd=root, timeout=timeout)
    if rc == 0:
        contribs = []
        for ln in sl_out.splitlines():
            parts = ln.strip().split(None, 1)
            if len(parts) == 2 and parts[0].isdigit():
                contribs.append({"author": parts[1].strip(), "commits": int(parts[0])})
        base["contributors"] = contribs[:20]

    rc, churn_out, _, _ = _run_cmd(["git", "log", "-n200", "--name-only", "--pretty=format:"], cwd=root, timeout=timeout)
    if rc == 0:
        f_churn: Counter[str] = Counter()
        d_churn: Counter[str] = Counter()
        for ln in churn_out.splitlines():
            if p_str := ln.strip():
                f_churn[p_str] += 1
                parts = PurePosixPath(p_str).parts
                d_churn[parts[0] + "/" if len(parts) > 1 else "(root)"] += 1
        base["top_churn_files"] = [{"path": p, "touches": c} for p, c in sorted(f_churn.items(), key=lambda kv: (-kv[1], kv[0]))[:15]]
        base["top_churn_dirs"] = [{"dir": d, "touches": c} for d, c in sorted(d_churn.items(), key=lambda kv: (-kv[1], kv[0]))[:15]]

    return base


def extract_github_info(
    repo_root: Path,
    *,
    skip_gh: bool = False,
    github_repo: str | None = None,
    max_issues: int = 30,
    max_prs: int = 30,
    timeout: int = DEFAULT_SUBPROCESS_TIMEOUT,
) -> dict[str, Any]:
    """Extract GitHub repo metadata, issues, PRs, and releases via `gh` CLI safely."""
    root = _validate_repo_root(repo_root)
    result: dict[str, Any] = {
        "status": "skipped", "reason": None, "github_repo": github_repo,
        "repo": None, "issues": [], "pull_requests": [], "releases": [], "errors": [],
    }
    if skip_gh:
        result["reason"] = "Skipped by user (--skip-gh)."
        return result
    if shutil.which("gh") is None:
        result.update(status="unavailable", reason="GitHub CLI (`gh`) not found in PATH.")
        return result
    if not github_repo:
        result.update(status="no_github_remote", reason="No GitHub remote found in git configuration.")
        return result

    rc, _, err, run_err = _run_cmd(["gh", "auth", "status"], cwd=root, timeout=min(timeout, 10))
    if run_err:
        result["errors"].append(run_err)
        result.update(status="error", reason=run_err)
        return result
    if rc != 0:
        detail = (err.strip().splitlines() or ["gh is not authenticated"])[0]
        result.update(status="unauthenticated", reason=f"GitHub CLI not authenticated or offline: {detail}")
        return result

    succeeded = 0

    def _gh_json(label: str, cmd: list[str]) -> Any:
        nonlocal succeeded
        rc_c, out_c, err_c, rerr_c = _run_cmd(cmd, cwd=root, timeout=timeout)
        if rerr_c:
            result["errors"].append(f"{label}: {rerr_c}")
            return None
        if rc_c != 0:
            result["errors"].append(f"{label} failed: {(err_c.strip().splitlines() or [f'exit code {rc_c}'])[0]}")
            return None
        try:
            parsed = json.loads(out_c)
            succeeded += 1
            return parsed
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
            result["errors"].append(f"{label} parse error: {exc}")
            return None

    raw_repo = _gh_json("repo view", [
        "gh", "repo", "view", github_repo, "--json",
        "nameWithOwner,description,url,defaultBranchRef,isPrivate,isArchived,"
        "licenseInfo,repositoryTopics,stargazerCount,primaryLanguage,createdAt,updatedAt",
    ])
    if isinstance(raw_repo, dict):
        topics = [t.get("name", "") if isinstance(t, dict) else str(t) for t in (raw_repo.get("repositoryTopics") or []) if t]
        lic = raw_repo.get("licenseInfo") or {}
        result["repo"] = {
            "name_with_owner": raw_repo.get("nameWithOwner", github_repo),
            "description": raw_repo.get("description") or "",
            "url": raw_repo.get("url") or "",
            "default_branch": (raw_repo.get("defaultBranchRef") or {}).get("name", ""),
            "is_private": bool(raw_repo.get("isPrivate", False)),
            "is_archived": bool(raw_repo.get("isArchived", False)),
            "license": lic.get("spdxId") or lic.get("name") or "",
            "primary_language": (raw_repo.get("primaryLanguage") or {}).get("name") or "",
            "stars": int(raw_repo.get("stargazerCount") or 0),
            "topics": sorted(t for t in topics if t),
            "created_at": raw_repo.get("createdAt") or "",
            "updated_at": raw_repo.get("updatedAt") or "",
        }

    if max_issues > 0:
        raw_issues = _gh_json("issue list", [
            "gh", "issue", "list", "-R", github_repo, "--state", "all", "--limit", str(max_issues),
            "--json", "number,title,state,labels,author,createdAt,updatedAt,closedAt,url",
        ])
        if isinstance(raw_issues, list):
            for item in raw_issues:
                if isinstance(item, dict):
                    author = item.get("author") or {}
                    result["issues"].append({
                        "number": item.get("number"), "title": str(item.get("title", "")),
                        "state": str(item.get("state", "")),
                        "labels": sorted(str(lb.get("name", "")) for lb in (item.get("labels") or []) if isinstance(lb, dict) and lb.get("name")),
                        "author": str(author.get("login", "")) if isinstance(author, dict) else "",
                        "created_at": str(item.get("createdAt") or ""), "updated_at": str(item.get("updatedAt") or ""),
                        "closed_at": str(item.get("closedAt") or ""), "url": str(item.get("url") or ""),
                    })

    if max_prs > 0:
        raw_prs = _gh_json("pr list", [
            "gh", "pr", "list", "-R", github_repo, "--state", "all", "--limit", str(max_prs),
            "--json", "number,title,state,author,createdAt,mergedAt,updatedAt,baseRefName,headRefName,labels,url",
        ])
        if isinstance(raw_prs, list):
            for item in raw_prs:
                if isinstance(item, dict):
                    author = item.get("author") or {}
                    result["pull_requests"].append({
                        "number": item.get("number"), "title": str(item.get("title", "")),
                        "state": str(item.get("state", "")),
                        "labels": sorted(str(lb.get("name", "")) for lb in (item.get("labels") or []) if isinstance(lb, dict) and lb.get("name")),
                        "author": str(author.get("login", "")) if isinstance(author, dict) else "",
                        "base_branch": str(item.get("baseRefName") or ""), "head_branch": str(item.get("headRefName") or ""),
                        "created_at": str(item.get("createdAt") or ""), "merged_at": str(item.get("mergedAt") or ""),
                        "updated_at": str(item.get("updatedAt") or ""), "url": str(item.get("url") or ""),
                    })

    raw_rel = _gh_json("release list", [
        "gh", "release", "list", "-R", github_repo, "--limit", "10",
        "--json", "tagName,name,isDraft,isPrerelease,publishedAt,createdAt",
    ])
    if isinstance(raw_rel, list):
        for item in raw_rel:
            if isinstance(item, dict):
                result["releases"].append({
                    "tag": str(item.get("tagName") or ""), "name": str(item.get("name") or ""),
                    "is_draft": bool(item.get("isDraft", False)), "is_prerelease": bool(item.get("isPrerelease", False)),
                    "published_at": str(item.get("publishedAt") or item.get("createdAt") or ""),
                })

    if succeeded == 0 and result["errors"]:
        result.update(status="error", reason=result["errors"][0])
    elif result["errors"]:
        result.update(status="partial", reason=f"Completed with {len(result['errors'])} warning(s).")
    else:
        result.update(status="ok", reason=None)
    return result


def build_docs_inventory(
    repo_root: Path,
    walk_data: dict[str, Any],
    *,
    okf_cfg: dict[str, Any] | None = None,
    is_r_pkg: bool = False,
    stray_override: list[str] | None = None,
) -> dict[str, Any]:
    """Inventory Markdown docs (aligned with okf.toml), OKF migration state, and CI workflows."""
    cfg = okf_cfg if okf_cfg is not None else _load_okf_toml(repo_root)
    markdown_files: list[dict[str, Any]] = []
    candidate_stray: list[str] = []
    agents_files: list[str] = []
    okf_files: list[str] = []
    existing_skills: list[str] = []
    workflows: list[dict[str, Any]] = []
    has_v03_index = has_legacy_index = False
    total_md_bytes = 0

    for rel_posix, fpath, size in walk_data["files"]:
        p = PurePosixPath(rel_posix)
        name, suffix_low = p.name, p.suffix.lower()
        if name in LOCAL_IGNORED_MD:
            continue
        if rel_posix == "okf/index.md":
            has_v03_index = True
        elif rel_posix == "okf/00_index.md":
            has_legacy_index = True
        if rel_posix.startswith(".agents/skills/") and name == "SKILL.md":
            existing_skills.append(rel_posix)
        if rel_posix.startswith(".github/workflows/") and suffix_low in (".yml", ".yaml"):
            wf_name = ""
            for ln in _safe_read_text(fpath, max_bytes=4096).splitlines()[:25]:
                if m := WORKFLOW_NAME_RE.match(ln):
                    wf_name = m.group(1).strip().strip("\"'")
                    break
            workflows.append({"path": rel_posix, "bytes": size, "name": wf_name})
        if suffix_low == ".md":
            total_md_bytes += size
            text = _safe_read_text(fpath, max_bytes=262144)
            title = next((m.group(1).strip() for ln in text.splitlines()[:40] if (m := H1_RE.match(ln))), "")
            category = _categorize_markdown(rel_posix, cfg, is_r_pkg=is_r_pkg)
            markdown_files.append({
                "path": rel_posix, "bytes": size, "lines": len(text.splitlines()) if text else 0,
                "category": category, "title": title,
            })
            if category == "stray":
                candidate_stray.append(rel_posix)
            if name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md") or rel_posix == ".github/copilot-instructions.md":
                agents_files.append(rel_posix)
            if rel_posix.startswith("okf/"):
                okf_files.append(rel_posix)

    stray_set = set(stray_override) if stray_override is not None else (
        set(candidate_stray) - _filter_gitignored_paths(repo_root, candidate_stray)
    )
    for md in markdown_files:
        if md["category"] == "stray" and md["path"] not in stray_set:
            md["category"] = "ignored"

    has_okf_dir = "okf" in set(walk_data["dirs"]) or bool(okf_files)
    legacy_migration = has_legacy_index and not has_v03_index
    mode = "okf_v03" if has_v03_index else ("legacy_v0_migration" if has_legacy_index else ("partial_okf" if has_okf_dir else "none"))
    return {
        "markdown_files": markdown_files,
        "total_markdown_files": len(markdown_files),
        "total_markdown_bytes": total_md_bytes,
        "stray_markdown_files": sorted(stray_set),
        "agents_files": sorted(agents_files),
        "okf_status": {
            "has_okf_dir": has_okf_dir, "has_okf_toml": bool(cfg.get("exists")),
            "has_v03_index": has_v03_index, "has_legacy_index": has_legacy_index,
            "legacy_migration_needed": legacy_migration, "mode": mode,
            "okf_files": sorted(okf_files), "existing_skills": sorted(existing_skills),
        },
        "workflows": sorted(workflows, key=lambda w: w["path"]),
    }


def draft_knowledge_gaps(
    stack: dict[str, Any],
    git_info: dict[str, Any],
    gh_info: dict[str, Any],
    docs_inventory: dict[str, Any],
) -> list[dict[str, str]]:
    """Draft 3-5 sharp, context-specific interview questions for facts code cannot prove."""
    gaps: list[dict[str, str]] = [
        {
            "topic": "Purpose & Audience",
            "question": "What is this project's primary goal, and who are its end users or maintainers (internal team, public/CRAN users, or external client handoff)?",
            "why": "Shapes plain-language framing and whether `--trait client-delivery` is warranted.",
        },
        {
            "topic": "Hard Invariants vs. Flexible Choices",
            "question": "Which architectural boundaries, public APIs, schemas, or workflows are hard invariants that must never break versus temporary defaults?",
            "why": "Stops agents from violating real contracts or freezing accidental details.",
        },
    ]

    traits: list[str] = list(stack.get("traits", []))
    if docs_inventory["okf_status"].get("legacy_migration_needed"):
        gaps.append({
            "topic": "Legacy OKF Migration (okf/00_index.md -> okf/index.md)",
            "question": "Legacy `okf/00_index.md` was detected. Should existing `okf/` docs be migrated in place to OKF v0.3 (`okf/index.md`) and which historical docs stay frozen?",
            "why": "`blueprint init` refuses overwriting legacy trees without explicit migration confirmation.",
        })

    if stray_md := docs_inventory.get("stray_markdown_files", []):
        sample = ", ".join(stray_md[:4]) + (f" (+{len(stray_md) - 4} more)" if len(stray_md) > 4 else "")
        gaps.append({
            "topic": "Stray Markdown Disposition",
            "question": f"Found {len(stray_md)} Markdown file(s) outside the allowlist ({sample}). Consolidate into `okf/`, archive under `archive/`, or allowlist in `okf.toml`?",
            "why": "Moving or archiving existing documentation requires explicit maintainer approval.",
        })

    trait_gap_map = {
        "r-pkg": (
            "R Package Target & Public API",
            "Is this package targeting CRAN, R-universe, or internal use, and which exported `NAMESPACE` functions carry backward-compatibility guarantees?",
            "Determines R CMD check strictness and API deprecation policy.",
        ),
        "cad-design": (
            "Physical Tolerances & BOM Invariants",
            "Which dimensions, clearances, materials, or BOM components are hard fabrication invariants versus optional aesthetic taste?",
            "CAD/artwork files encode geometry, not functional tolerances or vendor constraints.",
        ),
        "go-wails": (
            "Desktop Targets & RPC Contract",
            "Which target OSes (Linux/Windows/macOS), signing steps, and Go-to-frontend RPC bindings must stay stable across releases?",
            "Release packaging and cross-OS quirks are rarely fully visible in `go.mod`.",
        ),
        "service-deploy": (
            "Deployment Environments & Secrets",
            "What are the live deployment environments, secret injection paths, and rollback procedures not visible in Dockerfile/Helm configs?",
            "Operational runbooks must reflect real runtime and secret boundaries.",
        ),
        "batch-data": (
            "Input Provenance & Golden Oracles",
            "Where do authoritative inputs live, what golden fixtures or numeric tolerances verify outputs, and must pipeline runs be strictly idempotent?",
            "Prevents silent data drift or broken reproducibility in batch pipelines.",
        ),
    }
    for key in ("r-pkg", "cad-design", "go-wails", "service-deploy", "batch-data"):
        if key in traits:
            topic, q, why = trait_gap_map[key]
            gaps.append({"topic": topic, "question": q, "why": why})
            break

    if not docs_inventory.get("workflows") and len(gaps) < 5:
        gaps.append({
            "topic": "Canonical Build & Test Commands",
            "question": "No `.github/workflows/*.yml` files were found. What exact build, test, and lint commands should agents run before committing changes?",
            "why": "AGENTS.md and `okf/playbook.md` need authoritative local verification commands.",
        })
    if len(gaps) < 4 and (not git_info.get("is_git_repo") or gh_info.get("status") != "ok"):
        gaps.append({
            "topic": "External Context & Open Decisions",
            "question": "Are there critical open decisions, off-repo trackers, or local sibling references (for gitignored `.agents.local.md`) that code and git history do not capture?",
            "why": "Captures active priorities without committing personal machine paths.",
        })
    return gaps[:5]


def _build_suggested_init_commands(tier: str, traits: list[str]) -> tuple[str, str]:
    suffix = " ".join(["init", ".", "--tier", tier] + [x for t in traits for x in ("--trait", t)])
    return f"blueprint {suffix}", f"uvx --from git+https://github.com/Boostao/blueprint blueprint {suffix}"


def _md_cell(val: Any, max_len: int = 120) -> str:
    text = _sanitize_personal_paths(str(val if val is not None else "").replace("\r", " ").replace("\n", " ").strip()).replace("|", "\\|")
    return text[: max_len - 1].rstrip() + "…" if len(text) > max_len else text


def _append_table(lines: list[str], headers: list[str], align: list[str], rows: list[list[str]]) -> None:
    lines.append("| " + " | ".join(headers) + " |")
    lines.append("| " + " | ".join(align) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")


def render_dossier_markdown(dossier: dict[str, Any]) -> str:
    """Render a crisp, offline-ready Markdown dossier with zero personal paths."""
    stack, git_info, gh_info = dossier["stack"], dossier["git"], dossier["github"]
    docs, gaps = dossier["docs_inventory"], dossier["knowledge_gaps"]
    okf_status = docs["okf_status"]
    traits_disp = ", ".join(f"`{t}`" for t in stack["traits"]) if stack["traits"] else "_none (generic core)_"

    lines: list[str] = [f"# Forensic Repository Dossier: `{dossier['repo_name']}`", ""]
    _append_table(lines, ["Field", "Value"], ["---", "---"], [
        ["Generated (UTC)", f"`{dossier['generated_at']}`"],
        ["Repository", f"`{dossier['repo_name']}`"],
        ["Recommended Tier", f"**`{stack['tier']}`**"],
        ["Recommended Traits", traits_disp],
        ["Legacy OKF Migration (`okf/00_index.md`)", f"`{'YES' if stack['legacy_okf_migration'] else 'no'}`"],
        ["Git / GitHub", f"`git={git_info['status']}` ({git_info['total_commits']} commits) / `gh={gh_info['status']}`"],
        ["Suggested Command", f"`{dossier['suggested_init_command']}`"],
    ])

    if stack["legacy_okf_migration"]:
        lines += [
            "> **LEGACY OKF MIGRATION MODE DETECTED:** `okf/00_index.md` exists without `okf/index.md`. "
            "Preserve historical docs and migrate in place to OKF v0.3 (`okf/index.md` with `okf_version: \"0.3\"`). "
            "`blueprint init` refuses legacy trees unless `--force` is passed.",
            "",
        ]

    lines += [
        "## Bootstrap Protocol (Offline-Ready)", "",
        "1. **Read dossier & code:** Inspect key manifests and entry points below; never hallucinate specs.",
        "2. **Ask 3-5 sharp gap questions:** Use Section 5 below (skip anything already proven in code/docs).",
        "3. **Initialize Blueprint** (adjust tier/traits after the user interview):",
        "   ```bash",
        f"   {dossier['suggested_init_command']}",
        f"   # Or via uvx: {dossier['suggested_uvx_command']}",
        "   ```",
        "4. **Populate OKF v0.3 docs:** Replace placeholder stubs in `AGENTS.md` and `okf/*.md` with verified facts (confirm before moving/archiving stray Markdown).",
        "5. **Verify hygiene:** Run `python3 scripts/check-okf.py` and resolve all errors before committing.",
        "",
        "## 1. Stack Detection & Recommendations", "",
        f"- **Tier (`{stack['tier']}`):** {stack['tier_rationale']}",
    ]
    if stack["traits"]:
        lines += [f"- **Trait `{t}`:** {stack['trait_rationales'].get(t, '')}" for t in stack["traits"]]
    else:
        lines.append("- **Traits:** None auto-matched — pure generic `core` works cleanly with zero traits.")

    stats = stack["stats"]
    langs_disp = ", ".join(f"`{l}`" for l in stack["languages"]) if stack["languages"] else "_none detected_"
    lines += ["", f"- **Scanned Scope:** {stats['total_files']} files across {stats['total_dirs']} directories (languages: {langs_disp})"]
    if stats["top_level_dirs"]:
        lines.append(f"- **Top-Level Directories:** {', '.join(f'`{d}/`' for d in stats['top_level_dirs'][:20])}")
    if stack["r_pkg_dirs"]:
        lines.append(f"- **R Package Dirs:** {', '.join(f'`{d}`' for d in stack['r_pkg_dirs'])} (pkgdown: `{stack['has_pkgdown']}`)")
    if stack["go_mod_dirs"]:
        lines.append(f"- **Go Module Dirs:** {', '.join(f'`{d}`' for d in stack['go_mod_dirs'])}")
    if stack["manifests"]:
        more = f" (+{len(stack['manifests']) - 25} more)" if len(stack["manifests"]) > 25 else ""
        lines.append(f"- **Detected Manifests:** {', '.join(f'`{m}`' for m in stack['manifests'][:25])}{more}")
    if stats["extensions"]:
        lines.append(f"- **Top Extensions:** {', '.join(f'`{e}` ({c})' for e, c in list(stats['extensions'].items())[:12])}")
    lines.append("")

    meta = stack["manifest_metadata"]
    if any(meta.values()):
        lines += ["### Manifest Highlights", ""]
        for pkg in meta["r_packages"]:
            lines.append(f"- **R Package** (`{pkg['path']}`): `{pkg.get('package', '')}` v{pkg.get('version', '?')} — {pkg.get('title', '')}".rstrip(" —"))
        for mod in meta["go_modules"]:
            lines.append(f"- **Go Module** (`{mod['path']}`): `{mod.get('module', '')}` (go {mod.get('go_version', '?')}){' [Wails]' if mod.get('has_wails') else ''}")
        for npkg in meta["node_packages"]:
            tags = [t for t, f in (("Svelte", npkg.get("has_svelte")), ("Wails", npkg.get("has_wails"))) if f]
            tag_str = f" [{', '.join(tags)}]" if tags else ""
            lines.append(f"- **Node Package** (`{npkg['path']}`): `{npkg.get('name', '(unnamed)')}`{tag_str}")
        for ppkg in meta["python_projects"]:
            lines.append(f"- **Python Project** (`{ppkg['path']}`): `{ppkg.get('name', '(unnamed)')}` (python {ppkg.get('requires_python', '?')})")
        lines.append("")

    lines += [
        "## 2. Existing Docs, OKF Status & Workflows", "",
        f"- **OKF Mode:** `{okf_status['mode']}` (`okf.toml`: `{okf_status['has_okf_toml']}`, `okf/index.md`: `{okf_status['has_v03_index']}`, `okf/00_index.md`: `{okf_status['has_legacy_index']}`)",
        f"- **Agent Entrypoints:** {', '.join(f'`{p}`' for p in docs['agents_files']) if docs['agents_files'] else '_none found_'}",
    ]
    if okf_status["existing_skills"]:
        lines.append(f"- **Existing Skills:** {', '.join(f'`{p}`' for p in okf_status['existing_skills'])}")
    lines += [
        f"- **Markdown Total:** {docs['total_markdown_files']} file(s), {docs['total_markdown_bytes']:,} bytes ({len(docs['stray_markdown_files'])} stray outside allowlist)",
        "",
    ]

    if docs["stray_markdown_files"]:
        lines += ["### Stray Markdown Files (Outside Allowlist)", ""]
        lines += [f"- `{sp}`" for sp in docs["stray_markdown_files"][:40]]
        if len(docs["stray_markdown_files"]) > 40:
            lines.append(f"- _...and {len(docs['stray_markdown_files']) - 40} more_")
        lines.append("")

    if docs["markdown_files"]:
        lines += ["### Markdown Inventory", ""]
        rows = [[f"`{_md_cell(md['path'], 90)}`", str(md["bytes"]), str(md["lines"]), f"`{md['category']}`"] for md in docs["markdown_files"][:80]]
        if len(docs["markdown_files"]) > 80:
            rows.append([f"_...and {len(docs['markdown_files']) - 80} more_", "", "", ""])
        _append_table(lines, ["Path", "Bytes", "Lines", "Category"], ["---", "---:", "---:", "---"], rows)

    lines += ["### GitHub Actions Workflows", ""]
    if docs["workflows"]:
        _append_table(lines, ["Workflow", "Name", "Bytes"], ["---", "---", "---:"], [
            [f"`{_md_cell(wf['path'], 80)}`", _md_cell(wf["name"] or "-", 60), str(wf["bytes"])]
            for wf in docs["workflows"]
        ])
    else:
        lines += ["_No `.github/workflows/*.yml` files found._", ""]

    lines += ["## 3. Git Forensic Summary", ""]
    if not git_info["is_git_repo"]:
        reason = _sanitize_personal_paths(str(git_info.get("error") or "Directory is not a git repository."))
        lines += [f"_Git data unavailable (`{git_info['status']}`): {reason}_", ""]
    else:
        lines.append(
            f"- **Current Branch:** `{git_info['current_branch'] or '(unknown)'}` "
            f"(HEAD: `{git_info['head_commit'] or 'none'}`, total commits: {git_info['total_commits']}, dirty files: {git_info['dirty_count']})"
        )
        if git_info["remotes"]:
            rem_disp = ", ".join(f"`{r['name']}` -> `{r['url']}`" for r in git_info["remotes"])
            lines.append(f"- **Remotes:** {rem_disp}")
        if git_info["branches"]:
            more = f" (+{len(git_info['branches']) - 20} more)" if len(git_info["branches"]) > 20 else ""
            br_disp = ", ".join(f"`{b}`" for b in git_info["branches"][:20])
            lines.append(f"- **Branches:** {br_disp}{more}")
        if git_info["contributors"]:
            contrib_disp = ", ".join(f"{c['author']} ({c['commits']})" for c in git_info["contributors"][:10])
            lines.append(f"- **Top Contributors:** {contrib_disp}")
        lines.append("")
        if git_info["recent_tags"]:
            lines += ["### Recent Tags", ""]
            _append_table(lines, ["Tag", "Date", "Subject"], ["---", "---", "---"], [
                [f"`{_md_cell(tg['tag'], 40)}`", f"`{_md_cell(tg['date'], 20)}`", _md_cell(tg["subject"], 80)]
                for tg in git_info["recent_tags"][:15]
            ])
        if git_info["top_churn_dirs"] or git_info["top_churn_files"]:
            lines += ["### Code Churn Hotspots (Last 200 Commits)", ""]
            if git_info["top_churn_dirs"]:
                _append_table(lines, ["Directory", "Touches"], ["---", "---:"], [
                    [f"`{_md_cell(r['dir'], 60)}`", str(r["touches"])] for r in git_info["top_churn_dirs"][:10]
                ])
            if git_info["top_churn_files"]:
                _append_table(lines, ["File", "Touches"], ["---", "---:"], [
                    [f"`{_md_cell(r['path'], 90)}`", str(r["touches"])] for r in git_info["top_churn_files"][:12]
                ])
        if git_info["commits"]:
            lines += [f"### Recent Commits ({len(git_info['commits'])})", ""]
            _append_table(lines, ["Hash", "Date", "Author", "Subject"], ["---", "---", "---", "---"], [
                [f"`{_md_cell(c['hash'], 16)}`", f"`{_md_cell(c['date'], 16)}`", _md_cell(c["author"], 30), _md_cell(c["subject"], 90)]
                for c in git_info["commits"]
            ])

    lines += ["## 4. GitHub Intelligence (`gh` CLI)", ""]
    if gh_info["status"] not in ("ok", "partial"):
        reason = _sanitize_personal_paths(str(gh_info.get("reason") or gh_info["status"]))
        lines += [f"_GitHub harvest `{gh_info['status']}`: {reason}_", ""]
    else:
        if repo_meta := gh_info.get("repo"):
            lines.append(
                f"- **Repo:** `{repo_meta['name_with_owner']}` ({'private' if repo_meta['is_private'] else 'public'}, "
                f"default branch: `{repo_meta['default_branch'] or '?'}`, stars: {repo_meta['stars']})"
            )
            if repo_meta.get("description"):
                lines.append(f"- **Description:** {_md_cell(repo_meta['description'], 200)}")
            if repo_meta.get("topics"):
                lines.append(f"- **Topics:** {', '.join(f'`{t}`' for t in repo_meta['topics'])}")
            lines.append("")
        if gh_info["releases"]:
            lines += ["### Latest Releases", ""]
            _append_table(lines, ["Tag", "Name", "Published"], ["---", "---", "---"], [
                [f"`{_md_cell(r['tag'], 30)}`", _md_cell(r["name"], 60), f"`{_md_cell(r['published_at'][:10], 16)}`"]
                for r in gh_info["releases"][:10]
            ])
        if gh_info["issues"]:
            lines += [f"### Issues ({len(gh_info['issues'])})", ""]
            _append_table(lines, ["#", "State", "Labels", "Title"], ["---:", "---", "---", "---"], [
                [f"#{i['number']}", f"`{_md_cell(i['state'], 12)}`", _md_cell(", ".join(i["labels"]) or "-", 40), _md_cell(i["title"], 90)]
                for i in gh_info["issues"]
            ])
        if gh_info["pull_requests"]:
            lines += [f"### Pull Requests ({len(gh_info['pull_requests'])})", ""]
            _append_table(lines, ["#", "State", "Author", "Title"], ["---:", "---", "---", "---"], [
                [f"#{p['number']}", f"`{_md_cell(p['state'], 12)}`", _md_cell(p["author"], 24), _md_cell(p["title"], 90)]
                for p in gh_info["pull_requests"]
            ])
        if gh_info["errors"]:
            lines += ["### GitHub Harvest Warnings", ""] + [f"- {_sanitize_personal_paths(e)}" for e in gh_info["errors"]] + [""]

    lines += ["## 5. Knowledge Gaps to Ask User", ""]
    for idx, gap in enumerate(gaps, start=1):
        lines += [f"{idx}. **{gap['topic']}:** {gap['question']}", f"   - _Why:_ {gap['why']}"]
    lines.append("")
    return "\n".join(lines)


def _relative_output_label(root: Path, target: Path) -> str:
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        return target.name


def harvest_repo(
    repo_root: Path,
    output_dir: Path | None = None,
    *,
    skip_gh: bool = False,
    write_json: bool = False,
    max_commits: int = 40,
    max_issues: int = 30,
    max_prs: int = 30,
) -> dict[str, Any]:
    """Run forensic repository harvest; writes dossier.md (and dossier.json iff write_json=True)."""
    root = _validate_repo_root(repo_root)
    default_out = root / ".blueprint-harvest"
    out_dir = Path(output_dir).resolve() if output_dir is not None else default_out

    git_exclude_updated = _ensure_git_info_exclude(root, ".blueprint-harvest/") if out_dir == default_out else False

    extra_prune: set[str] = set()
    try:
        if (rel_out := out_dir.relative_to(root).as_posix()) and rel_out != ".":
            extra_prune.add(rel_out)
    except ValueError:
        pass

    okf_cfg = _load_okf_toml(root)
    walk_data = _walk_repository(root, okf_cfg=okf_cfg, extra_prune_rel=extra_prune)
    stack = _analyze_walk(root, walk_data, okf_cfg)
    docs_inventory = build_docs_inventory(
        root, walk_data, okf_cfg=okf_cfg,
        is_r_pkg=stack["signals"]["r"]["package_detected"],
        stray_override=stack["signals"]["docs_okf"]["stray_markdown_files"],
    )
    git_info = extract_git_info(root, max_commits=max_commits)
    gh_info = extract_github_info(
        root, skip_gh=skip_gh, github_repo=git_info.get("github_repo"),
        max_issues=max_issues, max_prs=max_prs,
    )
    knowledge_gaps = draft_knowledge_gaps(stack, git_info, gh_info, docs_inventory)

    out_dir.mkdir(parents=True, exist_ok=True)
    dossier_md_path = out_dir / "dossier.md"
    dossier_json_path = out_dir / "dossier.json"
    suggested_cmd, suggested_uvx = _build_suggested_init_commands(stack["tier"], stack["traits"])

    rel_md_label = _relative_output_label(root, dossier_md_path)
    rel_json_label = _relative_output_label(root, dossier_json_path) if write_json else None

    disk_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_name": root.name,
        "output_dir": _relative_output_label(root, out_dir),
        "dossier_md_path": rel_md_label,
        "dossier_json_path": rel_json_label,
        "git_exclude_updated": git_exclude_updated,
        "recommended_tier": stack["tier"],
        "recommended_traits": list(stack["traits"]),
        "suggested_init_command": suggested_cmd,
        "suggested_uvx_command": suggested_uvx,
        "stack": stack,
        "git": git_info,
        "github": gh_info,
        "docs_inventory": docs_inventory,
        "knowledge_gaps": knowledge_gaps,
    }

    dossier_md_path.write_text(render_dossier_markdown(disk_payload), encoding="utf-8")
    if write_json:
        dossier_json_path.write_text(json.dumps(disk_payload, indent=2) + "\n", encoding="utf-8")

    result = dict(disk_payload)
    result["dossier_md_path"] = str(dossier_md_path)
    result["dossier_json_path"] = str(dossier_json_path) if write_json else None
    result["dossier_md_rel"] = rel_md_label
    result["dossier_json_rel"] = rel_json_label
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Forensically harvest repository stack, git history, GitHub metadata, and knowledge gaps."
    )
    parser.add_argument("path", nargs="?", type=Path, default=None, help="Repository root directory (default: .)")
    parser.add_argument("--root", type=Path, default=None, help="Repository root directory alias")
    parser.add_argument("--output", type=Path, default=None, help="Output directory (default: <root>/.blueprint-harvest)")
    parser.add_argument("--skip-gh", action="store_true", help="Skip GitHub CLI (`gh`) queries")
    parser.add_argument("--max-commits", type=int, default=40, help="Max recent git commits (default: 40)")
    parser.add_argument("--max-issues", type=int, default=30, help="Max GitHub issues (default: 30)")
    parser.add_argument("--max-prs", type=int, default=30, help="Max GitHub pull requests (default: 30)")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Write dossier.json and emit JSON to stdout")
    args = parser.parse_args(argv)

    repo_root = args.root if args.root is not None else (args.path if args.path is not None else Path.cwd())
    try:
        dossier = harvest_repo(
            repo_root, output_dir=args.output, skip_gh=args.skip_gh, write_json=args.as_json,
            max_commits=max(0, args.max_commits), max_issues=max(0, args.max_issues), max_prs=max(0, args.max_prs),
        )
    except (FileNotFoundError, NotADirectoryError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        json_path = dossier.get("dossier_json_path")
        print(Path(json_path).read_text(encoding="utf-8").rstrip() if json_path and Path(json_path).is_file() else json.dumps(dossier, indent=2))
        return 0

    traits_str = ", ".join(dossier["recommended_traits"]) if dossier["recommended_traits"] else "none (generic core)"
    print(f"Harvested repository: {dossier['repo_name']}")
    print(f"  Recommended:  tier={dossier['recommended_tier']}, traits={traits_str}")
    if dossier["stack"]["legacy_okf_migration"]:
        print("  Migration:    LEGACY okf/00_index.md detected (migrate to OKF v0.3 okf/index.md)")
    print(
        f"  Evidence:     git={dossier['git']['status']} ({dossier['git']['total_commits']} commits), "
        f"gh={dossier['github']['status']}, md={dossier['docs_inventory']['total_markdown_files']} "
        f"({len(dossier['docs_inventory']['stray_markdown_files'])} stray), gaps={len(dossier['knowledge_gaps'])}"
    )
    print(f"  Dossier:      {dossier['dossier_md_path']}")
    print(f"  Next step:    {dossier['suggested_init_command']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
