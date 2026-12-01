"""Boostao Blueprint — Pure-signal OKF v0.3 scaffolding, header-stamped upgrades, promotion, traits, hooks, and doctor.

Python 3.11+ stdlib only (zero third-party runtime dependencies).
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tomllib
from typing import Any

from blueprint import BLUEPRINT_REPO, __version__
from blueprint.check_okf import (
    DEFAULT_CONFIG,
    check_hygiene,
    extract_relative_link_targets,
    load_config,
)

VALID_TIERS: tuple[str, ...] = ("core", "system")
TIER_ALIASES: dict[str, str] = {"lite": "core", "package": "core"}
TIER_ORDER: dict[str, int] = {"core": 0, "system": 1}

HOOK_MARKER = "# blueprint:pre-commit-hook"
HOOK_END_MARKER = "# /blueprint:pre-commit-hook"

MANAGED_HEADER_RE = re.compile(
    r"^# blueprint:managed\s+source=(\S+)\s+version=(\S+)\s+sha256=([0-9a-f]{64})[ \t]*\r?\n?"
)

UNIVERSAL_GITIGNORE_LINES: tuple[str, ...] = (
    ".agents.local.md",
    "CLAUDE.local.md",
    ".blueprint-harvest/",
    "*.blueprint.new",
    "site/okf/",
)

GITATTRIBUTES_LINES: tuple[str, ...] = (
    "scripts/check-okf.py linguist-vendored eol=lf",
    "scripts/build-okf-viewer.py linguist-vendored eol=lf",
)

POSIX_SHELL_NAMES = frozenset({"sh", "bash", "dash", "zsh", "ash", "ksh"})

_CLIENT_SNIPPET_MARKERS = (
    "Working with AI Agents",
    "Clone & Go",
)

_DEFAULT_GUARDRAIL_LINE = (
    "- Follow core OKF v0.3 hygiene rules and verify with `python3 scripts/check-okf.py`."
)
_DEFAULT_VALIDATION_PLACEHOLDER = "# Add project-specific build/test commands here"

_R_SCAN_PRUNE = (
    ".git",
    "node_modules",
    "dist",
    "build",
    "__pycache__",
    ".venv",
    "venv",
    ".blueprint-harvest",
    "site",
    "*.Rcheck",
    "renv",
    "revdep",
)

_PKGDOWN_CONFIG_RELS = (
    "_pkgdown.yml",
    "_pkgdown.yaml",
    "pkgdown/_pkgdown.yml",
    "pkgdown/_pkgdown.yaml",
)


def get_package_dir() -> Path:
    """Return the installed blueprint Python package directory."""
    return Path(__file__).resolve().parent


def get_templates_dir() -> Path:
    """Return the root directory containing core/, tiers/, and traits/ templates."""
    return get_package_dir() / "templates"


def resolve_tier(tier: str | None) -> tuple[str, str | None]:
    """Resolve canonical tier (`core` | `system`), accepting `lite`/`package` as aliases."""
    if tier is None:
        return "core", None
    raw = tier.strip().lower()
    if raw in VALID_TIERS:
        return raw, None
    if raw in TIER_ALIASES:
        target = TIER_ALIASES[raw]
        return target, f"Note: tier '{raw}' is a legacy alias mapped to '{target}'."
    raise ValueError(
        f"Invalid tier {tier!r}. Expected one of: {', '.join(VALID_TIERS)} (aliases: {', '.join(sorted(TIER_ALIASES))})"
    )


def available_traits() -> list[str]:
    """Return sorted names of all installed Blueprint capability traits."""
    traits_root = get_templates_dir() / "traits"
    if not traits_root.is_dir():
        return []
    return [
        child.name
        for child in sorted(traits_root.iterdir())
        if child.is_dir() and (child / "trait.json").is_file()
    ]


def load_trait(name: str) -> dict[str, Any]:
    """Load and return a trait's parsed `trait.json` manifest (with `_dir` attached)."""
    trait_dir = get_templates_dir() / "traits" / name
    manifest_path = trait_dir / "trait.json"
    if not manifest_path.is_file():
        known = ", ".join(available_traits()) or "(none found)"
        raise ValueError(f"Unknown trait {name!r}. Available traits: {known}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Trait manifest {manifest_path} must be a JSON object")
    data["_dir"] = trait_dir
    data.setdefault("name", name)
    return data


def _normalize_lf(data: bytes) -> bytes:
    """Normalize CRLF line endings to LF for cross-OS deterministic hashing."""
    return data.replace(b"\r\n", b"\n")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(_normalize_lf(data)).hexdigest()


