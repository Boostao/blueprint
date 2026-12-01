#!/usr/bin/env python3
"""Boostao Blueprint — Zero-dependency static HTML OKF v0.3 Knowledge Base Viewer generator.

Standalone Python 3.11+ stdlib module (zero imports from ``blueprint.*``).
Used via ``blueprint viewer`` or vendored verbatim as ``scripts/build-okf-viewer.py``
so it runs offline with bare ``python3 scripts/build-okf-viewer.py``.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass, field
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tomllib
from typing import Any
from urllib.parse import quote, unquote

if sys.version_info < (3, 11):  # pragma: no cover
    sys.stderr.write("build-okf-viewer.py requires Python 3.11+ (stdlib tomllib).\n")
    raise SystemExit(2)

# Official Boostao Developer Theme Pack defaults (Daylight Cream & Midnight/Blueprint)
DEFAULT_ACCENT = "#0974A3"
DEFAULT_BG = "#F2EFE9"
DEFAULT_INK = "#121110"
DEFAULT_DARK_BG = "#05080F"
DEFAULT_THEME = "blueprint"
VALID_THEMES = ("midnight", "blueprint", "daylight")

_MAX_INLINE_IMAGE_BYTES = 2 * 1024 * 1024
_INLINE_IMAGE_MIMES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}

# Canonical 24x24 Boostao Tao mark path (verbatim from studio/stickers/tao-blueprint.svg)
_TAO_BODY_PATH = (
    "M5.4 2.4c-1.38.02-2.48 1.14-2.48 2.52 0 1.12.74 2.11 1.81 2.42"
    "C3.37 8.91 2.62 10.91 2.62 12.99c0 4.73 3.83 8.56 8.56 8.56h1.64"
    "c4.73 0 8.56-3.83 8.56-8.56 0-2.08-.75-4.08-2.11-5.65 1.07-.31 "
    "1.81-1.3 1.81-2.42 0-1.39-1.13-2.52-2.52-2.52s-2.52 1.13-2.52 2.52"
    "c0 .04 0 .09 0 .13-1.02-.42-2.11-.63-3.22-.63h-.64c-1.11 0-2.2.21-"
    "3.22.63 0-.04 0-.09 0-.13 0-1.39-1.13-2.52-2.52-2.52-.01 0-.02 0-.03 0z"
)

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "project": {"name": "", "title": "", "repo": "", "tier": "core", "traits": []},
    "paths": {
        "okf_dir": "okf",
        "prune_dirs": [
            ".git", "node_modules", "dist", "build", "bin", "__pycache__",
            ".venv", "venv", ".svelte-kit", ".blueprint-harvest", "site/okf",
        ],
    },
    "viewer": {
        "enabled": True,
        "output_dir": "site/okf",
        "title": "",
        "subtitle": "",
        "theme": DEFAULT_THEME,
        "accent": DEFAULT_ACCENT,
        "bg": DEFAULT_BG,
        "ink": DEFAULT_INK,
        "dark_bg": DEFAULT_DARK_BG,
        "attribution": True,
    },
}

_SAFE_CSS_COLOR_RE = re.compile(r"^(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]{3,24}|(?:rgb|rgba|hsl|hsla)\(\s*[0-9.,%\s/]+\s*\))$")
_SAFE_LANG_RE = re.compile(r"[^A-Za-z0-9_+-]+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_DECISION_ID_RE = re.compile(r"^(D-\d+)\b(.*)$")
_HR_RE = re.compile(r"^[ ]{0,3}(?:([-*_])\s*){3,}$")
_UL_RE = re.compile(r"^([ ]*)([-*+])\s+(.*)$")
_OL_RE = re.compile(r"^([ ]*)(\d+)([.)])\s+(.*)$")
_TASK_RE = re.compile(r"^\[([ xX])\]\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
_CALLOUT_RE = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*$", re.IGNORECASE)
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_AUTOLINK_RE = re.compile(r"<(https?://[^\s<>]+)>")
_TITLE_SUFFIX_RE = re.compile(r"""^(.*?)\s+(?:"([^"]*)"|'([^']*)')\s*$""")

# Decision register field & canonical bucket matchers
_FIELD_LINE_RE = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?("
    r"status|severity|owner(?:\s*/\s*sign[- ]?off)?|decided\s+by|stakeholder|"
    r"recommended(?:\s+default)?|recommendation|"
    r"(?:business\s+)?impact|consequences?|risk|"
    r"decision|context|summary"
    r")(?:\*\*|__)?\s*[:\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_DECISION_NEEDED_RE = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?(?:decision\s+needed(?:\s+from\s+client)?|client\s+(?:confirmation|follow[- ]?up)(?:\s+items?)?|open\s+question)\s*(?:\(([^)]+)\))?(?:\*\*|__)?\s*[:\-]?\s*(.*?)\s*$",
    re.IGNORECASE,
)
_HEADING_STATUS_TAG_RE = re.compile(
    r"[\[(](accepted|approved|resolved|decided|open|proposed|draft|pending|deferred|rejected|superseded|deprecated|needs?\s+sign[- ]?off)[\])]",
    re.IGNORECASE,
)
_SIGNOFF_RE = re.compile(
    r"\b(?:client\s+sign[- ]?off|needs?\s+sign[- ]?off|sign[- ]?off\s+pending|decision\s+needed|"
    r"pending\s+(?:confirmation|sign[- ]?off|approval|review|client)|client\s+(?:confirmation|follow[- ]?up|evaluation)|"
    r"confirm\s+uat|uat\s+confirmation|awaiting\s+(?:client|approval|sign[- ]?off)|open)\b",
    re.IGNORECASE,
)
_BUCKET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Superseded", re.compile(r"\b(?:superseded|deprecated|rejected|obsolete|withdrawn)\b", re.I)),
    ("Deferred", re.compile(r"\b(?:deferred|postponed|parked|phase\s*2)\b", re.I)),
    ("Proposed", re.compile(r"\b(?:proposed|draft|under\s+review|rfc)\b", re.I)),
    ("Accepted", re.compile(r"\b(?:accepted|approved|resolved|decided|implemented|mitigated|settled|active|final)\b", re.I)),
)


@dataclass
class DocRecord:
    rel_path: str
    repo_path: str
    title: str
    description: str
    doc_type: str
    status: str
    verified_at: str
    stale_after: str
    okf_version: str
    tags: list[str] = field(default_factory=list)
    covers: list[str] = field(default_factory=list)
    sources: list[Any] = field(default_factory=list)
    frontmatter: dict[str, Any] = field(default_factory=dict)
    raw_body: str = ""
    html_body: str = ""
    plain_text: str = ""
    headings: list[dict[str, Any]] = field(default_factory=list)
    group_id: str = ""
    group_label: str = ""


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, val in override.items():
        out[key] = _deep_merge(out[key], val) if isinstance(val, dict) and isinstance(out.get(key), dict) else val
    return out


def load_config(repo_root: Path, config_path: Path | None = None) -> dict[str, Any]:
    """Load okf.toml via stdlib tomllib, falling back gracefully to defaults if missing."""
    cfg_file = Path(config_path) if config_path is not None else (Path(repo_root) / "okf.toml")
    if not cfg_file.is_file():
        return _deep_merge(DEFAULT_CONFIG, {})
    with cfg_file.open("rb") as fh:
        return _deep_merge(DEFAULT_CONFIG, tomllib.load(fh))


def _sanitize_css_color(value: Any, fallback: str) -> str:
    if isinstance(value, str) and _SAFE_CSS_COLOR_RE.fullmatch(value.strip()):
        return value.strip()
    return fallback


