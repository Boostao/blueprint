"""Unit & integration tests for blueprint.viewer."""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import unittest

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from blueprint import viewer


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _extract_embedded_payload(html_text: str) -> dict:
    m = re.search(
        r'<script id="okf-data" type="application/json">(.*?)</script>',
        html_text,
        re.DOTALL,
    )
    if not m:
        raise AssertionError("Missing embedded <script id='okf-data'> payload")
    return json.loads(m.group(1))


def _make_sample_okf_repo(root: Path, *, okf_toml: str | None = None) -> Path:
    if okf_toml is not None:
        _write(root / "okf.toml", okf_toml)
    _write(
        root / "okf" / "index.md",
        (
            "---\n"
            'okf_version: "0.3"\n'
            'title: "Acme Knowledge Base"\n'
            'description: "Project knowledge entry point."\n'
            "verified_at: 2026-12-01\n"
            "---\n\n"
            "# Acme Knowledge Base\n\n"
            "- [Active Work](now.md)\n"
            "- [Architecture](present/architecture.md#core-flow)\n"
            "- [Decisions](decisions.md)\n\n"
            "## Starter Prompt\n\n"
            "```text\n"
            "Read okf/index.md and AGENTS.md before proposing changes.\n"
            "```\n"
        ),
    )
    _write(
        root / "okf" / "AGENTS.md",
        "# Internal Agent Protocol\n\nNever expose this in client viewer.\n",
    )
    _write(
        root / "okf" / "present" / "AGENTS.md",
        "# Nested Agent Protocol\n\nAlso excluded.\n",
    )
    # Local relative PNG (valid 1x1 transparent PNG) + SVG for offline base64 inlining test
    assets_dir = root / "okf" / "present" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    tiny_png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
    )
    (assets_dir / "diagram.png").write_bytes(tiny_png)
    _write(
        root / "okf" / "now.md",
        (
            "---\n"
            "type: reference\n"
            'title: "Active Work"\n'
            'description: "Current sprint items."\n'
            "status: active\n"
            "verified_at: 2020-01-01\n"
            "stale_after: 30d\n"
            "tags: [sprint, priorities]\n"
            "---\n\n"
            "# Active Work\n\n"
            "- [x] Complete core parser\n"
            "- [ ] Ship static viewer\n"
        ),
    )
    _write(
        root / "okf" / "present" / "architecture.md",
        (
            "---\n"
            "type: architecture\n"
            'title: "System Architecture"\n'
            'description: "Core design & diagrams."\n'
            "status: active\n"
            "verified_at: 2026-12-01\n"
            "covers:\n"
            "  - src/**\n"
            "---\n\n"
            "# System Architecture\n\n"
            "## Core Flow\n\n"
            "Return to [Active Work](../now.md) or check [External](https://example.com).\n\n"
            "![Local Diagram](assets/diagram.png)\n\n"
            "Keep `snake_case_identifier` intact with **bold** and *italic*.\n\n"
            "| Layer | Role | Align |\n"
            "| :--- | :---: | ---: |\n"
            "| Core | `a | b` | 1 |\n"
            "| Edge | Escaped \\| Pipe | 2 |\n\n"
            "> [!NOTE]\n"
            "> Important operational note.\n\n"
            "```python\n"
            "def greet(name: str) -> str:\n"
            '    return f"hi {name}"\n'
            "```\n\n"
            "```mermaid\n"
            "flowchart LR\n"
            "  A[Source] --> B[Viewer]\n"
            "```\n"
        ),
    )
    _write(
        root / "okf" / "decisions.md",
        (
            "---\n"
            "type: decision-log\n"
            'title: "Decisions"\n'
            'description: "Architecture decisions."\n'
            "status: active\n"
            "verified_at: 2026-12-01\n"
            "---\n\n"
            "# Decisions\n\n"
            "### D-01: Zero runtime dependencies [Accepted]\n\n"
            "Use Python 3.11+ stdlib only.\n\n"
            "### D-02: Offline static viewer\n\n"
            "- **Status:** Approved\n"
            "- Emit a single self-contained HTML file.\n\n"
            "### D-03: Legacy XML format\n\n"
            "- **Status:** Superseded by D-01\n\n"
            "### D-04: Old CSV schema\n\n"
            "- **Status:** Superseded by D-02\n\n"
            "### D-14: Export column ordering\n\n"
            "- **Status:** Implemented (v2.1); Client Sign-Off Pending\n"
            "- **Owner:** Domain Custodian\n"
            "- **Recommended:** Keep canonical column order\n"
            "- **Impact:** Downstream Excel macros\n"
            "- **Decision Needed from Client:** Confirm canonical column order before final sign-off.\n\n"
            "```markdown\n"
            "### D-99: Example inside code fence (must be ignored)\n"
            "```\n"
        ),
    )
    return root