def _write_bytes(path: Path, data: bytes, *, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if executable:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _humanize_name(name: str) -> str:
    cleaned = re.sub(r"[-_]+", " ", name.strip()).strip()
    if not cleaned:
        return "Project"
    words = cleaned.split()
    return " ".join(w if any(c.isupper() for c in w[1:]) else w.capitalize() for w in words)


def _detect_repo_slug(repo_root: Path) -> str | None:
    """Detect `org/repo` from git origin remote if available, returning None when absent."""
    if (repo_root / ".git").exists():
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                url = proc.stdout.strip()
                m = re.search(r"[:/]([A-Za-z0-9._-]+/[A-Za-z0-9._-]+?)(?:\.git)?$", url)
                if m and not url.startswith(("/", "file://")):
                    return m.group(1)
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _dedupe_ordered(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# Header-stamped executable script management (CRLF-safe)
# ---------------------------------------------------------------------------

def stamp_managed_script(raw_bytes: bytes, source: str, version: str = __version__) -> bytes:
    """Insert `# blueprint:managed source=<src> version=<ver> sha256=<body_sha256>` under shebang."""
    _existing_meta, stripped_body = parse_managed_script(raw_bytes)
    clean_body = _normalize_lf(stripped_body)
    body_sha = _sha256_bytes(clean_body)
    header = f"# blueprint:managed source={source} version={version} sha256={body_sha}\n".encode("utf-8")
    if clean_body.startswith(b"#!"):
        nl = clean_body.find(b"\n")
        if nl != -1:
            return clean_body[: nl + 1] + header + clean_body[nl + 1 :]
        return clean_body + b"\n" + header
    return header + clean_body


def parse_managed_script(file_bytes: bytes) -> tuple[dict[str, str] | None, bytes]:
    """Parse and strip the `# blueprint:managed` header line, returning `(meta, body_bytes)`."""
    lines = file_bytes.splitlines(keepends=True)
    for idx in (0, 1):
        if idx >= len(lines):
            break
        line_str = lines[idx].decode("utf-8", errors="replace")
        m = MANAGED_HEADER_RE.match(line_str)
        if m:
            body = b"".join(lines[:idx] + lines[idx + 1 :])
            return (
                {"source": m.group(1), "version": m.group(2), "sha256": m.group(3)},
                body,
            )
    return None, file_bytes


def _resolve_managed_source_path(source_id: str) -> Path | None:
    """Map a managed script `source=` identifier back to its authoritative package file."""
    pkg = get_package_dir()
    if source_id == "check_okf.py":
        cand = pkg / "check_okf.py"
        return cand if cand.is_file() else None
    if source_id == "viewer.py":
        cand = pkg / "viewer.py"
        return cand if cand.is_file() else None
    if source_id.startswith("traits/"):
        cand = get_templates_dir() / source_id
        return cand if cand.is_file() else None
    return None


def _collect_managed_scripts(
    *,
    trait_defs: list[dict[str, Any]],
    include_viewer: bool,
) -> dict[str, tuple[str, bytes, bool]]:
    """Return `rel_posix -> (source_id, raw_source_bytes, executable)` for executable scripts only."""
    pkg = get_package_dir()
    managed: dict[str, tuple[str, bytes, bool]] = {}

    check_src = pkg / "check_okf.py"
    if check_src.is_file():
        managed["scripts/check-okf.py"] = ("check_okf.py", check_src.read_bytes(), True)

    if include_viewer:
        viewer_src = pkg / "viewer.py"
        if viewer_src.is_file():
            managed["scripts/build-okf-viewer.py"] = ("viewer.py", viewer_src.read_bytes(), True)

    for tdef in trait_defs:
        tdir: Path = tdef["_dir"]
        tname = str(tdef["name"])
        for plugin in tdef.get("plugins") or []:
            src_rel = str(plugin["src"])
            src = tdir / src_rel
            dest = str(plugin["dest"]).lstrip("/")
            if src.is_file():
                source_id = f"traits/{tname}/{src_rel}"
                managed[dest] = (source_id, src.read_bytes(), False)

    return managed


# ---------------------------------------------------------------------------
# Template rendering & non-destructive delimited AGENTS.md block merging
# ---------------------------------------------------------------------------

def render_template(text: str, context: dict[str, str]) -> str:
    """Substitute `{{PLACEHOLDER}}` tokens cleanly without touching `{}` syntax."""
    rendered = text
    for key, val in context.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", val)
    return rendered


def _extract_delimited_block(text: str, marker: str) -> str | None:
    pattern = re.compile(
        rf"<!--\s*blueprint:{re.escape(marker)}:start\s*-->\s*\n?(.*?)\n?\s*<!--\s*blueprint:{re.escape(marker)}:end\s*-->",
        re.DOTALL,
    )
    m = pattern.search(text)
    return m.group(1) if m else None


def _replace_delimited_block(text: str, marker: str, new_inner: str) -> tuple[str, bool]:
    pattern = re.compile(
        rf"(<!--\s*blueprint:{re.escape(marker)}:start\s*-->)(.*?)(<!--\s*blueprint:{re.escape(marker)}:end\s*-->)",
        re.DOTALL,
    )
    m = pattern.search(text)
    if m is None:
        return text, False
    replacement = f"{m.group(1)}\n{new_inner.strip()}\n{m.group(3)}"
    updated = text[: m.start()] + replacement + text[m.end() :]
    return updated, updated != text


def _build_template_context(
    *,
    project_name: str,
    project_title: str,
    trait_defs: list[dict[str, Any]],
    today: str,
) -> dict[str, str]:
    base_ctx: dict[str, str] = {
        "PROJECT_NAME": project_name,
        "PROJECT_TITLE": project_title,
        "TODAY": today,
    }

    guardrail_chunks: list[str] = []
    validation_chunks: list[str] = []
    client_snippet = ""

    for tdef in trait_defs:
        g = str(tdef.get("agents_guardrails", "")).strip()
        if g:
            guardrail_chunks.append(render_template(g, base_ctx))
        v = str(tdef.get("validation_commands", "")).strip()
        if v:
            validation_chunks.append(render_template(v, base_ctx))
        tdir: Path = tdef["_dir"]
        snippet_name = str(tdef.get("readme_snippet", "client_readme_snippet.md"))
        snippet_path = tdir / snippet_name
        if snippet_path.is_file():
            client_snippet = render_template(snippet_path.read_text(encoding="utf-8").strip(), base_ctx)

    base_ctx["TRAIT_GUARDRAILS"] = (
        "\n".join(guardrail_chunks) if guardrail_chunks else _DEFAULT_GUARDRAIL_LINE
    )
    base_ctx["TRAIT_VALIDATION"] = (
        "\n".join(validation_chunks) if validation_chunks else _DEFAULT_VALIDATION_PLACEHOLDER
    )
    base_ctx["CLIENT_README_SECTION"] = client_snippet
    return base_ctx


def _load_tier_template_files(tier: str) -> dict[str, Path]:
    """Return `rel_posix -> template_path` for `tier` (`system` overlays additively on `core`)."""
    tpl_root = get_templates_dir() / "tiers"
    core_dir = tpl_root / "core"
    if not core_dir.is_dir():
        raise FileNotFoundError(f"Core tier templates directory missing: {core_dir}")

    files: dict[str, Path] = {}
    for p in sorted(core_dir.rglob("*")):
        if p.is_file():
            files[p.relative_to(core_dir).as_posix()] = p

    if tier == "system":
        sys_dir = tpl_root / "system"
        if not sys_dir.is_dir():
            raise FileNotFoundError(f"System tier templates directory missing: {sys_dir}")
        for p in sorted(sys_dir.rglob("*")):
            if p.is_file():
                files[p.relative_to(sys_dir).as_posix()] = p

    return files


def _detect_r_pkg_dirs(repo_root: Path) -> list[str]:
    """Return relative POSIX directories containing `DESCRIPTION` (defaults to `['.']` if none)."""
    found: list[str] = []
    if repo_root.is_dir():
        for dirpath, dirnames, filenames in os.walk(repo_root):
            rel_dir = Path(dirpath).relative_to(repo_root)
            kept: list[str] = []
            for d in sorted(dirnames):
                cand = (rel_dir / d).as_posix() if rel_dir != Path(".") else d
                if any(fnmatch.fnmatchcase(d, pat) or fnmatch.fnmatchcase(cand, pat) for pat in _R_SCAN_PRUNE):
                    continue
                kept.append(d)
            dirnames[:] = kept
            if "DESCRIPTION" in filenames:
                found.append("." if rel_dir == Path(".") else rel_dir.as_posix())
    return sorted(found) if found else ["."]


def _has_pkgdown_config(base: Path) -> bool:
    return any((base / rel).is_file() for rel in _PKGDOWN_CONFIG_RELS)


def _detect_pkgdown_doc_dirs(repo_root: Path, r_pkg_dirs: list[str]) -> list[str]:
    """Return generated pkgdown `docs` directories to prune when `_pkgdown.y{,a}ml` exists."""
    dirs: list[str] = []
    if _has_pkgdown_config(repo_root):
        dirs.append("docs")
    for rdir in r_pkg_dirs:
        if rdir == ".":
            continue
        if _has_pkgdown_config(repo_root / rdir):
            dirs.append(f"{rdir}/docs")
    return _dedupe_ordered(dirs)


# ---------------------------------------------------------------------------
# Sparse TOML rendering (deltas only!) & surgical in-place updater
# ---------------------------------------------------------------------------

def _toml_format_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return json.dumps(val)
    if isinstance(val, list):
        if not val:
            return "[]"
        formatted_items = [_toml_format_value(x) for x in val]
        single_line = "[" + ", ".join(formatted_items) + "]"
        if len(val) <= 3 and len(single_line) <= 60 and all("\n" not in item for item in formatted_items):
            return single_line
        lines = ["["]
        for item in formatted_items:
            lines.append(f"  {item},")
        lines.append("]")
        return "\n".join(lines)
    raise TypeError(f"Unsupported TOML value type: {type(val).__name__}")


def render_okf_toml(
    *,
    project_name: str,
    project_title: str,
    repo_slug: str | None,
    tier: str,
    traits: list[str],
    trait_defs: list[dict[str, Any]],
    extra_allowed_exact_md: list[str] | None = None,
    extra_prune_dirs: list[str] | None = None,
    viewer_override: bool | None = None,
) -> str:
    """Generate a truly sparse `okf.toml` emitting only project identity + non-default deltas."""
    default_hyg = DEFAULT_CONFIG["hygiene"]
    default_paths = DEFAULT_CONFIG["paths"]

    hyg_overrides: dict[str, Any] = {}
    extra_allowed_exact: list[str] = list(extra_allowed_exact_md or [])
    extra_prune: list[str] = list(extra_prune_dirs or [])
    extra_allowed_dirs: list[str] = []
    extra_hist: list[str] = []

    for tdef in trait_defs:
        for key, val in (tdef.get("hygiene_overrides") or {}).items():
            if default_hyg.get(key) != val:
                hyg_overrides[key] = val
        extra_allowed_exact.extend(str(x) for x in (tdef.get("allowed_exact_md") or []))
        extra_prune.extend(str(x) for x in (tdef.get("prune_dirs") or []))
        extra_allowed_dirs.extend(str(x) for x in (tdef.get("allowed_md_dirs") or []))
        extra_hist.extend(str(x) for x in (tdef.get("historical_prefixes") or []))

    # Emit ONLY delta entries not already in DEFAULT_CONFIG (check_okf.py unions [paths] lists onto defaults!)
    path_deltas: dict[str, list[str]] = {}
    for key, extras in (
        ("allowed_exact_md", extra_allowed_exact),
        ("prune_dirs", extra_prune),
        ("allowed_md_dirs", extra_allowed_dirs),
        ("historical_prefixes", extra_hist),
    ):
        base_set = set(default_paths.get(key, []))
        novel = [x for x in _dedupe_ordered(extras) if x not in base_set]
        if novel:
            path_deltas[key] = novel

    lines: list[str] = [
        "# Boostao Blueprint — OKF v0.3 configuration (overrides only; defaults live in check-okf.py)",
        f"# Docs: {BLUEPRINT_REPO}",
        "",
        "[blueprint]",
        f"version = {_toml_format_value(__version__)}",
        "",
        "[project]",
        f"name = {_toml_format_value(project_name)}",
        f"title = {_toml_format_value(project_title)}",
    ]
    if repo_slug:
        lines.append(f"repo = {_toml_format_value(repo_slug)}")
    lines.extend([
        f"tier = {_toml_format_value(tier)}",
        f"traits = {_toml_format_value(traits)}",
    ])

    if hyg_overrides:
        lines.extend(["", "[hygiene]"])
        for key, val in hyg_overrides.items():
            lines.append(f"{key} = {_toml_format_value(val)}")

    if path_deltas:
        lines.extend(["", "[paths]"])
        for key, val in path_deltas.items():
            lines.append(f"{key} = {_toml_format_value(val)}")

    if viewer_override is not None:
        lines.extend([
            "",
            "[viewer]",
            f"enabled = {_toml_format_value(viewer_override)}",
            f"title = {_toml_format_value(project_title)}",
        ])

    lines.append("")
    text = "\n".join(lines)
    tomllib.loads(text)
    return text


def _scan_toml_array_end(text: str, open_bracket_idx: int) -> int:
    depth = 0
    quote: str | None = None
    escaped = False
    in_comment = False
    i = open_bracket_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if in_comment:
            if ch == "\n":
                in_comment = False
            i += 1
            continue
        if quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch == "#":
            in_comment = True
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                nl = text.find("\n", i)
                return n if nl == -1 else nl
        i += 1
    return n


def _toml_set_key(text: str, section: str, key: str, value: Any) -> str:
    """Surgically update or insert `key = value` inside `[section]` preserving comments."""
    formatted = _toml_format_value(value)
    section_header_re = re.compile(r"^\s*\[(\[?)([^\[\]]+?)(\]?)\]\s*(?:#.*)?$")

    lines = text.splitlines(keepends=True)
    offsets: list[int] = []
    pos = 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln)

    sec_body_start: int | None = None
    sec_body_end: int = len(text)
    in_target = False

    bracket_depth = 0
    for idx, ln in enumerate(lines):
        stripped = ln.strip()
        if bracket_depth == 0:
            m = section_header_re.match(ln)
            if m:
                is_array_table = bool(m.group(1) or m.group(3))
                sec_name = m.group(2).strip()
                if in_target:
                    sec_body_end = offsets[idx]
                    in_target = False
                    break
                if not is_array_table and sec_name == section:
                    in_target = True
                    sec_body_start = offsets[idx] + len(ln)
                    continue
        if not stripped.startswith("#"):
            quote: str | None = None
            esc = False
            for ch in ln:
                if quote:
                    if esc:
                        esc = False
                    elif ch == "\\" and quote == '"':
                        esc = True
                    elif ch == quote:
                        quote = None
                else:
                    if ch == "#":
                        break
                    if ch in ('"', "'"):
                        quote = ch
                    elif ch == "[":
                        bracket_depth += 1
                    elif ch == "]":
                        bracket_depth = max(0, bracket_depth - 1)

    if sec_body_start is None:
        sep = "" if (not text or text.endswith("\n\n")) else ("\n" if text.endswith("\n") else "\n\n")
        updated = f"{text}{sep}[{section}]\n{key} = {formatted}\n"
        tomllib.loads(updated)
        return updated

    section_slice = text[sec_body_start:sec_body_end]
    key_re = re.compile(rf"^([ \t]*){re.escape(key)}[ \t]*=[ \t]*", re.MULTILINE)

    search_pos = 0
    match_found: re.Match[str] | None = None
    while search_pos < len(section_slice):
        m = key_re.search(section_slice, search_pos)
        if m is None:
            break
        prefix = section_slice[: m.start()]
        if prefix.count("[") == prefix.count("]"):
            match_found = m
            break
        search_pos = m.end()

    if match_found is not None:
        indent = match_found.group(1)
        val_start_in_slice = match_found.end()
        if val_start_in_slice < len(section_slice) and section_slice[val_start_in_slice] == "[":
            val_end_in_slice = _scan_toml_array_end(section_slice, val_start_in_slice)
        else:
            nl = section_slice.find("\n", val_start_in_slice)
            val_end_in_slice = len(section_slice) if nl == -1 else nl
        abs_start = sec_body_start + match_found.start()
        abs_end = sec_body_start + val_end_in_slice
        updated = text[:abs_start] + f"{indent}{key} = {formatted}" + text[abs_end:]
    else:
        trimmed = section_slice.rstrip("\r\n")
        trailing = section_slice[len(trimmed) :]
        insert_prefix = "\n" if trimmed and not trimmed.endswith("\n") else ""
        if not trailing:
            trailing = "\n"
        updated = (
            text[:sec_body_start]
            + trimmed
            + insert_prefix
            + f"{key} = {formatted}"
            + trailing
            + text[sec_body_end:]
        )

    tomllib.loads(updated)
    return updated


# ---------------------------------------------------------------------------
# Helpers for .gitignore, .gitattributes, .Rbuildignore, okf/index.md, README.md
# ---------------------------------------------------------------------------

def _append_unique_lines(
    path: Path,
    lines: list[str],
    *,
    header: str | None = None,
    dry_run: bool = False,
) -> list[str]:
    existing_text = path.read_text(encoding="utf-8") if path.is_file() else ""
    existing_set = {ln.strip() for ln in existing_text.splitlines()}
    to_add: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s and s not in existing_set and s not in to_add:
            to_add.append(s)

    if not to_add:
        return []

    if not dry_run:
        chunks: list[str] = []
        if existing_text:
            chunks.append(existing_text if existing_text.endswith("\n") else existing_text + "\n")
            if header and header not in existing_set:
                chunks.append("\n")
        if header and header not in existing_set:
            chunks.append(header + "\n")
        for ln in to_add:
            chunks.append(ln + "\n")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(chunks), encoding="utf-8")
    return to_add