def _normalize_repo_url(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip().rstrip("/")
    low = s.lower()
    if not s or low.startswith("your-org/") or "github.com/your-org/" in low:
        return None
    if s.startswith(("https://", "http://")):
        return s
    return f"https://github.com/{s}" if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", s) else None


def _truncate_text(text: str, limit: int = 88) -> str:
    s = re.sub(r"\s+", " ", text).strip()
    if len(s) <= limit:
        return s
    cut = s[: limit - 1].rsplit(" ", 1)[0].rstrip(".,;:- ")
    return (cut or s[: limit - 1]) + "…"


def _build_tao_blueprint_svg(*, inline: bool) -> str:
    """Build canonical :tao-blueprint: SVG (exact Tao geometry, dashed reticle & crosshair)."""
    tile_bg = "var(--tao-tile,#092338)" if inline else "#092338"
    tile_border = "var(--tao-border,#7CE3FF)" if inline else "#7CE3FF"
    reticle = "var(--tao-reticle,#7CE3FF)" if inline else "#7CE3FF"
    halo = "var(--tao-halo,#11AEED)" if inline else "#11AEED"
    stroke = "var(--tao-stroke,#E8FAFF)" if inline else "#E8FAFF"
    cls = ' class="bp-tao-logo" data-mascot="tao-blueprint" width="32" height="32" aria-hidden="true"' if inline else ""
    gid = "bp-tao-glow" if inline else "g"
    tao = (
        f'<path d="{_TAO_BODY_PATH}" fill="none" stroke="{{c}}" stroke-width="{{w}}" stroke-linejoin="round"/>'
        f'<rect x="4.8" y="9.4" width="5.2" height="7.4" rx="2.6" fill="none" stroke="{{c}}" stroke-width="{{w}}"/>'
        f'<rect x="14" y="9.4" width="5.2" height="7.4" rx="2.6" fill="none" stroke="{{c}}" stroke-width="{{w}}"/>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"{cls}>'
        f'<defs><radialGradient id="{gid}" cx="50%" cy="46%" r="55%">'
        f'<stop offset="0%" stop-color="#11AEED" stop-opacity="0.34"/>'
        f'<stop offset="100%" stop-color="#092338" stop-opacity="0"/></radialGradient></defs>'
        f'<rect x="28" y="28" width="456" height="456" rx="108" fill="{tile_bg}"/>'
        f'<rect x="28" y="28" width="456" height="456" rx="108" fill="url(#{gid})"/>'
        f'<g fill="none" stroke="{reticle}" opacity="0.38">'
        f'<circle cx="256" cy="256" r="172" stroke-width="4" stroke-dasharray="14,12"/>'
        f'<circle cx="256" cy="256" r="126" stroke="{halo}" stroke-width="2.5" opacity="0.7"/>'
        f'<path d="M256 48v42M256 422v42M48 256h42M422 256h42" stroke-width="3" stroke-linecap="round"/></g>'
        f'<g fill="none" stroke="{reticle}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" opacity="0.72">'
        f'<polyline points="72,110 72,72 110,72"/><polyline points="402,72 440,72 440,110"/>'
        f'<polyline points="72,402 72,440 110,440"/><polyline points="402,440 440,440 440,402"/></g>'
        f'<g transform="translate(94,98) scale(13.5)" opacity="0.42">{tao.format(c=halo, w="2.45")}</g>'
        f'<g transform="translate(94,98) scale(13.5)">{tao.format(c=stroke, w="1.45")}</g>'
        f'<rect x="28" y="28" width="456" height="456" rx="108" fill="none" stroke="{tile_border}" stroke-width="7" opacity="0.86"/>'
        f"</svg>"
    )


# ---------------------------------------------------------------------------
# Self-contained YAML frontmatter parser (consistent with check_okf.py)
# ---------------------------------------------------------------------------


def _strip_quotes(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        inner = s[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\") if s[0] == '"' else inner
    return s


def _split_inline_items(inner: str) -> list[str]:
    items, cur, quote_ch, depth, esc = [], [], None, 0, False
    for ch in inner:
        if esc:
            cur.append(ch)
            esc = False
            continue
        if ch == "\\" and quote_ch == '"':
            cur.append(ch)
            esc = True
            continue
        if quote_ch:
            cur.append(ch)
            if ch == quote_ch:
                quote_ch = None
            continue
        if ch in ('"', "'"):
            quote_ch = ch
            cur.append(ch)
        elif ch in ("[", "{"):
            depth += 1
            cur.append(ch)
        elif ch in ("]", "}"):
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch == "," and depth == 0:
            part = "".join(cur).strip()
            if part:
                items.append(part)
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        items.append(tail)
    return items


def _strip_yaml_comment(val: str) -> str:
    quote_ch, esc = None, False
    for idx, ch in enumerate(val):
        if esc:
            esc = False
            continue
        if ch == "\\" and quote_ch == '"':
            esc = True
            continue
        if quote_ch:
            if ch == quote_ch:
                quote_ch = None
            continue
        if ch in ('"', "'"):
            quote_ch = ch
        elif ch == "#" and (idx == 0 or val[idx - 1].isspace()):
            return val[:idx].rstrip()
    return val.strip()


def _parse_yaml_scalar(raw: str) -> Any:
    val = _strip_yaml_comment(raw)
    if not val:
        return ""
    if val.startswith("[") and val.endswith("]"):
        return [_parse_yaml_scalar(item) for item in _split_inline_items(val[1:-1])]
    if val.startswith("{") and val.endswith("}"):
        obj: dict[str, Any] = {}
        for item in _split_inline_items(val[1:-1]):
            if ":" in item:
                k, v = item.split(":", 1)
                obj[_strip_quotes(k)] = _parse_yaml_scalar(v)
        return obj
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return _strip_quotes(val)
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    return int(val) if re.fullmatch(r"-?\d+", val) else val


def parse_yaml_frontmatter(text: str) -> tuple[dict[str, Any] | None, str, str | None]:
    """Parse a standard OKF v0.3 YAML frontmatter block using Python stdlib only."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text, None

    end_idx = next((idx for idx in range(1, len(lines)) if lines[idx].strip() in ("---", "...")), None)
    if end_idx is None:
        return None, text, "Unclosed YAML frontmatter block (missing closing '---')"

    fm_lines, body = lines[1:end_idx], "\n".join(lines[end_idx + 1 :])
    data: dict[str, Any] = {}
    i = 0
    while i < len(fm_lines):
        raw_line = fm_lines[i]
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or len(raw_line) - len(raw_line.lstrip(" ")) != 0:
            i += 1
            continue
        if ":" not in stripped:
            return None, body, f"Malformed YAML frontmatter line {i + 2}: {stripped!r}"
        key, rest = stripped.split(":", 1)
        key, rest_clean = _strip_quotes(key.strip()), _strip_yaml_comment(rest.strip())

        if rest_clean in ("|", ">", "|-", ">-"):
            block_lines: list[str] = []
            i += 1
            while i < len(fm_lines) and not (fm_lines[i].strip() and not fm_lines[i].startswith((" ", "\t"))):
                block_lines.append(fm_lines[i].strip())
                i += 1
            data[key] = ("\n" if rest_clean.startswith("|") else " ").join(block_lines).strip()
            continue

        if rest_clean != "":
            data[key] = _parse_yaml_scalar(rest_clean)
            i += 1
            continue

        i += 1
        nested: list[str] = []
        while i < len(fm_lines):
            nxt = fm_lines[i]
            nxt_s = nxt.strip()
            if not nxt_s or nxt_s.startswith("#"):
                i += 1
                continue
            if not nxt.startswith((" ", "\t")):
                break
            nested.append(nxt)
            i += 1

        if not nested:
            data[key] = []
        elif nested[0].strip().startswith("-"):
            items: list[Any] = []
            j = 0
            while j < len(nested):
                nl = nested[j]
                nl_indent, nl_s = len(nl) - len(nl.lstrip(" ")), nl.strip()
                if nl_s.startswith("- "):
                    after = nl_s[2:].strip()
                    if ":" in after and not after.startswith(('"', "'")):
                        k2, v2 = after.split(":", 1)
                        entry: dict[str, Any] = {_strip_quotes(k2): _parse_yaml_scalar(v2)}
                        j += 1
                        while j < len(nested):
                            sub = nested[j]
                            sub_indent, sub_s = len(sub) - len(sub.lstrip(" ")), sub.strip()
                            if sub_indent <= nl_indent and sub_s.startswith("-"):
                                break
                            if ":" in sub_s:
                                sk, sv = sub_s.split(":", 1)
                                entry[_strip_quotes(sk)] = _parse_yaml_scalar(sv)
                            j += 1
                        items.append(entry)
                    else:
                        items.append(_parse_yaml_scalar(after))
                        j += 1
                else:
                    j += 1
            data[key] = items
        else:
            data[key] = {
                _strip_quotes(nl.strip().split(":", 1)[0]): _parse_yaml_scalar(nl.strip().split(":", 1)[1])
                for nl in nested if ":" in nl
            }
    return data, body, None


# ---------------------------------------------------------------------------
# Lean, Zero-Dependency, XSS-Safe Syntax Highlighter (Developer Theme Pack)
# ---------------------------------------------------------------------------

_LANG_ALIASES: dict[str, str] = {
    "py": "python", "python": "python", "python3": "python",
    "sh": "bash", "bash": "bash", "shell": "bash", "zsh": "bash", "console": "bash",
    "go": "go", "golang": "go",
    "r": "r", "rscript": "r",
    "js": "js", "javascript": "js", "ts": "js", "typescript": "js", "jsx": "js", "tsx": "js", "svelte": "js",
    "json": "json", "jsonc": "json",
    "toml": "toml", "ini": "toml",
    "yaml": "yaml", "yml": "yaml",
    "css": "css", "scss": "css",
    "sql": "sql",
}

_KEYWORDS: dict[str, frozenset[str]] = {
    "python": frozenset("False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield".split()),
    "bash": frozenset("if then else elif fi for in do done while until case esac function return local export readonly set unset exit true false cd echo printf source".split()),
    "go": frozenset("break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var true false nil iota".split()),
    "r": frozenset("if else repeat while function for in next break TRUE FALSE NULL NA NaN Inf library require return".split()),
    "js": frozenset("async await break case catch class const continue default delete do else enum export extends false finally for from function if implements import in instanceof interface let new null of private public readonly return static super switch this throw true try type typeof undefined var void while".split()),
    "sql": frozenset("select from where join inner left right outer full on as insert into values update set delete create alter drop table view index primary key foreign references and or not in is null like between group by order asc desc having limit offset distinct union all case when then else end with true false".split()),
}

_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset("int float str bool bytes list dict set tuple Any Path Exception".split()),
    "go": frozenset("bool byte error float32 float64 int int32 int64 rune string uint uint64 any".split()),
    "js": frozenset("Array Boolean Date Error Map Number Object Promise RegExp Set String Record".split()),
    "r": frozenset("data.frame tibble list vector matrix numeric character logical factor".split()),
    "sql": frozenset("int integer bigint text varchar boolean bool date timestamp numeric decimal json jsonb uuid".split()),
}

_CODE_PATTERNS: dict[str, re.Pattern[str]] = {
    "python": re.compile(
        r'(?P<com>#[^\n]*)|'
        r'(?P<str>[fFrRbBuU]{0,2}(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'))|'
        r'(?P<attr>@[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)|'
        r'(?P<num>\b0[xXoObB][0-9a-fA-F_]+\b|\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)|'
        r'(?P<id>[A-Za-z_]\w*)|(?P<op>->|:=|==|!=|<=|>=|\*\*|//|[+\-*/%=<>!&|^~:])|(?P<punct>[(){}\[\],;.])'
    ),
    "bash": re.compile(
        r'(?P<com>(?:^|(?<=\s))#[^\n]*)|(?P<str>"(?:\\.|[^"\\])*"|\'[^\']*\')|'
        r'(?P<attr>\$\{[^}\n]+\}|\$[A-Za-z_0-9@#?*!-]+|(?<=\s)--?[A-Za-z0-9][A-Za-z0-9_-]*)|'
        r'(?P<num>\b\d+(?:\.\d+)?\b)|(?P<id>[A-Za-z_][A-Za-z0-9_-]*)|(?P<op>&&|\|\||>>|<<|[|&;<>!=])|(?P<punct>[(){}\[\],])',
        re.MULTILINE,
    ),
    "c_like": re.compile(
        r'(?P<com>//[^\n]*|/\*[\s\S]*?\*/)|(?P<str>`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|'
        r'(?P<attr>@[A-Za-z_]\w*)|(?P<num>\b0[xXoObB][0-9a-fA-F_]+\b|\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)|'
        r'(?P<id>[A-Za-z_$][\w$]*)|(?P<op>=>|:=|<-|===|!==|==|!=|<=|>=|&&|\|\||\.\.\.|[+\-*/%=<>!&|^~?:])|(?P<punct>[(){}\[\],;.])'
    ),
    "r": re.compile(
        r'(?P<com>#[^\n]*)|(?P<str>"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|'
        r'(?P<num>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?L?\b)|(?P<id>[A-Za-z_.][A-Za-z0-9_.]*)|'
        r'(?P<op><-|->|\|>|%%|%[^%\s]+%|==|!=|<=|>=|::|&&|\|\||[+\-*/%=<>!&|^~$:])|(?P<punct>[(){}\[\],;])'
    ),
    "sql": re.compile(
        r'(?P<com>--[^\n]*|/\*[\s\S]*?\*/)|(?P<str>\'(?:\'\'|[^\'\\])*\'|"(?:\\.|[^"\\])*")|'
        r'(?P<num>\b\d+(?:\.\d+)?\b)|(?P<id>[A-Za-z_]\w*)|(?P<op><>|!=|<=|>=|\|\||::|[=<>+\-*/%])|(?P<punct>[(),;.])'
    ),
    "json": re.compile(
        r'(?P<com>//[^\n]*|/\*[\s\S]*?\*/)|(?P<attr>"(?:\\.|[^"\\\n])*"(?=\s*:))|(?P<str>"(?:\\.|[^"\\\n])*")|'
        r'(?P<kw>\b(?:true|false|null)\b)|(?P<num>-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)|(?P<punct>[{}\[\]:,])'
    ),
    "config": re.compile(
        r'(?P<com>#[^\n]*)|(?P<typ>^\[+[^\]\n]+\]+)|(?P<str>"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|'
        r'(?P<attr>(?:^|(?<=\n))[ \t-]*(?:"[^"\n]+"|[A-Za-z0-9_.-]+)(?=\s*[:=]))|'
        r'(?P<kw>\b(?:true|false|null|yes|no|on|off)\b)|(?P<num>\b\d{4}-\d{2}-\d{2}\b|-?\b\d+(?:\.\d+)?\b)|'
        r'(?P<op>[:=])|(?P<punct>[{}\[\],])',
        re.MULTILINE,
    ),
    "css": re.compile(
        r'(?P<com>/\*[\s\S]*?\*/)|(?P<str>"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|(?P<kw>@[a-zA-Z-]+)|'
        r'(?P<fn>--[a-zA-Z0-9_-]+)|(?P<attr>(?<![A-Za-z0-9_-])[a-zA-Z-]+(?=\s*:))|'
        r'(?P<num>#[0-9a-fA-F]{3,8}\b|-?\b\d+(?:\.\d+)?(?:px|rem|em|vh|vw|%|s|ms|fr)?\b)|(?P<punct>[{}:;,()])'
    ),
}


def highlight_code(code: str, lang: str) -> str:
    """Apply lean, single-pass, XSS-safe syntax highlighting using Boostao Developer Theme tokens."""
    norm = _LANG_ALIASES.get(lang.lower(), "")
    if not norm:
        return html.escape(code, quote=False)
    pat = _CODE_PATTERNS["c_like" if norm in ("go", "js") else ("config" if norm in ("toml", "yaml") else norm)]
    kws, typs = _KEYWORDS.get(norm, frozenset()), _TYPES.get(norm, frozenset())
    out: list[str] = []
    pos, length = 0, len(code)

    for m in pat.finditer(code):
        start, end = m.span()
        if start > pos:
            out.append(html.escape(code[pos:start], quote=False))
        kind, tok = m.lastgroup or "", m.group()
        esc = html.escape(tok, quote=False)

        if kind == "id":
            key = tok.lower() if norm == "sql" else tok
            if key in kws:
                out.append(f'<span class="tok-kw">{esc}</span>')
            elif key in typs or (norm != "sql" and len(tok) > 1 and tok[0].isupper() and any(c.islower() for c in tok[1:])):
                out.append(f'<span class="tok-typ">{esc}</span>')
            elif end < length and code[end] == "(":
                out.append(f'<span class="tok-fn">{esc}</span>')
            else:
                out.append(esc)
        elif kind == "attr" and norm in ("toml", "yaml"):
            m_lead = re.match(r"^[ \t]*(?:-[ \t]+)?", tok)
            lead = m_lead.end() if m_lead else 0
            out.append(
                (html.escape(tok[:lead], quote=False) if lead else "")
                + f'<span class="tok-attr">{html.escape(tok[lead:], quote=False)}</span>'
            )
        elif kind:
            out.append(f'<span class="tok-{kind}">{esc}</span>')
        else:
            out.append(esc)
        pos = end

    if pos < length:
        out.append(html.escape(code[pos:], quote=False))
    return "".join(out)


# ---------------------------------------------------------------------------
# Slugification, URL safety, Offline Image Inlining & Markdown -> HTML
# ---------------------------------------------------------------------------


def slugify(text: str) -> str:
    """Create a deterministic GitHub-style heading anchor ID."""
    plain = re.sub(r"`([^`]*)`", r"\1", text)
    plain = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", plain)
    plain = re.sub(r"[^a-z0-9\s-]", "", re.sub(r"[*_~]", "", plain).lower().strip())
    return re.sub(r"[\s-]+", "-", plain).strip("-") or "section"


def _strip_markdown_inline(text: str) -> str:
    s = re.sub(r"`([^`]*)`", r"\1", text)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    return re.sub(r"\s+", " ", re.sub(r"(\*\*\*|\*\*|\*|__|~~)", "", s)).strip()


def _resolve_rel_posix(base_doc: str, target_path: str) -> str:
    base_parts = list(PurePosixPath(base_doc).parent.parts) if base_doc else []
    parts = [] if target_path.startswith("/") else ([] if base_parts == ["."] else list(base_parts))
    for seg in target_path.lstrip("/").split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            parts.pop() if (parts and parts[-1] != "..") else parts.append("..")
        else:
            parts.append(seg)
    return "/".join(parts)


def _has_unsafe_scheme(url: str) -> bool:
    compact = re.sub(r"[\x00-\x20]+", "", url).lower()
    if compact.startswith(("http://", "https://", "mailto:")):
        return False
    return bool(re.match(r"^[a-z][a-z0-9+.-]*:", compact))


def _encode_doc_hash(rel_path: str, fragment: str = "") -> str:
    ep = "/".join(quote(seg, safe="._-") for seg in rel_path.split("/"))
    return f"#doc/{ep}#{quote(fragment, safe='._-')}" if fragment else f"#doc/{ep}"


def _parse_link_target(raw_target: str) -> tuple[str, str]:
    s = raw_target.strip()
    if s.startswith("<"):
        close = s.find(">")
        if close != -1:
            rem = s[close + 1 :].strip()
            return s[1:close].strip(), (rem[1:-1] if len(rem) >= 2 and rem[0] == rem[-1] and rem[0] in ('"', "'") else "")
    m = _TITLE_SUFFIX_RE.match(s)
    return (m.group(1).strip(), m.group(2) if m.group(2) is not None else m.group(3) or "") if m else (s, "")


def _find_matching_bracket(text: str, start: int, open_ch: str, close_ch: str) -> int:
    depth, i = 0, start
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _inline_local_image(dest: str, doc_dir: Path | None, repo_root: Path | None) -> str | None:
    """Base64-inline a local relative image (<= 2 MB) inside repo_root for offline portability."""
    if doc_dir is None or dest.startswith(("http://", "https://", "data:", "/")):
        return None
    path_part = unquote(dest.split("#", 1)[0].split("?", 1)[0].strip())
    if not path_part:
        return None
    try:
        cand = (doc_dir / path_part).resolve()
        if repo_root is not None and not cand.is_relative_to(repo_root.resolve()):
            return None
        mime = _INLINE_IMAGE_MIMES.get(cand.suffix.lower())
        if not mime or not cand.is_file() or cand.stat().st_size > _MAX_INLINE_IMAGE_BYTES:
            return None
        return f"data:{mime};base64,{base64.b64encode(cand.read_bytes()).decode('ascii')}"
    except OSError:
        return None


def _render_inline(
    text: str,
    *,
    current_doc: str = "",
    known_docs: set[str] | None = None,
    okf_dir_posix: str = "okf",
    repo_url: str | None = None,
    doc_dir: Path | None = None,
    repo_root: Path | None = None,
) -> str:
    """Convert inline Markdown to strictly XSS-safe HTML."""
    clean = text.replace("\x00", "")
    tokens: list[str] = []

    def stash(fragment: str) -> str:
        tokens.append(fragment)
        return f"\x00TOK{len(tokens) - 1}\x00"

    # 1. Extract inline code spans first
    out_chars: list[str] = []
    i, n = 0, len(clean)
    while i < n:
        if clean[i] == "`":
            run = 0
            while i + run < n and clean[i + run] == "`":
                run += 1
            close = clean.find("`" * run, i + run)
            if close != -1:
                inner = clean[i + run : close]
                if len(inner) >= 2 and inner.startswith(" ") and inner.endswith(" ") and inner.strip():
                    inner = inner[1:-1]
                out_chars.append(stash(f"<code>{html.escape(inner, quote=True)}</code>"))
                i = close + run
                continue
        out_chars.append(clean[i])
        i += 1
    s = "".join(out_chars)

    def _emphasis(seg: str) -> str:
        e = html.escape(seg, quote=True)
        e = re.sub(r"\*\*\*((?:(?!\*\*\*).)+?)\*\*\*", r"<strong><em>\1</em></strong>", e)
        e = re.sub(r"\*\*((?:(?!\*\*).)+?)\*\*", r"<strong>\1</strong>", e)
        e = re.sub(r"(?<!\w)__([^\n_]+?)__(?!\w)", r"<strong>\1</strong>", e)
        e = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", e)
        e = re.sub(r"(?<!\w)_([^\n_]+?)_(?!\w)", r"<em>\1</em>", e)
        return re.sub(r"~~((?:(?!~~).)+?)~~", r"<del>\1</del>", e)

    def build_link_or_image(is_image: bool, label_raw: str, dest_raw: str) -> str:
        dest, title = _parse_link_target(dest_raw)
        title_attr = f' title="{html.escape(title, quote=True)}"' if title else ""

        if is_image:
            alt_text = html.escape(_strip_markdown_inline(label_raw), quote=True)
            if not dest or _has_unsafe_scheme(dest):
                return f'<span class="unsafe-img">{alt_text}</span>'
            src_val = _inline_local_image(dest, doc_dir, repo_root) or dest
            return f'<img src="{html.escape(src_val, quote=True)}" alt="{alt_text}"{title_attr} loading="lazy">'

        label_html = _emphasis(label_raw)
        if not dest or _has_unsafe_scheme(dest):
            return f'<span class="unsafe-link">{label_html}</span>'
        if dest.startswith(("http://", "https://")):
            return f'<a href="{html.escape(dest, quote=True)}" class="ext-link" target="_blank" rel="noopener noreferrer"{title_attr}>{label_html}</a>'
        if dest.startswith("mailto:"):
            return f'<a href="{html.escape(dest, quote=True)}"{title_attr}>{label_html}</a>'
        if dest.startswith("#"):
            frag = dest[1:].strip()
            href = _encode_doc_hash(current_doc, frag) if current_doc else f"#{quote(frag, safe='._-')}"
            return f'<a href="{html.escape(href, quote=True)}" class="doc-link"{title_attr}>{label_html}</a>'

        path_part, frag = (dest.split("#", 1) + [""])[:2] if "#" in dest else (dest, "")
        path_part = path_part.split("?", 1)[0].strip()
        norm = _resolve_rel_posix(current_doc, path_part)
        resolved_doc: str | None = None

        if known_docs is not None:
            if norm in known_docs:
                resolved_doc = norm
            elif okf_dir_posix and norm.startswith(okf_dir_posix.strip("/") + "/"):
                stripped = norm[len(okf_dir_posix.strip("/")) + 1 :]
                if stripped in known_docs:
                    resolved_doc = stripped
        elif norm.endswith(".md") and not norm.startswith(".."):
            resolved_doc = norm

        if resolved_doc is not None:
            return f'<a href="{html.escape(_encode_doc_hash(resolved_doc, frag), quote=True)}" class="doc-link"{title_attr}>{label_html}</a>'

        repo_rel = _resolve_rel_posix(f"{okf_dir_posix.strip('/')}/{current_doc}" if current_doc else okf_dir_posix, path_part)
        if repo_url and not repo_rel.startswith(".."):
            gh_url = f"{repo_url}/blob/HEAD/{quote(repo_rel, safe='/._-')}" + (f"#{quote(frag, safe='._-')}" if frag else "")
            return f'<a href="{html.escape(gh_url, quote=True)}" class="repo-link" target="_blank" rel="noopener noreferrer" title="Repository file: {html.escape(repo_rel, quote=True)}">{label_html}</a>'
        return f'<span class="repo-ref" title="Repository path: {html.escape(repo_rel, quote=True)}">{label_html}</span>'

    # 2. Links & images
    parsed: list[str] = []
    i, m_len = 0, len(s)
    while i < m_len:
        is_img = s[i] == "!" and i + 1 < m_len and s[i + 1] == "["
        if is_img or s[i] == "[":
            b_start = i + 1 if is_img else i
            b_end = _find_matching_bracket(s, b_start, "[", "]")
            if b_end != -1 and b_end + 1 < m_len and s[b_end + 1] == "(":
                p_end = _find_matching_bracket(s, b_end + 1, "(", ")")
                if p_end != -1:
                    parsed.append(stash(build_link_or_image(is_img, s[b_start + 1 : b_end], s[b_end + 2 : p_end])))
                    i = p_end + 1
                    continue
        parsed.append(s[i])
        i += 1
    s = "".join(parsed)

    # 3. Autolinks, emphasis, token restoration
    s = _AUTOLINK_RE.sub(
        lambda m: stash(f'<a href="{html.escape(m.group(1), quote=True)}" class="ext-link" target="_blank" rel="noopener noreferrer">{html.escape(m.group(1), quote=True)}</a>'),
        s,
    )
    rendered = _emphasis(s)
    tok_re = re.compile(r"\x00TOK(\d+)\x00")
    for _ in range(5):
        if "\x00TOK" not in rendered:
            break
        rendered = tok_re.sub(lambda m: tokens[int(m.group(1))], rendered)
    return rendered


def _split_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells, cur, in_code, ticks, i = [], [], False, 0, 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and not in_code and i + 1 < len(s) and s[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "`":
            run = 0
            while i + run < len(s) and s[i + run] == "`":
                run += 1
            cur.append("`" * run)
            if not in_code:
                in_code, ticks = True, run
            elif run == ticks:
                in_code, ticks = False, 0
            i += run
            continue
        if ch == "|" and not in_code:
            cells.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _parse_table_alignments(sep_line: str) -> list[str]:
    return [
        "center" if (c.startswith(":") and c.endswith(":")) else ("right" if c.endswith(":") else ("left" if c.startswith(":") else ""))
        for c in (cell.strip() for cell in _split_table_row(sep_line))
    ]


def _is_table_start(lines: list[str], idx: int) -> bool:
    if idx + 1 >= len(lines):
        return False
    h, sep = lines[idx].strip(), lines[idx + 1].strip()
    if "|" not in h or not sep or not _TABLE_SEP_RE.match(sep):
        return False
    hc = _split_table_row(h)
    return len(hc) >= 1 and len(hc) == len(_split_table_row(sep))


def _match_list_line(line: str) -> tuple[str, int, str] | None:
    exp = line.expandtabs(4)
    if _HR_RE.match(exp):
        return None
    if m := _UL_RE.match(exp):
        return "ul", len(m.group(1)), m.group(3)
    if m := _OL_RE.match(exp):
        return "ol", len(m.group(1)), m.group(4)
    return None


def _strip_html_comments(text: str) -> str:
    """Strip single-line and multi-line HTML comments outside fenced and inline code."""
    out_lines: list[str] = []
    in_fence_ch: str | None = None
    in_fence_len = 0
    in_comment = False

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if in_fence_ch is not None:
            out_lines.append(line)
            cs = line.lstrip(" ")
            if cs.startswith(in_fence_ch * in_fence_len) and not cs.lstrip(in_fence_ch).strip():
                in_fence_ch = None
            continue

        if not in_comment:
            m_f = _FENCE_OPEN_RE.match(line)
            if m_f and not (m_f.group(1)[0] == "`" and "`" in m_f.group(2)):
                in_fence_ch, in_fence_len = m_f.group(1)[0], len(m_f.group(1))
                out_lines.append(line)
                continue

        buf: list[str] = []
        i, n = 0, len(line)
        had_comment = in_comment
        while i < n:
            if in_comment:
                end = line.find("-->", i)
                if end == -1:
                    i = n
                else:
                    in_comment = False
                    i = end + 3
                continue
            if line[i] == "`":
                run = 0
                while i + run < n and line[i + run] == "`":
                    run += 1
                close = line.find("`" * run, i + run)
                if close != -1:
                    buf.append(line[i : close + run])
                    i = close + run
                    continue
            if line.startswith("<!--", i):
                in_comment = True
                had_comment = True
                i += 4
                continue
            buf.append(line[i])
            i += 1

        joined = "".join(buf)
        if not (had_comment and not joined.strip()):
            out_lines.append(joined)
        else:
            out_lines.append("")

    return "\n".join(out_lines)


def markdown_to_html(
    text: str,
    *,
    current_doc: str = "",
    known_docs: set[str] | None = None,
    okf_dir_posix: str = "okf",
    repo_url: str | None = None,
    doc_dir: Path | None = None,
    repo_root: Path | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Convert Markdown to clean, XSS-safe HTML and extract heading metadata."""
    cleaned = _strip_html_comments(text.replace("\x00", ""))
    lines = cleaned.split("\n")
    headings: list[dict[str, Any]] = []
    slug_counts: dict[str, int] = {}

    def inline(s: str) -> str:
        return _render_inline(
            s, current_doc=current_doc, known_docs=known_docs,
            okf_dir_posix=okf_dir_posix, repo_url=repo_url, doc_dir=doc_dir, repo_root=repo_root,
        )

    def unique_slug(raw_h: str) -> str:
        base = slugify(raw_h)
        slug_counts[base] = slug_counts.get(base, 0) + 1
        return base if slug_counts[base] == 1 else f"{base}-{slug_counts[base]}"

    def render_blocks(block_lines: list[str], *, collect_headings: bool = True) -> str:
        out: list[str] = []
        i, total = 0, len(block_lines)

        while i < total:
            line = block_lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue

            # 1. Fenced code block
            m_fence = _FENCE_OPEN_RE.match(line)
            if m_fence:
                f_str, info = m_fence.group(1), m_fence.group(2).strip()
                f_ch, f_len = f_str[0], len(f_str)
                if not (f_ch == "`" and "`" in info):
                    lang = _SAFE_LANG_RE.sub("", info.split()[0] if info else "").lower()
                    code_lines: list[str] = []
                    i += 1
                    while i < total:
                        cand_s = block_lines[i].lstrip(" ")
                        if cand_s.startswith(f_ch * f_len) and not cand_s.lstrip(f_ch).strip():
                            i += 1
                            break
                        code_lines.append(block_lines[i])
                        i += 1
                    code_text = "\n".join(code_lines)
                    if lang == "mermaid":
                        esc_code = html.escape(code_text, quote=False)
                        out.append(
                            '<div class="mermaid-block"><div class="code-header">'
                            '<span class="code-lang">mermaid</span>'
                            '<div class="code-header-actions">'
                            '<button type="button" class="copy-code-btn" data-copy-mermaid="1">Copy</button>'
                            '<button type="button" class="mermaid-fullscreen-btn" data-mermaid-fullscreen="1" '
                            'aria-label="Open diagram fullscreen" title="Open diagram fullscreen">'
                            '<svg class="bp-icon-expand" width="13" height="13" viewBox="0 0 16 16" fill="none" '
                            'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" '
                            'aria-hidden="true"><path d="M10 2h4v4M14 2l-4.5 4.5M6 14H2v-4M2 14l4.5-4.5"/></svg>'
                            '<span>Fullscreen</span></button>'
                            '</div></div><div class="mermaid-caption">Offline mode — diagram source (Mermaid)</div>'
                            f'<div class="mermaid"><pre class="mermaid-fallback"><code>{esc_code}</code></pre></div></div>'
                        )
                    else:
                        cls = f' class="language-{lang}"' if lang else ""
                        label = html.escape(lang or "text", quote=True)
                        out.append(
                            f'<div class="code-block"><div class="code-header"><span class="code-lang">{label}</span>'
                            f'<button type="button" class="copy-code-btn" data-copy-code="1">Copy</button>'
                            f"</div><pre><code{cls}>{highlight_code(code_text, lang)}</code></pre></div>"
                        )
                    continue

            # 2. ATX Heading
            if m_head := _HEADING_RE.match(line):
                level, raw_text = len(m_head.group(1)), m_head.group(2).strip()
                plain_text = _strip_markdown_inline(raw_text)
                anchor_id = unique_slug(plain_text)
                m_dec = _DECISION_ID_RE.match(plain_text)
                dec_id = m_dec.group(1) if m_dec else None
                if collect_headings:
                    headings.append({"level": level, "text": plain_text, "id": anchor_id, "decision_id": dec_id})
                dec_attr = f' data-decision-id="{html.escape(dec_id, quote=True)}"' if dec_id else ""
                a_href = _encode_doc_hash(current_doc, anchor_id) if current_doc else f"#{anchor_id}"
                out.append(
                    f'<h{level} id="{html.escape(anchor_id, quote=True)}"{dec_attr}>'
                    f'{inline(raw_text)}<a class="heading-anchor" href="{html.escape(a_href, quote=True)}" aria-label="Link to section">#</a></h{level}>'
                )
                i += 1
                continue

            # 3. Horizontal Rule
            if _HR_RE.match(line):
                out.append("<hr>")
                i += 1
                continue

            # 4. Blockquote / Callout
            if line.lstrip(" ").startswith(">"):
                bq: list[str] = []
                while i < total and block_lines[i].lstrip(" ").startswith(">"):
                    inner_l = block_lines[i].lstrip(" ")[1:]
                    bq.append(inner_l[1:] if inner_l.startswith(" ") else inner_l)
                    i += 1
                kind: str | None = None
                if bq and (m_call := _CALLOUT_RE.match(bq[0].strip())):
                    kind, bq = m_call.group(1).lower(), bq[1:]
                inner_html = render_blocks(bq, collect_headings=False)
                out.append(
                    f'<blockquote class="callout callout-{kind}"><div class="callout-title">{kind.upper()}</div>{inner_html}</blockquote>'
                    if kind else f"<blockquote>{inner_html}</blockquote>"
                )
                continue

            # 5. GFM Pipe Table
            if _is_table_start(block_lines, i):
                headers, aligns = _split_table_row(block_lines[i]), _parse_table_alignments(block_lines[i + 1])
                i += 2
                rows: list[list[str]] = []
                while i < total:
                    rl = block_lines[i]
                    if not rl.strip() or "|" not in rl or _FENCE_OPEN_RE.match(rl) or _HEADING_RE.match(rl):
                        break
                    cells = _split_table_row(rl)
                    rows.append((cells + [""] * max(0, len(headers) - len(cells)))[: len(headers)])
                    i += 1
                def _cell_style(col: int) -> str:
                    if col < len(aligns) and aligns[col]:
                        return f' style="text-align:{aligns[col]}"'
                    return ""

                th = "".join(
                    f"<th{_cell_style(c)}>{inline(cell)}</th>"
                    for c, cell in enumerate(headers)
                )
                tb = "".join(
                    "<tr>" + "".join(
                        f"<td{_cell_style(c)}>{inline(cell)}</td>"
                        for c, cell in enumerate(row)
                    ) + "</tr>"
                    for row in rows
                )
                out.append(f'<div class="table-wrap"><table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table></div>')
                continue

            # 6. Lists
            if fl := _match_list_line(line):
                list_html, i = parse_list(block_lines, i, fl[0], fl[1])
                out.append(list_html)
                continue

            # 7. Paragraph
            para = [stripped]
            i += 1
            while i < total:
                nxt = block_lines[i]
                nxt_s = nxt.strip()
                if not nxt_s or _FENCE_OPEN_RE.match(nxt) or _HEADING_RE.match(nxt) or _HR_RE.match(nxt) or nxt.lstrip(" ").startswith(">") or _is_table_start(block_lines, i) or _match_list_line(nxt):
                    break
                para.append(nxt_s)
                i += 1
            out.append(f"<p>{inline(' '.join(para))}</p>")

        return "\n".join(out)

    def parse_list(block_lines: list[str], start_idx: int, kind: str, base_indent: int) -> tuple[str, int]:
        items_html: list[str] = []
        i, total, has_task = start_idx, len(block_lines), False

        while i < total:
            if not block_lines[i].strip():
                look = i + 1
                while look < total and not block_lines[look].strip():
                    look += 1
                if look < total and (nm := _match_list_line(block_lines[look])) and nm[0] == kind and nm[1] == base_indent:
                    i = look
                    continue
                break

            m = _match_list_line(block_lines[i])
            if m is None or m[0] != kind or m[1] != base_indent:
                break

            item_parts, nested = [m[2]], []
            i += 1
            while i < total:
                nxt = block_lines[i]
                if not nxt.strip():
                    look = i + 1
                    while look < total and not block_lines[look].strip():
                        look += 1
                    if look < total:
                        el = block_lines[look].expandtabs(4)
                        if len(el) - len(el.lstrip(" ")) > base_indent:
                            i = look
                            continue
                    break

                exp = nxt.expandtabs(4)
                nxt_indent = len(exp) - len(exp.lstrip(" "))
                if sub_m := _match_list_line(nxt):
                    if sub_m[1] > base_indent:
                        sub_html, i = parse_list(block_lines, i, sub_m[0], sub_m[1])
                        nested.append(sub_html)
                        continue
                    break
                if nxt_indent > base_indent:
                    dedented = exp[min(nxt_indent, base_indent + 4) :]
                    m_sf = _FENCE_OPEN_RE.match(dedented)
                    if m_sf and not (m_sf.group(1)[0] == "`" and "`" in m_sf.group(2)):
                        f_ch, f_len = m_sf.group(1)[0], len(m_sf.group(1))
                        sf_lines = [dedented]
                        i += 1
                        while i < total:
                            fr = block_lines[i].expandtabs(4)
                            fc = fr[nxt_indent:] if len(fr) >= nxt_indent and not fr[:nxt_indent].strip() else fr.lstrip(" ")
                            sf_lines.append(fc)
                            i += 1
                            fcs = fc.lstrip(" ")
                            if fcs.startswith(f_ch * f_len) and not fcs.lstrip(f_ch).strip():
                                break
                        nested.append(render_blocks(sf_lines, collect_headings=False))
                        continue
                    item_parts.append(nxt.strip())
                    i += 1
                    continue
                if _FENCE_OPEN_RE.match(nxt) or _HEADING_RE.match(nxt) or _HR_RE.match(nxt) or nxt.lstrip(" ").startswith(">") or _is_table_start(block_lines, i):
                    break
                item_parts.append(nxt.strip())
                i += 1

            joined = " ".join(item_parts)
            if m_task := _TASK_RE.match(joined):
                has_task = True
                chk = " checked" if m_task.group(1).lower() == "x" else ""
                body_html, cls_attr = f'<input type="checkbox" disabled{chk}> <span>{inline(m_task.group(2))}</span>', ' class="task-item"'
            else:
                body_html, cls_attr = inline(joined), ""
            nested_html = ("\n" + "\n".join(nested)) if nested else ""
            items_html.append(f"<li{cls_attr}>{body_html}{nested_html}</li>")

        list_cls = ' class="task-list"' if has_task else ""
        return f"<{kind}{list_cls}>\n" + "\n".join(items_html) + f"\n</{kind}>", i

    return render_blocks(lines, collect_headings=True), headings


# ---------------------------------------------------------------------------
# OKF extractors: Starter Prompt, Sign-Off-Aware Decisions, Sidebar Grouping
# ---------------------------------------------------------------------------


def extract_starter_prompt(markdown_text: str) -> str | None:
    """Extract the first fenced code block associated with a 'Starter Prompt' section."""
    _, body, _ = parse_yaml_frontmatter(markdown_text)
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_section, section_level, cue, i, total = False, 0, False, 0, len(lines)

    while i < total:
        line, stripped = lines[i], lines[i].strip()
        if m_head := _HEADING_RE.match(line):
            level = len(m_head.group(1))
            if "starter prompt" in _strip_markdown_inline(m_head.group(2)).lower():
                in_section, section_level, cue = True, level, False
            elif in_section and level <= section_level:
                in_section, cue = False, False
            i += 1
            continue
        if m_fence := _FENCE_OPEN_RE.match(line):
            f_str, info = m_fence.group(1), m_fence.group(2).strip()
            f_ch, f_len = f_str[0], len(f_str)
            if not (f_ch == "`" and "`" in info):
                code_lines: list[str] = []
                i += 1
                while i < total:
                    cs = lines[i].lstrip(" ")
                    if cs.startswith(f_ch * f_len) and not cs.lstrip(f_ch).strip():
                        i += 1
                        break
                    code_lines.append(lines[i])
                    i += 1
                if (in_section or cue) and info.split()[:1] != ["mermaid"]:
                    if prompt := "\n".join(code_lines).strip():
                        return prompt
                cue = False
                continue
        if stripped:
            if "starter prompt" in stripped.lower():
                cue = True
            elif not in_section:
                cue = False
        i += 1
    return None


def _classify_decision_bucket(status_raw: str, has_decision_needed: bool, severity: str) -> str:
    """Map raw decision status/signals into a canonical filter bucket."""
    if has_decision_needed or (status_raw and _SIGNOFF_RE.search(status_raw)):
        return "Needs Sign-Off"
    if status_raw:
        for bucket, pat in _BUCKET_PATTERNS:
            if pat.search(status_raw):
                return bucket
    return "Needs Sign-Off" if severity and not status_raw else ""


def _extract_decisions_from_doc(doc: DocRecord) -> list[dict[str, Any]]:
    decision_headings = [h for h in doc.headings if h.get("decision_id") and 2 <= h["level"] <= 4]
    if not decision_headings:
        return []

    lines = _strip_html_comments(doc.raw_body).split("\n")
    sections: list[tuple[str, list[str]]] = []
    in_fence_ch: str | None = None
    in_fence_len = 0
    cur_id: str | None = None
    cur_lines: list[str] = []

    for line in lines:
        if in_fence_ch is not None:
            cs = line.lstrip(" ")
            if cs.startswith(in_fence_ch * in_fence_len) and not cs.lstrip(in_fence_ch).strip():
                in_fence_ch = None
            continue
        if (m_f := _FENCE_OPEN_RE.match(line)) and not (m_f.group(1)[0] == "`" and "`" in m_f.group(2)):
            in_fence_ch, in_fence_len = m_f.group(1)[0], len(m_f.group(1))
            continue
        if (m_h := _HEADING_RE.match(line)) and 2 <= len(m_h.group(1)) <= 4:
            m_dec = _DECISION_ID_RE.match(_strip_markdown_inline(m_h.group(2)))
            if cur_id is not None:
                sections.append((cur_id, cur_lines))
            cur_id, cur_lines = (m_dec.group(1) if m_dec else None), []
            continue
        if cur_id is not None:
            cur_lines.append(line)
    if cur_id is not None:
        sections.append((cur_id, cur_lines))

    results: list[dict[str, Any]] = []
    for idx, heading in enumerate(decision_headings):
        dec_id = str(heading["decision_id"])
        full_text = str(heading["text"])
        m_dec = _DECISION_ID_RE.match(full_text)
        title_clean = re.sub(r"^[\s:\-—–|]+", "", m_dec.group(2).strip() if m_dec else "").strip() or full_text

        m_tag = _HEADING_STATUS_TAG_RE.search(title_clean)
        status_raw = m_tag.group(1).strip().title() if m_tag else ""
        severity = owner = recommended = impact = decision_needed_text = decision_text = context_text = summary = ""
        has_decision_needed = False
        expect_decision_bullet = False

        body_lines = sections[idx][1] if idx < len(sections) and sections[idx][0] == dec_id else []
        for bl in body_lines:
            bs = bl.strip()
            if not bs or bs == "---":
                continue

            if m_dn := _DECISION_NEEDED_RE.match(bs):
                has_decision_needed = True
                if m_dn.group(1) and not owner:
                    owner = _strip_markdown_inline(m_dn.group(1))
                inline_rest = _strip_markdown_inline(m_dn.group(2))
                if inline_rest:
                    decision_needed_text = inline_rest
                    expect_decision_bullet = False
                else:
                    expect_decision_bullet = True
                continue

            if expect_decision_bullet and not bs.startswith(("#", "|", ">")):
                clean_dn = _strip_markdown_inline(re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", bs))
                if clean_dn:
                    decision_needed_text = clean_dn
                    expect_decision_bullet = False
                    continue

            if m_fld := _FIELD_LINE_RE.match(bs):
                expect_decision_bullet = False
                fkey = re.sub(r"\s+", " ", m_fld.group(1).lower())
                fval = _strip_markdown_inline(m_fld.group(2))
                if fkey == "status":
                    status_raw = fval[:120]
                elif fkey == "severity" and not severity:
                    severity = fval[:90]
                elif (fkey.startswith("owner") or fkey in ("decided by", "stakeholder")) and not owner:
                    owner = fval[:80]
                elif fkey.startswith("recommend") and not recommended:
                    recommended = fval[:140]
                elif fkey in ("impact", "business impact", "consequence", "consequences", "risk") and not impact:
                    impact = fval[:160]
                elif fkey in ("decision", "summary") and not decision_text:
                    decision_text = fval
                elif fkey == "context" and not context_text:
                    context_text = fval
                continue

            if not summary and not bs.startswith(("|", ">", "#", "- **", "* **", "**Date", "**Evidence")):
                pl = _strip_markdown_inline(re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", bs))
                if pl:
                    summary = _truncate_text(pl, 165)

        if decision_needed_text:
            summary = _truncate_text(decision_needed_text, 180)
        elif decision_text:
            summary = _truncate_text(decision_text, 180)
        elif context_text:
            summary = _truncate_text(context_text, 180)
        if not impact and severity:
            impact = severity

        bucket = _classify_decision_bucket(status_raw, has_decision_needed, severity)
        needs_signoff = bucket == "Needs Sign-Off"
        status_display = status_raw or bucket

        results.append(
            {
                "id": dec_id,
                "title": title_clean,
                "status": status_display,
                "bucket": bucket,
                "needs_signoff": needs_signoff,
                "owner": owner,
                "recommended": recommended,
                "impact": impact,
                "severity": severity,
                "doc_path": doc.rel_path,
                "anchor": heading["id"],
                "summary": summary,
            }
        )
    return results


def _is_decision_doc(doc: DocRecord) -> bool:
    return PurePosixPath(doc.rel_path).name.lower() in ("decisions.md", "decisions_and_gaps.md") or doc.doc_type.lower() == "decision-log"


def extract_decisions(docs: list[DocRecord]) -> list[dict[str, Any]]:
    """Extract D-XX decisions from decisions.md / decisions_and_gaps.md / decision-log docs."""
    decisions: list[dict[str, Any]] = []
    for doc in docs:
        if _is_decision_doc(doc):
            decisions.extend(_extract_decisions_from_doc(doc))
    return decisions


def _humanize_name(raw: str) -> str:
    stem = raw.removesuffix(".md")
    if m := re.match(r"^(\d+)[_-](.+)$", stem):
        return f"{m.group(1)} · {re.sub(r'[_-]+', ' ', m.group(2)).strip().title()}"
    return re.sub(r"[_-]+", " ", stem).strip().title() or raw


_DIR_PRIORITY: dict[str, int] = {
    "present": 8,
    "future": 9,
    "roadmap": 9,
    "evidence": 10,
    "reference": 10,
    "oracles": 10,
    "engineering": 11,
    "operations": 11,
    "history": 15,
}


def _classify_doc_group(doc: DocRecord) -> tuple[int, str, str]:
    parts = PurePosixPath(doc.rel_path).parts
    name, dtype = parts[-1].lower(), doc.doc_type.lower()
    if len(parts) == 1 and name in ("index.md", "00_index.md"):
        return (0, "index", "Index")
    if name == "now.md" or dtype == "now":
        return (1, "now", "Active / Now")
    if name == "log.md" or dtype == "log":
        return (2, "log", "Milestones / Log")
    if _is_decision_doc(doc):
        return (3, "decisions", "Decisions")
    if len(parts) > 1:
        top = parts[0]
        return (_DIR_PRIORITY.get(top.lower(), 12), f"dir:{top}", _humanize_name(top))
    return (20, "guides", "Guides & Reference")


def _extract_plain_text(html_fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html_fragment))).strip()


def _safe_json_for_script(obj: Any) -> str:
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
        .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    )


def _coerce_str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in value.split(",") if p.strip()] if isinstance(value, str) and value.strip() else []


def _collect_okf_markdown_files(okf_dir: Path, prune_dirs: list[str]) -> list[Path]:
    """Collect OKF markdown docs, excluding any AGENTS.md agent-protocol files from client view."""
    if not okf_dir.is_dir():
        return []
    prune_set = {p.strip("/") for p in prune_dirs}
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(okf_dir):
        rel_dir = Path(dirpath).relative_to(okf_dir)
        dirnames[:] = [
            d for d in sorted(dirnames)
            if d not in prune_set and ((rel_dir / d).as_posix() if rel_dir != Path(".") else d) not in prune_set
        ]
        found.extend(
            Path(dirpath) / f for f in sorted(filenames)
            if f.endswith(".md") and f.lower() != "agents.md"
        )
    return sorted(found)


# ---------------------------------------------------------------------------
# Lean CSS (3 Boostao Developer Themes + Syntax Tokens) & Vanilla JS
# ---------------------------------------------------------------------------

_CSS_TEMPLATE = r"""
:root, [data-theme="daylight"] {
  --bp-accent: __ACCENT__; --bp-accent-fg: #FFFFFF;
  --bp-bg: __BG__; --bp-ink: __INK__;
  --bp-chrome: #EAE4D8; --bp-surface: #FAF8F4; --bp-surface-alt: #EAE4D8; --bp-input-bg: #FAF8F4;
  --bp-border: #D5CEC2; --bp-border-strong: #9A7150; --bp-muted: #434C56;
  --bp-code-bg: #EAE4D8; --bp-code-ink: #121110;
  --bp-warn: #8C5812; --bp-warn-bg: rgba(140, 88, 18, 0.12); --bp-warn-border: rgba(140, 88, 18, 0.42);
  --bp-shadow: 0 1px 2px rgba(18, 17, 16, 0.06), 0 4px 16px rgba(18, 17, 16, 0.04);
  --bp-accent-soft: color-mix(in srgb, var(--bp-accent) 13%, transparent);
  --bp-accent-border: color-mix(in srgb, var(--bp-accent) 36%, transparent);
  --tao-tile: #092338; --tao-border: #0974A3; --tao-reticle: #7CE3FF; --tao-halo: #11AEED; --tao-stroke: #E8FAFF;
  --syn-com: #56606B; --syn-kw: #0974A3; --syn-str: #236B48; --syn-num: #78553A;
  --syn-fn: #0B5D8A; --syn-typ: #0F6E6A; --syn-op: #0974A3; --syn-punct: #434C56; --syn-attr: #78553A;
  --bp-radius: 10px; --bp-header-h: 58px; --bp-sidebar-w: 272px; --bp-toc-w: 224px;
  --font-sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  --font-mono: "JetBrains Mono", "Fira Code", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
[data-theme="blueprint"] {
  --bp-accent: #7CE3FF; --bp-accent-fg: #081C2B;
  --bp-bg: #092338; --bp-ink: #E8FAFF;
  --bp-chrome: #081C2B; --bp-surface: #0B2840; --bp-surface-alt: #0E3250; --bp-input-bg: #061624;
  --bp-border: #164061; --bp-border-strong: #225882; --bp-muted: #86B8D4;
  --bp-code-bg: #061624; --bp-code-ink: #E8FAFF;
  --bp-warn: #F0C181; --bp-warn-bg: rgba(240, 193, 129, 0.14); --bp-warn-border: rgba(240, 193, 129, 0.45);
  --bp-shadow: 0 1px 3px rgba(0, 0, 0, 0.32), 0 8px 24px rgba(3, 12, 22, 0.34);
  --bp-accent-soft: color-mix(in srgb, var(--bp-accent) 16%, transparent);
  --bp-accent-border: color-mix(in srgb, var(--bp-accent) 44%, transparent);
  --tao-tile: #092338; --tao-border: #7CE3FF; --tao-reticle: #7CE3FF; --tao-halo: #11AEED; --tao-stroke: #E8FAFF;
  --syn-com: #7EB0CE; --syn-kw: #7CE3FF; --syn-str: #86D4A6; --syn-num: #F5DFB0;
  --syn-fn: #5ED0FA; --syn-typ: #5CE0D2; --syn-op: #5ED0FA; --syn-punct: #86B8D4; --syn-attr: #F5DFB0;
}
[data-theme="midnight"] {
  --bp-accent: #11AEED; --bp-accent-fg: #05080F;
  --bp-bg: __DARK_BG__; --bp-ink: #F2EFE9;
  --bp-chrome: #080D16; --bp-surface: #0C121D; --bp-surface-alt: #131C2B; --bp-input-bg: #0A101B;
  --bp-border: #1D2430; --bp-border-strong: #2E333A; --bp-muted: #A3ABB3;
  --bp-code-bg: #080D16; --bp-code-ink: #F2EFE9;
  --bp-warn: #EBB96A; --bp-warn-bg: rgba(235, 185, 106, 0.14); --bp-warn-border: rgba(235, 185, 106, 0.44);
  --bp-shadow: 0 1px 3px rgba(0, 0, 0, 0.4), 0 8px 24px rgba(0, 0, 0, 0.38);
  --bp-accent-soft: color-mix(in srgb, var(--bp-accent) 18%, transparent);
  --bp-accent-border: color-mix(in srgb, var(--bp-accent) 46%, transparent);
  --tao-tile: #092338; --tao-border: #11AEED; --tao-reticle: #7CE3FF; --tao-halo: #11AEED; --tao-stroke: #E8FAFF;
  --syn-com: #7D8B99; --syn-kw: #11AEED; --syn-str: #78C99B; --syn-num: #F5DFB0;
  --syn-fn: #7CE3FF; --syn-typ: #4AD4C6; --syn-op: #5ED0FA; --syn-punct: #A3ABB3; --syn-attr: #E8B878;
}

*, *::before, *::after { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bp-bg); color: var(--bp-ink); font-family: var(--font-sans); font-size: 15px; line-height: 1.65; -webkit-font-smoothing: antialiased; }
a { color: var(--bp-accent); text-decoration: none; }
a:hover { text-decoration: underline; }
button { font-family: inherit; cursor: pointer; }

/* Header & Search */
.bp-header { position: sticky; top: 0; z-index: 40; height: var(--bp-header-h); background: var(--bp-chrome); border-bottom: 1px solid var(--bp-border); display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 18px; }
.bp-header-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.bp-menu-btn { display: none; align-items: center; justify-content: center; width: 34px; height: 34px; border-radius: 8px; border: 1px solid var(--bp-border); background: transparent; color: var(--bp-ink); font-size: 18px; }
.bp-brand { display: flex; align-items: center; gap: 10px; color: var(--bp-ink); text-decoration: none; min-width: 0; }
.bp-brand:hover { text-decoration: none; }
.bp-tao-logo { width: 32px; height: 32px; flex-shrink: 0; display: block; }
.bp-brand-text { display: flex; flex-direction: column; min-width: 0; }
.bp-brand-title { font-weight: 650; font-size: 15px; line-height: 1.2; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bp-brand-sub { font-size: 11px; color: var(--bp-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 340px; }

.bp-header-center { flex: 1 1 240px; max-width: 400px; position: relative; }
.bp-search-wrap { position: relative; display: flex; align-items: center; }
.bp-search-icon { position: absolute; left: 11px; color: var(--bp-muted); pointer-events: none; font-size: 13px; }
.bp-search-input { width: 100%; height: 34px; padding: 0 38px 0 32px; border-radius: 8px; border: 1px solid var(--bp-border); background: var(--bp-input-bg); color: var(--bp-ink); font-size: 13.5px; outline: none; transition: border-color 0.15s, box-shadow 0.15s; }
.bp-search-input::placeholder { color: var(--bp-muted); }
.bp-search-input:focus { border-color: var(--bp-accent); box-shadow: 0 0 0 3px var(--bp-accent-soft); }
.bp-search-kbd { position: absolute; right: 9px; font-family: var(--font-mono); font-size: 11px; color: var(--bp-muted); border: 1px solid var(--bp-border); border-radius: 4px; padding: 0 5px; background: var(--bp-chrome); pointer-events: none; }
.bp-search-results { position: absolute; top: calc(100% + 6px); left: 0; right: 0; max-height: 440px; overflow-y: auto; background: var(--bp-surface); border: 1px solid var(--bp-border); border-radius: var(--bp-radius); box-shadow: var(--bp-shadow); z-index: 60; display: none; }
.bp-search-results.open { display: block; }
.bp-search-item { display: block; padding: 10px 14px; border-bottom: 1px solid var(--bp-border); color: var(--bp-ink); text-decoration: none; }
.bp-search-item:last-child { border-bottom: none; }
.bp-search-item:hover, .bp-search-item:focus { background: var(--bp-surface-alt); text-decoration: none; outline: none; }
.bp-search-item-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 2px; }
.bp-search-item-title { font-weight: 600; font-size: 13.5px; }
.bp-search-item-meta { font-size: 11px; color: var(--bp-muted); font-family: var(--font-mono); }
.bp-search-snippet { font-size: 12.5px; color: var(--bp-muted); line-height: 1.45; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.bp-search-snippet mark { background: var(--bp-accent-soft); color: var(--bp-accent); font-weight: 600; padding: 0 2px; border-radius: 3px; }
.bp-search-empty { padding: 18px 14px; text-align: center; color: var(--bp-muted); font-size: 13px; }

/* Header Controls & 3-Theme Switcher */
.bp-header-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.bp-btn { display: inline-flex; align-items: center; gap: 6px; height: 34px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--bp-border); background: var(--bp-surface); color: var(--bp-ink); font-size: 12.5px; font-weight: 550; white-space: nowrap; transition: background 0.15s, border-color 0.15s, color 0.15s; }
.bp-btn:hover { background: var(--bp-surface-alt); border-color: var(--bp-accent-border); }
.bp-btn.active { background: var(--bp-accent-soft); border-color: var(--bp-accent-border); color: var(--bp-accent); }
.bp-btn-decisions { border-color: var(--bp-accent-border); background: var(--bp-accent-soft); color: var(--bp-ink); font-weight: 600; border-radius: 999px; }
.bp-btn-decisions:hover { border-color: var(--bp-accent); background: var(--bp-accent-soft); }
.bp-btn-decisions.has-signoff { border-color: var(--bp-warn-border); background: var(--bp-warn-bg); }
.bp-count-badge { display: inline-flex; align-items: center; justify-content: center; min-width: 20px; height: 18px; padding: 0 6px; border-radius: 999px; background: var(--bp-surface); border: 1px solid var(--bp-border); color: var(--bp-accent); font-size: 11px; font-weight: 700; }
.bp-signoff-badge { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px; background: var(--bp-warn); color: var(--bp-accent-fg); font-size: 11px; font-weight: 700; }
[data-theme="daylight"] .bp-signoff-badge { color: #FFFFFF; }

.bp-theme-switcher { display: inline-flex; align-items: center; gap: 2px; height: 34px; padding: 3px; border-radius: 999px; border: 1px solid var(--bp-border); background: var(--bp-input-bg); }
.bp-theme-opt { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 9px; border-radius: 999px; border: 1px solid transparent; background: transparent; color: var(--bp-muted); font-size: 12px; font-weight: 550; transition: background 0.15s, color 0.15s, border-color 0.15s; }
.bp-theme-opt:hover { color: var(--bp-ink); }
.bp-theme-opt.active { background: var(--bp-accent-soft); border-color: var(--bp-accent-border); color: var(--bp-accent); font-weight: 650; }
.bp-swatch { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; border: 1.5px solid; }
.sw-midnight { background: #05080F; border-color: #11AEED; }
.sw-blueprint { background: #092338; border-color: #7CE3FF; }
.sw-daylight { background: #F2EFE9; border-color: #0974A3; }

/* Shell & Sidebar */
.bp-shell { display: grid; grid-template-columns: var(--bp-sidebar-w) minmax(0, 1fr) var(--bp-toc-w); min-height: calc(100vh - var(--bp-header-h)); max-width: 1480px; margin: 0 auto; }
.bp-sidebar { border-right: 1px solid var(--bp-border); background: var(--bp-chrome); padding: 16px 12px 24px; position: sticky; top: var(--bp-header-h); height: calc(100vh - var(--bp-header-h)); overflow-y: auto; }
.bp-nav-group { margin-bottom: 16px; }
.bp-nav-group-title { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--bp-muted); padding: 4px 10px; margin-bottom: 4px; }
.bp-nav-list { list-style: none; margin: 0; padding: 0; }
.bp-nav-link { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 6px 10px; border-radius: 7px; color: var(--bp-ink); font-size: 13.5px; line-height: 1.35; text-decoration: none; transition: background 0.12s, color 0.12s; }
.bp-nav-link:hover { background: var(--bp-surface-alt); text-decoration: none; }
.bp-nav-link.active { background: var(--bp-accent-soft); color: var(--bp-accent); font-weight: 600; }
.bp-nav-link-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bp-status-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; background: var(--bp-muted); }
.bp-status-dot.s-active, .bp-status-dot.s-stable, .bp-status-dot.s-living { background: var(--syn-str); }
.bp-status-dot.s-draft, .bp-status-dot.s-proposed { background: var(--bp-warn); }
.bp-status-dot.s-frozen { background: var(--syn-typ); }
.bp-sidebar-backdrop { display: none; position: fixed; inset: 0; background: rgba(5, 8, 15, 0.55); z-index: 45; }
.bp-sidebar-backdrop.open { display: block; }

/* Main Document Card, Ribbon & Collapsed Doc Info */
.bp-main { padding: 28px 36px 56px; min-width: 0; }
.bp-doc-card { background: var(--bp-surface); border: 1px solid var(--bp-border); border-radius: 12px; padding: 28px 34px 36px; box-shadow: var(--bp-shadow); }
.bp-doc-header { padding-bottom: 18px; margin-bottom: 22px; border-bottom: 1px solid var(--bp-border); }
.bp-doc-kicker { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; font-size: 12px; color: var(--bp-muted); }
.bp-doc-title { margin: 0 0 6px; font-size: 27px; line-height: 1.25; letter-spacing: -0.02em; }
.bp-doc-desc { margin: 0 0 12px; color: var(--bp-muted); font-size: 15px; }
.bp-meta-ribbon { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 8px; }
.bp-badge { display: inline-flex; align-items: center; gap: 5px; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 550; border: 1px solid var(--bp-border); background: var(--bp-surface-alt); color: var(--bp-ink); }
.bp-badge-status-active, .bp-badge-status-stable, .bp-badge-status-living { background: color-mix(in srgb, var(--syn-str) 16%, transparent); border-color: color-mix(in srgb, var(--syn-str) 42%, transparent); color: var(--syn-str); }
.bp-badge-status-draft, .bp-badge-status-proposed { background: var(--bp-warn-bg); border-color: var(--bp-warn-border); color: var(--bp-warn); }
.bp-badge-status-frozen { background: color-mix(in srgb, var(--syn-typ) 16%, transparent); border-color: color-mix(in srgb, var(--syn-typ) 42%, transparent); color: var(--syn-typ); }
.bp-badge-status-deprecated, .bp-badge-status-archived { color: var(--bp-muted); }
.bp-tag-btn { display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 6px; border: 1px solid var(--bp-accent-border); background: var(--bp-accent-soft); color: var(--bp-accent); font-size: 11.5px; font-weight: 550; }
.bp-tag-btn:hover { filter: brightness(0.95); }

.bp-doc-info { margin-top: 12px; font-size: 12px; color: var(--bp-muted); }
.bp-doc-info > summary { cursor: pointer; display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px; border-radius: 6px; border: 1px solid var(--bp-border); background: var(--bp-surface-alt); color: var(--bp-muted); font-weight: 600; font-size: 11.5px; user-select: none; }
.bp-doc-info > summary:hover { color: var(--bp-ink); border-color: var(--bp-accent-border); }
.bp-doc-info-body { margin-top: 8px; padding: 10px 12px; border-radius: 8px; background: var(--bp-surface-alt); border: 1px solid var(--bp-border); display: flex; flex-direction: column; gap: 6px; }
.bp-doc-info-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.bp-doc-info-key { min-width: 62px; font-weight: 650; text-transform: uppercase; letter-spacing: 0.04em; font-size: 10.5px; color: var(--bp-muted); }
.bp-covers-pill { font-family: var(--font-mono); font-size: 11.5px; padding: 1px 6px; border-radius: 4px; background: var(--bp-surface); border: 1px solid var(--bp-border); color: var(--bp-ink); }

/* Article Typography & Syntax Tokens */
.bp-article > :first-child { margin-top: 0; }
.bp-article > :last-child { margin-bottom: 0; }
.bp-article h1, .bp-article h2, .bp-article h3, .bp-article h4, .bp-article h5, .bp-article h6 { margin: 1.5em 0 0.55em; line-height: 1.3; letter-spacing: -0.015em; scroll-margin-top: calc(var(--bp-header-h) + 18px); }
.bp-article h1 { font-size: 1.6em; padding-bottom: 0.25em; border-bottom: 1px solid var(--bp-border); }
.bp-article h2 { font-size: 1.35em; padding-bottom: 0.2em; border-bottom: 1px solid var(--bp-border); }
.bp-article h3 { font-size: 1.14em; }
.bp-article h4 { font-size: 1.02em; }
.heading-anchor { margin-left: 8px; opacity: 0; color: var(--bp-muted); font-weight: 400; font-size: 0.85em; text-decoration: none; transition: opacity 0.12s; }
.bp-article h1:hover .heading-anchor, .bp-article h2:hover .heading-anchor, .bp-article h3:hover .heading-anchor, .bp-article h4:hover .heading-anchor, .heading-anchor:focus { opacity: 1; text-decoration: none; }
.bp-target-flash { animation: bpFlash 1.8s ease; }
@keyframes bpFlash { 0% { background: var(--bp-accent-soft); border-radius: 6px; } 100% { background: transparent; } }
.bp-article p { margin: 0.8em 0; }
.bp-article ul, .bp-article ol { margin: 0.7em 0; padding-left: 1.6em; }
.bp-article li { margin: 0.3em 0; }
.bp-article ul.task-list { list-style: none; padding-left: 0.4em; }
.bp-article li.task-item { display: flex; align-items: flex-start; gap: 8px; }
.bp-article li.task-item input[type="checkbox"] { margin-top: 5px; accent-color: var(--bp-accent); }
.bp-article hr { border: 0; border-top: 1px solid var(--bp-border); margin: 1.6em 0; }
.bp-article code { font-family: var(--font-mono); font-size: 0.88em; background: var(--bp-code-bg); color: var(--bp-code-ink); padding: 2px 5px; border-radius: 5px; }

.code-block, .mermaid-block { margin: 1.1em 0; border: 1px solid var(--bp-border); border-radius: var(--bp-radius); overflow: hidden; background: var(--bp-code-bg); }
.code-header { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 5px 12px; border-bottom: 1px solid var(--bp-border); background: var(--bp-surface-alt); font-size: 11.5px; }
.code-lang { font-family: var(--font-mono); color: var(--bp-muted); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 600; }
.code-header-actions { display: inline-flex; align-items: center; gap: 6px; }
.copy-code-btn, .mermaid-fullscreen-btn { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--bp-border); background: var(--bp-surface); color: var(--bp-ink); border-radius: 5px; padding: 2px 8px; font-size: 11.5px; font-weight: 550; line-height: 1.4; transition: border-color 0.15s, color 0.15s, background 0.15s; }
.copy-code-btn:hover, .mermaid-fullscreen-btn:hover { border-color: var(--bp-accent-border); color: var(--bp-accent); background: var(--bp-accent-soft); }
.mermaid-fullscreen-btn svg { flex-shrink: 0; display: block; }
.code-block pre, .mermaid-fallback { margin: 0; padding: 13px 16px; overflow-x: auto; font-family: var(--font-mono); font-size: 13px; line-height: 1.55; color: var(--bp-code-ink); }
.code-block pre code, .mermaid-fallback code { background: transparent; padding: 0; border-radius: 0; font-size: inherit; }
.mermaid-caption { padding: 6px 14px; font-size: 12px; color: var(--bp-muted); background: color-mix(in srgb, var(--bp-surface-alt) 65%, transparent); border-bottom: 1px dashed var(--bp-border); }
.mermaid-block.is-rendered .mermaid-caption { display: none; }
.mermaid { overflow-x: auto; }
.mermaid.mermaid-rendered { padding: 16px; background: var(--bp-surface); display: flex; justify-content: center; }
.mermaid.mermaid-rendered svg { max-width: 100%; height: auto; }

/* Boostao Developer Theme Pack syntax token classes */
.tok-com { color: var(--syn-com); font-style: italic; }
.tok-kw { color: var(--syn-kw); font-weight: 600; }
.tok-str { color: var(--syn-str); }
.tok-num { color: var(--syn-num); }
.tok-fn { color: var(--syn-fn); }
.tok-typ { color: var(--syn-typ); }
.tok-op { color: var(--syn-op); }
.tok-punct { color: var(--syn-punct); }
.tok-attr { color: var(--syn-attr); }

.bp-article blockquote { margin: 1em 0; padding: 10px 16px; border-left: 3.5px solid var(--bp-accent); background: var(--bp-surface-alt); border-radius: 0 8px 8px 0; color: var(--bp-ink); }
.bp-article blockquote > :first-child { margin-top: 0; }
.bp-article blockquote > :last-child { margin-bottom: 0; }
.callout-title { font-size: 11.5px; font-weight: 700; letter-spacing: 0.05em; margin-bottom: 4px; color: var(--bp-accent); }
.callout-warning, .callout-caution { border-left-color: var(--bp-warn); }
.callout-warning .callout-title, .callout-caution .callout-title { color: var(--bp-warn); }
.callout-tip { border-left-color: var(--syn-str); }
.callout-tip .callout-title { color: var(--syn-str); }
.callout-important { border-left-color: var(--syn-typ); }
.callout-important .callout-title { color: var(--syn-typ); }

.table-wrap { margin: 1.1em 0; overflow-x: auto; border: 1px solid var(--bp-border); border-radius: var(--bp-radius); }
.bp-article table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
.bp-article th, .bp-article td { padding: 9px 13px; border-bottom: 1px solid var(--bp-border); text-align: left; vertical-align: top; }
.bp-article thead th { background: var(--bp-surface-alt); font-weight: 650; white-space: nowrap; }
.bp-article tbody tr:last-child td { border-bottom: none; }
.bp-article tbody tr:hover td { background: color-mix(in srgb, var(--bp-surface-alt) 55%, transparent); }
.bp-article img { max-width: 100%; height: auto; border-radius: 8px; }
.repo-ref { font-family: var(--font-mono); font-size: 0.88em; background: var(--bp-surface-alt); border: 1px solid var(--bp-border); padding: 1px 6px; border-radius: 5px; color: var(--bp-ink); }

/* Pager, ToC, Decision Register, Footer, Toast */
.bp-pager { display: flex; justify-content: space-between; gap: 12px; margin-top: 24px; }
.bp-pager-link { flex: 1; max-width: 48%; padding: 12px 14px; border: 1px solid var(--bp-border); border-radius: var(--bp-radius); background: var(--bp-surface); color: var(--bp-ink); text-decoration: none; display: flex; flex-direction: column; gap: 2px; }
.bp-pager-link:hover { border-color: var(--bp-accent-border); background: var(--bp-surface-alt); text-decoration: none; }
.bp-pager-link.next { text-align: right; margin-left: auto; }
.bp-pager-dir { font-size: 11px; color: var(--bp-muted); text-transform: uppercase; letter-spacing: 0.05em; }
.bp-pager-title { font-weight: 600; font-size: 13.5px; color: var(--bp-accent); }

.bp-toc { padding: 24px 16px; position: sticky; top: var(--bp-header-h); height: calc(100vh - var(--bp-header-h)); overflow-y: auto; }
.bp-toc-title { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--bp-muted); margin-bottom: 10px; }
.bp-toc-list { list-style: none; margin: 0; padding: 0; border-left: 1px solid var(--bp-border); }
.bp-toc-link { display: block; padding: 4px 0 4px 12px; font-size: 12.5px; color: var(--bp-muted); line-height: 1.35; text-decoration: none; }
.bp-toc-link:hover { color: var(--bp-accent); text-decoration: none; }
.bp-toc-link.lvl-3 { padding-left: 22px; font-size: 12px; }

.bp-decisions-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 18px; }
.bp-filter-pill { border: 1px solid var(--bp-border); background: var(--bp-surface-alt); color: var(--bp-ink); border-radius: 999px; padding: 4px 12px; font-size: 12.5px; font-weight: 550; }
.bp-filter-pill.pill-signoff { border-color: var(--bp-warn-border); background: var(--bp-warn-bg); color: var(--bp-warn); font-weight: 650; }
.bp-filter-pill.active { background: var(--bp-accent); border-color: var(--bp-accent); color: var(--bp-accent-fg); font-weight: 650; }
.bp-filter-pill.pill-signoff.active { background: var(--bp-warn); border-color: var(--bp-warn); color: var(--bp-accent-fg); }
[data-theme="daylight"] .bp-filter-pill.pill-signoff.active { color: #FFFFFF; }
.bp-decision-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 12px; }
.bp-decision-card { display: flex; flex-direction: column; gap: 6px; padding: 14px 16px; border: 1px solid var(--bp-border); border-radius: var(--bp-radius); background: var(--bp-surface-alt); color: var(--bp-ink); text-decoration: none; transition: border-color 0.15s, transform 0.12s; }
.bp-decision-card:hover { border-color: var(--bp-accent); transform: translateY(-1px); text-decoration: none; }
.bp-decision-card.needs-signoff { border-color: var(--bp-warn-border); border-left: 4px solid var(--bp-warn); background: color-mix(in srgb, var(--bp-warn-bg) 55%, var(--bp-surface-alt)); }
.bp-decision-card-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.bp-decision-id { font-family: var(--font-mono); font-size: 12px; font-weight: 700; padding: 2px 7px; border-radius: 5px; background: var(--bp-accent-soft); color: var(--bp-accent); }
.bp-badge-signoff { background: var(--bp-warn-bg); border-color: var(--bp-warn-border); color: var(--bp-warn); font-weight: 650; }
.bp-decision-title { font-weight: 600; font-size: 14px; line-height: 1.35; }
.bp-decision-status-note { font-size: 11.5px; color: var(--bp-muted); font-style: italic; }
.bp-decision-meta { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--bp-muted); padding: 6px 8px; border-radius: 6px; background: color-mix(in srgb, var(--bp-surface) 75%, transparent); border: 1px solid var(--bp-border); }
.bp-decision-meta strong { color: var(--bp-ink); font-weight: 600; }
.bp-decision-summary { font-size: 12.5px; color: var(--bp-muted); line-height: 1.45; }

.bp-footer { margin-top: 28px; padding-top: 14px; border-top: 1px solid var(--bp-border); text-align: center; font-size: 12px; color: var(--bp-muted); }
.bp-toast { position: fixed; bottom: 20px; right: 20px; padding: 9px 14px; border-radius: 8px; background: var(--bp-ink); color: var(--bp-bg); font-size: 13px; font-weight: 550; box-shadow: var(--bp-shadow); opacity: 0; transform: translateY(8px); pointer-events: none; transition: opacity 0.18s, transform 0.18s; z-index: 120; }
.bp-toast.show { opacity: 1; transform: translateY(0); }

/* Mermaid Fullscreen Lightbox */
.bp-modal { display: none; position: fixed; inset: 0; z-index: 95; padding: 18px; align-items: center; justify-content: center; background: rgba(5, 8, 15, 0.78); backdrop-filter: blur(4px); }
[data-theme="daylight"] .bp-modal { background: rgba(18, 17, 16, 0.56); }
.bp-modal.open { display: flex; }
.bp-modal-dialog { width: min(96vw, 1680px); height: min(92vh, 1080px); display: flex; flex-direction: column; background: var(--bp-surface); color: var(--bp-ink); border: 1px solid var(--bp-border-strong); border-radius: 12px; box-shadow: 0 18px 60px rgba(0, 0, 0, 0.45); overflow: hidden; }
.bp-modal-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 9px 14px; background: var(--bp-chrome); border-bottom: 1px solid var(--bp-border); flex-shrink: 0; }
.bp-modal-heading { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1 1 180px; }
.bp-modal-title { font-weight: 650; font-size: 13.5px; color: var(--bp-ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bp-modal-pill { flex-shrink: 0; font-family: var(--font-mono); font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--bp-accent-border); background: var(--bp-accent-soft); color: var(--bp-accent); }
.bp-modal-pill.is-offline { border-color: var(--bp-warn-border); background: var(--bp-warn-bg); color: var(--bp-warn); }
.bp-modal-controls { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
.bp-modal-zoom-group { display: inline-flex; align-items: center; gap: 2px; padding: 2px; border-radius: 8px; border: 1px solid var(--bp-border); background: var(--bp-input-bg); }
.bp-modal-btn { display: inline-flex; align-items: center; justify-content: center; gap: 5px; height: 28px; min-width: 28px; padding: 0 9px; border-radius: 6px; border: 1px solid var(--bp-border); background: var(--bp-surface); color: var(--bp-ink); font-size: 12px; font-weight: 600; transition: border-color 0.15s, color 0.15s, background 0.15s; }
.bp-modal-btn:hover { border-color: var(--bp-accent-border); color: var(--bp-accent); background: var(--bp-accent-soft); }
.bp-modal-zoom-group .bp-modal-btn { height: 24px; border-color: transparent; background: transparent; padding: 0 8px; }
.bp-modal-zoom-group .bp-modal-btn:hover { border-color: var(--bp-accent-border); background: var(--bp-accent-soft); }
.bp-modal-zoom-readout { min-width: 46px; text-align: center; font-family: var(--font-mono); font-size: 11.5px; font-weight: 650; color: var(--bp-muted); padding: 0 4px; user-select: none; }
.bp-modal-close { font-size: 13px; }
.bp-modal-viewport { flex: 1; min-height: 0; position: relative; overflow: hidden; display: flex; align-items: center; justify-content: center; cursor: grab; user-select: none; touch-action: none; background-color: var(--bp-surface); background-image: radial-gradient(color-mix(in srgb, var(--bp-border) 60%, transparent) 1px, transparent 1px); background-size: 20px 20px; }
.bp-modal-viewport.is-dragging { cursor: grabbing; }
.bp-modal-stage { transform-origin: center center; display: inline-flex; align-items: center; justify-content: center; padding: 16px; }
.bp-modal-stage svg { display: block; max-width: none !important; max-height: none !important; }
.bp-modal-fallback { max-width: min(860px, 88vw); max-height: calc(92vh - 110px); overflow: auto; background: var(--bp-code-bg); border: 1px solid var(--bp-border); border-radius: var(--bp-radius); box-shadow: var(--bp-shadow); user-select: text; cursor: default; }
.bp-modal-fallback-cap { padding: 8px 14px; font-size: 12px; color: var(--bp-muted); background: var(--bp-surface-alt); border-bottom: 1px dashed var(--bp-border); }
.bp-modal-fallback pre { margin: 0; padding: 16px 20px; font-family: var(--font-mono); font-size: 13.5px; line-height: 1.6; color: var(--bp-code-ink); white-space: pre; overflow-x: auto; }
.bp-modal-hint { position: absolute; bottom: 10px; right: 14px; font-size: 11px; color: var(--bp-muted); background: color-mix(in srgb, var(--bp-chrome) 86%, transparent); border: 1px solid var(--bp-border); border-radius: 6px; padding: 2px 8px; pointer-events: none; }

@media (max-width: 1180px) {
  .bp-shell { grid-template-columns: var(--bp-sidebar-w) minmax(0, 1fr); }
  .bp-toc { display: none; }
  .bp-theme-opt span:last-child { display: none; }
  .bp-theme-opt { padding: 0 7px; }
}
@media (max-width: 860px) {
  .bp-menu-btn { display: inline-flex; }
  .bp-shell { grid-template-columns: minmax(0, 1fr); }
  .bp-sidebar { position: fixed; top: var(--bp-header-h); left: 0; bottom: 0; width: min(300px, 84vw); z-index: 50; transform: translateX(-105%); transition: transform 0.2s ease; box-shadow: var(--bp-shadow); }
  .bp-sidebar.open { transform: translateX(0); }
  .bp-main { padding: 18px 14px 40px; }
  .bp-doc-card { padding: 20px 18px 26px; }
  .bp-header-center { max-width: none; }
  .bp-btn-label-hide-sm { display: none; }
  .bp-modal { padding: 8px; }
  .bp-modal-dialog { width: 100%; height: 100%; border-radius: 8px; }
  .bp-modal-hint { display: none; }
}
@media print {
  .bp-header, .bp-sidebar, .bp-toc, .bp-pager, .copy-code-btn, .mermaid-fullscreen-btn, .bp-modal { display: none !important; }
  .bp-shell { display: block; }
  .bp-main { padding: 0; }
  .bp-doc-card { border: none; box-shadow: none; padding: 0; }
}
""".strip()

_JS_TEMPLATE = r"""
(function () {
  "use strict";

  var dataEl = document.getElementById("okf-data");
  if (!dataEl) return;
  var DATA;
  try { DATA = JSON.parse(dataEl.textContent || "{}"); } catch (_) { return; }

  // All state initialized upfront (zero hoisting hazards)
  var THEME_KEY = "okf-viewer-theme";
  var VALID_THEMES = { midnight: 1, blueprint: 1, daylight: 1 };
  var BUCKET_ORDER = ["Needs Sign-Off", "Accepted", "Proposed", "Deferred", "Superseded"];
  var DOCS = DATA.docs || {};
  var GROUPS = DATA.groups || [];
  var DECISIONS = DATA.decisions || [];
  var META = DATA.meta || {};
  var STARTER_PROMPT = DATA.starter_prompt || null;
  var DEFAULT_THEME = VALID_THEMES[META.default_theme] ? META.default_theme : "blueprint";
  var FLAT_ORDER = [];
  GROUPS.forEach(function (g) { (g.items || []).forEach(function (p) { FLAT_ORDER.push(p); }); });

  var DOC_HTML = Object.create(null);
  var articleEl = document.getElementById("doc-article");
  if (articleEl && articleEl.getAttribute("data-initial-doc")) {
    DOC_HTML[articleEl.getAttribute("data-initial-doc")] = articleEl.innerHTML;
  }
  var tpls = document.querySelectorAll("template.okf-doc-tpl");
  for (var t = 0; t < tpls.length; t++) {
    var k = tpls[t].getAttribute("data-doc");
    if (k) DOC_HTML[k] = tpls[t].innerHTML;
  }

  var sidebarEl = document.getElementById("bp-sidebar");
  var backdropEl = document.getElementById("bp-backdrop");
  var menuBtn = document.getElementById("bp-menu-btn");
  var navEl = document.getElementById("bp-nav");
  var docHeaderEl = document.getElementById("doc-header");
  var docPagerEl = document.getElementById("doc-pager");
  var tocNavEl = document.getElementById("bp-toc-nav");
  var tocWrapEl = document.getElementById("bp-toc");
  var searchInput = document.getElementById("bp-search-input");
  var searchResultsEl = document.getElementById("bp-search-results");
  var themeOptBtns = document.querySelectorAll("[data-theme-opt]");
  var starterBtn = document.getElementById("bp-starter-btn");
  var decisionsBtn = document.getElementById("bp-decisions-btn");
  var toastEl = document.getElementById("bp-toast");
  var modalEl = document.getElementById("bp-mermaid-modal");
  var modalTitleEl = document.getElementById("bp-mermaid-modal-title");
  var modalModeEl = document.getElementById("bp-mermaid-modal-mode");
  var modalViewportEl = document.getElementById("bp-mermaid-viewport");
  var modalStageEl = document.getElementById("bp-mermaid-stage");
  var modalZoomLabelEl = document.getElementById("bp-mmd-zoom-label");
  var modalZoomOutBtn = document.getElementById("bp-mmd-zoom-out");
  var modalZoomInBtn = document.getElementById("bp-mmd-zoom-in");
  var modalZoomResetBtn = document.getElementById("bp-mmd-zoom-reset");
  var modalCopyBtn = document.getElementById("bp-mmd-copy");
  var modalCloseBtn = document.getElementById("bp-mmd-close");

  var defaultDocPath = META.default_doc || FLAT_ORDER[0] || "";
  var currentView = { kind: "doc", path: defaultDocPath };
  var lastDocPath = defaultDocPath;
  var toastTimer = null;
  var starterResetTimer = null;
  var starterOrigHtml = starterBtn ? starterBtn.innerHTML : "";
  var mermaidPromise = null;
  var mermaidCounter = 0;
  var modalZoom = 1;
  var modalPanX = 0;
  var modalPanY = 0;
  var modalNatW = 0;
  var modalNatH = 0;
  var modalSource = "";
  var modalTriggerBtn = null;
  var modalActiveBlock = null;
  var modalPrevOverflow = "";
  var modalDragging = false;
  var modalDragX = 0;
  var modalDragY = 0;
  var modalCopyTimer = null;

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function encodeDocPath(p) { return String(p || "").split("/").map(encodeURIComponent).join("/"); }
  function storageGet(k) { try { return window.localStorage.getItem(k); } catch (_) { return null; } }
  function storageSet(k, v) { try { window.localStorage.setItem(k, v); } catch (_) {} }

  function showToast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove("show"); }, 2200);
  }

  function copyViaTextarea(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;top:0;left:-9999px;font-size:12pt";
    document.body.appendChild(ta);
    var prev = document.activeElement, ok = false;
    try { ta.focus({ preventScroll: true }); } catch (_) { try { ta.focus(); } catch (__) {} }
    ta.select();
    try { ta.setSelectionRange(0, text.length); } catch (_) {}
    try { ok = Boolean(document.execCommand("copy")); } catch (_) { ok = false; }
    document.body.removeChild(ta);
    if (prev && typeof prev.focus === "function") try { prev.focus({ preventScroll: true }); } catch (_) {}
    return ok;
  }

  function copyText(text, successMsg, onResult) {
    if (!text) return;
    var done = typeof onResult === "function" ? onResult : function () {};
    var okMsg = successMsg || "Copied to clipboard";
    var hasClip = navigator.clipboard && typeof navigator.clipboard.writeText === "function";
    var preferAsync = !(window.location && window.location.protocol === "file:") && window.isSecureContext && hasClip;

    if (preferAsync) {
      navigator.clipboard.writeText(text).then(function () { showToast(okMsg); done(true); }).catch(function () {
        var ok = copyViaTextarea(text);
        showToast(ok ? okMsg : "Copy unavailable in this browser");
        done(ok);
      });
    } else if (copyViaTextarea(text)) {
      showToast(okMsg); done(true);
    } else if (hasClip) {
      navigator.clipboard.writeText(text).then(function () { showToast(okMsg); done(true); }).catch(function () {
        showToast("Copy unavailable in this browser"); done(false);
      });
    } else {
      showToast("Copy unavailable in this browser"); done(false);
    }
  }

  function normalizeTheme(v) { return v === "dark" ? "midnight" : (v === "light" ? "daylight" : (VALID_THEMES[v] ? v : DEFAULT_THEME)); }
  function getPreferredTheme() { var s = storageGet(THEME_KEY); return s ? normalizeTheme(s) : DEFAULT_THEME; }

  function applyTheme(theme, skipMermaid) {
    var resolved = normalizeTheme(theme);
    document.documentElement.setAttribute("data-theme", resolved);
    for (var i = 0; i < themeOptBtns.length; i++) {
      var isAct = themeOptBtns[i].getAttribute("data-theme-opt") === resolved;
      themeOptBtns[i].classList.toggle("active", isAct);
      themeOptBtns[i].setAttribute("aria-pressed", isAct ? "true" : "false");
    }
    if (!skipMermaid) renderMermaidBlocks(true);
  }

  function closeSidebar() {
    if (sidebarEl) sidebarEl.classList.remove("open");
    if (backdropEl) backdropEl.classList.remove("open");
  }

  function loadMermaidOnce() {
    if (mermaidPromise && typeof mermaidPromise.then === "function") return mermaidPromise;
    try {
      if (typeof navigator !== "undefined" && navigator.onLine === false) {
        mermaidPromise = Promise.resolve(null);
        return mermaidPromise;
      }
      var cdnUrl = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
      var imp = Promise.resolve()
        .then(function () { return import(cdnUrl); })
        .then(function (m) { return (m && m.default) ? m.default : m; })
        .catch(function () { return null; });
      var tmo = new Promise(function (r) { setTimeout(function () { r(null); }, 4500); });
      mermaidPromise = Promise.race([imp, tmo]).catch(function () { return null; });
    } catch (_) {
      mermaidPromise = Promise.resolve(null);
    }
    return mermaidPromise;
  }

  function renderMermaidBlocks(force) {
    try {
      if (!articleEl) return;
      var nodes = articleEl.querySelectorAll(".mermaid");
      if (!nodes.length) return;
      for (var i = 0; i < nodes.length; i++) {
        if (!nodes[i].dataset.mermaidSrc) nodes[i].dataset.mermaidSrc = (nodes[i].textContent || "").trim();
      }
      Promise.resolve(loadMermaidOnce()).then(function (api) {
        if (!api || typeof api.render !== "function") return;
        var mmdTheme = (document.documentElement.getAttribute("data-theme") || DEFAULT_THEME) === "daylight" ? "default" : "dark";
        try { api.initialize({ startOnLoad: false, securityLevel: "strict", theme: mmdTheme }); } catch (_) { return; }
        var cur = articleEl.querySelectorAll(".mermaid");
        for (var j = 0; j < cur.length; j++) {
          (function (el) {
            if (!force && el.classList.contains("mermaid-rendered")) return;
            var src = el.dataset.mermaidSrc || "";
            if (!src) return;
            mermaidCounter += 1;
            try {
              Promise.resolve(api.render("bp-mmd-" + mermaidCounter, src)).then(function (res) {
                if (res && res.svg) {
                  el.innerHTML = res.svg;
                  el.classList.add("mermaid-rendered");
                  var blk = el.closest(".mermaid-block");
                  if (blk) {
                    blk.classList.add("is-rendered");
                    if (isMermaidModalOpen() && modalActiveBlock === blk) {
                      populateModalContent(blk);
                      sizeModalSvg();
                      applyModalTransform();
                    }
                  }
                }
              }).catch(function () {});
            } catch (_) {}
          })(cur[j]);
        }
      }).catch(function () {});
    } catch (_) {}
  }

  function isMermaidModalOpen() {
    return Boolean(modalEl && modalEl.classList.contains("open"));
  }

  function getDiagramTitle(block) {
    var node = block ? block.previousElementSibling : null;
    while (node) {
      if (/^H[1-6]$/.test(node.tagName)) {
        var txt = (node.textContent || "").replace(/#\s*$/, "").trim();
        if (txt) return txt;
      }
      node = node.previousElementSibling;
    }
    var docT = docHeaderEl ? docHeaderEl.querySelector(".bp-doc-title") : null;
    return (docT && docT.textContent ? docT.textContent.trim() : "") || "Mermaid Diagram";
  }

  function getMermaidSource(block) {
    if (!block) return "";
    var mmd = block.querySelector(".mermaid");
    if (!mmd) return "";
    if (mmd.dataset && mmd.dataset.mermaidSrc) return mmd.dataset.mermaidSrc;
    var fb = mmd.querySelector("pre.mermaid-fallback code, pre code");
    return ((fb ? fb.textContent : mmd.textContent) || "").trim();
  }

  function applyModalTransform() {
    if (modalStageEl) {
      modalStageEl.style.transform = "translate(" + Math.round(modalPanX) + "px," + Math.round(modalPanY) + "px) scale(" + modalZoom + ")";
    }
    if (modalZoomLabelEl) {
      modalZoomLabelEl.textContent = Math.round(modalZoom * 100) + "%";
    }
  }

  function sizeModalSvg() {
    if (!modalStageEl) return;
    var svg = modalStageEl.querySelector("svg");
    if (!svg || !modalNatW || !modalNatH) return;
    var vpW = Math.max(240, (modalViewportEl ? modalViewportEl.clientWidth : window.innerWidth) - 56);
    var vpH = Math.max(180, (modalViewportEl ? modalViewportEl.clientHeight : window.innerHeight) - 56);
    var fit = Math.min(vpW / modalNatW, vpH / modalNatH);
    if (!isFinite(fit) || fit <= 0) fit = 1;
    fit = Math.min(fit, 2.2);
    var dispW = Math.max(120, Math.round(modalNatW * fit));
    var dispH = Math.max(80, Math.round(modalNatH * fit));
    svg.setAttribute("width", String(dispW));
    svg.setAttribute("height", String(dispH));
    svg.style.width = dispW + "px";
    svg.style.height = dispH + "px";
  }

  function resetModalView() {
    modalZoom = 1;
    modalPanX = 0;
    modalPanY = 0;
    sizeModalSvg();
    applyModalTransform();
  }

  function setModalZoom(nextZoom, pivotX, pivotY) {
    var clamped = Math.max(0.25, Math.min(5, Math.round(nextZoom * 100) / 100));
    if (clamped === modalZoom) return;
    if (typeof pivotX === "number" && typeof pivotY === "number" && isFinite(pivotX) && isFinite(pivotY)) {
      var ratio = clamped / modalZoom;
      modalPanX = pivotX - (pivotX - modalPanX) * ratio;
      modalPanY = pivotY - (pivotY - modalPanY) * ratio;
    }
    modalZoom = clamped;
    applyModalTransform();
  }

  function populateModalContent(block) {
    if (!modalStageEl || !block) return;
    var mmd = block.querySelector(".mermaid");
    var srcSvg = mmd ? mmd.querySelector("svg") : null;
    modalSource = getMermaidSource(block);
    modalStageEl.innerHTML = "";
    modalNatW = 0;
    modalNatH = 0;

    if (srcSvg) {
      var natW = 0, natH = 0;
      var vb = (srcSvg.getAttribute("viewBox") || "").trim().split(/[\s,]+/);
      if (vb.length === 4) {
        var vw = parseFloat(vb[2]), vh = parseFloat(vb[3]);
        if (isFinite(vw) && isFinite(vh) && vw > 0 && vh > 0) { natW = vw; natH = vh; }
      }
      if (!natW || !natH) {
        var r = srcSvg.getBoundingClientRect ? srcSvg.getBoundingClientRect() : null;
        if (r && r.width > 0 && r.height > 0) { natW = r.width; natH = r.height; }
      }
      if (!natW || !natH) {
        var aw = parseFloat(srcSvg.getAttribute("width") || ""), ah = parseFloat(srcSvg.getAttribute("height") || "");
        if (isFinite(aw) && aw > 0) natW = aw;
        if (isFinite(ah) && ah > 0) natH = ah;
      }
      if (!natW || !natH) { natW = 800; natH = 480; }
      modalNatW = natW;
      modalNatH = natH;

      var clone = srcSvg.cloneNode(true);
      var origId = clone.getAttribute("id");
      if (origId) {
        var cloneId = origId + "-fs";
        clone.setAttribute("id", cloneId);
        var styles = clone.querySelectorAll("style");
        var idRe = new RegExp("#" + origId.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "(?![A-Za-z0-9_-])", "g");
        for (var s = 0; s < styles.length; s++) {
          styles[s].textContent = (styles[s].textContent || "").replace(idRe, "#" + cloneId);
        }
      }
      if (!clone.getAttribute("viewBox")) {
        clone.setAttribute("viewBox", "0 0 " + natW + " " + natH);
      }
      clone.style.maxWidth = "none";
      clone.style.maxHeight = "none";
      clone.style.display = "block";
      modalStageEl.appendChild(clone);
      if (modalModeEl) {
        modalModeEl.textContent = "Mermaid";
        modalModeEl.classList.remove("is-offline");
      }
    } else {
      var wrap = document.createElement("div");
      wrap.className = "bp-modal-fallback";
      var cap = document.createElement("div");
      cap.className = "bp-modal-fallback-cap";
      cap.textContent = "Offline mode — diagram source (Mermaid)";
      var pre = document.createElement("pre");
      var code = document.createElement("code");
      code.textContent = modalSource || "(Empty Mermaid diagram)";
      pre.appendChild(code);
      wrap.appendChild(cap);
      wrap.appendChild(pre);
      modalStageEl.appendChild(wrap);
      if (modalModeEl) {
        modalModeEl.textContent = "Offline source";
        modalModeEl.classList.add("is-offline");
      }
    }
  }

  function openMermaidModal(block, triggerBtn) {
    if (!modalEl || !block) return;
    modalActiveBlock = block;
    modalTriggerBtn = triggerBtn || document.activeElement || null;
    if (modalCopyTimer) { clearTimeout(modalCopyTimer); modalCopyTimer = null; }
    if (modalCopyBtn) modalCopyBtn.textContent = "Copy";
    if (modalTitleEl) modalTitleEl.textContent = getDiagramTitle(block);
    populateModalContent(block);
    if (!isMermaidModalOpen()) {
      modalPrevOverflow = document.body.style.overflow || "";
      document.body.style.overflow = "hidden";
    }
    modalEl.classList.add("open");
    modalEl.setAttribute("aria-hidden", "false");
    resetModalView();
    if (modalCloseBtn && typeof modalCloseBtn.focus === "function") {
      try { modalCloseBtn.focus({ preventScroll: true }); } catch (_) { try { modalCloseBtn.focus(); } catch (__) {} }
    }
  }

  function closeMermaidModal() {
    if (!modalEl || !isMermaidModalOpen()) return;
    modalDragging = false;
    if (modalViewportEl) modalViewportEl.classList.remove("is-dragging");
    modalEl.classList.remove("open");
    modalEl.setAttribute("aria-hidden", "true");
    document.body.style.overflow = modalPrevOverflow;
    if (modalStageEl) modalStageEl.innerHTML = "";
    modalActiveBlock = null;
    var restore = modalTriggerBtn;
    modalTriggerBtn = null;
    if (restore && typeof restore.focus === "function" && document.contains(restore)) {
      try { restore.focus({ preventScroll: true }); } catch (_) { try { restore.focus(); } catch (__) {} }
    }
  }

  function renderSidebar() {
    if (decisionsBtn) decisionsBtn.classList.toggle("active", currentView.kind === "decisions");
    if (!navEl) return;
    var parts = [];
    GROUPS.forEach(function (g) {
      parts.push('<div class="bp-nav-group"><div class="bp-nav-group-title">' + escapeHtml(g.label) + '</div><ul class="bp-nav-list">');
      (g.items || []).forEach(function (relPath) {
        var doc = DOCS[relPath];
        if (!doc) return;
        var isAct = currentView.kind === "doc" && currentView.path === relPath;
        var sCls = doc.status ? "s-" + doc.status.toLowerCase().replace(/[^a-z0-9-]/g, "") : "";
        parts.push(
          '<li><a class="bp-nav-link' + (isAct ? " active" : "") + '" href="#doc/' + encodeDocPath(relPath) +
          '" data-nav-doc="' + escapeHtml(relPath) + '"><span class="bp-nav-link-text">' + escapeHtml(doc.title) + "</span>" +
          (doc.status ? '<span class="bp-status-dot ' + sCls + '" title="Status: ' + escapeHtml(doc.status) + '"></span>' : "") + "</a></li>"
        );
      });
      parts.push("</ul></div>");
    });
    navEl.innerHTML = parts.join("");
  }

  function renderDoc(relPath, anchorId) {
    var doc = DOCS[relPath];
    if (!doc) {
      var stripped = String(relPath || "").replace(/^okf\//, "");
      if (DOCS[stripped]) { relPath = stripped; doc = DOCS[stripped]; }
    }
    if (!doc) {
      if (FLAT_ORDER.length) { relPath = FLAT_ORDER[0]; doc = DOCS[relPath]; }
      else { renderEmptyState(); return; }
    }

    var sameDoc = currentView.kind === "doc" && currentView.path === relPath && articleEl && articleEl.getAttribute("data-rendered-doc") === relPath;
    currentView = { kind: "doc", path: relPath };
    lastDocPath = relPath;
    renderSidebar();
    closeSidebar();

    if (sameDoc) {
      if (anchorId) scrollToAnchor(anchorId);
      else window.scrollTo({ top: 0, behavior: "auto" });
      return;
    }

    var ribbon = [];
    if (doc.status) {
      ribbon.push('<span class="bp-badge bp-badge-status-' + doc.status.toLowerCase().replace(/[^a-z0-9-]/g, "") + '">' + escapeHtml(doc.status) + "</span>");
    }
    if (doc.verified_at) {
      ribbon.push('<span class="bp-badge">Verified ' + escapeHtml(doc.verified_at) + "</span>");
    }
    (doc.tags || []).forEach(function (tag) {
      ribbon.push('<button type="button" class="bp-tag-btn" data-filter-tag="' + escapeHtml(tag) + '">#' + escapeHtml(tag) + "</button>");
    });

    // Collapsed Doc Info disclosure for developer/CI metadata (type, TTL, source path, covers globs)
    var infoRows = [];
    if (doc.repo_path) infoRows.push('<div class="bp-doc-info-row"><span class="bp-doc-info-key">Source</span><span class="bp-covers-pill">' + escapeHtml(doc.repo_path) + "</span></div>");
    if (doc.type) infoRows.push('<div class="bp-doc-info-row"><span class="bp-doc-info-key">Type</span><span>' + escapeHtml(doc.type) + "</span></div>");
    if (doc.stale_after) infoRows.push('<div class="bp-doc-info-row"><span class="bp-doc-info-key">Cadence</span><span>' + escapeHtml(doc.stale_after) + "</span></div>");
    if (doc.covers && doc.covers.length) {
      infoRows.push('<div class="bp-doc-info-row"><span class="bp-doc-info-key">Covers</span>' +
        doc.covers.map(function (c) { return '<span class="bp-covers-pill">' + escapeHtml(c) + "</span>"; }).join("") + "</div>");
    }
    var docInfoHtml = infoRows.length
      ? '<details class="bp-doc-info"><summary>Doc Info</summary><div class="bp-doc-info-body">' + infoRows.join("") + "</div></details>"
      : "";

    if (docHeaderEl) {
      docHeaderEl.innerHTML =
        '<div class="bp-doc-kicker"><span>' + escapeHtml(doc.group_label || "Document") + "</span></div>" +
        '<h1 class="bp-doc-title">' + escapeHtml(doc.title) + "</h1>" +
        (doc.description ? '<p class="bp-doc-desc">' + escapeHtml(doc.description) + "</p>" : "") +
        (ribbon.length ? '<div class="bp-meta-ribbon">' + ribbon.join("") + "</div>" : "") +
        docInfoHtml;

      var tagBtns = docHeaderEl.querySelectorAll("[data-filter-tag]");
      for (var b = 0; b < tagBtns.length; b++) {
        tagBtns[b].addEventListener("click", function (ev) {
          ev.stopPropagation();
          var val = ev.currentTarget.getAttribute("data-filter-tag") || "";
          if (searchInput) { searchInput.value = val; searchInput.focus(); runSearch(val); }
        });
      }
    }

    if (articleEl) {
      articleEl.innerHTML = DOC_HTML[relPath] || "<p><em>Empty document.</em></p>";
      articleEl.setAttribute("data-rendered-doc", relPath);
    }
    wireCodeCopyButtons();
    renderToc(doc, relPath);
    renderPager(relPath);
    renderMermaidBlocks(false);
    if (anchorId) scrollToAnchor(anchorId);
    else window.scrollTo({ top: 0, behavior: "auto" });
  }

  function wireCodeCopyButtons() {
    if (!articleEl) return;
    var btns = articleEl.querySelectorAll(".copy-code-btn");
    for (var i = 0; i < btns.length; i++) {
      btns[i].addEventListener("click", function (ev) {
        var btn = ev.currentTarget, box = btn.closest(".code-block, .mermaid-block");
        if (!box) return;
        var mmd = box.querySelector(".mermaid"), codeEl = box.querySelector("pre code");
        var text = mmd ? (mmd.dataset.mermaidSrc || mmd.textContent || "") : (codeEl ? codeEl.textContent : "");
        copyText(text, "Code copied!", function (ok) {
          if (!ok) return;
          btn.textContent = "Copied";
          setTimeout(function () { btn.textContent = "Copy"; }, 1400);
        });
      });
    }
  }

  function scrollToAnchor(rawAnchor) {
    if (!rawAnchor) return;
    var decoded = rawAnchor;
    try { decoded = decodeURIComponent(rawAnchor); } catch (_) {}
    var target = document.getElementById(decoded) || document.getElementById(decoded.toLowerCase());
    if (!target && articleEl) {
      var want = decoded.toUpperCase(), nodes = articleEl.querySelectorAll("[data-decision-id]");
      for (var i = 0; i < nodes.length; i++) {
        if ((nodes[i].getAttribute("data-decision-id") || "").toUpperCase() === want) { target = nodes[i]; break; }
      }
    }
    if (target) {
      try { target.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (_) { target.scrollIntoView(true); }
      target.classList.remove("bp-target-flash");
      void target.offsetWidth;
      target.classList.add("bp-target-flash");
    }
  }

  function renderToc(doc, relPath) {
    if (!tocNavEl || !tocWrapEl) return;
    var items = (doc.headings || []).filter(function (h) { return h.level === 2 || h.level === 3; });
    if (items.length < 2) { tocWrapEl.style.visibility = "hidden"; tocNavEl.innerHTML = ""; return; }
    tocWrapEl.style.visibility = "visible";
    tocNavEl.innerHTML = '<div class="bp-toc-title">On this page</div><ul class="bp-toc-list">' +
      items.map(function (h) {
        return '<li><a class="bp-toc-link lvl-' + h.level + '" href="#doc/' + encodeDocPath(relPath) + "#" + encodeURIComponent(h.id) + '">' + escapeHtml(h.text) + "</a></li>";
      }).join("") + "</ul>";
  }

  function renderPager(relPath) {
    if (!docPagerEl) return;
    var idx = FLAT_ORDER.indexOf(relPath);
    if (idx === -1 || FLAT_ORDER.length < 2) { docPagerEl.innerHTML = ""; return; }
    var parts = [], prev = idx > 0 ? FLAT_ORDER[idx - 1] : null, next = idx < FLAT_ORDER.length - 1 ? FLAT_ORDER[idx + 1] : null;
    if (prev && DOCS[prev]) parts.push('<a class="bp-pager-link prev" href="#doc/' + encodeDocPath(prev) + '"><span class="bp-pager-dir">&larr; Previous</span><span class="bp-pager-title">' + escapeHtml(DOCS[prev].title) + "</span></a>");
    if (next && DOCS[next]) parts.push('<a class="bp-pager-link next" href="#doc/' + encodeDocPath(next) + '"><span class="bp-pager-dir">Next &rarr;</span><span class="bp-pager-title">' + escapeHtml(DOCS[next].title) + "</span></a>");
    docPagerEl.innerHTML = parts.join("");
  }

  function renderDecisionsView(bucketFilter) {
    currentView = { kind: "decisions", path: "" };
    if (articleEl) articleEl.removeAttribute("data-rendered-doc");
    renderSidebar();
    closeSidebar();
    if (tocWrapEl) tocWrapEl.style.visibility = "hidden";
    if (docPagerEl) docPagerEl.innerHTML = "";

    var active = bucketFilter || "ALL";
    var pendingCount = DECISIONS.filter(function (d) { return d.needs_signoff; }).length;
    var counts = Object.create(null);
    DECISIONS.forEach(function (d) { if (d.bucket) counts[d.bucket] = (counts[d.bucket] || 0) + 1; });

    if (docHeaderEl) {
      docHeaderEl.innerHTML =
        '<div class="bp-doc-kicker"><span>Decision Register</span><span>' + DECISIONS.length + " recorded" +
        (pendingCount ? " · " + pendingCount + " awaiting sign-off" : "") + "</span></div>" +
        '<h1 class="bp-doc-title">Project Decisions &amp; Sign-Offs</h1>' +
        '<p class="bp-doc-desc">Key architectural, scope, and governance decisions. Items awaiting client sign-off are pinned first.</p>';
    }

    var pills = '<div class="bp-decisions-toolbar">' +
      '<button type="button" class="bp-filter-pill' + (active === "ALL" ? " active" : "") + '" data-dec-filter="ALL">All (' + DECISIONS.length + ")</button>" +
      BUCKET_ORDER.filter(function (b) { return counts[b] > 0; }).map(function (b) {
        var extra = b === "Needs Sign-Off" ? " pill-signoff" : "";
        return '<button type="button" class="bp-filter-pill' + extra + (active === b ? " active" : "") + '" data-dec-filter="' + escapeHtml(b) + '">' + escapeHtml(b) + " (" + counts[b] + ")</button>";
      }).join("") + "</div>";

    var filtered = (active === "ALL" ? DECISIONS.slice() : DECISIONS.filter(function (d) { return d.bucket === active; }));
    // Pin Needs Sign-Off cards to the top while preserving D-XX order within each tier
    var pinned = filtered.filter(function (d) { return d.needs_signoff; });
    var rest = filtered.filter(function (d) { return !d.needs_signoff; });
    var ordered = pinned.concat(rest);

    var cards = ordered.length
      ? '<div class="bp-decision-grid">' + ordered.map(function (d) {
          var badgeLabel = d.needs_signoff ? "Needs Sign-Off" : (d.bucket || d.status);
          var showNote = d.status && d.status !== badgeLabel;
          var metaLines = [];
          if (d.owner) metaLines.push("<div><strong>Owner:</strong> " + escapeHtml(d.owner) + "</div>");
          if (d.recommended) metaLines.push("<div><strong>Recommended:</strong> " + escapeHtml(d.recommended) + "</div>");
          if (d.impact) metaLines.push("<div><strong>Impact:</strong> " + escapeHtml(d.impact) + "</div>");
          return (
            '<a class="bp-decision-card' + (d.needs_signoff ? " needs-signoff" : "") + '" href="#doc/' + encodeDocPath(d.doc_path) + "#" + encodeURIComponent(d.anchor) + '">' +
            '<div class="bp-decision-card-top"><span class="bp-decision-id">' + escapeHtml(d.id) + "</span>" +
            (badgeLabel ? '<span class="bp-badge' + (d.needs_signoff ? " bp-badge-signoff" : "") + '">' + escapeHtml(badgeLabel) + "</span>" : "") + "</div>" +
            '<div class="bp-decision-title">' + escapeHtml(d.title) + "</div>" +
            (showNote ? '<div class="bp-decision-status-note">' + escapeHtml(d.status) + "</div>" : "") +
            (metaLines.length ? '<div class="bp-decision-meta">' + metaLines.join("") + "</div>" : "") +
            (d.summary ? '<div class="bp-decision-summary">' + escapeHtml(d.summary) + "</div>" : "") + "</a>"
          );
        }).join("") + "</div>"
      : "<p>No decisions match this filter.</p>";

    if (articleEl) {
      articleEl.innerHTML = pills + cards;
      var fBtns = articleEl.querySelectorAll("[data-dec-filter]");
      for (var i = 0; i < fBtns.length; i++) {
        fBtns[i].addEventListener("click", function (ev) {
          renderDecisionsView(ev.currentTarget.getAttribute("data-dec-filter") || "ALL");
        });
      }
    }
    window.scrollTo({ top: 0, behavior: "auto" });
  }

  function renderEmptyState() {
    if (docHeaderEl) docHeaderEl.innerHTML = '<h1 class="bp-doc-title">No Documents Found</h1>';
    if (articleEl) { articleEl.removeAttribute("data-rendered-doc"); articleEl.innerHTML = "<p>Add Markdown files under <code>okf/</code> and rebuild the viewer.</p>"; }
  }

  function highlightTerms(text, terms) {
    var raw = String(text == null ? "" : text);
    var clean = (terms || []).filter(Boolean).sort(function (a, b) { return b.length - a.length; }).map(function (t) { return t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); });
    if (!clean.length) return escapeHtml(raw);
    var re = new RegExp("(" + clean.join("|") + ")", "gi"), out = "", last = 0, m;
    while ((m = re.exec(raw)) !== null) {
      if (!m[0].length) { re.lastIndex += 1; continue; }
      out += escapeHtml(raw.slice(last, m.index)) + "<mark>" + escapeHtml(m[0]) + "</mark>";
      last = m.index + m[0].length;
    }
    return out + escapeHtml(raw.slice(last));
  }

  function makeSnippet(plain, terms) {
    var lower = plain.toLowerCase(), pos = -1;
    for (var i = 0; i < terms.length; i++) {
      var idx = lower.indexOf(terms[i]);
      if (idx !== -1 && (pos === -1 || idx < pos)) pos = idx;
    }
    var start = pos > 48 ? pos - 48 : 0, slice = plain.slice(start, start + 180);
    if (start > 0) slice = "\u2026" + slice;
    if (start + 180 < plain.length) slice += "\u2026";
    return highlightTerms(slice, terms);
  }

  function runSearch(rawQuery) {
    if (!searchResultsEl) return;
    var q = String(rawQuery || "").trim().toLowerCase();
    if (!q) { searchResultsEl.classList.remove("open"); searchResultsEl.innerHTML = ""; return; }
    var terms = q.split(/\s+/).filter(Boolean), scored = [];

    FLAT_ORDER.forEach(function (relPath) {
      var doc = DOCS[relPath];
      if (!doc) return;
      var tL = (doc.title || "").toLowerCase(), dL = (doc.description || "").toLowerCase();
      var gL = (doc.tags || []).join(" ").toLowerCase(), pL = relPath.toLowerCase(), bL = (doc.plain_text || "").toLowerCase();
      var all = tL + " " + dL + " " + gL + " " + pL + " " + bL;
      if (!terms.every(function (t) { return all.indexOf(t) !== -1; })) return;
      var score = 0;
      terms.forEach(function (t) {
        if (tL.indexOf(t) !== -1) score += 12;
        if (gL.indexOf(t) !== -1) score += 8;
        if (dL.indexOf(t) !== -1) score += 6;
        if (pL.indexOf(t) !== -1) score += 5;
        if (bL.indexOf(t) !== -1) score += 2;
      });
      scored.push({ doc: doc, relPath: relPath, score: score });
    });

    var decMatches = DECISIONS.filter(function (d) {
      var blob = (d.id + " " + d.title + " " + d.summary + " " + d.status + " " + d.bucket + " " + (d.owner || "")).toLowerCase();
      return terms.every(function (t) { return blob.indexOf(t) !== -1; });
    }).slice(0, 4);

    scored.sort(function (a, b) { return b.score - a.score; });

    var parts = decMatches.map(function (d) {
      return (
        '<a class="bp-search-item" href="#doc/' + encodeDocPath(d.doc_path) + "#" + encodeURIComponent(d.anchor) + '">' +
        '<div class="bp-search-item-head"><span class="bp-search-item-title">' + highlightTerms(d.id + ": " + d.title, terms) +
        '</span><span class="bp-search-item-meta">' + escapeHtml(d.needs_signoff ? "Needs Sign-Off" : "Decision") + "</span></div>" +
        (d.summary ? '<div class="bp-search-snippet">' + highlightTerms(d.summary, terms) + "</div>" : "") + "</a>"
      );
    });
    scored.slice(0, 10).forEach(function (entry) {
      var d = entry.doc;
      var src = (d.plain_text && terms.some(function (t) { return d.plain_text.toLowerCase().indexOf(t) !== -1; }))
        ? d.plain_text : (d.description || d.plain_text || "");
      parts.push(
        '<a class="bp-search-item" href="#doc/' + encodeDocPath(entry.relPath) + '">' +
        '<div class="bp-search-item-head"><span class="bp-search-item-title">' + highlightTerms(d.title, terms) +
        '</span><span class="bp-search-item-meta">' + escapeHtml(entry.relPath) + "</span></div>" +
        '<div class="bp-search-snippet">' + makeSnippet(src, terms) + "</div></a>"
      );
    });

    searchResultsEl.innerHTML = parts.length ? parts.join("") : '<div class="bp-search-empty">No matching documents found.</div>';
    searchResultsEl.classList.add("open");
  }

  function handleRoute() {
    closeMermaidModal();
    var rawHash = (window.location.hash || "").replace(/^#/, "");
    if (!rawHash) { renderDoc(defaultDocPath, ""); return; }
    if (rawHash === "decisions") { renderDecisionsView("ALL"); return; }
    if (rawHash.indexOf("doc/") === 0) {
      var rest = rawHash.slice(4), hp = rest.indexOf("#");
      var docPath = hp === -1 ? rest : rest.slice(0, hp), anchor = hp === -1 ? "" : rest.slice(hp + 1);
      try { docPath = decodeURIComponent(docPath); } catch (_) {}
      renderDoc(docPath, anchor);
      return;
    }
    if (currentView.kind === "doc" && currentView.path) scrollToAnchor(rawHash);
    else renderDoc(defaultDocPath, rawHash);
  }

  // Bind ALL interactive listeners BEFORE initial render / optional async work
  for (var i = 0; i < themeOptBtns.length; i++) {
    themeOptBtns[i].addEventListener("click", function (ev) {
      var picked = ev.currentTarget.getAttribute("data-theme-opt") || DEFAULT_THEME;
      storageSet(THEME_KEY, picked);
      applyTheme(picked, false);
    });
  }
  if (menuBtn) {
    menuBtn.addEventListener("click", function () {
      if (sidebarEl) sidebarEl.classList.toggle("open");
      if (backdropEl) backdropEl.classList.toggle("open");
    });
  }
  if (backdropEl) backdropEl.addEventListener("click", closeSidebar);
  if (starterBtn && STARTER_PROMPT) {
    starterBtn.addEventListener("click", function () {
      copyText(STARTER_PROMPT, "AI Prompt copied!", function (ok) {
        if (!ok) return;
        starterBtn.textContent = "Copied!";
        if (starterResetTimer) clearTimeout(starterResetTimer);
        starterResetTimer = setTimeout(function () { starterBtn.innerHTML = starterOrigHtml; }, 1800);
      });
    });
  }
  if (decisionsBtn) {
    decisionsBtn.addEventListener("click", function () {
      window.location.hash = currentView.kind === "decisions" ? "#doc/" + encodeDocPath(lastDocPath || defaultDocPath) : "#decisions";
    });
  }
  if (searchInput) {
    searchInput.addEventListener("input", function () { runSearch(searchInput.value); });
    searchInput.addEventListener("focus", function () { if (searchInput.value.trim()) runSearch(searchInput.value); });
  }
  if (searchResultsEl) {
    searchResultsEl.addEventListener("click", function (ev) {
      if (ev.target && typeof ev.target.closest === "function" && ev.target.closest(".bp-search-item")) searchResultsEl.classList.remove("open");
    });
  }
  document.addEventListener("click", function (ev) {
    var tgt = ev.target;
    if (!tgt || typeof tgt.closest !== "function") return;
    if (searchResultsEl && !tgt.closest(".bp-header-center") && !tgt.closest("[data-filter-tag]")) searchResultsEl.classList.remove("open");
    var link = tgt.closest('a[href^="#"]');
    if (link && link.getAttribute("href") === window.location.hash) { ev.preventDefault(); handleRoute(); }
  });
  if (articleEl) {
    articleEl.addEventListener("click", function (ev) {
      var tgt = ev.target;
      if (!tgt || typeof tgt.closest !== "function") return;
      var fsBtn = tgt.closest(".mermaid-fullscreen-btn");
      if (!fsBtn) return;
      var blk = fsBtn.closest(".mermaid-block");
      if (blk) openMermaidModal(blk, fsBtn);
    });
  }
  if (modalEl) {
    modalEl.addEventListener("click", function (ev) {
      if (ev.target === modalEl) closeMermaidModal();
    });
  }
  if (modalCloseBtn) modalCloseBtn.addEventListener("click", closeMermaidModal);
  if (modalZoomInBtn) modalZoomInBtn.addEventListener("click", function () { setModalZoom(modalZoom + 0.25); });
  if (modalZoomOutBtn) modalZoomOutBtn.addEventListener("click", function () { setModalZoom(modalZoom - 0.25); });
  if (modalZoomResetBtn) modalZoomResetBtn.addEventListener("click", resetModalView);
  if (modalCopyBtn) {
    modalCopyBtn.addEventListener("click", function () {
      var src = modalSource || (modalActiveBlock ? getMermaidSource(modalActiveBlock) : "");
      copyText(src, "Diagram source copied!", function (ok) {
        if (!ok) return;
        modalCopyBtn.textContent = "Copied";
        if (modalCopyTimer) clearTimeout(modalCopyTimer);
        modalCopyTimer = setTimeout(function () { modalCopyBtn.textContent = "Copy"; }, 1400);
      });
    });
  }
  if (modalViewportEl) {
    modalViewportEl.addEventListener("wheel", function (ev) {
      if (!isMermaidModalOpen()) return;
      ev.preventDefault();
      var r = modalViewportEl.getBoundingClientRect();
      var cx = (ev.clientX || ev.clientY) ? (ev.clientX - (r.left + r.width / 2)) : 0;
      var cy = (ev.clientX || ev.clientY) ? (ev.clientY - (r.top + r.height / 2)) : 0;
      var factor = ev.deltaY < 0 ? 1.15 : (1 / 1.15);
      setModalZoom(modalZoom * factor, cx, cy);
    }, { passive: false });
    modalViewportEl.addEventListener("mousedown", function (ev) {
      if (!isMermaidModalOpen() || ev.button !== 0) return;
      if (ev.target && typeof ev.target.closest === "function" && ev.target.closest(".bp-modal-fallback")) return;
      ev.preventDefault();
      modalDragging = true;
      modalDragX = ev.clientX - modalPanX;
      modalDragY = ev.clientY - modalPanY;
      modalViewportEl.classList.add("is-dragging");
    });
    modalViewportEl.addEventListener("dblclick", function (ev) {
      if (!isMermaidModalOpen()) return;
      if (ev.target && typeof ev.target.closest === "function" && ev.target.closest(".bp-modal-fallback")) return;
      resetModalView();
    });
  }
  window.addEventListener("mousemove", function (ev) {
    if (!modalDragging) return;
    modalPanX = ev.clientX - modalDragX;
    modalPanY = ev.clientY - modalDragY;
    applyModalTransform();
  });
  function stopModalDrag() {
    if (!modalDragging) return;
    modalDragging = false;
    if (modalViewportEl) modalViewportEl.classList.remove("is-dragging");
  }
  window.addEventListener("mouseup", stopModalDrag);
  window.addEventListener("blur", stopModalDrag);
  window.addEventListener("resize", function () {
    if (isMermaidModalOpen()) sizeModalSvg();
  });
  document.addEventListener("keydown", function (ev) {
    if (isMermaidModalOpen()) {
      if (ev.key === "Escape") { ev.preventDefault(); closeMermaidModal(); }
      else if (ev.key === "+" || ev.key === "=") { ev.preventDefault(); setModalZoom(modalZoom + 0.25); }
      else if (ev.key === "-" || ev.key === "_") { ev.preventDefault(); setModalZoom(modalZoom - 0.25); }
      else if (ev.key === "0") { ev.preventDefault(); resetModalView(); }
      return;
    }
    if (ev.key === "Escape") {
      if (searchResultsEl) searchResultsEl.classList.remove("open");
      if (searchInput && document.activeElement === searchInput) searchInput.blur();
      closeSidebar();
    } else if (
      (ev.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || "")) ||
      ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k")
    ) {
      if (searchInput) { ev.preventDefault(); searchInput.focus(); searchInput.select(); }
    }
  });
  window.addEventListener("hashchange", handleRoute);

  applyTheme(getPreferredTheme(), true);
  try { handleRoute(); } catch (_) { renderEmptyState(); }
})();
""".strip()


def _render_html_document(
    *,
    site_title: str,
    subtitle: str,
    docs: list[DocRecord],
    groups: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    starter_prompt: str | None,
    default_doc: str,
    default_theme: str,
    accent: str,
    bg: str,
    ink: str,
    dark_bg: str,
    attribution: bool,
    tier: str,
) -> str:
    css = (
        _CSS_TEMPLATE.replace("__ACCENT__", accent)
        .replace("__BG__", bg)
        .replace("__INK__", ink)
        .replace("__DARK_BG__", dark_bg)
    )

    docs_map: dict[str, dict[str, Any]] = {}
    doc_by_path: dict[str, DocRecord] = {}
    for d in docs:
        doc_by_path[d.rel_path] = d
        docs_map[d.rel_path] = {
            "rel_path": d.rel_path, "repo_path": d.repo_path, "title": d.title,
            "description": d.description, "type": d.doc_type, "status": d.status,
            "verified_at": d.verified_at, "stale_after": d.stale_after, "okf_version": d.okf_version,
            "tags": d.tags, "covers": d.covers, "headings": d.headings,
            "plain_text": d.plain_text, "group_id": d.group_id, "group_label": d.group_label,
        }

    pending_signoff = sum(1 for d in decisions if d.get("needs_signoff"))
    payload = {
        "meta": {
            "title": site_title, "subtitle": subtitle, "tier": tier,
            "default_doc": default_doc, "default_theme": default_theme,
            "doc_count": len(docs), "decision_count": len(decisions),
            "pending_signoff_count": pending_signoff,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "starter_prompt": starter_prompt,
        "groups": groups,
        "decisions": decisions,
        "docs": docs_map,
    }
    safe_json = _safe_json_for_script(payload)

    initial_rec = doc_by_path.get(default_doc)
    initial_html = initial_rec.html_body if initial_rec else "<p>No documents found.</p>"
    initial_title = initial_rec.title if initial_rec else site_title
    template_blocks = "".join(
        f'<template class="okf-doc-tpl" data-doc="{html.escape(d.rel_path, quote=True)}">{d.html_body}</template>'
        for d in docs if d.rel_path != default_doc
    )

    esc_title, esc_sub = html.escape(site_title, quote=True), html.escape(subtitle, quote=True)
    page_title = esc_title if "knowledge base" in site_title.lower() else f"{esc_title} — Knowledge Base"
    logo_svg = _build_tao_blueprint_svg(inline=True)
    favicon_uri = "data:image/svg+xml," + quote(_build_tao_blueprint_svg(inline=False), safe="")

    decisions_btn_html = ""
    if decisions:
        signoff_pill = f'<span class="bp-signoff-badge">Needs Sign-Off ({pending_signoff})</span>' if pending_signoff else ""
        btn_cls = "bp-btn bp-btn-decisions has-signoff" if pending_signoff else "bp-btn bp-btn-decisions"
        decisions_btn_html = (
            f'<button type="button" id="bp-decisions-btn" class="{btn_cls}" '
            f'title="Browse recorded project decisions and client sign-off items">'
            f'<span class="bp-btn-label-hide-sm">Decisions</span>'
            f'<span class="bp-count-badge">{len(decisions)}</span>{signoff_pill}</button>'
        )

    starter_btn_html = (
        '<button type="button" id="bp-starter-btn" class="bp-btn" '
        'title="Copy starter prompt with project context for Claude, Copilot, Cursor, or Antigravity">'
        '<span>Copy AI Prompt</span></button>'
        if starter_prompt else ""
    )
    footer_html = '<footer class="bp-footer">Structured with Boostao Blueprint (OKF v0.3)</footer>' if attribution else ""

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="{html.escape(default_theme, quote=True)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="{favicon_uri}">
<title>{page_title}</title>
<style>
{css}
</style>
</head>
<body>
<header class="bp-header">
  <div class="bp-header-left">
    <button type="button" id="bp-menu-btn" class="bp-menu-btn" aria-label="Toggle navigation">&#9776;</button>
    <a class="bp-brand" href="#doc/{quote(default_doc, safe='/._-')}">
      {logo_svg}
      <span class="bp-brand-text">
        <span class="bp-brand-title">{esc_title}</span>
        {f'<span class="bp-brand-sub">{esc_sub}</span>' if esc_sub else ''}
      </span>
    </a>
  </div>
  <div class="bp-header-center">
    <div class="bp-search-wrap">
      <span class="bp-search-icon" aria-hidden="true">&#128269;</span>
      <input type="search" id="bp-search-input" class="bp-search-input" placeholder="Search docs, tags, decisions..." autocomplete="off" aria-label="Search knowledge base">
      <span class="bp-search-kbd" aria-hidden="true">/</span>
    </div>
    <div id="bp-search-results" class="bp-search-results" role="listbox" aria-label="Search results"></div>
  </div>
  <div class="bp-header-actions">
    {decisions_btn_html}
    {starter_btn_html}
    <div id="bp-theme-switcher" class="bp-theme-switcher" role="group" aria-label="Color theme">
      <button type="button" class="bp-theme-opt" data-theme-opt="midnight" aria-pressed="false" title="Boostao Midnight"><span class="bp-swatch sw-midnight" aria-hidden="true"></span><span>Midnight</span></button>
      <button type="button" class="bp-theme-opt" data-theme-opt="blueprint" aria-pressed="false" title="Boostao Blueprint"><span class="bp-swatch sw-blueprint" aria-hidden="true"></span><span>Blueprint</span></button>
      <button type="button" class="bp-theme-opt" data-theme-opt="daylight" aria-pressed="false" title="Boostao Daylight Cream"><span class="bp-swatch sw-daylight" aria-hidden="true"></span><span>Daylight</span></button>
    </div>
  </div>
</header>

<div id="bp-backdrop" class="bp-sidebar-backdrop"></div>

<div class="bp-shell">
  <aside id="bp-sidebar" class="bp-sidebar" aria-label="Knowledge Base Navigation">
    <nav id="bp-nav"></nav>
  </aside>

  <main class="bp-main">
    <div class="bp-doc-card">
      <div id="doc-header" class="bp-doc-header">
        <h1 class="bp-doc-title">{html.escape(initial_title, quote=True)}</h1>
      </div>
      <article id="doc-article" class="bp-article" data-initial-doc="{html.escape(default_doc, quote=True)}">{initial_html}</article>
    </div>
    <nav id="doc-pager" class="bp-pager" aria-label="Document pagination"></nav>
    {footer_html}
  </main>

  <aside id="bp-toc" class="bp-toc" aria-label="Table of contents">
    <nav id="bp-toc-nav"></nav>
  </aside>
</div>

<div id="bp-mermaid-modal" class="bp-modal" role="dialog" aria-modal="true" aria-hidden="true" aria-labelledby="bp-mermaid-modal-title">
  <div class="bp-modal-dialog">
    <div class="bp-modal-bar">
      <div class="bp-modal-heading">
        <span id="bp-mermaid-modal-title" class="bp-modal-title">Mermaid Diagram</span>
        <span id="bp-mermaid-modal-mode" class="bp-modal-pill">Mermaid</span>
      </div>
      <div class="bp-modal-controls">
        <div class="bp-modal-zoom-group" role="group" aria-label="Diagram zoom controls">
          <button type="button" id="bp-mmd-zoom-out" class="bp-modal-btn" data-mmd-action="zoom-out" aria-label="Zoom out" title="Zoom out (-)">&#8722;</button>
          <span id="bp-mmd-zoom-label" class="bp-modal-zoom-readout" aria-live="polite">100%</span>
          <button type="button" id="bp-mmd-zoom-in" class="bp-modal-btn" data-mmd-action="zoom-in" aria-label="Zoom in" title="Zoom in (+)">+</button>
          <button type="button" id="bp-mmd-zoom-reset" class="bp-modal-btn" data-mmd-action="reset" aria-label="Fit and reset zoom" title="Fit diagram to view (0)">Reset</button>
        </div>
        <button type="button" id="bp-mmd-copy" class="bp-modal-btn" data-mmd-action="copy" aria-label="Copy Mermaid source" title="Copy Mermaid source">Copy</button>
        <button type="button" id="bp-mmd-close" class="bp-modal-btn bp-modal-close" data-mmd-action="close" aria-label="Close fullscreen diagram" title="Close (Esc)"><span aria-hidden="true">&#215;</span><span class="bp-btn-label-hide-sm">Close</span></button>
      </div>
    </div>
    <div id="bp-mermaid-viewport" class="bp-modal-viewport">
      <div id="bp-mermaid-stage" class="bp-modal-stage"></div>
      <div class="bp-modal-hint" aria-hidden="true">Scroll to zoom · Drag to pan · Esc to close</div>
    </div>
  </div>
</div>

<div id="bp-toast" class="bp-toast" role="status" aria-live="polite"></div>

{template_blocks}

<script id="okf-data" type="application/json">{safe_json}</script>
<script>
{_JS_TEMPLATE}
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Public Build API & Standalone CLI
# ---------------------------------------------------------------------------


def build_viewer(
    repo_root: Path,
    output_dir: Path | None = None,
    *,
    config_path: Path | None = None,
    title: str | None = None,
) -> Path:
    """Build a self-contained static HTML OKF v0.3 viewer and return path to index.html."""
    root = Path(repo_root)
    if not root.exists():
        raise FileNotFoundError(f"Repository root does not exist: {root}")
    root_resolved = root.resolve()

    cfg = load_config(root_resolved, config_path=config_path)
    project_cfg, paths_cfg, viewer_cfg = cfg.get("project", {}), cfg.get("paths", {}), cfg.get("viewer", {})

    okf_dir_rel = str(paths_cfg.get("okf_dir", "okf")).strip("/") or "okf"
    okf_dir = root_resolved / okf_dir_rel
    repo_url = _normalize_repo_url(project_cfg.get("repo"))

    md_files = _collect_okf_markdown_files(okf_dir, list(paths_cfg.get("prune_dirs", [])))
    known_docs = {p.relative_to(okf_dir).as_posix() for p in md_files}

    docs: list[DocRecord] = []
    index_raw_text: str | None = None

    for md_path in md_files:
        rel_posix = md_path.relative_to(okf_dir).as_posix()
        repo_posix = md_path.relative_to(root_resolved).as_posix()
        raw = md_path.read_text(encoding="utf-8", errors="replace")

        if rel_posix == "index.md" or (index_raw_text is None and rel_posix == "00_index.md"):
            index_raw_text = raw

        fm, body, _ = parse_yaml_frontmatter(raw)
        fm_dict = fm if isinstance(fm, dict) else {}

        rendered_html, headings = markdown_to_html(
            body, current_doc=rel_posix, known_docs=known_docs,
            okf_dir_posix=okf_dir_rel, repo_url=repo_url,
            doc_dir=md_path.parent, repo_root=root_resolved,
        )

        fm_title = str(fm_dict.get("title", "")).strip()
        first_h1 = next((str(h["text"]) for h in headings if h["level"] == 1 and h["text"]), "")
        doc_title = fm_title or first_h1 or _humanize_name(PurePosixPath(rel_posix).name)

        # Suppress redundant leading <h1> in article body when #doc-header already displays it
        m_lead_h1 = re.match(r"^\s*<h1\b[^>]*>.*?</h1>\s*", rendered_html, re.S)
        if m_lead_h1 and first_h1:
            norm_title = re.sub(r"[^a-z0-9]+", " ", doc_title.lower()).strip()
            norm_h1 = re.sub(r"[^a-z0-9]+", " ", first_h1.lower()).strip()
            if (not fm_title) or (norm_title and norm_h1 and (norm_title == norm_h1 or norm_title in norm_h1 or norm_h1 in norm_title)):
                rendered_html = rendered_html[m_lead_h1.end() :]

        docs.append(
            DocRecord(
                rel_path=rel_posix, repo_path=repo_posix, title=doc_title,
                description=str(fm_dict.get("description", "")).strip(),
                doc_type=str(fm_dict.get("type", "")).strip(),
                status=str(fm_dict.get("status", "")).strip(),
                verified_at=str(fm_dict.get("verified_at", "")).strip(),
                stale_after=str(fm_dict.get("stale_after", "")).strip(),
                okf_version=str(fm_dict.get("okf_version", "")).strip(),
                tags=_coerce_str_list(fm_dict.get("tags")),
                covers=_coerce_str_list(fm_dict.get("covers")),
                sources=fm_dict.get("sources") if isinstance(fm_dict.get("sources"), list) else [],
                frontmatter=fm_dict, raw_body=body, html_body=rendered_html,
                plain_text=_extract_plain_text(rendered_html), headings=headings,
            )
        )

    group_buckets: dict[str, tuple[int, str, list[DocRecord]]] = {}
    for rec in docs:
        prio, gid, glabel = _classify_doc_group(rec)
        rec.group_id, rec.group_label = gid, glabel
        group_buckets.setdefault(gid, (prio, glabel, []))[2].append(rec)

    ordered_groups = [
        {
            "id": gid,
            "label": glabel,
            "items": [
                d.rel_path for d in sorted(items, key=lambda d: (0 if d.rel_path in ("index.md", "00_index.md") else 1, d.rel_path))
            ],
        }
        for gid, (prio, glabel, items) in sorted(group_buckets.items(), key=lambda kv: (kv[1][0], kv[0]))
    ]

    if "index.md" in known_docs:
        default_doc = "index.md"
    elif "00_index.md" in known_docs:
        default_doc = "00_index.md"
    else:
        default_doc = ordered_groups[0]["items"][0] if (ordered_groups and ordered_groups[0]["items"]) else ""

    starter_prompt = extract_starter_prompt(index_raw_text) if index_raw_text else None
    decisions = extract_decisions(docs)

    default_rec = next((d for d in docs if d.rel_path == default_doc), None)
    resolved_title = (
        (title or "").strip()
        or str(viewer_cfg.get("title", "")).strip()
        or str(project_cfg.get("title", "")).strip()
        or str(project_cfg.get("name", "")).strip()
        or (default_rec.title if default_rec else "")
        or root_resolved.name
    )

    subtitle = str(viewer_cfg.get("subtitle", "")).strip()
    if not subtitle:
        idx_desc = default_rec.description if default_rec else ""
        if idx_desc:
            subtitle = _truncate_text(idx_desc, 88)
        else:
            fallback_sub = str(project_cfg.get("title", "")).strip() or str(project_cfg.get("name", "")).strip()
            subtitle = fallback_sub if fallback_sub and fallback_sub.lower() != resolved_title.lower() else ""

    raw_theme = str(viewer_cfg.get("theme", DEFAULT_THEME)).strip().lower()
    default_theme = raw_theme if raw_theme in VALID_THEMES else DEFAULT_THEME

    accent = _sanitize_css_color(viewer_cfg.get("accent"), DEFAULT_ACCENT)
    raw_bg = _sanitize_css_color(viewer_cfg.get("bg"), DEFAULT_BG)
    bg = DEFAULT_BG if raw_bg.upper() == "#F8FAFC" else raw_bg
    ink = _sanitize_css_color(viewer_cfg.get("ink"), DEFAULT_INK)
    dark_bg = _sanitize_css_color(viewer_cfg.get("dark_bg"), DEFAULT_DARK_BG)
    attribution = bool(viewer_cfg.get("attribution", True))
    tier = str(project_cfg.get("tier", "core")).strip() or "core"

    html_output = _render_html_document(
        site_title=resolved_title, subtitle=subtitle, docs=docs, groups=ordered_groups,
        decisions=decisions, starter_prompt=starter_prompt, default_doc=default_doc,
        default_theme=default_theme, accent=accent, bg=bg, ink=ink, dark_bg=dark_bg,
        attribution=attribution, tier=tier,
    )

    out_dir = Path(output_dir) if output_dir is not None else (root / (str(viewer_cfg.get("output_dir", "site/okf")).strip() or "site/okf"))
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.html"
    index_path.write_text(html_output, encoding="utf-8")
    return index_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a self-contained static HTML OKF v0.3 Knowledge Base Viewer.")
    parser.add_argument("--root", type=Path, default=None, help="Repository root directory")
    parser.add_argument("--output", type=Path, default=None, help="Output directory for index.html")
    parser.add_argument("--config", type=Path, default=None, help="Explicit path to okf.toml")
    parser.add_argument("--title", type=str, default=None, help="Override viewer site title")
    args = parser.parse_args(argv)

    if args.root is not None:
        repo_root = args.root
    else:
        sp = Path(__file__).resolve()
        repo_root = sp.parents[1] if sp.parent.name == "scripts" and ((sp.parents[1] / "okf.toml").is_file() or (sp.parents[1] / "okf").is_dir()) else Path.cwd()

    try:
        out_file = build_viewer(repo_root, output_dir=args.output, config_path=args.config, title=args.title)
    except Exception as exc:
        sys.stderr.write(f"ERROR: Failed to build OKF viewer: {exc}\n")
        return 1

    print(f"OK: Built OKF v0.3 static viewer -> {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