class TestViewerStandaloneAndConversion(unittest.TestCase):
    def test_viewer_module_is_100_percent_standalone(self) -> None:
        src_path = Path(viewer.__file__)
        tree = ast.parse(src_path.read_text(encoding="utf-8"), feature_version=(3, 11))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(
                        alias.name == "blueprint" or alias.name.startswith("blueprint."),
                        f"viewer.py must not import {alias.name}",
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertFalse(
                    node.module == "blueprint" or node.module.startswith("blueprint."),
                    f"viewer.py must not import from {node.module}",
                )

    def test_markdown_tables_code_mermaid_links_and_xss_escaping(self) -> None:
        md = (
            "# Title <script>alert(1)</script>\n\n"
            "Inline `<img src=x onerror=alert(1)>` and raw <img src=x onerror=alert(2)>.\n\n"
            "Bad links: [JS](javascript:alert(1)) and [Data](data:text/html,<script>evil()</script>).\n\n"
            "Good links: [Arch](present/architecture.md#core-flow) and [Site](https://example.com).\n\n"
            "Preserve my_var_name and **bold** + *italic*.\n\n"
            "| Col A | Col B |\n"
            "| --- | ---: |\n"
            "| `x | y` | 42 |\n\n"
            "```python\n"
            'x = "<script>boom</script>"\n'
            "```\n\n"
            "```mermaid\n"
            "graph TD\n"
            "  A --> B\n"
            "```\n"
        )
        rendered, headings = viewer.markdown_to_html(
            md,
            current_doc="index.md",
            known_docs={"index.md", "present/architecture.md"},
        )
        self.assertEqual(len(headings), 1)
        # Raw script/img tags escaped
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertNotIn("<img src=x", rendered)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", rendered)
        # Unsafe link schemes blocked
        self.assertNotIn('href="javascript:', rendered.lower())
        self.assertNotIn('href="data:', rendered.lower())
        self.assertIn('class="unsafe-link"', rendered)
        # Internal .md link rewritten to #doc/...
        self.assertIn('href="#doc/present/architecture.md#core-flow"', rendered)
        # External link has rel=noopener noreferrer
        self.assertIn('href="https://example.com"', rendered)
        self.assertIn('rel="noopener noreferrer"', rendered)
        # snake_case preserved, formatting converted
        self.assertIn("my_var_name", rendered)
        self.assertIn("<strong>bold</strong>", rendered)
        self.assertIn("<em>italic</em>", rendered)
        # Table, language-python highlighted code block, and mermaid block rendered
        self.assertIn("<table>", rendered)
        self.assertIn('<td style="text-align:right">42</td>', rendered)
        self.assertIn('<code class="language-python">', rendered)
        self.assertIn('<span class="tok-str">', rendered)
        self.assertNotIn("<script>boom</script>", rendered)
        self.assertIn("&lt;script&gt;boom&lt;/script&gt;", rendered)
        self.assertIn('<div class="mermaid">', rendered)
        self.assertIn("mermaid-fallback", rendered)
        self.assertIn('<div class="code-header-actions">', rendered)
        self.assertIn('data-copy-mermaid="1"', rendered)
        self.assertIn('class="mermaid-fullscreen-btn"', rendered)
        self.assertIn('data-mermaid-fullscreen="1"', rendered)
        self.assertIn('aria-label="Open diagram fullscreen"', rendered)
        self.assertIn("<span>Fullscreen</span>", rendered)

    def test_syntax_highlighter_languages_tokens_roundtrip_and_xss(self) -> None:
        import html as html_mod

        samples = {
            "python": (
                '# comment\n@decorator\ndef compute(n: int) -> str:\n    x = n + 42\n    return f"val={x}"\n',
                ("tok-com", "tok-attr", "tok-kw", "tok-fn", "tok-typ", "tok-str", "tok-num", "tok-op", "tok-punct"),
            ),
            "bash": (
                '# run check\nexport FOO="bar"\nif [ -f "$FOO" ]; then python3 scripts/check-okf.py --json; fi\n',
                ("tok-com", "tok-kw", "tok-str", "tok-attr"),
            ),
            "go": (
                '// go func\npackage main\nfunc run(x int) string { return "ok" }\n',
                ("tok-com", "tok-kw", "tok-fn", "tok-typ", "tok-str"),
            ),
            "r": (
                '# R stats\nfn <- function(df) { return(nrow(df) + 1L) }\n',
                ("tok-com", "tok-op", "tok-kw", "tok-fn", "tok-num"),
            ),
            "ts": (
                '/* ts */\nexport const count: Number = 42;\n',
                ("tok-com", "tok-kw", "tok-typ", "tok-num"),
            ),
            "json": (
                '{"enabled": true, "count": 3, "name": "okf"}\n',
                ("tok-attr", "tok-kw", "tok-num", "tok-str", "tok-punct"),
            ),
            "toml": (
                '# config\n[viewer]\nenabled = true\nmax_lines = 120\ntitle = "KB"\n',
                ("tok-com", "tok-typ", "tok-attr", "tok-kw", "tok-num", "tok-str"),
            ),
            "yaml": (
                '# frontmatter\nstatus: active\nverified_at: 2026-12-01\n',
                ("tok-com", "tok-attr", "tok-num"),
            ),
            "css": (
                '/* theme */\n@media screen { :root { --bp-bg: #092338; padding: 12px; } }\n',
                ("tok-com", "tok-kw", "tok-fn", "tok-attr", "tok-num"),
            ),
            "sql": (
                "-- query\nSELECT id, name FROM docs WHERE active = TRUE LIMIT 10;\n",
                ("tok-com", "tok-kw", "tok-num", "tok-punct"),
            ),
        }

        tag_re = re.compile(r"<[^>]+>")
        for lang, (code, expected_classes) in samples.items():
            with self.subTest(lang=lang):
                highlighted = viewer.highlight_code(code, lang)
                for cls in expected_classes:
                    self.assertIn(f'class="{cls}"', highlighted, f"Missing {cls} for {lang}: {highlighted}")
                # Lossless roundtrip: stripping span tags + unescaping recovers exact source text
                plain = html_mod.unescape(tag_re.sub("", highlighted))
                self.assertEqual(plain, code)

        # XSS payload inside highlighted code must be strictly escaped
        xss_code = 'const s = "</span><script>alert(1)</script>"; // <img src=x onerror=alert(2)>\n'
        xss_out = viewer.highlight_code(xss_code, "js")
        self.assertNotIn("<script>", xss_out)
        self.assertNotIn("<img ", xss_out)
        self.assertEqual(html_mod.unescape(tag_re.sub("", xss_out)), xss_code)

        # Indented fenced code block inside a list item renders as highlighted code-block
        list_md = "1. Run check:\n   ```bash\n   python3 scripts/check-okf.py --json\n   ```\n"
        list_html, _ = viewer.markdown_to_html(list_md)
        self.assertIn('<div class="code-block">', list_html)
        self.assertIn('<code class="language-bash">', list_html)
        self.assertIn('<span class="tok-attr">--json</span>', list_html)


class TestBuildViewerEndToEnd(unittest.TestCase):
    def test_full_build_starter_prompt_decisions_links_and_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_sample_okf_repo(
                Path(td),
                okf_toml=(
                    "[project]\n"
                    'name = "acme"\n'
                    'title = "Acme Docs"\n'
                    'tier = "package"\n'
                    "[viewer]\n"
                    "enabled = true\n"
                    'output_dir = "site/okf"\n'
                    "attribution = true\n"
                ),
            )
            out_path = viewer.build_viewer(repo)
            self.assertEqual(out_path, repo / "site" / "okf" / "index.html")
            self.assertTrue(out_path.is_file())

            html_text = out_path.read_text(encoding="utf-8")
            self.assertIn("Structured with Boostao Blueprint (OKF v0.3)", html_text)
            self.assertIn("Copy AI Prompt", html_text)
            self.assertIn("bp-decisions-btn", html_text)
            self.assertIn("Needs Sign-Off (1)", html_text)
            # Subtitle defaults to okf/index.md description, never "OKF v0.3 · package"
            self.assertIn("Project knowledge entry point.", html_text)
            self.assertNotIn("OKF v0.3 · package", html_text)
            # Boostao Developer Theme Pack tokens (Daylight Cream, Blueprint, Midnight)
            self.assertIn("--bp-accent: #0974A3;", html_text)
            self.assertIn("--bp-bg: #F2EFE9;", html_text)
            self.assertIn("--bp-ink: #121110;", html_text)
            self.assertIn('[data-theme="blueprint"]', html_text)
            self.assertIn('[data-theme="midnight"]', html_text)
            self.assertIn('[data-theme="daylight"]', html_text)
            self.assertIn("--syn-kw:", html_text)
            self.assertIn("--syn-str:", html_text)
            # Canonical :tao-blueprint: mascot SVG logo + inline SVG favicon (no BB monogram)
            self.assertIn('class="bp-tao-logo"', html_text)
            self.assertIn('data-mascot="tao-blueprint"', html_text)
            self.assertIn(viewer._TAO_BODY_PATH, html_text)
            self.assertIn('<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,', html_text)
            self.assertNotIn("bp-brand-mark", html_text)
            # 3-theme pill switcher
            self.assertIn('id="bp-theme-switcher"', html_text)
            for theme_name in ("midnight", "blueprint", "daylight"):
                self.assertIn(f'data-theme-opt="{theme_name}"', html_text)
            # Syntax-highlighted tokens in rendered Python code block
            self.assertIn('<span class="tok-kw">def</span>', html_text)
            self.assertIn('<span class="tok-fn">greet</span>', html_text)
            # Offline portability: local relative PNG base64-inlined + offline Mermaid caption
            self.assertIn('src="data:image/png;base64,', html_text)
            self.assertIn("Offline mode — diagram source (Mermaid)", html_text)

            payload = _extract_embedded_payload(html_text)
            # okf/AGENTS.md and okf/present/AGENTS.md MUST be excluded from corpus & nav
            self.assertEqual(payload["meta"]["doc_count"], 4)
            self.assertNotIn("AGENTS.md", payload["docs"])
            self.assertNotIn("present/AGENTS.md", payload["docs"])
            self.assertEqual(payload["meta"]["decision_count"], 5)
            self.assertEqual(payload["meta"]["pending_signoff_count"], 1)
            self.assertEqual(
                payload["starter_prompt"],
                "Read okf/index.md and AGENTS.md before proposing changes.",
            )
            decision_ids = [d["id"] for d in payload["decisions"]]
            self.assertEqual(decision_ids, ["D-01", "D-02", "D-03", "D-04", "D-14"])
            self.assertNotIn("D-99", decision_ids)
            by_id = {d["id"]: d for d in payload["decisions"]}
            self.assertEqual(by_id["D-01"]["bucket"], "Accepted")
            self.assertEqual(by_id["D-02"]["bucket"], "Accepted")
            self.assertEqual(by_id["D-03"]["bucket"], "Superseded")
            self.assertEqual(by_id["D-04"]["bucket"], "Superseded")
            self.assertTrue(by_id["D-14"]["needs_signoff"])
            self.assertEqual(by_id["D-14"]["bucket"], "Needs Sign-Off")
            self.assertEqual(by_id["D-14"]["owner"], "Domain Custodian")
            self.assertIn("canonical column order", by_id["D-14"]["recommended"].lower())
            self.assertIn("Excel macros", by_id["D-14"]["impact"])

            # Verify nested relative link rewriting (../now.md -> #doc/now.md)
            self.assertIn('href="#doc/now.md"', html_text)
            self.assertIn('href="#doc/present/architecture.md#core-flow"', html_text)
            self.assertIn('class="callout callout-note"', html_text)
            self.assertIn('<div class="mermaid">', html_text)
            # Mermaid Fullscreen button alongside Copy + lightbox modal markup
            self.assertIn('class="mermaid-fullscreen-btn"', html_text)
            self.assertIn('id="bp-mermaid-modal"', html_text)
            self.assertIn('role="dialog" aria-modal="true" aria-hidden="true"', html_text)
            for ctrl_id in (
                "bp-mmd-zoom-out",
                "bp-mmd-zoom-label",
                "bp-mmd-zoom-in",
                "bp-mmd-zoom-reset",
                "bp-mmd-copy",
                "bp-mmd-close",
            ):
                self.assertIn(f'id="{ctrl_id}"', html_text)

    def test_theme_overrides_css_sanitization_and_attribution_false(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_sample_okf_repo(
                Path(td),
                okf_toml=(
                    "[viewer]\n"
                    'title = "Custom Brand KB"\n'
                    'theme = "daylight"\n'
                    'accent = "#1E40AF"\n'
                    'bg = "#FFFFFF"\n'
                    'ink = "#111827"\n'
                    'dark_bg = "#090D16"\n'
                    "attribution = false\n"
                ),
            )
            out_path = viewer.build_viewer(repo)
            html_text = out_path.read_text(encoding="utf-8")
            self.assertIn('<html lang="en" data-theme="daylight">', html_text)
            self.assertIn("--bp-accent: #1E40AF;", html_text)
            self.assertIn("--bp-bg: #FFFFFF;", html_text)
            self.assertIn("--bp-ink: #111827;", html_text)
            self.assertIn("--bp-bg: #090D16;", html_text)
            self.assertNotIn("Structured with Boostao Blueprint (OKF v0.3)", html_text)
            self.assertIn("Custom Brand KB", html_text)

            # Malicious CSS override falls back safely to default tokens
            _write(
                repo / "okf.toml",
                '[viewer]\naccent = "red; } body { background: magenta"\nattribution = false\n',
            )
            out_path2 = viewer.build_viewer(repo)
            html_text2 = out_path2.read_text(encoding="utf-8")
            self.assertIn(f"--bp-accent: {viewer.DEFAULT_ACCENT};", html_text2)
            self.assertNotIn("background: magenta", html_text2)

    def test_script_breakout_xss_escaped_in_embedded_json_and_missing_toml(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Missing okf.toml falls back gracefully
            repo = _make_sample_okf_repo(Path(td), okf_toml=None)
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "type: reference\n"
                    'title: "Payload </script><script>alert(9)</script>"\n'
                    'description: "XSS breakout test"\n'
                    "status: active\n"
                    "---\n\n"
                    "Body </script><script>alert(10)</script>\n"
                ),
            )
            out_path = viewer.build_viewer(repo)
            html_text = out_path.read_text(encoding="utf-8")
            # Embedded JSON must escape < and > as \u003c / \u003e so </script> never breaks out
            self.assertNotIn("</script><script>alert(", html_text)
            payload = _extract_embedded_payload(html_text)
            self.assertIn("</script><script>alert(9)</script>", payload["docs"]["now.md"]["title"])

    def test_vendored_standalone_script_execution_and_cli_flags(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_sample_okf_repo(Path(td), okf_toml='[project]\nname = "vendored"\n')
            vendored = repo / "scripts" / "build-okf-viewer.py"
            vendored.parent.mkdir(parents=True, exist_ok=True)
            vendored.write_bytes(Path(viewer.__file__).read_bytes())

            custom_out = Path(td) / "dist-site"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(vendored),
                    "--output",
                    str(custom_out),
                    "--title",
                    "Standalone Title",
                ],
                cwd="/tmp",
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            index_html = custom_out / "index.html"
            self.assertTrue(index_html.is_file())
            self.assertIn("Standalone Title", index_html.read_text(encoding="utf-8"))

            # Direct main() invocation error handling on nonexistent root
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_err = viewer.main(["--root", str(Path(td) / "nope")])
            self.assertEqual(rc_err, 1)

    def test_round2_decision_schema_comment_stripping_h1_dedup_repo_ref_and_sidebar_order(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_sample_okf_repo(
                Path(td),
                okf_toml=(
                    "[project]\n"
                    'name = "acme"\n'
                    'repo = "your-org/acme"\n'
                    'tier = "system"\n'
                ),
            )
            # Add history/evolution.md so we verify dir:present sorts BEFORE dir:history
            _write(
                repo / "okf" / "history" / "evolution.md",
                (
                    "---\n"
                    'title: "Historical Evolution"\n'
                    'description: "Early prototypes."\n'
                    "status: historical\n"
                    "verified_at: 2026-12-01\n"
                    "---\n\n"
                    "# Historical Evolution\n\n"
                    "Legacy timeline and [Source File](../../pyproject.toml).\n"
                ),
            )
            # Exercise Blueprint's own decision schema + commented-out template D-88 + HTML comments in/out of code
            _write(
                repo / "okf" / "decisions.md",
                (
                    "---\n"
                    'title: "Architectural Decisions"\n'
                    'description: "ADRs."\n'
                    "status: active\n"
                    "verified_at: 2026-12-01\n"
                    "---\n\n"
                    "# Architectural Decisions\n\n"
                    "<!--\n"
                    "### D-88: Commented Template Decision\n"
                    "- **Status:** Proposed\n"
                    "- **Decision:** Must NEVER leak into viewer or create a card!\n"
                    "-->\n\n"
                    "Inline <!-- hidden comment --> visible text, plus code `<!-- kept inline -->`.\n\n"
                    "```html\n"
                    "<!-- kept in fence -->\n"
                    "```\n\n"
                    "### D-01: Pure-Signal Architecture\n\n"
                    "- **Status:** Accepted\n"
                    "- **Context:** Legacy config duplicated defaults across repos.\n"
                    "- **Decision:** Keep okf.toml sparse and union path lists onto defaults.\n"
                    "- **Consequences:** Minimal config diffs and zero accidental wipes.\n\n"
                    "### D-02: Client Sign-Off Schema\n\n"
                    "- **Status:** Proposed — Client Sign-Off Pending\n"
                    "- **Owner / Sign-Off:** Lead Architect\n"
                    "- **Recommended Default:** Adopt additive merging\n"
                    "- **Business Impact:** Eliminates silent regressions on upgrades\n"
                    "- **Context:** Downstream teams customize allowed_exact_md.\n"
                ),
            )
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.3"\n'
                    'title: "Acme Knowledge Base"\n'
                    'description: "Project knowledge entry point."\n'
                    "verified_at: 2026-12-01\n"
                    "---\n\n"
                    "# Acme Knowledge Base\n\n"
                    "- [Architecture](present/architecture.md)\n"
                    "- [Evolution](history/evolution.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Package Manifest](../pyproject.toml)\n"
                ),
            )
            out_path = viewer.build_viewer(repo)
            html_text = out_path.read_text(encoding="utf-8")
            payload = _extract_embedded_payload(html_text)
            tpl_map = dict(
                re.findall(
                    r'<template class="okf-doc-tpl" data-doc="([^"]+)">(.*?)</template>',
                    html_text,
                    re.DOTALL,
                )
            )
            art_match = re.search(r'<article id="doc-article"[^>]*>(.*?)</article>', html_text, re.DOTALL)
            self.assertIsNotNone(art_match, "Missing initial <article id='doc-article'>")
            assert art_match is not None
            tpl_map["index.md"] = art_match.group(1)

            # 1. Decision schema extraction (Owner / Sign-Off, Recommended Default, Business Impact, Consequences, Decision/Context)
            by_id = {d["id"]: d for d in payload["decisions"]}
            self.assertEqual(sorted(by_id.keys()), ["D-01", "D-02"])
            self.assertNotIn("D-88", by_id)
            self.assertIn("sparse", by_id["D-01"]["summary"])
            self.assertIn("Minimal config diffs", by_id["D-01"]["impact"])
            self.assertEqual(by_id["D-02"]["owner"], "Lead Architect")
            self.assertIn("additive merging", by_id["D-02"]["recommended"])
            self.assertIn("Eliminates silent regressions", by_id["D-02"]["impact"])
            self.assertIn("Downstream teams", by_id["D-02"]["summary"])

            # 2. HTML comments stripped outside code blocks, preserved inside inline/fenced code
            dec_html = tpl_map["decisions.md"]
            self.assertNotIn("Commented Template Decision", dec_html)
            self.assertNotIn("hidden comment", dec_html)
            self.assertIn("visible text", dec_html)
            self.assertIn("&lt;!-- kept inline --&gt;", dec_html)
            self.assertIn("&lt;!-- kept in fence --&gt;", dec_html)

            # 3. Duplicate leading <h1> matching doc.title suppressed across pages
            for rel, doc_html in tpl_map.items():
                self.assertNotRegex(
                    doc_html,
                    r"^\s*<h1\b",
                    f"Duplicate leading <h1> not suppressed in {rel}: {doc_html[:120]}",
                )

            # 4. Placeholder repo = "your-org/acme" renders <span class="repo-ref">, NEVER 404 github link
            idx_html = tpl_map["index.md"]
            self.assertIn('class="repo-ref"', idx_html)
            self.assertNotIn("github.com/your-org/acme", html_text.lower())

            # 5. Sidebar ordering: dir:present MUST appear before dir:history
            group_keys = [g["id"] for g in payload["groups"]]
            self.assertIn("dir:present", group_keys)
            self.assertIn("dir:history", group_keys)
            self.assertLess(
                group_keys.index("dir:present"),
                group_keys.index("dir:history"),
                f"Expected dir:present before dir:history, got {group_keys}",
            )

            # 6. Dogfood Blueprint's own okf/decisions.md: all 11/11 decisions have populated summary & impact
            bp_out = Path(td) / "bp-site"
            repo_root = Path(__file__).resolve().parents[1]
            bp_html_path = viewer.build_viewer(repo_root, output_dir=bp_out)
            bp_html = bp_html_path.read_text(encoding="utf-8")
            bp_payload = _extract_embedded_payload(bp_html)
            bp_tpls = dict(
                re.findall(
                    r'<template class="okf-doc-tpl" data-doc="([^"]+)">(.*?)</template>',
                    bp_html,
                    re.DOTALL,
                )
            )
            bp_art = re.search(r'<article id="doc-article"[^>]*>(.*?)</article>', bp_html, re.DOTALL)
            self.assertIsNotNone(bp_art)
            assert bp_art is not None
            bp_tpls["index.md"] = bp_art.group(1)
            self.assertEqual(len(bp_payload["decisions"]), 11)
            for dec in bp_payload["decisions"]:
                self.assertTrue(dec["summary"].strip(), f"Empty summary on Blueprint {dec['id']}")
                self.assertTrue(dec["impact"].strip(), f"Empty impact on Blueprint {dec['id']}")
            for rel, doc_html in bp_tpls.items():
                self.assertNotRegex(doc_html, r"^\s*<h1\b", f"Duplicate leading <h1> in Blueprint {rel}")
                stripped_code = re.sub(r"<pre\b.*?</pre>|<code\b.*?</code>", "", doc_html, flags=re.DOTALL)
                self.assertNotIn("&lt;!--", stripped_code, f"Leaked HTML comment in Blueprint {rel}")
                self.assertNotIn("<!--", stripped_code, f"Raw HTML comment in Blueprint {rel}")