def _collect_reachable_okf_rel_paths(okf_dir: Path) -> set[str]:
    index_path = okf_dir / "index.md"
    if not index_path.is_file():
        return set()
    okf_resolved = okf_dir.resolve()
    reachable: set[str] = {"index.md"}
    queue: deque[Path] = deque([index_path.resolve()])
    visited: set[Path] = {index_path.resolve()}
    while queue:
        cur = queue.popleft()
        cur_text = cur.read_text(encoding="utf-8")
        for _lineno, target in extract_relative_link_targets(cur_text):
            resolved = (cur.parent / target).resolve()
            try:
                rel = resolved.relative_to(okf_resolved).as_posix()
            except ValueError:
                continue
            reachable.add(rel)
            if resolved.is_file() and resolved.name == "index.md" and resolved not in visited:
                visited.add(resolved)
                queue.append(resolved)
    return reachable


def _ensure_okf_index_links(
    repo_root: Path,
    okf_rel: str,
    entries: list[tuple[str, str, str]],
    *,
    dry_run: bool = False,
    index_text_override: str | None = None,
) -> list[str]:
    """Ensure `(rel_from_okf, label, section_title)` links appear in `okf/index.md`."""
    okf_dir = repo_root / okf_rel
    index_path = okf_dir / "index.md"
    if not entries:
        return []

    if index_path.is_file():
        text = index_path.read_text(encoding="utf-8")
        reachable = _collect_reachable_okf_rel_paths(okf_dir)
    elif index_text_override is not None:
        text = index_text_override
        reachable = {"index.md"}
    else:
        return []

    for _lineno, target in extract_relative_link_targets(text):
        norm = PurePosixPath(target.lstrip("./")).as_posix()
        reachable.add(norm)

    by_section: dict[str, list[tuple[str, str]]] = {}
    added_rels: list[str] = []
    seen_pending: set[str] = set()
    for rel_from_okf, label, section_title in entries:
        norm_rel = PurePosixPath(rel_from_okf.lstrip("./")).as_posix()
        if norm_rel in ("index.md", "AGENTS.md") or norm_rel in reachable or norm_rel in seen_pending:
            continue
        seen_pending.add(norm_rel)
        sec = section_title.strip() or "Additional Guides"
        by_section.setdefault(sec, []).append((norm_rel, label.strip() or norm_rel))
        added_rels.append(norm_rel)

    if not by_section:
        return []

    updated = text
    for sec_title, items in by_section.items():
        bullets = "\n".join(f"- [{label}]({rel})" for rel, label in items)
        sec_re = re.compile(rf"^##\s+{re.escape(sec_title)}\s*$", re.MULTILINE)
        m_sec = sec_re.search(updated)
        if m_sec is not None:
            next_h2 = re.search(r"^##\s+", updated[m_sec.end() :], re.MULTILINE)
            insert_at = m_sec.end() + next_h2.start() if next_h2 else len(updated)
            before = updated[:insert_at].rstrip("\n")
            after = updated[insert_at:]
            sep_after = "\n\n" if after else "\n"
            updated = before + "\n" + bullets + sep_after + after.lstrip("\n")
        else:
            m_starter = re.search(r"^##\s+Starter Prompt\b", updated, re.MULTILINE | re.IGNORECASE)
            block = f"## {sec_title}\n\n{bullets}\n\n"
            if m_starter is not None:
                before = updated[: m_starter.start()].rstrip("\n")
                after = updated[m_starter.start() :]
                updated = before + "\n\n" + block + after
            else:
                updated = updated.rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n"

    if not updated.endswith("\n"):
        updated += "\n"
    if not dry_run and index_path.is_file():
        index_path.write_text(updated, encoding="utf-8")
    return added_rels


def _handle_readme(
    repo_root: Path,
    *,
    client_section: str,
    dry_run: bool,
    context: dict[str, str],
) -> str:
    """Create `README.md` from `templates/core/README.md` if missing; never overwrite existing."""
    readme_path = repo_root / "README.md"
    if not readme_path.is_file():
        tpl_readme = get_templates_dir() / "core" / "README.md"
        if not tpl_readme.is_file():
            raise FileNotFoundError(f"Core README template missing: {tpl_readme}")
        rendered = render_template(tpl_readme.read_text(encoding="utf-8"), context).rstrip() + "\n"
        if not dry_run:
            readme_path.write_text(rendered, encoding="utf-8")
        return "created"

    if client_section:
        existing = readme_path.read_text(encoding="utf-8")
        if not any(marker in existing for marker in _CLIENT_SNIPPET_MARKERS):
            if not dry_run:
                base = existing.rstrip("\n")
                readme_path.write_text(base + "\n\n" + client_section.strip() + "\n", encoding="utf-8")
            return "appended"

    return "preserved"


def _resolve_trait_extra_src(trait_dir: Path, src_rel: str) -> Path:
    for cand in (
        trait_dir / src_rel,
        get_templates_dir() / "core" / src_rel,
        get_templates_dir() / src_rel,
    ):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"Trait extra file {src_rel!r} not found in {trait_dir} or core templates")


def _extract_title_from_markdown(text: str, fallback_rel: str) -> str:
    m_title = re.search(r'^title:\s*["\']?([^"\'\n]+)["\']?\s*$', text, re.MULTILINE)
    if m_title:
        return m_title.group(1).strip()
    m_h1 = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    if m_h1:
        return m_h1.group(1).strip()
    return _humanize_name(PurePosixPath(fallback_rel).stem)


def _routing_rows_for_tier(tier: str, okf_rel: str = "okf") -> list[str]:
    rows = [
        f"| Knowledge map & starter prompt | [{okf_rel}/index.md]({okf_rel}/index.md) |",
    ]
    if tier == "system":
        rows.extend([
            f"| System architecture & boundaries | [{okf_rel}/present/architecture.md]({okf_rel}/present/architecture.md) |",
            f"| Domain model & invariants | [{okf_rel}/present/domain.md]({okf_rel}/present/domain.md) |",
            f"| Historical context & milestones | [{okf_rel}/history/evolution.md]({okf_rel}/history/evolution.md) |",
        ])
    rows.extend([
        f"| Decisions (`D-XX`) & sign-offs | [{okf_rel}/decisions.md]({okf_rel}/decisions.md) |",
        f"| Setup, run, test & access handoff | [{okf_rel}/playbook.md]({okf_rel}/playbook.md) |",
    ])
    return rows


def _routing_block_for_tier(tier: str, okf_rel: str = "okf") -> str:
    """Return the canonical Markdown routing table for `AGENTS.md` (`core` vs `system`)."""
    return "\n".join([
        "| Need | Canonical Document |",
        "| --- | --- |",
        *_routing_rows_for_tier(tier, okf_rel),
    ])


def _merge_routing_block(existing: str, tier: str, okf_rel: str = "okf") -> str:
    """Append missing tier routing rows while preserving every user-authored row."""
    existing_lines = [ln for ln in existing.strip().splitlines() if ln.strip()]
    if not existing_lines or not any(ln.lstrip().startswith("|") for ln in existing_lines):
        return _routing_block_for_tier(tier, okf_rel)

    existing_targets = {
        PurePosixPath(t.lstrip("./")).as_posix()
        for _ln, t in extract_relative_link_targets(existing)
    }
    merged = list(existing_lines)
    for row in _routing_rows_for_tier(tier, okf_rel):
        row_targets = [
            PurePosixPath(t.lstrip("./")).as_posix()
            for _ln, t in extract_relative_link_targets(row)
        ]
        if row_targets and all(t in existing_targets for t in row_targets):
            continue
        merged.append(row)
        existing_targets.update(row_targets)
    return "\n".join(merged)


def _merge_traits_block(existing: str, trait_defs: list[dict[str, Any]], ctx: dict[str, str]) -> str:
    """Append missing trait guardrail bullets while preserving user-authored guardrails."""
    new_lines: list[str] = []
    for tdef in trait_defs:
        g = str(tdef.get("agents_guardrails", "")).strip()
        if g:
            for ln in render_template(g, ctx).splitlines():
                if ln.strip():
                    new_lines.append(ln.rstrip())

    existing_lines = [ln.rstrip() for ln in existing.strip().splitlines() if ln.strip()]
    if new_lines:
        existing_lines = [ln for ln in existing_lines if ln.strip() != _DEFAULT_GUARDRAIL_LINE]

    existing_stripped = {ln.strip() for ln in existing_lines}
    existing_blob = "\n".join(existing_lines)
    merged = list(existing_lines)

    for ln in new_lines:
        s = ln.strip()
        if s in existing_stripped:
            continue
        # Avoid duplicating a trait bullet if the user edited wording for that same (`<trait>`) tag
        m_tag = re.search(r"\(`([a-z0-9-]+)`\)", s)
        if m_tag and f"(`{m_tag.group(1)}`)" in existing_blob:
            continue
        merged.append(ln)
        existing_stripped.add(s)
        existing_blob += "\n" + s

    if not merged:
        return _DEFAULT_GUARDRAIL_LINE
    return "\n".join(merged)


def _merge_validation_block(existing: str, trait_defs: list[dict[str, Any]], ctx: dict[str, str]) -> str:
    """Append missing trait validation commands while preserving all user-authored commands."""
    new_cmds: list[str] = []
    for tdef in trait_defs:
        v = str(tdef.get("validation_commands", "")).strip()
        if v:
            for ln in render_template(v, ctx).splitlines():
                if ln.strip():
                    new_cmds.append(ln.rstrip())

    raw_lines = existing.strip().splitlines()
    # Locate fenced code block inside delimited section if present
    fence_start: int | None = None
    fence_end: int | None = None
    for idx, ln in enumerate(raw_lines):
        if ln.lstrip().startswith("```"):
            if fence_start is None:
                fence_start = idx
            else:
                fence_end = idx
                break

    if fence_start is not None and fence_end is not None:
        before = raw_lines[: fence_start + 1]
        inner = raw_lines[fence_start + 1 : fence_end]
        after = raw_lines[fence_end:]
        if new_cmds:
            inner = [ln for ln in inner if ln.strip() != _DEFAULT_VALIDATION_PLACEHOLDER]
        existing_set = {ln.strip() for ln in inner}
        for cmd in new_cmds:
            if cmd.strip() not in existing_set:
                inner.append(cmd)
                existing_set.add(cmd.strip())
        return "\n".join([*before, *inner, *after])

    # Unfenced validation lines
    kept = list(raw_lines)
    if new_cmds:
        kept = [ln for ln in kept if ln.strip() != _DEFAULT_VALIDATION_PLACEHOLDER]
    existing_set = {ln.strip() for ln in kept}
    for cmd in new_cmds:
        if cmd.strip() not in existing_set:
            kept.append(cmd)
            existing_set.add(cmd.strip())
    return "\n".join(kept)


def _update_agents_delimited_sections(
    repo_root: Path,
    *,
    tier: str,
    trait_defs: list[dict[str, Any]],
    ctx: dict[str, str],
    okf_rel: str = "okf",
    update_routing: bool = False,
    update_traits: bool = False,
    dry_run: bool = False,
) -> bool:
    """Non-destructively merge missing items into delimited `<!-- blueprint:*:start/end -->` blocks."""
    agents_path = repo_root / "AGENTS.md"
    if not agents_path.is_file():
        return False

    text = agents_path.read_text(encoding="utf-8")
    updated = text
    changed = False

    if update_routing:
        existing_routing = _extract_delimited_block(updated, "routing")
        if existing_routing is not None:
            merged_routing = _merge_routing_block(existing_routing, tier, okf_rel)
            updated, did = _replace_delimited_block(updated, "routing", merged_routing)
            changed = changed or did

    if update_traits:
        existing_traits = _extract_delimited_block(updated, "traits")
        if existing_traits is not None:
            merged_traits = _merge_traits_block(existing_traits, trait_defs, ctx)
            updated, did = _replace_delimited_block(updated, "traits", merged_traits)
            changed = changed or did

        existing_val = _extract_delimited_block(updated, "validation")
        if existing_val is not None:
            merged_val = _merge_validation_block(existing_val, trait_defs, ctx)
            updated, did = _replace_delimited_block(updated, "validation", merged_val)
            changed = changed or did

    if changed and not dry_run:
        agents_path.write_text(updated, encoding="utf-8")
    return changed


# ---------------------------------------------------------------------------
# Public API: init_repo, upgrade_repo, promote_repo, add_trait, manage_hooks, doctor_repo
# ---------------------------------------------------------------------------

def init_repo(
    repo_root: Path,
    *,
    tier: str | None = None,
    traits: list[str] | None = None,
    auto: bool = False,
    name: str | None = None,
    title: str | None = None,
    repo: str | None = None,
    viewer: bool | None = None,
    vendor_viewer: bool = False,
    force: bool = False,
    dry_run: bool = False,
    today: str | None = None,
) -> dict[str, Any]:
    """Scaffold an OKF v0.3 Boostao Blueprint structure into `repo_root`."""
    repo_root = Path(repo_root).resolve()

    if (repo_root / "okf" / "00_index.md").is_file() and not force:
        raise ValueError(
            "Found legacy OKF manifest `okf/00_index.md`. Refusing to create a parallel OKF tree. "
            "Migrate `okf/00_index.md` to OKF v0.3 `okf/index.md` (with `okf_version: \"0.3\"`), "
            "or re-run with `--force` to scaffold alongside it."
        )

    if not dry_run:
        repo_root.mkdir(parents=True, exist_ok=True)

    selected_traits: list[str] = list(traits or [])
    detected: dict[str, Any] | None = None
    warnings: list[str] = []

    if auto:
        from blueprint.harvest import detect_stack_and_recommendations

        detected = detect_stack_and_recommendations(repo_root)
        if tier is None:
            tier = str(detected.get("recommended_tier", "core"))
        rec_traits = [str(t) for t in (detected.get("recommended_traits") or [])]
        selected_traits = _dedupe_ordered(selected_traits + rec_traits)

    resolved_tier, tier_alias_note = resolve_tier(tier)
    if tier_alias_note:
        warnings.append(tier_alias_note)

    selected_traits = _dedupe_ordered(selected_traits)
    trait_defs = [load_trait(t) for t in selected_traits]

    project_name = name or repo_root.name or "project"
    project_title = title or _humanize_name(project_name)
    repo_slug = repo if repo is not None else _detect_repo_slug(repo_root)
    today_str = today or datetime.now(timezone.utc).date().isoformat()

    viewer_override: bool | None = viewer
    if viewer_override is None and (vendor_viewer or any(bool(t.get("viewer_enabled", False)) for t in trait_defs)):
        viewer_override = True

    # Detect R package subdirectories, pkgdown docs/, and subdir cran-comments.md
    r_pkg_dirs = _detect_r_pkg_dirs(repo_root) if "r-pkg" in selected_traits else []
    pkgdown_prune = _detect_pkgdown_doc_dirs(repo_root, r_pkg_dirs or ["."])
    extra_allowed_exact_md = [
        f"{rdir}/cran-comments.md"
        for rdir in r_pkg_dirs
        if rdir != "."
    ]

    ctx = _build_template_context(
        project_name=project_name,
        project_title=project_title,
        trait_defs=trait_defs,
        today=today_str,
    )

    created: list[str] = []
    updated: list[str] = []
    skipped: list[str] = []
    planned_texts: dict[str, str] = {}

    def _write_user_file(rel_posix: str, content: bytes, *, executable: bool = False) -> bool:
        dest = repo_root / rel_posix
        existed = dest.exists()
        if existed and not force:
            skipped.append(rel_posix)
            return False
        if not dry_run:
            _write_bytes(dest, content, executable=executable)
        (updated if existed else created).append(rel_posix)
        return True

    # 1. Truly sparse okf.toml (deltas only; omits `repo` if no git origin remote)
    toml_text = render_okf_toml(
        project_name=project_name,
        project_title=project_title,
        repo_slug=repo_slug,
        tier=resolved_tier,
        traits=selected_traits,
        trait_defs=trait_defs,
        extra_allowed_exact_md=extra_allowed_exact_md,
        extra_prune_dirs=pkgdown_prune,
        viewer_override=viewer_override,
    )
    _write_user_file("okf.toml", toml_text.encode("utf-8"))

    # 2. Tier template files (core base + additive system overlay)
    tier_files = _load_tier_template_files(resolved_tier)
    index_links_to_add: list[tuple[str, str, str]] = []
    for rel_posix, src_path in sorted(tier_files.items()):
        rendered = render_template(src_path.read_text(encoding="utf-8"), ctx)
        if rel_posix == "AGENTS.md":
            if resolved_tier == "system":
                rendered, _ = _replace_delimited_block(rendered, "routing", _routing_block_for_tier("system", "okf"))
            if ctx["TRAIT_VALIDATION"] == _DEFAULT_VALIDATION_PLACEHOLDER:
                val_blk = _extract_delimited_block(rendered, "validation")
                if val_blk is not None:
                    cleaned_val = "\n".join(
                        ln for ln in val_blk.splitlines() if ln.strip() != _DEFAULT_VALIDATION_PLACEHOLDER
                    )
                    rendered, _ = _replace_delimited_block(rendered, "validation", cleaned_val)
        planned_texts[rel_posix] = rendered
        wrote = _write_user_file(rel_posix, rendered.encode("utf-8"))
        if not wrote and rel_posix == "AGENTS.md":
            warnings.append(
                "Skipped existing AGENTS.md — merge the Blueprint routing block into your existing AGENTS.md manually."
            )
        if rel_posix.startswith("okf/") and rel_posix.endswith(".md") and rel_posix not in ("okf/index.md", "okf/AGENTS.md"):
            rel_from_okf = rel_posix[len("okf/") :]
            label = _extract_title_from_markdown(rendered, rel_from_okf)
            index_links_to_add.append((rel_from_okf, label, "System Architecture & History"))

    # 3. Core scaffold-once files (user-owned forever)
    core_dir = get_templates_dir() / "core"
    core_starters: list[tuple[Path, str, bool]] = [
        (core_dir / "CLAUDE.md", "CLAUDE.md", False),
        (core_dir / "copilot-instructions.md", ".github/copilot-instructions.md", True),
        (core_dir / "okf-hygiene.yml", ".github/workflows/okf-hygiene.yml", True),
        (core_dir / "skills" / "okf-curator" / "SKILL.md", ".agents/skills/okf-curator/SKILL.md", False),
    ]
    if resolved_tier == "system":
        core_starters.extend([
            (core_dir / "PULL_REQUEST_TEMPLATE.md", ".github/PULL_REQUEST_TEMPLATE.md", True),
            (core_dir / "agents.local.md.example", ".agents.local.md.example", True),
        ])

    for src_path, dest_rel, should_render in core_starters:
        if src_path.is_file():
            data = (
                render_template(src_path.read_text(encoding="utf-8"), ctx).encode("utf-8")
                if should_render
                else src_path.read_bytes()
            )
            wrote = _write_user_file(dest_rel, data)
            if not wrote and dest_rel == "CLAUDE.md":
                existing_claude = (repo_root / "CLAUDE.md").read_text(encoding="utf-8", errors="replace").strip()
                if existing_claude != "@AGENTS.md":
                    warnings.append(
                        "Skipped existing CLAUDE.md — merge its rules into AGENTS.md and point CLAUDE.md to '@AGENTS.md' to avoid competing agent rules."
                    )

    # 4. Header-stamped managed executable scripts ONLY (check-okf.py, optional viewer, trait plugins)
    managed_scripts = _collect_managed_scripts(
        trait_defs=trait_defs,
        include_viewer=vendor_viewer,
    )
    for rel_posix, (source_id, raw_bytes, is_exec) in sorted(managed_scripts.items()):
        stamped = stamp_managed_script(raw_bytes, source_id, __version__)
        _write_user_file(rel_posix, stamped, executable=is_exec)

    # 5. Trait extra_files
    for tdef in trait_defs:
        tdir: Path = tdef["_dir"]
        for extra in tdef.get("extra_files") or []:
            dest_rel = str(extra["dest"]).lstrip("/")
            if dest_rel in managed_scripts:
                continue
            src_path = _resolve_trait_extra_src(tdir, str(extra["src"]))
            rendered = render_template(src_path.read_text(encoding="utf-8"), ctx)
            _write_user_file(dest_rel, rendered.encode("utf-8"))

            is_okf_md = dest_rel.startswith("okf/") and dest_rel.endswith(".md")
            if extra.get("link_in_index") or (is_okf_md and dest_rel not in ("okf/index.md", "okf/AGENTS.md")):
                rel_from_okf = dest_rel[len("okf/") :] if dest_rel.startswith("okf/") else dest_rel
                label = str(extra.get("index_label") or _extract_title_from_markdown(rendered, rel_from_okf))
                section = str(extra.get("index_section") or "Trait Guides")
                index_links_to_add.append((rel_from_okf, label, section))

    # 6. Link trait & system OKF docs in okf/index.md (also accurate in --dry-run!)
    indexed = _ensure_okf_index_links(
        repo_root,
        "okf",
        index_links_to_add,
        dry_run=dry_run,
        index_text_override=planned_texts.get("okf/index.md"),
    )

    # 7. Append .gitignore lines safely (includes CLAUDE.local.md!)
    gitignore_lines = list(UNIVERSAL_GITIGNORE_LINES)
    for tdef in trait_defs:
        gitignore_lines.extend(str(ln) for ln in (tdef.get("gitignore_lines") or []))
    gitignore_added = _append_unique_lines(
        repo_root / ".gitignore",
        gitignore_lines,
        header="# Boostao Blueprint",
        dry_run=dry_run,
    )
    if gitignore_added:
        updated.append(".gitignore")

    # 8. Append .gitattributes linguist-vendored + eol=lf rules safely
    gitattributes_added = _append_unique_lines(
        repo_root / ".gitattributes",
        list(GITATTRIBUTES_LINES),
        header=None,
        dry_run=dry_run,
    )
    if gitattributes_added:
        updated.append(".gitattributes")

    # 9. Append .Rbuildignore next to EVERY detected DESCRIPTION directory when r-pkg active
    rbuildignore_lines: list[str] = []
    for tdef in trait_defs:
        rbuildignore_lines.extend(str(ln) for ln in (tdef.get("rbuildignore_lines") or []))
    rbuildignore_added: list[str] = []
    rbuildignore_paths: list[str] = []
    if rbuildignore_lines:
        target_r_dirs = r_pkg_dirs or _detect_r_pkg_dirs(repo_root)
        for rdir in target_r_dirs:
            rbi_path = repo_root / ".Rbuildignore" if rdir == "." else repo_root / rdir / ".Rbuildignore"
            rbi_rel = ".Rbuildignore" if rdir == "." else f"{rdir}/.Rbuildignore"
            added_here = _append_unique_lines(rbi_path, rbuildignore_lines, header=None, dry_run=dry_run)
            if added_here:
                rbuildignore_added = _dedupe_ordered(rbuildignore_added + added_here)
                rbuildignore_paths.append(rbi_rel)
                updated.append(rbi_rel)

    # 10. README.md (never overwrite existing)
    readme_status = _handle_readme(
        repo_root,
        client_section=ctx["CLIENT_README_SECTION"],
        dry_run=dry_run,
        context=ctx,
    )
    if readme_status == "created":
        created.append("README.md")
    elif readme_status == "appended":
        updated.append("README.md")
    else:
        skipped.append("README.md")

    return {
        "repo_root": str(repo_root),
        "tier": resolved_tier,
        "traits": selected_traits,
        "vendor_viewer": vendor_viewer,
        "viewer_enabled": bool(viewer_override),
        "auto_detected": detected,
        "created": _dedupe_ordered(created),
        "updated": _dedupe_ordered(updated),
        "skipped": _dedupe_ordered(skipped),
        "indexed": indexed,
        "warnings": warnings,
        "gitignore_added": gitignore_added,
        "gitattributes_added": gitattributes_added,
        "rbuildignore_added": rbuildignore_added,
        "rbuildignore_paths": rbuildignore_paths,
        "readme_status": readme_status,
        "managed_scripts": sorted(managed_scripts.keys()),
        "dry_run": dry_run,
    }