def _extract_inline_js(html_text: str) -> str:
    matches = re.findall(r"<script(?![^>]*\bid=[\"']okf-data[\"'])[^>]*>(.*?)</script>", html_text, re.DOTALL)
    if not matches:
        raise AssertionError("Missing inline viewer <script> block")
    return "\n".join(matches)


def _find_chromium_binary() -> str | None:
    """Find a Chromium/Chrome executable, preferring native non-snap installs."""
    candidates: list[str] = []
    for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path and path not in candidates:
            candidates.append(path)
    # Prefer native binaries over Ubuntu snap wrappers (snaps often block /tmp user-data-dir)
    for path in candidates:
        resolved = str(Path(path).resolve())
        if "/snap/" not in resolved and "/snap/" not in path:
            return path
    return candidates[0] if candidates else None


def _node_major_version(node_bin: str) -> int:
    proc = subprocess.run([node_bin, "-v"], capture_output=True, text=True, check=False)
    m = re.match(r"v(\d+)", proc.stdout.strip())
    return int(m.group(1)) if m else 0


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


_CDP_VERIFY_SCRIPT = r"""
const port = process.argv[2];
const targetUrl = process.argv[3];
const mode = process.argv[4] || "sample";

async function waitForTarget(maxMs = 20000) {
  const deadline = Date.now() + maxMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      if (res.ok) {
        const targets = await res.json();
        const page = targets.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
        if (page) return page.webSocketDebuggerUrl;
      }
    } catch (_) {}
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("Timed out waiting for Chromium CDP target");
}

function connectCdp(wsUrl) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(wsUrl);
    let nextId = 1;
    const pending = new Map();
    const listeners = new Map();

    ws.addEventListener("open", () => {
      resolve({
        send(method, params = {}) {
          const id = nextId++;
          return new Promise((res, rej) => {
            pending.set(id, { res, rej });
            ws.send(JSON.stringify({ id, method, params }));
          });
        },
        on(event, fn) {
          if (!listeners.has(event)) listeners.set(event, []);
          listeners.get(event).push(fn);
        },
        close() {
          try { ws.close(); } catch (_) {}
        },
      });
    });

    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && pending.has(msg.id)) {
        const { res, rej } = pending.get(msg.id);
        pending.delete(msg.id);
        if (msg.error) rej(new Error(msg.error.message || JSON.stringify(msg.error)));
        else res(msg.result);
      } else if (msg.method && listeners.has(msg.method)) {
        for (const fn of listeners.get(msg.method)) fn(msg.params || {});
      }
    });

    ws.addEventListener("error", (err) => reject(err));
  });
}

async function run() {
  const wsUrl = await waitForTarget();
  const cdp = await connectCdp(wsUrl);

  const exceptions = [];
  const consoleErrors = [];
  const logErrors = [];

  cdp.on("Runtime.exceptionThrown", (p) => {
    const d = p.exceptionDetails || {};
    exceptions.push(d.exception?.description || d.text || JSON.stringify(d));
  });
  cdp.on("Runtime.consoleAPICalled", (p) => {
    if (p.type === "error") {
      consoleErrors.push((p.args || []).map((a) => a.value ?? a.description ?? "").join(" "));
    }
  });
  cdp.on("Log.entryAdded", (p) => {
    const e = p.entry || {};
    if (e.level === "error") {
      logErrors.push(`${e.source || ""}: ${e.text || ""}`);
    }
  });

  async function evalJs(expression, opts = {}) {
    const res = await cdp.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
      ...opts,
    });
    if (res.exceptionDetails) {
      throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
    }
    return res.result ? res.result.value : undefined;
  }

  async function realClick(selector) {
    const pos = await evalJs(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return null;
      el.scrollIntoView({ block: 'center', inline: 'center' });
      const r = el.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    })()`);
    if (!pos) return false;
    await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: pos.x, y: pos.y });
    await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: pos.x, y: pos.y, button: "left", clickCount: 1 });
    await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: pos.x, y: pos.y, button: "left", clickCount: 1 });
    await new Promise((r) => setTimeout(r, 150));
    return true;
  }

  try {
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Log.enable");
    await cdp.send("Network.enable");
    // Block external Mermaid CDN so test verifies zero-error offline file:// behavior
    await cdp.send("Network.setBlockedURLs", { urls: ["*cdn.jsdelivr.net*"] });

    const loadDone = new Promise((resolve) => {
      cdp.on("Page.loadEventFired", () => resolve());
    });
    await cdp.send("Page.navigate", { url: targetUrl });
    await Promise.race([loadDone, new Promise((r) => setTimeout(r, 8000))]);
    await new Promise((r) => setTimeout(r, 300));

    const summary = {};
    summary.initialTitle = await evalJs(`document.querySelector('#doc-header .bp-doc-title')?.textContent || ''`);
    summary.initialHash = await evalJs(`window.location.hash`);
    summary.hasMermaid = await evalJs(`document.querySelectorAll('#doc-article .mermaid').length`);
    summary.mascotAndFavicon = await evalJs(`({
      hasTaoLogo: !!document.querySelector('svg.bp-tao-logo[data-mascot="tao-blueprint"]'),
      hasFavicon: !!document.querySelector('link[rel="icon"][type="image/svg+xml"]'),
      syntaxTokenCount: document.querySelectorAll('#doc-article .tok-kw, #doc-article .tok-str, #doc-article .tok-fn, #doc-article .tok-attr').length,
      docInfoCollapsed: (() => {
        const d = document.querySelector('details.bp-doc-info');
        return d ? !d.hasAttribute('open') : null;
      })(),
      hasOfflineMermaidCaption: document.body.textContent.includes('Offline mode — diagram source (Mermaid)'),
      hasAgentsInNav: Array.from(document.querySelectorAll('a.bp-nav-link')).some((a) => (a.getAttribute('data-nav-doc') || '').toLowerCase().endsWith('agents.md')),
      articleH1Count: document.querySelectorAll('#doc-article > h1').length,
    })`);

    // 1. Copy Starter Prompt under file:// via genuine mouse click
    const starterClicked = await realClick("#bp-starter-btn");
    summary.copyResult = starterClicked
      ? await evalJs(`({
          present: true,
          btnText: (document.getElementById('bp-starter-btn')?.textContent || '').trim(),
          toastText: (document.getElementById('bp-toast')?.textContent || '').trim(),
        })`)
      : { present: false };

    // 2. 3-theme pill switcher (Blueprint -> Midnight -> Daylight -> Blueprint, including throwing localStorage)
    const initialTheme = await evalJs(`document.documentElement.getAttribute('data-theme')`);
    await realClick('[data-theme-opt="midnight"]');
    const afterMidnight = await evalJs(`({
      theme: document.documentElement.getAttribute('data-theme'),
      bg: getComputedStyle(document.body).backgroundColor,
      pressed: document.querySelector('[data-theme-opt="midnight"]')?.getAttribute('aria-pressed'),
    })`);
    await evalJs(`void Object.defineProperty(window, 'localStorage', {
      configurable: true,
      get() { throw new DOMException('Blocked under file://', 'SecurityError'); },
    });`);
    await realClick('[data-theme-opt="daylight"]');
    const afterDaylight = await evalJs(`({
      theme: document.documentElement.getAttribute('data-theme'),
      bg: getComputedStyle(document.body).backgroundColor,
      pressed: document.querySelector('[data-theme-opt="daylight"]')?.getAttribute('aria-pressed'),
    })`);
    await realClick('[data-theme-opt="blueprint"]');
    const afterBlueprint = await evalJs(`({
      theme: document.documentElement.getAttribute('data-theme'),
      bg: getComputedStyle(document.body).backgroundColor,
      pressed: document.querySelector('[data-theme-opt="blueprint"]')?.getAttribute('aria-pressed'),
    })`);
    summary.themeResult = {
      initial: initialTheme,
      midnight: afterMidnight,
      daylight: afterDaylight,
      blueprint: afterBlueprint,
    };

    // 3. Sidebar link navigation (including neutral Verified pill with no stale alarm!)
    summary.sidebarNav = await evalJs(`(async () => {
      const link = document.querySelector('a.bp-nav-link[data-nav-doc="now.md"]')
        || document.querySelector('a.bp-nav-link[data-nav-doc="playbook.md"]')
        || document.querySelector('a.bp-nav-link:not(.active)');
      if (!link) return { found: false };
      link.click();
      await new Promise((r) => setTimeout(r, 120));
      const headerText = document.getElementById('doc-header')?.textContent || '';
      return {
        found: true,
        hash: window.location.hash,
        title: document.querySelector('#doc-header .bp-doc-title')?.textContent || '',
        hasVerifiedPill: headerText.includes('Verified '),
        hasStaleAlarm: headerText.toLowerCase().includes('(stale)'),
      };
    })()`);

    // 4. Tag chip click (verifies search stays open and doesn't immediately close via bubbling)
    summary.tagClick = await evalJs(`(() => {
      const chip = document.querySelector('.bp-tag-btn[data-filter-tag]');
      if (!chip) return { found: false };
      const tag = chip.getAttribute('data-filter-tag');
      chip.click();
      const resEl = document.getElementById('bp-search-results');
      return {
        found: true,
        tag,
        open: resEl.classList.contains('open'),
        items: resEl.querySelectorAll('.bp-search-item').length,
      };
    })()`);

    // 5. Full-text search + Escape shortcut + '/' shortcut
    summary.searchResult = await evalJs(`(() => {
      const input = document.getElementById('bp-search-input');
      const resEl = document.getElementById('bp-search-results');
      input.value = modeQuery;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      const openAfterInput = resEl.classList.contains('open');
      const itemCount = resEl.querySelectorAll('.bp-search-item').length;
      const html = resEl.innerHTML;
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      const openAfterEsc = resEl.classList.contains('open');
      document.dispatchEvent(new KeyboardEvent('keydown', { key: '/', bubbles: true }));
      const focusedAfterSlash = document.activeElement === input;
      return { openAfterInput, itemCount, hasMarkTag: html.includes('<mark>'), openAfterEsc, focusedAfterSlash };
    })()`.replace("modeQuery", JSON.stringify(mode === "sample" ? "offline viewer" : "okf")));

    // 6. Navigate to index.md via brand link and click an in-doc #doc/ link
    summary.inDocLink = await evalJs(`(async () => {
      const brand = document.querySelector('a.bp-brand');
      brand.click();
      await new Promise((r) => setTimeout(r, 120));
      const idxTitle = document.querySelector('#doc-header .bp-doc-title')?.textContent || '';
      const targetLink = document.querySelector('#doc-article a.doc-link[href^="#doc/"]');
      if (!targetLink) return { idxTitle, foundLink: false };
      const href = targetLink.getAttribute('href');
      targetLink.click();
      await new Promise((r) => setTimeout(r, 120));
      return {
        idxTitle,
        foundLink: true,
        clickedHref: href,
        resultingHash: window.location.hash,
        resultingTitle: document.querySelector('#doc-header .bp-doc-title')?.textContent || '',
      };
    })()`);

    // 7. Decision Register view, pinned Needs Sign-Off, normalized bucket pills, and card jump
    summary.decisionsResult = await evalJs(`(async () => {
      const btn = document.getElementById('bp-decisions-btn');
      if (!btn) return { present: false };
      btn.click();
      await new Promise((r) => setTimeout(r, 120));
      const cards = Array.from(document.querySelectorAll('.bp-decision-card'));
      const allCount = cards.length;
      const firstCardId = cards[0]?.querySelector('.bp-decision-id')?.textContent?.trim() || '';
      const filterBtns = Array.from(document.querySelectorAll('[data-dec-filter]'));
      const buckets = filterBtns.map((b) => b.getAttribute('data-dec-filter'));
      const nonAll = filterBtns.find((b) => b.getAttribute('data-dec-filter') !== 'ALL');
      let filteredCount = allCount;
      let clickedFilter = null;
      if (nonAll) {
        clickedFilter = nonAll.getAttribute('data-dec-filter');
        nonAll.click();
        await new Promise((r) => setTimeout(r, 80));
        filteredCount = document.querySelectorAll('.bp-decision-card').length;
      }
      const firstCard = document.querySelector('.bp-decision-card');
      let cardTargetHash = '';
      if (firstCard) {
        firstCard.click();
        await new Promise((r) => setTimeout(r, 120));
        cardTargetHash = window.location.hash;
      }
      return {
        present: true,
        allCount,
        firstCardId,
        buckets,
        clickedFilter,
        filteredCount,
        cardTargetHash,
      };
    })()`);

    // 8. Code block copy button via genuine mouse click
    await evalJs(`(async () => {
      window.location.hash = '#doc/index.md';
      await new Promise((r) => setTimeout(r, 120));
    })()`);
    const codeClicked = await realClick(".copy-code-btn");
    summary.codeCopy = codeClicked
      ? await evalJs(`({
          present: true,
          btnText: (document.querySelector('.copy-code-btn')?.textContent || '').trim(),
          toastText: (document.getElementById('bp-toast')?.textContent || '').trim(),
        })`)
      : { present: false };

    // 8b. Mermaid Fullscreen button + lightbox modal E2E (offline fallback & mock rendered SVG across all 3 themes)
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1440,
      height: 900,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await evalJs(`(async () => {
      window.location.hash = '#doc/present/architecture.md';
      await new Promise((r) => setTimeout(r, 150));
    })()`);
    const mermaidToolbar = await evalJs(`(() => {
      const actions = document.querySelector('#doc-article .mermaid-block .code-header-actions');
      if (!actions) return { found: false };
      return {
        found: true,
        hasCopy: !!actions.querySelector('.copy-code-btn[data-copy-mermaid="1"]'),
        hasFullscreen: !!actions.querySelector('.mermaid-fullscreen-btn[data-mermaid-fullscreen="1"]'),
        fullscreenAria: actions.querySelector('.mermaid-fullscreen-btn')?.getAttribute('aria-label') || '',
      };
    })()`);

    // Offline fallback mode
    await realClick(".mermaid-fullscreen-btn");
    const offlineOpened = await evalJs(`(() => {
      const m = document.getElementById('bp-mermaid-modal');
      return {
        open: !!m?.classList.contains('open'),
        ariaHidden: m?.getAttribute('aria-hidden') || '',
        display: m ? getComputedStyle(m).display : '',
        modeText: (document.getElementById('bp-mermaid-modal-mode')?.textContent || '').trim(),
        hasFallback: !!document.querySelector('#bp-mermaid-stage .bp-modal-fallback'),
        fallbackText: (document.querySelector('#bp-mermaid-stage .bp-modal-fallback pre code')?.textContent || '').trim(),
        zoomInit: (document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim(),
      };
    })()`);
    await realClick("#bp-mmd-zoom-in");
    const offZoomIn = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);
    await realClick("#bp-mmd-zoom-out");
    const offZoomMid = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);
    await realClick("#bp-mmd-zoom-out");
    const offZoomOut = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);
    await realClick("#bp-mmd-zoom-reset");
    const offZoomReset = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);
    await realClick("#bp-mmd-copy");
    const offCopy = await evalJs(`({
      btnText: (document.getElementById('bp-mmd-copy')?.textContent || '').trim(),
      toastText: (document.getElementById('bp-toast')?.textContent || '').trim(),
    })`);
    await evalJs(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
    await new Promise((r) => setTimeout(r, 100));
    const offlineClosed = await evalJs(`(() => {
      const m = document.getElementById('bp-mermaid-modal');
      const fsBtn = document.querySelector('#doc-article .mermaid-fullscreen-btn');
      return {
        open: !!m?.classList.contains('open'),
        ariaHidden: m?.getAttribute('aria-hidden') || '',
        display: m ? getComputedStyle(m).display : '',
        focusRestored: document.activeElement === fsBtn,
      };
    })()`);

    // Mock rendered wide SVG mode across all 3 Boostao themes (blueprint, midnight, daylight)
    await evalJs(`(() => {
      const mmd = document.querySelector('#doc-article .mermaid');
      if (!mmd) return;
      if (!mmd.dataset.mermaidSrc) mmd.dataset.mermaidSrc = (mmd.textContent || '').trim();
      mmd.innerHTML = '<svg id="bp-mmd-mock-1" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1800 420" style="max-width: 520px"><style>#bp-mmd-mock-1 .node { fill: #0974A3; }</style><rect class="node" width="1800" height="420" rx="12"/><text x="40" y="210" fill="#ffffff" font-size="36">Architecture Flow</text></svg>';
      mmd.classList.add('mermaid-rendered');
      mmd.closest('.mermaid-block')?.classList.add('is-rendered');
    })()`);

    const svgByTheme = {};
    for (const themeName of ["blueprint", "midnight", "daylight"]) {
      await realClick(`[data-theme-opt="${themeName}"]`);
      await realClick(".mermaid-fullscreen-btn");
      const opened = await evalJs(`(() => {
        const m = document.getElementById('bp-mermaid-modal');
        const svg = document.querySelector('#bp-mermaid-stage svg');
        const styleEl = svg ? svg.querySelector('style') : null;
        const rect = svg ? svg.getBoundingClientRect() : null;
        return {
          theme: document.documentElement.getAttribute('data-theme'),
          open: !!m?.classList.contains('open'),
          ariaHidden: m?.getAttribute('aria-hidden') || '',
          display: m ? getComputedStyle(m).display : '',
          modeText: (document.getElementById('bp-mermaid-modal-mode')?.textContent || '').trim(),
          clonedSvgId: svg ? (svg.getAttribute('id') || '') : '',
          styleRewritten: !!(styleEl && (styleEl.textContent || '').includes('#bp-mmd-mock-1-fs')),
          maxWidth: svg ? getComputedStyle(svg).maxWidth : '',
          renderedWidth: rect ? Math.round(rect.width) : 0,
          renderedHeight: rect ? Math.round(rect.height) : 0,
          zoomInit: (document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim(),
        };
      })()`);
      await realClick("#bp-mmd-zoom-in");
      const zIn = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);
      await realClick("#bp-mmd-zoom-out");
      await realClick("#bp-mmd-zoom-out");
      const zOut = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);
      await realClick("#bp-mmd-zoom-reset");
      const zReset = await evalJs(`(document.getElementById('bp-mmd-zoom-label')?.textContent || '').trim()`);

      if (themeName === "blueprint") {
        await realClick("#bp-mmd-close");
      } else if (themeName === "midnight") {
        await evalJs(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
        await new Promise((r) => setTimeout(r, 100));
      } else {
        await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 4, y: 4 });
        await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: 4, y: 4, button: "left", clickCount: 1 });
        await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: 4, y: 4, button: "left", clickCount: 1 });
        await new Promise((r) => setTimeout(r, 120));
      }
      const closed = await evalJs(`(() => {
        const m = document.getElementById('bp-mermaid-modal');
        const fsBtn = document.querySelector('#doc-article .mermaid-fullscreen-btn');
        return {
          open: !!m?.classList.contains('open'),
          ariaHidden: m?.getAttribute('aria-hidden') || '',
          display: m ? getComputedStyle(m).display : '',
          focusRestored: document.activeElement === fsBtn,
        };
      })()`);
      svgByTheme[themeName] = { opened, zIn, zOut, zReset, closed };
    }
    summary.mermaidFullscreen = {
      toolbar: mermaidToolbar,
      offline: {
        opened: offlineOpened,
        zoomIn: offZoomIn,
        zoomMid: offZoomMid,
        zoomOut: offZoomOut,
        zoomReset: offZoomReset,
        copy: offCopy,
        closed: offlineClosed,
      },
      svgByTheme,
    };

    // 9. 1024px responsive header check: theme text labels collapse to swatches-only & zero header overflow
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1024,
      height: 800,
      deviceScaleFactor: 1,
      mobile: false,
    });
    await new Promise((r) => setTimeout(r, 120));
    summary.responsive1024 = await evalJs(`(() => {
      const header = document.querySelector('header.bp-header') || document.querySelector('header');
      const label = document.querySelector('.bp-theme-opt span:last-child');
      return {
        headerScrollWidth: header ? header.scrollWidth : 0,
        headerClientWidth: header ? header.clientWidth : 0,
        overflows: header ? header.scrollWidth > header.clientWidth + 1 : false,
        themeLabelDisplay: label ? getComputedStyle(label).display : '',
      };
    })()`);

    // Filter out only expected network error from our intentional CDN block (if Chromium logs ERR_BLOCKED_BY_CLIENT)
    const realLogErrors = logErrors.filter((msg) => !msg.includes("ERR_BLOCKED_BY_CLIENT") && !msg.includes("cdn.jsdelivr.net"));
    const realConsoleErrors = consoleErrors.filter((msg) => !msg.includes("ERR_BLOCKED_BY_CLIENT") && !msg.includes("cdn.jsdelivr.net"));

    console.log(JSON.stringify({
      exceptions,
      consoleErrors: realConsoleErrors,
      logErrors: realLogErrors,
      summary,
    }, null, 2));

    if (exceptions.length || realConsoleErrors.length || realLogErrors.length) {
      process.exitCode = 1;
    }
  } finally {
    cdp.close();
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""


def run_headless_chromium_check(index_html: Path, *, hash_fragment: str = "", mode: str = "sample") -> dict:
    """Open index_html via file:// in real headless Chromium and verify zero errors + interactivity."""
    chromium_bin = _find_chromium_binary()
    node_bin = shutil.which("node")
    if not chromium_bin or not node_bin or _node_major_version(node_bin) < 22:
        raise unittest.SkipTest("Requires chromium-browser and node >= 22 for real browser E2E check")

    port = _pick_free_port()
    with tempfile.TemporaryDirectory(prefix="bp-cdp-", ignore_cleanup_errors=True) as td:
        profile_dir = Path(td) / "profile"
        chrome_err_path = Path(td) / "chrome_stderr.log"
        script_path = Path(td) / "verify_cdp.mjs"
        script_path.write_text(_CDP_VERIFY_SCRIPT, encoding="utf-8")

        url = index_html.resolve().as_uri()
        if hash_fragment:
            url += hash_fragment

        chrome_err_fh = chrome_err_path.open("w", encoding="utf-8")
        chrome_proc = subprocess.Popen(
            [
                chromium_bin,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--no-first-run",
                "--no-default-browser-check",
                "--remote-debugging-address=127.0.0.1",
                f"--remote-debugging-port={port}",
                "--remote-allow-origins=*",
                f"--user-data-dir={profile_dir}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=chrome_err_fh,
            start_new_session=True,
        )
        try:
            proc = subprocess.run(
                [node_bin, str(script_path), str(port), url, mode],
                capture_output=True,
                text=True,
                timeout=35,
                check=False,
            )
            if proc.returncode != 0:
                chrome_err_fh.flush()
                chrome_stderr = chrome_err_path.read_text(encoding="utf-8", errors="replace").strip()
                raise AssertionError(
                    f"Headless Chromium verification failed (bin={chromium_bin}, rc={proc.returncode}, "
                    f"chrome_poll={chrome_proc.poll()}):\n"
                    f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}\nCHROME_STDERR:\n{chrome_stderr[-1500:]}"
                )
            return json.loads(proc.stdout)
        finally:
            chrome_err_fh.close()
            try:
                os.killpg(os.getpgid(chrome_proc.pid), signal.SIGTERM)
            except OSError:
                chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(chrome_proc.pid), signal.SIGKILL)
                except OSError:
                    chrome_proc.kill()
                chrome_proc.wait(timeout=5)


class TestViewerJsAndHeadlessBrowser(unittest.TestCase):
    def test_generated_inline_js_passes_node_syntax_check_and_init_order(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_sample_okf_repo(Path(td), okf_toml='[project]\nname = "js-check"\n')
            out_path = viewer.build_viewer(repo)
            html_text = out_path.read_text(encoding="utf-8")
            js_code = _extract_inline_js(html_text)

            # Structural anti-hoisting guard: mermaidPromise must be declared before loadMermaidOnce & boot
            idx_decl = js_code.find("var mermaidPromise = null;")
            idx_fn = js_code.find("function loadMermaidOnce()")
            idx_boot = js_code.find("applyTheme(getPreferredTheme()")
            self.assertNotEqual(idx_decl, -1, "Missing `var mermaidPromise = null;` declaration")
            self.assertNotEqual(idx_fn, -1, "Missing `function loadMermaidOnce()`")
            self.assertNotEqual(idx_boot, -1, "Missing initial `applyTheme(...)` boot call")
            self.assertLess(idx_decl, idx_fn, "mermaidPromise must be initialized before loadMermaidOnce()")
            self.assertLess(idx_decl, idx_boot, "mermaidPromise must be initialized before applyTheme() boot")

            node_bin = shutil.which("node")
            if node_bin:
                js_file = Path(td) / "viewer_inline.js"
                js_file.write_text(js_code, encoding="utf-8")
                proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, f"node --check failed: {proc.stderr}")

    def test_headless_chromium_file_url_interactivity_and_zero_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_sample_okf_repo(
                Path(td),
                okf_toml=(
                    "[project]\n"
                    'name = "acme"\n'
                    'title = "Acme Docs"\n'
                    'tier = "package"\n'
                ),
            )
            out_path = viewer.build_viewer(repo)

            # Open directly on a Mermaid-containing doc via file:// (exact regression scenario from #16)
            report = run_headless_chromium_check(
                out_path,
                hash_fragment="#doc/present/architecture.md",
                mode="sample",
            )
            self.assertEqual(report["exceptions"], [], f"Uncaught JS exceptions: {report['exceptions']}")
            self.assertEqual(report["consoleErrors"], [], f"Console errors: {report['consoleErrors']}")
            self.assertEqual(report["logErrors"], [], f"Browser log errors: {report['logErrors']}")

            s = report["summary"]
            self.assertEqual(s["initialTitle"], "System Architecture")
            self.assertEqual(s["initialHash"], "#doc/present/architecture.md")
            self.assertGreaterEqual(s["hasMermaid"], 1)

            # :tao-blueprint: mascot logo, inline SVG favicon, collapsed Doc Info, offline Mermaid caption, no AGENTS.md
            self.assertTrue(s["mascotAndFavicon"]["hasTaoLogo"])
            self.assertTrue(s["mascotAndFavicon"]["hasFavicon"])
            self.assertGreaterEqual(s["mascotAndFavicon"]["syntaxTokenCount"], 2)
            self.assertTrue(s["mascotAndFavicon"]["docInfoCollapsed"])
            self.assertTrue(s["mascotAndFavicon"]["hasOfflineMermaidCaption"])
            self.assertFalse(s["mascotAndFavicon"]["hasAgentsInNav"])
            self.assertEqual(s["mascotAndFavicon"]["articleH1Count"], 0)

            # Copy AI Prompt works under file://
            self.assertTrue(s["copyResult"]["present"])
            self.assertEqual(s["copyResult"]["btnText"], "Copied!")
            self.assertIn("AI Prompt copied", s["copyResult"]["toastText"])

            # 3-theme pill switcher transitions cleanly even when localStorage throws
            self.assertEqual(s["themeResult"]["initial"], "blueprint")
            self.assertEqual(s["themeResult"]["midnight"]["theme"], "midnight")
            self.assertEqual(s["themeResult"]["midnight"]["bg"], "rgb(5, 8, 15)")
            self.assertEqual(s["themeResult"]["midnight"]["pressed"], "true")
            self.assertEqual(s["themeResult"]["daylight"]["theme"], "daylight")
            self.assertEqual(s["themeResult"]["daylight"]["bg"], "rgb(242, 239, 233)")
            self.assertEqual(s["themeResult"]["daylight"]["pressed"], "true")
            self.assertEqual(s["themeResult"]["blueprint"]["theme"], "blueprint")
            self.assertEqual(s["themeResult"]["blueprint"]["bg"], "rgb(9, 35, 56)")
            self.assertEqual(s["themeResult"]["blueprint"]["pressed"], "true")

            # Sidebar nav + neutral Verified 2020-01-01 (no stale alarm!)
            self.assertTrue(s["sidebarNav"]["found"])
            self.assertEqual(s["sidebarNav"]["hash"], "#doc/now.md")
            self.assertEqual(s["sidebarNav"]["title"], "Active Work")
            self.assertTrue(s["sidebarNav"]["hasVerifiedPill"])
            self.assertFalse(s["sidebarNav"]["hasStaleAlarm"])

            # Tag chip click keeps dropdown open & shows results
            self.assertTrue(s["tagClick"]["found"])
            self.assertTrue(s["tagClick"]["open"])
            self.assertGreaterEqual(s["tagClick"]["items"], 1)

            # Full-text search + keyboard shortcuts
            self.assertTrue(s["searchResult"]["openAfterInput"])
            self.assertGreaterEqual(s["searchResult"]["itemCount"], 1)
            self.assertTrue(s["searchResult"]["hasMarkTag"])
            self.assertFalse(s["searchResult"]["openAfterEsc"])
            self.assertTrue(s["searchResult"]["focusedAfterSlash"])

            # In-doc #doc/ link navigation
            self.assertEqual(s["inDocLink"]["idxTitle"], "Acme Knowledge Base")
            self.assertTrue(s["inDocLink"]["foundLink"])
            self.assertTrue(s["inDocLink"]["resultingHash"].startswith("#doc/"))

            # Decision Register: D-14 pinned first (Needs Sign-Off), normalized Superseded bucket
            self.assertTrue(s["decisionsResult"]["present"])
            self.assertEqual(s["decisionsResult"]["allCount"], 5)
            self.assertEqual(s["decisionsResult"]["firstCardId"], "D-14")
            self.assertEqual(s["decisionsResult"]["buckets"], ["ALL", "Needs Sign-Off", "Accepted", "Superseded"])
            self.assertEqual(s["decisionsResult"]["clickedFilter"], "Needs Sign-Off")
            self.assertEqual(s["decisionsResult"]["filteredCount"], 1)
            self.assertTrue(s["decisionsResult"]["cardTargetHash"].startswith("#doc/decisions.md#d-14"))

            # Code copy button
            self.assertTrue(s["codeCopy"]["present"])
            self.assertEqual(s["codeCopy"]["btnText"], "Copied")

            # Mermaid Fullscreen button + lightbox E2E (offline fallback & mock SVG across all 3 themes)
            mfs = s["mermaidFullscreen"]
            self.assertTrue(mfs["toolbar"]["found"])
            self.assertTrue(mfs["toolbar"]["hasCopy"])
            self.assertTrue(mfs["toolbar"]["hasFullscreen"])
            self.assertEqual(mfs["toolbar"]["fullscreenAria"], "Open diagram fullscreen")

            off = mfs["offline"]
            self.assertTrue(off["opened"]["open"])
            self.assertEqual(off["opened"]["ariaHidden"], "false")
            self.assertEqual(off["opened"]["display"], "flex")
            self.assertEqual(off["opened"]["modeText"], "Offline source")
            self.assertTrue(off["opened"]["hasFallback"])
            self.assertIn("flowchart LR", off["opened"]["fallbackText"])
            self.assertEqual(off["opened"]["zoomInit"], "100%")
            self.assertEqual(off["zoomIn"], "125%")
            self.assertEqual(off["zoomMid"], "100%")
            self.assertEqual(off["zoomOut"], "75%")
            self.assertEqual(off["zoomReset"], "100%")
            self.assertEqual(off["copy"]["btnText"], "Copied")
            self.assertIn("Diagram source copied", off["copy"]["toastText"])
            self.assertFalse(off["closed"]["open"])
            self.assertEqual(off["closed"]["ariaHidden"], "true")
            self.assertEqual(off["closed"]["display"], "none")
            self.assertTrue(off["closed"]["focusRestored"])

            for theme_name in ("blueprint", "midnight", "daylight"):
                with self.subTest(mermaid_fullscreen_theme=theme_name):
                    t = mfs["svgByTheme"][theme_name]
                    self.assertEqual(t["opened"]["theme"], theme_name)
                    self.assertTrue(t["opened"]["open"])
                    self.assertEqual(t["opened"]["ariaHidden"], "false")
                    self.assertEqual(t["opened"]["display"], "flex")
                    self.assertEqual(t["opened"]["modeText"], "Mermaid")
                    self.assertEqual(t["opened"]["clonedSvgId"], "bp-mmd-mock-1-fs")
                    self.assertTrue(t["opened"]["styleRewritten"])
                    self.assertEqual(t["opened"]["maxWidth"], "none")
                    self.assertGreater(t["opened"]["renderedWidth"], 700)
                    self.assertGreater(t["opened"]["renderedHeight"], 150)
                    self.assertEqual(t["opened"]["zoomInit"], "100%")
                    self.assertEqual(t["zIn"], "125%")
                    self.assertEqual(t["zOut"], "75%")
                    self.assertEqual(t["zReset"], "100%")
                    self.assertFalse(t["closed"]["open"])
                    self.assertEqual(t["closed"]["ariaHidden"], "true")
                    self.assertEqual(t["closed"]["display"], "none")
                    self.assertTrue(t["closed"]["focusRestored"])

            # 1024px responsive header: theme labels collapse & zero horizontal overflow
            self.assertFalse(s["responsive1024"]["overflows"], f"Header overflow at 1024px: {s['responsive1024']}")
            self.assertEqual(s["responsive1024"]["themeLabelDisplay"], "none")


if __name__ == "__main__":
    unittest.main()