def upgrade_repo(
    repo_root: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Safely upgrade Blueprint-managed executable scripts using CRLF-safe `# blueprint:managed` SHA-256 headers."""
    repo_root = Path(repo_root).resolve()
    okf_toml_path = repo_root / "okf.toml"
    if not okf_toml_path.is_file():
        raise FileNotFoundError(
            f"Missing {okf_toml_path}. Run `blueprint init` before upgrading."
        )

    cfg = load_config(repo_root)
    proj = cfg.get("project", {})
    tier, _alias = resolve_tier(str(proj.get("tier", "core")))
    traits = [str(t) for t in (proj.get("traits") or [])]
    trait_defs = [load_trait(t) for t in traits]

    include_viewer = (repo_root / "scripts" / "build-okf-viewer.py").is_file()
    managed_scripts = _collect_managed_scripts(
        trait_defs=trait_defs,
        include_viewer=include_viewer,
    )

    scripts_dir = repo_root / "scripts"
    if scripts_dir.is_dir():
        for py_path in sorted(scripts_dir.rglob("*.py")):
            rel_posix = py_path.relative_to(repo_root).as_posix()
            if rel_posix in managed_scripts:
                continue
            meta, _body = parse_managed_script(py_path.read_bytes())
            if meta is not None:
                src_path = _resolve_managed_source_path(meta["source"])
                if src_path is not None:
                    is_exec = rel_posix in ("scripts/check-okf.py", "scripts/build-okf-viewer.py")
                    managed_scripts[rel_posix] = (meta["source"], src_path.read_bytes(), is_exec)

    created: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    conflicts: list[dict[str, str]] = []

    for rel_posix, (source_id, new_raw, is_exec) in sorted(managed_scripts.items()):
        dest = repo_root / rel_posix
        new_stamped = stamp_managed_script(new_raw, source_id, __version__)
        sidecar_rel = f"{rel_posix}.blueprint.new"
        sidecar_path = repo_root / sidecar_rel

        if not dest.is_file():
            if not dry_run:
                _write_bytes(dest, new_stamped, executable=is_exec)
                if sidecar_path.is_file():
                    sidecar_path.unlink()
            created.append(rel_posix)
            continue

        disk_bytes = dest.read_bytes()
        if _normalize_lf(disk_bytes) == _normalize_lf(new_stamped):
            if not dry_run and is_exec:
                mode = dest.stat().st_mode
                dest.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            if not dry_run and sidecar_path.is_file():
                sidecar_path.unlink()
            unchanged.append(rel_posix)
            continue

        meta, body_bytes = parse_managed_script(disk_bytes)
        body_sha = _sha256_bytes(body_bytes)
        is_unmodified = (
            (meta is not None and body_sha == meta["sha256"])
            or (_normalize_lf(disk_bytes) == _normalize_lf(new_raw))
        )

        if force or is_unmodified:
            if not dry_run:
                _write_bytes(dest, new_stamped, executable=is_exec)
                if sidecar_path.is_file():
                    sidecar_path.unlink()
            updated.append(rel_posix)
        else:
            if not dry_run:
                _write_bytes(sidecar_path, new_stamped, executable=is_exec)
            conflicts.append({"path": rel_posix, "sidecar": sidecar_rel})

    # Only bump [blueprint].version in okf.toml when no managed scripts conflicted!
    if not dry_run and not conflicts:
        toml_text = okf_toml_path.read_text(encoding="utf-8")
        new_toml_text = _toml_set_key(toml_text, "blueprint", "version", __version__)
        if new_toml_text != toml_text:
            okf_toml_path.write_text(new_toml_text, encoding="utf-8")

    return {
        "repo_root": str(repo_root),
        "blueprint_version": __version__,
        "tier": tier,
        "traits": traits,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "conflicts": conflicts,
        "dry_run": dry_run,
    }


def promote_repo(
    repo_root: Path,
    target_tier: str,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Non-destructively promote a Blueprint repository (`core -> system`) with zero duplicate paths."""
    repo_root = Path(repo_root).resolve()
    resolved_target, alias_note = resolve_tier(target_tier)

    okf_toml_path = repo_root / "okf.toml"
    if not okf_toml_path.is_file():
        raise FileNotFoundError(f"Missing {okf_toml_path}. Run `blueprint init` before promoting.")

    cfg = load_config(repo_root)
    proj = cfg.get("project", {})
    raw_current = str(proj.get("tier", "core"))
    current_tier, _ = resolve_tier(raw_current) if raw_current in (*VALID_TIERS, *TIER_ALIASES) else ("core", None)

    if TIER_ORDER[resolved_target] < TIER_ORDER[current_tier]:
        raise ValueError(
            f"Cannot demote tier from {current_tier!r} to {resolved_target!r}. Promotion is strictly non-destructive."
        )

    traits = [str(t) for t in (proj.get("traits") or [])]
    trait_defs = [load_trait(t) for t in traits]
    project_name = str(proj.get("name") or repo_root.name)
    project_title = str(proj.get("title") or _humanize_name(project_name))
    today_str = datetime.now(timezone.utc).date().isoformat()
    okf_rel = str(cfg.get("paths", {}).get("okf_dir", "okf")).strip("/")

    ctx = _build_template_context(
        project_name=project_name,
        project_title=project_title,
        trait_defs=trait_defs,
        today=today_str,
    )

    tier_files = _load_tier_template_files(resolved_target)
    created: list[str] = []
    updated: list[str] = []
    preserved: list[str] = []
    links_to_add: list[tuple[str, str, str]] = []

    for rel_posix, src_path in sorted(tier_files.items()):
        if rel_posix.startswith("okf/") and okf_rel != "okf":
            dest_rel = f"{okf_rel}/{rel_posix[len('okf/'):]}"
        else:
            dest_rel = rel_posix

        dest_path = repo_root / dest_rel
        if dest_path.exists():
            preserved.append(dest_rel)
            continue

        rendered = render_template(src_path.read_text(encoding="utf-8"), ctx)
        if not dry_run:
            _write_bytes(dest_path, rendered.encode("utf-8"))
        created.append(dest_rel)

        if dest_rel.startswith(f"{okf_rel}/") and dest_rel.endswith(".md"):
            rel_from_okf = dest_rel[len(f"{okf_rel}/") :]
            if rel_from_okf not in ("index.md", "AGENTS.md"):
                label = _extract_title_from_markdown(rendered, rel_from_okf)
                section = "System Architecture & History" if resolved_target == "system" else "Knowledge Base"
                links_to_add.append((rel_from_okf, label, section))

    if resolved_target == "system":
        core_dir = get_templates_dir() / "core"
        for src_path, dest_rel in (
            (core_dir / "PULL_REQUEST_TEMPLATE.md", ".github/PULL_REQUEST_TEMPLATE.md"),
            (core_dir / "agents.local.md.example", ".agents.local.md.example"),
        ):
            if src_path.is_file():
                dest_path = repo_root / dest_rel
                if dest_path.exists():
                    preserved.append(dest_rel)
                else:
                    rendered = render_template(src_path.read_text(encoding="utf-8"), ctx)
                    if not dry_run:
                        _write_bytes(dest_path, rendered.encode("utf-8"))
                    created.append(dest_rel)

    indexed = _ensure_okf_index_links(repo_root, okf_rel, links_to_add, dry_run=dry_run)

    # Non-destructively append missing system routing rows into AGENTS.md
    if _update_agents_delimited_sections(
        repo_root,
        tier=resolved_target,
        trait_defs=trait_defs,
        ctx=ctx,
        okf_rel=okf_rel,
        update_routing=True,
        update_traits=False,
        dry_run=dry_run,
    ):
        updated.append("AGENTS.md")

    if not dry_run:
        toml_text = okf_toml_path.read_text(encoding="utf-8")
        new_toml_text = _toml_set_key(toml_text, "project", "tier", resolved_target)
        if new_toml_text != toml_text:
            okf_toml_path.write_text(new_toml_text, encoding="utf-8")
            updated.append("okf.toml")

    warnings = [alias_note] if alias_note else []
    return {
        "repo_root": str(repo_root),
        "previous_tier": current_tier,
        "tier": resolved_target,
        "created": _dedupe_ordered(created),
        "updated": _dedupe_ordered(updated),
        "preserved": _dedupe_ordered(preserved),
        "indexed": indexed,
        "warnings": warnings,
        "dry_run": dry_run,
    }


def add_trait(
    repo_root: Path,
    trait_name: str,
    *,
    vendor_viewer: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Layer an additional capability trait onto an existing Blueprint repository."""
    repo_root = Path(repo_root).resolve()
    tdef = load_trait(trait_name)

    okf_toml_path = repo_root / "okf.toml"
    if not okf_toml_path.is_file():
        raise FileNotFoundError(f"Missing {okf_toml_path}. Run `blueprint init` before adding a trait.")

    raw_toml = tomllib.loads(okf_toml_path.read_text(encoding="utf-8"))
    cfg = load_config(repo_root)
    proj = cfg.get("project", {})
    tier, _ = resolve_tier(str(proj.get("tier", "core")))
    existing_traits = [str(t) for t in (proj.get("traits") or [])]
    already_present = trait_name in existing_traits
    updated_traits = _dedupe_ordered(existing_traits + [trait_name])

    all_trait_defs = [load_trait(t) for t in updated_traits]
    project_name = str(proj.get("name") or repo_root.name)
    project_title = str(proj.get("title") or _humanize_name(project_name))
    today_str = datetime.now(timezone.utc).date().isoformat()
    okf_rel = str(cfg.get("paths", {}).get("okf_dir", "okf")).strip("/")

    prev_viewer = bool(raw_toml.get("viewer", {}).get("enabled", False))
    enable_viewer = prev_viewer or bool(tdef.get("viewer_enabled", False)) or vendor_viewer

    ctx = _build_template_context(
        project_name=project_name,
        project_title=project_title,
        trait_defs=all_trait_defs,
        today=today_str,
    )

    created: list[str] = []
    updated: list[str] = []
    skipped: list[str] = []

    # 1. Trait plugins (header-stamped managed executable scripts)
    tdir: Path = tdef["_dir"]
    for plugin in tdef.get("plugins") or []:
        src_rel = str(plugin["src"])
        src = tdir / src_rel
        dest_rel = str(plugin["dest"]).lstrip("/")
        dest = repo_root / dest_rel
        source_id = f"traits/{trait_name}/{src_rel}"
        stamped = stamp_managed_script(src.read_bytes(), source_id, __version__)
        existed = dest.exists()
        if existed and not force:
            skipped.append(dest_rel)
        else:
            if not dry_run:
                _write_bytes(dest, stamped)
            (updated if existed else created).append(dest_rel)

    # 2. Opt-in vendored viewer script
    if vendor_viewer:
        viewer_src = get_package_dir() / "viewer.py"
        if viewer_src.is_file():
            dest_rel = "scripts/build-okf-viewer.py"
            dest = repo_root / dest_rel
            stamped = stamp_managed_script(viewer_src.read_bytes(), "viewer.py", __version__)
            existed = dest.exists()
            if not existed or force:
                if not dry_run:
                    _write_bytes(dest, stamped, executable=True)
                (updated if existed else created).append(dest_rel)

    # 3. Trait extra_files
    index_links_to_add: list[tuple[str, str, str]] = []
    for extra in tdef.get("extra_files") or []:
        dest_rel = str(extra["dest"]).lstrip("/")
        if dest_rel.startswith("okf/") and okf_rel != "okf":
            dest_rel = f"{okf_rel}/{dest_rel[len('okf/'):]}"
        src_path = _resolve_trait_extra_src(tdir, str(extra["src"]))
        rendered = render_template(src_path.read_text(encoding="utf-8"), ctx)
        dest = repo_root / dest_rel
        existed = dest.exists()
        if existed and not force:
            skipped.append(dest_rel)
        else:
            if not dry_run:
                _write_bytes(dest, rendered.encode("utf-8"))
            (updated if existed else created).append(dest_rel)

        is_okf_md = dest_rel.startswith(f"{okf_rel}/") and dest_rel.endswith(".md")
        if extra.get("link_in_index") or (is_okf_md and dest_rel not in (f"{okf_rel}/index.md", f"{okf_rel}/AGENTS.md")):
            rel_from_okf = dest_rel[len(f"{okf_rel}/") :] if dest_rel.startswith(f"{okf_rel}/") else dest_rel
            default_label = _extract_title_from_markdown(rendered, rel_from_okf)
            label = str(extra.get("index_label") or default_label)
            section = str(extra.get("index_section") or "Trait Guides")
            index_links_to_add.append((rel_from_okf, label, section))

    # 4. Link new OKF files into okf/index.md
    indexed = _ensure_okf_index_links(repo_root, okf_rel, index_links_to_add, dry_run=dry_run)

    # 5. Non-destructively append new trait guardrails & validation commands into AGENTS.md
    if _update_agents_delimited_sections(
        repo_root,
        tier=tier,
        trait_defs=all_trait_defs,
        ctx=ctx,
        okf_rel=okf_rel,
        update_routing=False,
        update_traits=True,
        dry_run=dry_run,
    ):
        updated.append("AGENTS.md")

    # 6. Append .gitignore / .Rbuildignore lines safely
    gi_lines = [str(ln) for ln in (tdef.get("gitignore_lines") or [])]
    if enable_viewer:
        gi_lines.append("site/okf/")
    gitignore_added = _append_unique_lines(
        repo_root / ".gitignore",
        gi_lines,
        header="# Boostao Blueprint",
        dry_run=dry_run,
    )
    if gitignore_added:
        updated.append(".gitignore")

    rbi_lines = [str(ln) for ln in (tdef.get("rbuildignore_lines") or [])]
    rbuildignore_added: list[str] = []
    rbuildignore_paths: list[str] = []
    r_pkg_dirs = _detect_r_pkg_dirs(repo_root) if (trait_name == "r-pkg" or rbi_lines) else []
    if rbi_lines:
        for rdir in r_pkg_dirs or ["."]:
            rbi_path = repo_root / ".Rbuildignore" if rdir == "." else repo_root / rdir / ".Rbuildignore"
            rbi_rel = ".Rbuildignore" if rdir == "." else f"{rdir}/.Rbuildignore"
            added_here = _append_unique_lines(rbi_path, rbi_lines, header=None, dry_run=dry_run)
            if added_here:
                rbuildignore_added = _dedupe_ordered(rbuildignore_added + added_here)
                rbuildignore_paths.append(rbi_rel)
                updated.append(rbi_rel)

    # 7. Client README onboarding snippet if this trait provides one
    snippet_name = str(tdef.get("readme_snippet", "client_readme_snippet.md"))
    if (tdir / snippet_name).is_file():
        snippet_rendered = render_template((tdir / snippet_name).read_text(encoding="utf-8").strip(), ctx)
        rstatus = _handle_readme(
            repo_root,
            client_section=snippet_rendered,
            dry_run=dry_run,
            context=ctx,
        )
        if rstatus == "created":
            created.append("README.md")
        elif rstatus == "appended":
            updated.append("README.md")

    # 8. Surgically update sparse okf.toml with ONLY non-default deltas!
    pkgdown_prune = _detect_pkgdown_doc_dirs(repo_root, r_pkg_dirs or ["."]) if trait_name == "r-pkg" else []
    subdir_cran = [f"{rdir}/cran-comments.md" for rdir in r_pkg_dirs if rdir != "."] if trait_name == "r-pkg" else []

    if not dry_run:
        toml_text = okf_toml_path.read_text(encoding="utf-8")
        new_toml = _toml_set_key(toml_text, "project", "traits", updated_traits)
        raw_paths = raw_toml.get("paths") if isinstance(raw_toml.get("paths"), dict) else {}

        for pkey, candidate_items in (
            ("allowed_exact_md", [str(x) for x in (tdef.get("allowed_exact_md") or [])] + subdir_cran),
            ("prune_dirs", [str(x) for x in (tdef.get("prune_dirs") or [])] + pkgdown_prune),
            ("allowed_md_dirs", [str(x) for x in (tdef.get("allowed_md_dirs") or [])]),
        ):
            if not candidate_items:
                continue
            default_set = set(DEFAULT_CONFIG["paths"].get(pkey, []))
            cur_raw = [str(x) for x in (raw_paths.get(pkey) or [])]
            novel = [x for x in _dedupe_ordered(candidate_items) if x not in default_set and x not in cur_raw]
            if novel:
                new_toml = _toml_set_key(new_toml, "paths", pkey, _dedupe_ordered(cur_raw + novel))

        for hkey, hval in (tdef.get("hygiene_overrides") or {}).items():
            if DEFAULT_CONFIG["hygiene"].get(hkey) != hval:
                new_toml = _toml_set_key(new_toml, "hygiene", str(hkey), hval)

        if enable_viewer and not prev_viewer:
            new_toml = _toml_set_key(new_toml, "viewer", "enabled", True)

        if new_toml != toml_text:
            okf_toml_path.write_text(new_toml, encoding="utf-8")
            updated.append("okf.toml")

    return {
        "repo_root": str(repo_root),
        "trait": trait_name,
        "already_present": already_present,
        "traits": updated_traits,
        "created": _dedupe_ordered(created),
        "updated": _dedupe_ordered(updated),
        "skipped": _dedupe_ordered(skipped),
        "indexed": indexed,
        "gitignore_added": gitignore_added,
        "rbuildignore_added": rbuildignore_added,
        "rbuildignore_paths": rbuildignore_paths,
        "dry_run": dry_run,
    }


# ---------------------------------------------------------------------------
# Pre-commit hook management (worktree-safe & core.hooksPath-aware)
# ---------------------------------------------------------------------------

def _resolve_git_common_dir(repo_root: Path) -> Path | None:
    """Resolve the shared git common dir (works for both standard repos and git worktrees)."""
    dot_git = repo_root / ".git"
    if not dot_git.exists():
        return None

    git_bin = shutil.which("git")
    if git_bin:
        try:
            proc = subprocess.run(
                [git_bin, "-C", str(repo_root), "rev-parse", "--git-common-dir"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = Path(proc.stdout.strip())
                resolved = raw if raw.is_absolute() else (repo_root / raw).resolve()
                if resolved.is_dir():
                    return resolved
        except (OSError, subprocess.SubprocessError):
            pass

    if dot_git.is_dir():
        return dot_git
    if dot_git.is_file():
        text = dot_git.read_text(encoding="utf-8", errors="replace").strip()
        if text.startswith("gitdir:"):
            target = (repo_root / text[len("gitdir:") :].strip()).resolve()
            commondir_file = target / "commondir"
            if commondir_file.is_file():
                cd = commondir_file.read_text(encoding="utf-8", errors="replace").strip()
                common = (target / cd).resolve()
                if common.is_dir():
                    return common
            if target.is_dir():
                return target
    return None


def _resolve_hooks_dir(repo_root: Path) -> tuple[Path | None, str | None]:
    """Return `(hooks_dir, custom_hooks_path_config)` respecting `core.hooksPath` and worktrees."""
    git_common = _resolve_git_common_dir(repo_root)
    if git_common is None:
        return None, None

    git_bin = shutil.which("git")
    if git_bin:
        try:
            proc = subprocess.run(
                [git_bin, "-C", str(repo_root), "config", "--get", "core.hooksPath"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw_hp = proc.stdout.strip()
                hp_path = Path(raw_hp)
                if hp_path.is_absolute():
                    return hp_path.resolve(), raw_hp
                # Git resolves relative core.hooksPath from the repository top-level directory
                top = subprocess.run(
                    [git_bin, "-C", str(repo_root), "rev-parse", "--show-toplevel"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                base = Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else repo_root
                return (base / hp_path).resolve(), raw_hp
        except (OSError, subprocess.SubprocessError):
            pass

    return git_common / "hooks", None


def _is_posix_shell_script(text: str) -> bool:
    if "\x00" in text:
        return False
    stripped = text.lstrip()
    if not stripped:
        return True
    first_line = stripped.splitlines()[0].strip()
    if not first_line.startswith("#!"):
        return True
    parts = first_line[2:].strip().split()
    if not parts:
        return False
    interp = Path(parts[0]).name
    if interp == "env":
        for tok in parts[1:]:
            if not tok.startswith("-"):
                return Path(tok).name in POSIX_SHELL_NAMES
        return False
    return interp in POSIX_SHELL_NAMES


def _hook_block() -> str:
    return (
        f"{HOOK_MARKER}\n"
        'if [ -f "scripts/check-okf.py" ]; then\n'
        "  python3 scripts/check-okf.py || exit 1\n"
        "fi\n"
        f"{HOOK_END_MARKER}\n"
    )


def _strip_hook_block(text: str) -> str:
    pattern = re.compile(
        rf"\n?{re.escape(HOOK_MARKER)}\n.*?{re.escape(HOOK_END_MARKER)}\n?",
        re.DOTALL,
    )
    cleaned, count = pattern.subn("\n", text)
    if count == 0 and HOOK_MARKER in text:
        out_lines: list[str] = []
        skip = False
        for ln in text.splitlines(keepends=True):
            if ln.strip() == HOOK_MARKER:
                skip = True
                continue
            if skip and ln.strip() in ("fi", HOOK_END_MARKER):
                skip = False
                continue
            if not skip:
                out_lines.append(ln)
        cleaned = "".join(out_lines)
    return cleaned


def _has_meaningful_shell_content(text: str) -> bool:
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("#!") or s == "set -e":
            continue
        return True
    return False


def manage_hooks(repo_root: Path, action: str) -> dict[str, Any]:
    """Install, remove, or inspect the opt-in Blueprint pre-commit hook (worktree & `core.hooksPath`-safe)."""
    if action not in ("install", "remove", "status"):
        raise ValueError(f"Invalid hooks action {action!r}. Expected: install, remove, status")

    repo_root = Path(repo_root).resolve()
    hooks_dir, hooks_path_cfg = _resolve_hooks_dir(repo_root)
    if hooks_dir is None:
        return {
            "ok": action == "status",
            "git_repo": False,
            "installed": False,
            "hook_path": None,
            "hooks_path_config": None,
            "status": "not-a-git-repo",
            "message": f"Not a git repository (no .git found in {repo_root}).",
        }

    hook_path = hooks_dir / "pre-commit"
    hp_note = f" (via core.hooksPath={hooks_path_cfg})" if hooks_path_cfg else ""

    if action == "status":
        if not hook_path.is_file():
            return {
                "ok": True,
                "git_repo": True,
                "installed": False,
                "has_custom_hook": False,
                "hook_path": str(hook_path),
                "hooks_path_config": hooks_path_cfg,
                "status": "not-installed",
                "message": f"Pre-commit hook is not installed{hp_note}.",
            }
        try:
            content = hook_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {
                "ok": True,
                "git_repo": True,
                "installed": False,
                "has_custom_hook": True,
                "hook_path": str(hook_path),
                "hooks_path_config": hooks_path_cfg,
                "status": "custom-binary",
                "message": f"Custom non-text pre-commit hook present{hp_note}; Blueprint hook not installed.",
            }
        has_marker = HOOK_MARKER in content
        remaining = _strip_hook_block(content) if has_marker else content
        has_custom = _has_meaningful_shell_content(remaining)
        return {
            "ok": True,
            "git_repo": True,
            "installed": has_marker,
            "has_custom_hook": has_custom,
            "hook_path": str(hook_path),
            "hooks_path_config": hooks_path_cfg,
            "status": "installed" if has_marker else "custom-only",
            "message": (
                f"Blueprint pre-commit hook is installed{hp_note}."
                if has_marker
                else f"Custom pre-commit hook exists{hp_note} without Blueprint check."
            ),
        }

    if action == "install":
        hook_path.parent.mkdir(parents=True, exist_ok=True)
        if not hook_path.is_file():
            content = "#!/bin/sh\nset -e\n\n" + _hook_block()
            _write_bytes(hook_path, content.encode("utf-8"), executable=True)
            return {
                "ok": True,
                "git_repo": True,
                "installed": True,
                "hook_path": str(hook_path),
                "hooks_path_config": hooks_path_cfg,
                "status": "installed",
                "message": f"Installed Blueprint pre-commit hook at {hook_path}{hp_note}.",
            }

        try:
            existing = hook_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {
                "ok": False,
                "git_repo": True,
                "installed": False,
                "hook_path": str(hook_path),
                "hooks_path_config": hooks_path_cfg,
                "status": "refused-non-shell",
                "message": (
                    f"Existing pre-commit hook at {hook_path} is binary/non-shell; "
                    "refusing to modify it. Invoke `python3 scripts/check-okf.py` manually."
                ),
            }

        if not _is_posix_shell_script(existing):
            return {
                "ok": False,
                "git_repo": True,
                "installed": False,
                "hook_path": str(hook_path),
                "hooks_path_config": hooks_path_cfg,
                "status": "refused-non-shell",
                "message": (
                    f"Existing pre-commit hook at {hook_path} is not a POSIX shell script; "
                    "refusing to modify it. Invoke `python3 scripts/check-okf.py` manually."
                ),
            }

        if HOOK_MARKER in existing:
            mode = hook_path.stat().st_mode
            hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            return {
                "ok": True,
                "git_repo": True,
                "installed": True,
                "hook_path": str(hook_path),
                "hooks_path_config": hooks_path_cfg,
                "status": "already-installed",
                "message": f"Blueprint pre-commit hook is already installed at {hook_path}{hp_note}.",
            }

        sep = "\n" if existing.endswith("\n") else "\n\n"
        combined = existing + sep + _hook_block()
        _write_bytes(hook_path, combined.encode("utf-8"), executable=True)
        return {
            "ok": True,
            "git_repo": True,
            "installed": True,
            "hook_path": str(hook_path),
            "hooks_path_config": hooks_path_cfg,
            "status": "appended",
            "message": f"Appended Blueprint pre-commit hook block to existing {hook_path}{hp_note}.",
        }

    # action == "remove"
    if not hook_path.is_file():
        return {
            "ok": True,
            "git_repo": True,
            "installed": False,
            "hook_path": str(hook_path),
            "hooks_path_config": hooks_path_cfg,
            "status": "not-installed",
            "message": f"No pre-commit hook present{hp_note}.",
        }

    try:
        existing = hook_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {
            "ok": True,
            "git_repo": True,
            "installed": False,
            "hook_path": str(hook_path),
            "hooks_path_config": hooks_path_cfg,
            "status": "not-installed",
            "message": "Custom non-text pre-commit hook left untouched.",
        }

    if HOOK_MARKER not in existing:
        return {
            "ok": True,
            "git_repo": True,
            "installed": False,
            "hook_path": str(hook_path),
            "hooks_path_config": hooks_path_cfg,
            "status": "not-installed",
            "message": "Blueprint pre-commit hook block not found; existing hook left untouched.",
        }

    remaining = _strip_hook_block(existing)
    if not _has_meaningful_shell_content(remaining):
        hook_path.unlink()
        return {
            "ok": True,
            "git_repo": True,
            "installed": False,
            "hook_path": str(hook_path),
            "hooks_path_config": hooks_path_cfg,
            "status": "removed",
            "message": f"Removed Blueprint pre-commit hook at {hook_path}{hp_note}.",
        }

    cleaned = remaining.rstrip("\n") + "\n"
    mode = hook_path.stat().st_mode
    hook_path.write_text(cleaned, encoding="utf-8")
    hook_path.chmod(mode)
    return {
        "ok": True,
        "git_repo": True,
        "installed": False,
        "hook_path": str(hook_path),
        "hooks_path_config": hooks_path_cfg,
        "status": "removed-block",
        "message": f"Removed Blueprint block from {hook_path}{hp_note}; preserved existing custom hook.",
    }


# ---------------------------------------------------------------------------
# Diagnostics: doctor_repo
# ---------------------------------------------------------------------------

def doctor_repo(repo_root: Path) -> dict[str, Any]:
    """Run diagnostics on Python, git, gh, okf.toml, header-stamped scripts, hooks, and OKF hygiene."""
    repo_root = Path(repo_root).resolve()

    # 1. Python
    py_info = {
        "version": platform.python_version(),
        "executable": sys.executable,
        "ok": sys.version_info >= (3, 11),
    }

    # 2. Git status (with unborn-branch symbolic-ref fallback!)
    git_bin = shutil.which("git")
    git_info: dict[str, Any] = {
        "available": bool(git_bin),
        "is_repo": False,
        "branch": None,
        "dirty_files": 0,
    }
    if git_bin and _resolve_git_common_dir(repo_root) is not None:
        git_info["is_repo"] = True
        try:
            br = subprocess.run(
                [git_bin, "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if br.returncode == 0 and br.stdout.strip():
                git_info["branch"] = br.stdout.strip()
            else:
                sym = subprocess.run(
                    [git_bin, "-C", str(repo_root), "symbolic-ref", "--short", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if sym.returncode == 0 and sym.stdout.strip():
                    git_info["branch"] = sym.stdout.strip()
            st = subprocess.run(
                [git_bin, "-C", str(repo_root), "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if st.returncode == 0:
                git_info["dirty_files"] = len([ln for ln in st.stdout.splitlines() if ln.strip()])
        except (OSError, subprocess.SubprocessError):
            pass

    # 3. GitHub CLI availability & auth
    gh_bin = shutil.which("gh")
    gh_info: dict[str, Any] = {
        "available": bool(gh_bin),
        "authenticated": False,
        "detail": "gh CLI not installed",
    }
    if gh_bin:
        try:
            auth = subprocess.run(
                [gh_bin, "auth", "status"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            gh_info["authenticated"] = auth.returncode == 0
            combined = (auth.stdout + "\n" + auth.stderr).strip()
            first_line = combined.splitlines()[0] if combined else (
                "authenticated" if auth.returncode == 0 else "not authenticated"
            )
            gh_info["detail"] = first_line
        except (OSError, subprocess.SubprocessError) as exc:
            gh_info["detail"] = f"gh check failed: {exc}"

    # 4. okf.toml validity
    okf_toml_path = repo_root / "okf.toml"
    toml_info: dict[str, Any] = {
        "exists": okf_toml_path.is_file(),
        "valid": False,
        "error": None,
        "blueprint_version": None,
        "tier": None,
        "traits": [],
        "viewer_enabled": False,
    }
    raw_toml: dict[str, Any] = {}
    if okf_toml_path.is_file():
        try:
            raw_toml = tomllib.loads(okf_toml_path.read_text(encoding="utf-8"))
            toml_info["valid"] = True
            toml_info["blueprint_version"] = raw_toml.get("blueprint", {}).get("version")
            proj = raw_toml.get("project", {})
            toml_info["tier"] = proj.get("tier")
            toml_info["traits"] = list(proj.get("traits") or [])
            toml_info["viewer_enabled"] = bool(raw_toml.get("viewer", {}).get("enabled", False))
        except Exception as exc:
            toml_info["error"] = str(exc)
    else:
        toml_info["error"] = "okf.toml not found"

    # 5. Header-stamped managed executable scripts inspection (CRLF-safe)
    scripts_info: dict[str, Any] = {
        "clean": [],
        "outdated": [],
        "modified": [],
        "unmanaged": [],
        "missing": [],
        "sidecars": [],
    }
    expected_scripts: dict[str, tuple[str, bytes, bool]] = {}
    if toml_info["valid"]:
        try:
            t_defs = [load_trait(str(t)) for t in toml_info["traits"]]
            include_viewer = (repo_root / "scripts" / "build-okf-viewer.py").is_file()
            expected_scripts = _collect_managed_scripts(
                trait_defs=t_defs,
                include_viewer=include_viewer,
            )
        except Exception:
            expected_scripts = {}

    seen_rel: set[str] = set()
    for rel_posix, (_src_id, exp_raw, _is_exec) in sorted(expected_scripts.items()):
        seen_rel.add(rel_posix)
        fpath = repo_root / rel_posix
        sidecar = repo_root / f"{rel_posix}.blueprint.new"
        if sidecar.is_file():
            scripts_info["sidecars"].append(f"{rel_posix}.blueprint.new")
        if not fpath.is_file():
            scripts_info["missing"].append(rel_posix)
            continue
        disk_bytes = fpath.read_bytes()
        meta, body_bytes = parse_managed_script(disk_bytes)
        body_sha = _sha256_bytes(body_bytes)
        exp_sha = _sha256_bytes(exp_raw)
        if meta is None:
            if _normalize_lf(disk_bytes) == _normalize_lf(exp_raw):
                scripts_info["outdated"].append(rel_posix)
            else:
                scripts_info["modified"].append(rel_posix)
        elif body_sha != meta["sha256"]:
            scripts_info["modified"].append(rel_posix)
        elif body_sha != exp_sha or meta["version"] != __version__:
            scripts_info["outdated"].append(rel_posix)
        else:
            scripts_info["clean"].append(rel_posix)

    scripts_dir = repo_root / "scripts"
    if scripts_dir.is_dir():
        for py_path in sorted(scripts_dir.rglob("*.py")):
            rel_posix = py_path.relative_to(repo_root).as_posix()
            if rel_posix in seen_rel:
                continue
            sidecar = repo_root / f"{rel_posix}.blueprint.new"
            if sidecar.is_file():
                scripts_info["sidecars"].append(f"{rel_posix}.blueprint.new")
            meta, body_bytes = parse_managed_script(py_path.read_bytes())
            if meta is None:
                scripts_info["unmanaged"].append(rel_posix)
            else:
                body_sha = _sha256_bytes(body_bytes)
                src_path = _resolve_managed_source_path(meta["source"])
                exp_sha = _sha256_bytes(src_path.read_bytes()) if src_path else None
                if body_sha != meta["sha256"]:
                    scripts_info["modified"].append(rel_posix)
                elif exp_sha is not None and (body_sha != exp_sha or meta["version"] != __version__):
                    scripts_info["outdated"].append(rel_posix)
                else:
                    scripts_info["clean"].append(rel_posix)

    # 6. Pre-commit hook status
    hooks_info = manage_hooks(repo_root, "status")

    # 7. OKF v0.3 hygiene check
    if toml_info["exists"] and not toml_info["valid"]:
        hygiene_info: dict[str, Any] = {
            "ok": False,
            "stats": {"markdown_files": 0, "okf_docs": 0, "errors": 1, "warnings": 0},
            "errors": [{"severity": "error", "code": "invalid-okf-toml", "message": str(toml_info["error"])}],
            "warnings": [],
        }
    else:
        res = check_hygiene(repo_root)
        hygiene_info = {
            "ok": len(res.errors) == 0,
            "stats": res.stats,
            "errors": [f.to_dict() for f in res.errors],
            "warnings": [f.to_dict() for f in res.warnings],
        }

    overall_ok = bool(py_info["ok"] and toml_info["valid"] and hygiene_info["ok"])
    return {
        "ok": overall_ok,
        "repo_root": str(repo_root),
        "blueprint_version": __version__,
        "python": py_info,
        "git": git_info,
        "gh": gh_info,
        "okf_toml": toml_info,
        "managed_scripts": scripts_info,
        "hooks": hooks_info,
        "hygiene": hygiene_info,
    }
