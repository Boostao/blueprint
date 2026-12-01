"""Comprehensive unit & integration tests for blueprint.check_okf."""

from __future__ import annotations

import contextlib
from datetime import date
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from blueprint import check_okf


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_minimal_okf_repo(root: Path, *, extra_okf_toml: str = "") -> Path:
    """Create a minimal valid OKF v0.3 repository that passes check_hygiene cleanly."""
    _write(root / "AGENTS.md", "# Agent Instructions\n\nSee [OKF Index](okf/index.md).\n")
    _write(root / "CLAUDE.md", "@AGENTS.md\n")
    _write(
        root / ".github" / "copilot-instructions.md",
        "# Copilot\n\nFollow [AGENTS.md](../AGENTS.md) and [okf/index.md](../okf/index.md).\n",
    )
    _write(root / "README.md", "# Sample Repo\n")
    _write(
        root / "okf" / "index.md",
        (
            "---\n"
            'okf_version: "0.3"\n'
            'title: "Sample Knowledge Base"\n'
            'description: "Root OKF manifest for sample repo."\n'
            "verified_at: 2026-12-01\n"
            "---\n\n"
            "# Sample Knowledge Base\n\n"
            "- [Now](now.md)\n"
            "- [Decisions](decisions.md)\n"
        ),
    )
    _write(
        root / "okf" / "now.md",
        (
            "---\n"
            "type: reference\n"
            'title: "Active Work"\n'
            'description: "Current tasks."\n'
            "status: active\n"
            "verified_at: 2026-12-01\n"
            "---\n\n"
            "# Active Work\n\nAll green.\n"
        ),
    )
    _write(
        root / "okf" / "decisions.md",
        (
            "---\n"
            "type: decision-log\n"
            'title: "Decisions"\n'
            'description: "Architectural decision register."\n'
            "status: active\n"
            "verified_at: 2026-12-01\n"
            "---\n\n"
            "# Decisions\n\n"
            "### D-01: Initial structure\n\n"
            "Use OKF v0.3.\n"
        ),
    )
    if extra_okf_toml:
        _write(root / "okf.toml", extra_okf_toml)
    return root


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")
    return proc


class TestYamlFrontmatter(unittest.TestCase):
    def test_scalars_comments_and_types(self) -> None:
        raw = (
            "---\n"
            'okf_version: "0.3"  # spec version\n'
            "title: 'Single quoted # not a comment'\n"
            'escaped: "Line with \\"quotes\\" and \\\\slash"\n'
            "count: 42\n"
            "negative: -7\n"
            "enabled: true\n"
            "disabled: false\n"
            "empty_null: null\n"
            "tilde_null: ~\n"
            "verified_at: 2026-12-01\n"
            "---\n"
            "# Body heading\n"
        )
        fm, body, err = check_okf.parse_yaml_frontmatter(raw)
        self.assertIsNone(err)
        self.assertIsNotNone(fm)
        assert fm is not None
        self.assertEqual(fm["okf_version"], "0.3")
        self.assertEqual(fm["title"], "Single quoted # not a comment")
        self.assertEqual(fm["escaped"], 'Line with "quotes" and \\slash')
        self.assertEqual(fm["count"], 42)
        self.assertEqual(fm["negative"], -7)
        self.assertIs(fm["enabled"], True)
        self.assertIs(fm["disabled"], False)
        self.assertIsNone(fm["empty_null"])
        self.assertIsNone(fm["tilde_null"])
        self.assertEqual(fm["verified_at"], "2026-12-01")
        self.assertEqual(body, "# Body heading")

    def test_lists_nested_sources_inline_objects_and_block_scalars(self) -> None:
        raw = (
            "---\n"
            "type: architecture\n"
            "tags: [core, okf, \"a, b\"]\n"
            'meta: {owner: team, priority: 1, label: "v0.3"}\n'
            "covers:\n"
            "  - src/app/**\n"
            "  - pyproject.toml\n"
            "sources:\n"
            "  - path: src/blueprint/check_okf.py\n"
            "    kind: code\n"
            '  - url: "https://example.com/spec"\n'
            "    title: Spec Ref\n"
            "nested_map:\n"
            "  tier: package\n"
            "  strict: true\n"
            "summary: |\n"
            "  Line one\n"
            "  Line two\n"
            "folded: >-\n"
            "  Alpha\n"
            "  Beta\n"
            "empty_list:\n"
            "status: active\n"
            "...\n"
            "Body text\n"
        )
        fm, body, err = check_okf.parse_yaml_frontmatter(raw)
        self.assertIsNone(err)
        assert fm is not None
        self.assertEqual(fm["tags"], ["core", "okf", "a, b"])
        self.assertEqual(fm["meta"], {"owner": "team", "priority": 1, "label": "v0.3"})
        self.assertEqual(fm["covers"], ["src/app/**", "pyproject.toml"])
        self.assertEqual(
            fm["sources"],
            [
                {"path": "src/blueprint/check_okf.py", "kind": "code"},
                {"url": "https://example.com/spec", "title": "Spec Ref"},
            ],
        )
        self.assertEqual(fm["nested_map"], {"tier": "package", "strict": True})
        self.assertEqual(fm["summary"], "Line one\nLine two")
        self.assertEqual(fm["folded"], "Alpha Beta")
        self.assertEqual(fm["empty_list"], [])
        self.assertEqual(fm["status"], "active")
        self.assertEqual(body, "Body text")

    def test_missing_unclosed_and_malformed_frontmatter(self) -> None:
        fm, body, err = check_okf.parse_yaml_frontmatter("# No frontmatter\nHello\n")
        self.assertIsNone(fm)
        self.assertIsNone(err)
        self.assertIn("# No frontmatter", body)

        fm, _body, err = check_okf.parse_yaml_frontmatter("---\ntitle: Oops\n# forgot closing fence\n")
        self.assertIsNone(fm)
        self.assertIsNotNone(err)
        self.assertIn("Unclosed", err or "")

        fm, _body, err = check_okf.parse_yaml_frontmatter("---\ntitle: Good\nnot_a_key_value_pair\n---\nBody\n")
        self.assertIsNone(fm)
        self.assertIsNotNone(err)
        self.assertIn("Malformed", err or "")


class TestHygieneChecks(unittest.TestCase):
    def test_minimal_valid_repo_passes_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            res = check_okf.check_hygiene(repo)
            self.assertEqual(res.errors, [], [e.format_human() for e in res.errors])
            self.assertEqual(res.warnings, [])
            self.assertEqual(res.stats["okf_docs"], 3)

    def test_stray_markdown_allowlist_scoped_agents_and_nested_prune_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            toml = (
                "[paths]\n"
                'prune_dirs = [".git", "node_modules", "src/blueprint/templates", "site/okf"]\n'
            )
            repo = _make_minimal_okf_repo(Path(td), extra_okf_toml=toml)
            # Pruned nested template markdown and node_modules should be ignored
            _write(repo / "src" / "blueprint" / "templates" / "core" / "sample.md", "# Template\n")
            _write(repo / "site" / "okf" / "generated.md", "# Built\n")
            _write(repo / "node_modules" / "pkg" / "README.md", "# Dep\n")
            # Scoped AGENTS.md allowed by default
            _write(repo / "packages" / "sub" / "AGENTS.md", "# Sub-package rules\n")
            # Allowed dirs
            _write(repo / ".agents" / "skills" / "demo" / "SKILL.md", "# Skill\n")
            _write(repo / "archive" / "old_notes.md", "# Old\n")
            # Stray markdown outside allowlist
            _write(repo / "notes" / "random.md", "# Stray\n")

            res = check_okf.check_hygiene(repo)
            codes = [(e.code, e.path) for e in res.errors]
            self.assertEqual(codes, [("stray-markdown", "notes/random.md")])

            # Disabling allow_scoped_agents_md flags packages/sub/AGENTS.md
            _write(
                repo / "okf.toml",
                "[hygiene]\nallow_scoped_agents_md = false\n" + toml,
            )
            res2 = check_okf.check_hygiene(repo)
            stray_paths = {e.path for e in res2.errors if e.code == "stray-markdown"}
            self.assertEqual(stray_paths, {"notes/random.md", "packages/sub/AGENTS.md"})

    def test_rule_index_and_now_budgets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            toml = (
                "[hygiene]\n"
                "max_rule_bytes = 200\n"
                "max_index_bytes = 300\n"
                "max_now_lines = 10\n"
            )
            repo = _make_minimal_okf_repo(Path(td), extra_okf_toml=toml)
            _write(repo / "AGENTS.md", "# Rules\n" + ("x" * 210) + "\n")
            _write(repo / "sub" / "AGENTS.md", "# Scoped\n" + ("y" * 210) + "\n")
            idx_text = (repo / "okf" / "index.md").read_text(encoding="utf-8")
            _write(repo / "okf" / "index.md", idx_text + "\n" + ("z" * 310) + "\n")
            now_text = (repo / "okf" / "now.md").read_text(encoding="utf-8")
            _write(repo / "okf" / "now.md", now_text + "\n" + "\n".join(f"- item {i}" for i in range(15)) + "\n")

            res = check_okf.check_hygiene(repo)
            by_code = {(e.code, e.path) for e in res.errors}
            self.assertIn(("rule-budget", "AGENTS.md"), by_code)
            self.assertIn(("rule-budget", "sub/AGENTS.md"), by_code)
            self.assertIn(("index-budget", "okf/index.md"), by_code)
            self.assertIn(("now-budget", "okf/now.md"), by_code)

    def test_default_budgets_exact_thresholds(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            # okf/index.md > 10240 bytes fails default 10 KB budget
            base_idx = (repo / "okf" / "index.md").read_text(encoding="utf-8")
            _write(repo / "okf" / "index.md", base_idx + ("a" * 10250))
            # okf/now.md > 120 lines fails default 120-line budget
            base_now = (repo / "okf" / "now.md").read_text(encoding="utf-8")
            _write(repo / "okf" / "now.md", base_now + "\n" + "\n".join(f"line {i}" for i in range(125)))
            # AGENTS.md >= 24000 bytes fails default 24 KB rule budget
            _write(repo / "AGENTS.md", "r" * 24000)

            res = check_okf.check_hygiene(repo)
            codes = {e.code for e in res.errors}
            self.assertEqual(codes, {"rule-budget", "index-budget", "now-budget"})

    def test_index_completeness_flat_and_multi_index_bfs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            # Unlinked doc in flat layout
            _write(
                repo / "okf" / "orphan.md",
                "---\ntype: concept\ntitle: Orphan\ndescription: Unlinked.\nstatus: active\n---\n# Orphan\n",
            )
            res = check_okf.check_hygiene(repo)
            self.assertEqual([(e.code, e.path) for e in res.errors], [("unindexed-okf-doc", "okf/orphan.md")])

            # Multi-index BFS with cyclic link back to root index + okf/AGENTS.md exemption
            (repo / "okf" / "orphan.md").unlink()
            _write(repo / "okf" / "AGENTS.md", "# OKF self-curation rules\n")
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.3"\n'
                    "title: Root\n"
                    "description: Root manifest\n"
                    "---\n\n"
                    "- [Now](now.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Present Index](02_present/index.md)\n"
                ),
            )
            _write(
                repo / "okf" / "02_present" / "index.md",
                (
                    "---\n"
                    "title: Present\n"
                    "description: Present sub-index\n"
                    "---\n\n"
                    "- [Back](../index.md)\n"
                    "- [Architecture](architecture.md)\n"
                    "- [Deep](deep/index.md)\n"
                ),
            )
            _write(
                repo / "okf" / "02_present" / "architecture.md",
                "---\ntype: architecture\ntitle: Arch\ndescription: Arch.\nstatus: active\n---\n# Arch\n",
            )
            _write(
                repo / "okf" / "02_present" / "deep" / "index.md",
                "---\ntitle: Deep\ndescription: Deep sub-index\n---\n- [Leaf](leaf.md)\n",
            )
            _write(
                repo / "okf" / "02_present" / "deep" / "leaf.md",
                "---\ntype: concept\ntitle: Leaf\ndescription: Deep leaf.\nstatus: active\n---\n# Leaf\n",
            )
            res2 = check_okf.check_hygiene(repo)
            self.assertEqual(res2.errors, [], [e.format_human() for e in res2.errors])

    def test_legacy_and_missing_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            (repo / "okf" / "index.md").unlink()
            res_missing = check_okf.check_hygiene(repo)
            self.assertIn("missing-index", {e.code for e in res_missing.errors})

            _write(
                repo / "okf" / "00_index.md",
                "---\ntype: reference\ntitle: Legacy\ndescription: Old index\nstatus: active\n---\n# Old\n",
            )
            res_legacy = check_okf.check_hygiene(repo)
            self.assertIn("legacy-index", {e.code for e in res_legacy.errors})

    def test_frontmatter_validation_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.2"\n'
                    "title: Sample\n"
                    "---\n"
                    "- [Now](now.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Minimal](minimal.md)\n"
                    "- [NoStatus](nostatus.md)\n"
                    "- [BadDoc](bad.md)\n"
                    "- [NoFm](nofm.md)\n"
                    "- [Unclosed](unclosed.md)\n"
                ),
            )
            # High-signal minimal leaf (only title + canonical status; omitting type & description is 0 errors/0 warnings!)
            _write(
                repo / "okf" / "minimal.md",
                "---\ntitle: Minimal Leaf\nstatus: active\n---\n# Minimal\n",
            )
            # Missing status on leaf -> non-blocking warning (not error)
            _write(
                repo / "okf" / "nostatus.md",
                "---\ntitle: No Status Leaf\n---\n# No Status\n",
            )
            # Missing title + invalid status + invalid date/duration + non-list covers -> hard errors
            _write(
                repo / "okf" / "bad.md",
                (
                    "---\n"
                    "type: concept\n"
                    "status: bogus-state\n"
                    "verified_at: 2026-99-99\n"
                    "stale_after: forever\n"
                    'covers: "not-a-list"\n'
                    "---\n# Bad\n"
                ),
            )
            _write(repo / "okf" / "nofm.md", "# No frontmatter\n")
            _write(repo / "okf" / "unclosed.md", "---\ntype: concept\ntitle: Open\n")

            res = check_okf.check_hygiene(repo)
            codes = {(e.code, e.path) for e in res.errors}
            warn_codes = {(w.code, w.path) for w in res.warnings}
            self.assertIn(("okf-version", "okf/index.md"), codes)
            self.assertIn(("frontmatter-field", "okf/bad.md"), codes)
            self.assertIn(("frontmatter-status", "okf/bad.md"), codes)
            self.assertIn(("frontmatter-date", "okf/bad.md"), codes)
            self.assertIn(("frontmatter-duration", "okf/bad.md"), codes)
            self.assertIn(("missing-frontmatter", "okf/nofm.md"), codes)
            self.assertIn(("frontmatter-syntax", "okf/unclosed.md"), codes)
            # Minimal leaf must have 0 errors and 0 warnings
            self.assertNotIn("okf/minimal.md", {f.path for f in res.findings})
            # Missing description on root index & missing status on leaf are warnings only
            self.assertIn(("frontmatter-field", "okf/index.md"), warn_codes)
            self.assertIn(("frontmatter-field", "okf/nostatus.md"), warn_codes)
            self.assertNotIn("okf/nostatus.md", {e.path for e in res.errors})

    def test_broken_links_ignore_fenced_and_inline_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "type: reference\n"
                    "title: Active\n"
                    "description: Link test.\n"
                    "status: active\n"
                    "---\n\n"
                    "Valid link: [Decisions](decisions.md#d-01 \"Decision Log\") and [anchor](#top).\n"
                    "External: [Web](https://example.com/nope) [Mail](mailto:a@b.test) [Conv](conversation://abc)\n"
                    "Inline code ignored: `[ghost](does_not_exist.md)` and ``[ghost2](nope.md)``.\n\n"
                    "```markdown\n"
                    "[fenced-backtick](missing_in_fence.md)\n"
                    "```\n\n"
                    "~~~\n"
                    "[fenced-tilde](missing_in_tilde.md)\n"
                    "~~~\n\n"
                    "Real broken link: [Broken](really_missing.md#sec)\n"
                ),
            )
            res = check_okf.check_hygiene(repo)
            broken = [e for e in res.errors if e.code == "broken-link"]
            self.assertEqual(len(broken), 1)
            self.assertEqual(broken[0].path, "okf/now.md")
            self.assertIn("really_missing.md", broken[0].message)
            self.assertEqual(broken[0].line, 20)

    def test_personal_path_leak_detection_vs_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            # Safe placeholders should pass cleanly
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "type: reference\n"
                    "title: Placeholders\n"
                    "description: Safe paths.\n"
                    "status: active\n"
                    "---\n\n"
                    "Examples:\n"
                    "- /home/<user>/work/repo\n"
                    "- /home/runner/work/repo\n"
                    "- /Users/alice/dev/repo\n"
                    "- C:\\Users\\bob\\repo\n"
                    "- /home/your-user/project\n"
                ),
            )
            # Historical archive paths are exempt
            _write(repo / "archive" / "legacy.md", "Old machine: /home/jdoe/old\n")

            res_safe = check_okf.check_hygiene(repo)
            self.assertEqual(res_safe.errors, [], [e.format_human() for e in res_safe.errors])

            # Real personal paths (Linux, macOS, Windows) must be caught
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "type: reference\n"
                    "title: Leaks\n"
                    "description: Hardcoded personal paths.\n"
                    "status: active\n"
                    "---\n\n"
                    "Linux: /home/bruno/Work/secret\n"
                    "macOS: /Users/jane/Documents/repo\n"
                    "Windows: C:\\Users\\carlos\\Code\\app\n"
                ),
            )
            res_leak = check_okf.check_hygiene(repo)
            leaks = [e for e in res_leak.errors if e.code == "personal-path-leak"]
            self.assertEqual(len(leaks), 3)
            joined = "\n".join(e.message for e in leaks)
            self.assertIn("/home/bruno/", joined)
            self.assertIn("/Users/jane/", joined)
            self.assertIn("C:\\Users\\carlos\\", joined)

    def test_banned_tokens_whitespace_filenames_and_duplicate_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            toml = (
                "[[hygiene.banned_tokens]]\n"
                'pattern = "LEGACY_CODENAME"\n'
                'message = "Do not use LEGACY_CODENAME"\n'
                "[[hygiene.banned_tokens]]\n"
                'pattern = "oldbrand"\n'
                "ignore_case = true\n"
                'message = "Avoid oldbrand"\n'
            )
            repo = _make_minimal_okf_repo(Path(td), extra_okf_toml=toml)
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.3"\n'
                    "title: Sample\n"
                    "description: Root\n"
                    "---\n\n"
                    "- [Now](now.md)\n"
                    "- [Log](log.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Sub Decisions](sub/decisions_and_gaps.md)\n"
                ),
            )
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "title: Now\n"
                    "status: active\n"
                    "---\n\n"
                    "Mentions LEGACY_CODENAME and OldBrand here.\n"
                ),
            )
            # decisions.md and log.md are exempt from banned_tokens (recording historical renames never breaks CI!)
            _write(
                repo / "okf" / "log.md",
                "---\ntitle: Log\nstatus: active\n---\nRenamed LEGACY_CODENAME and OldBrand.\n",
            )
            _write(
                repo / "okf" / "decisions.md",
                (
                    "---\n"
                    "title: Decisions\n"
                    "status: active\n"
                    "---\n\n"
                    "<!-- ### D-01: Commented example must be ignored -->\n\n"
                    "### D-01: Rename LEGACY_CODENAME to Modern\n\nText.\n\n"
                    "### D-02: Second\n\nText.\n"
                ),
            )
            # Global cross-file duplicate D-01 across decisions.md and sub/decisions_and_gaps.md
            _write(
                repo / "okf" / "sub" / "decisions_and_gaps.md",
                (
                    "---\n"
                    "title: Sub Decisions\n"
                    "status: active\n"
                    "---\n\n"
                    "### D-01: Cross-file duplicate\n\nText.\n"
                ),
            )
            _write(repo / "src" / "file with spaces.txt", "oops\n")

            res = check_okf.check_hygiene(repo)
            err_codes = [e.code for e in res.errors]
            warn_codes = [w.code for w in res.warnings]
            # Only now.md triggers banned-token (decisions.md and log.md are exempt!)
            self.assertEqual(err_codes.count("banned-token"), 2)
            self.assertEqual({e.path for e in res.errors if e.code == "banned-token"}, {"okf/now.md"})
            # filename-space defaults to warning (not error)
            self.assertNotIn("filename-space", err_codes)
            self.assertIn("filename-space", warn_codes)
            # Global cross-file duplicate D-01 caught referencing okf/decisions.md
            self.assertIn("duplicate-decision-id", err_codes)
            dup = next(e for e in res.errors if e.code == "duplicate-decision-id")
            self.assertEqual(dup.path, "okf/sub/decisions_and_gaps.md")
            self.assertIn("okf/decisions.md:", dup.message)

            # filename_spaces_mode = "error" promotes to error; legacy forbid_filename_spaces = false turns off
            _write(repo / "okf.toml", '[hygiene]\nfilename_spaces_mode = "error"\n')
            res_err_sp = check_okf.check_hygiene(repo)
            self.assertIn("filename-space", [e.code for e in res_err_sp.errors])

            _write(repo / "okf.toml", "[hygiene]\nforbid_filename_spaces = false\n")
            res_off_sp = check_okf.check_hygiene(repo)
            self.assertNotIn("filename-space", [f.code for f in res_off_sp.findings])

    def test_calendar_freshness_warn_vs_strict_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "type: reference\n"
                    "title: Stale Now\n"
                    "description: Needs verification.\n"
                    "status: active\n"
                    "verified_at: 2026-01-01\n"
                    "stale_after: 30d\n"
                    "---\n\n# Active\n"
                ),
            )
            # Within 30d -> clean
            res_fresh = check_okf.check_hygiene(repo, today=date(2026, 1, 20))
            self.assertEqual(res_fresh.errors, [])
            self.assertEqual(res_fresh.warnings, [])

            # Beyond 30d -> warning by default
            res_warn = check_okf.check_hygiene(repo, today=date(2026, 3, 1))
            self.assertEqual(res_warn.errors, [])
            self.assertEqual([w.code for w in res_warn.warnings], ["stale-doc"])

            # Beyond 30d + strict_freshness -> hard error
            res_strict = check_okf.check_hygiene(repo, today=date(2026, 3, 1), strict_freshness=True)
            self.assertEqual([e.code for e in res_strict.errors], ["stale-doc"])
            self.assertEqual(res_strict.warnings, [])

    def test_covers_pr_diff_staleness_with_real_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.3"\n'
                    "title: Sample\n"
                    "description: Root\n"
                    "---\n\n"
                    "- [Now](now.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Architecture](architecture.md)\n"
                ),
            )
            _write(
                repo / "okf" / "architecture.md",
                (
                    "---\n"
                    "type: architecture\n"
                    "title: Architecture\n"
                    "description: Covers src.\n"
                    "status: active\n"
                    "verified_at: 2026-12-01\n"
                    "covers:\n"
                    '  - "src/**/*.py"\n'
                    "---\n\n# Architecture\n"
                ),
            )
            _write(repo / "src" / "core" / "engine.py", "VALUE = 1\n")

            _git(repo, "init")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "initial")

            # Modify covered code without updating okf/architecture.md
            _write(repo / "src" / "core" / "engine.py", "VALUE = 2\n")
            _git(repo, "add", "src/core/engine.py")
            _git(repo, "commit", "-m", "update engine")

            res_warn = check_okf.check_hygiene(repo, diff_base="HEAD~1")
            self.assertEqual(res_warn.errors, [])
            self.assertEqual([(w.code, w.path) for w in res_warn.warnings], [("covers-drift", "okf/architecture.md")])
            self.assertIn("src/core/engine.py", res_warn.warnings[0].message)

            res_strict = check_okf.check_hygiene(repo, diff_base="HEAD~1", strict_freshness=True)
            self.assertEqual([(e.code, e.path) for e in res_strict.errors], [("covers-drift", "okf/architecture.md")])

            # Now update okf/architecture.md in the same diff range -> drift clears
            _write(
                repo / "okf" / "architecture.md",
                (repo / "okf" / "architecture.md").read_text(encoding="utf-8") + "\nUpdated for VALUE=2.\n",
            )
            _git(repo, "add", "okf/architecture.md")
            _git(repo, "commit", "-m", "sync architecture doc")

            res_synced = check_okf.check_hygiene(repo, diff_base="HEAD~2", strict_freshness=True)
            self.assertEqual(res_synced.errors, [])
            self.assertEqual(res_synced.warnings, [])

    def test_custom_plugin_loading_api_variants_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            pdir = repo / "scripts" / "okf_checks.d"
            # Ignored helper
            _write(pdir / "_helper.py", "def check(ctx): raise RuntimeError('must not run')\n")
            # Dict-list plugin verifying context keys
            _write(
                pdir / "01_dicts.py",
                (
                    "def check(context):\n"
                    "    assert 'repo_root' in context and 'okf_docs' in context\n"
                    "    return [\n"
                    "        {'severity': 'warning', 'code': 'custom-warn', 'message': 'Heads up', 'path': 'okf/now.md', 'line': 2},\n"
                    "    ]\n"
                ),
            )
            # Tuple (errors, warnings) plugin
            _write(
                pdir / "02_tuple.py",
                "def check(context):\n    return (['tuple error'], ['tuple warn'])\n",
            )
            # Missing check() plugin
            _write(pdir / "03_missing_fn.py", "VALUE = 123\n")
            # Crashing plugin
            _write(pdir / "04_crash.py", "def check(context):\n    raise ValueError('boom')\n")

            res = check_okf.check_hygiene(repo)
            err_codes = {e.code for e in res.errors}
            warn_codes = {w.code for w in res.warnings}
            self.assertEqual(err_codes, {"plugin:02_tuple", "plugin-api", "plugin-crash"})
            self.assertEqual(warn_codes, {"custom-warn", "plugin:02_tuple"})

    def test_cli_json_and_github_annotations_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(repo / "stray.md", "# Oops\n")
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "type: reference\n"
                    "title: Stale\n"
                    "description: Stale doc.\n"
                    "status: active\n"
                    "verified_at: 2020-01-01\n"
                    "stale_after: 30d\n"
                    "---\n# Stale\n"
                ),
            )

            # --json mode
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = check_okf.main(["--root", str(repo), "--json"])
            self.assertEqual(rc, 1)
            payload = json.loads(out_buf.getvalue())
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["stats"]["errors"], 1)
            self.assertEqual(payload["stats"]["warnings"], 1)
            self.assertEqual(payload["errors"][0]["code"], "stray-markdown")
            self.assertEqual(payload["warnings"][0]["code"], "stale-doc")

            # --github-annotations mode
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc2 = check_okf.main(["--root", str(repo), "--github-annotations"])
            self.assertEqual(rc2, 1)
            gh_stdout = out_buf.getvalue()
            self.assertIn("::warning file=okf/now.md,line=1,title=OKF stale-doc::", gh_stdout)
            self.assertIn("::error file=stray.md,title=OKF stray-markdown::", gh_stdout)

            # Fix stray.md -> exit 0 even with warning
            (repo / "stray.md").unlink()
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc3 = check_okf.main(["--root", str(repo), "--json"])
            self.assertEqual(rc3, 0)
            payload3 = json.loads(out_buf.getvalue())
            self.assertTrue(payload3["ok"])
            self.assertEqual(payload3["stats"]["warnings"], 1)

    def test_duration_units_glob_matching_and_decisions_and_gaps_filename(self) -> None:
        self.assertEqual(check_okf.parse_duration_days("10d"), 10)
        self.assertEqual(check_okf.parse_duration_days("2w"), 14)
        self.assertEqual(check_okf.parse_duration_days("3m"), 90)
        self.assertEqual(check_okf.parse_duration_days("1y"), 365)
        self.assertIsNone(check_okf.parse_duration_days("abc"))

        self.assertTrue(check_okf._glob_matches("src/a/b/c.py", "src/**/*.py"))
        self.assertTrue(check_okf._glob_matches("src/c.py", "src/**/*.py"))
        self.assertFalse(check_okf._glob_matches("other/c.py", "src/**/*.py"))
        self.assertTrue(check_okf._glob_matches("deploy/helm/values.yaml", "deploy/"))
        self.assertTrue(check_okf._glob_matches("src/a.go", "src/*.go"))

        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.3"\n'
                    "title: Sample\n"
                    "description: Root\n"
                    "---\n"
                    "- [Now](now.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Gaps](decisions_and_gaps.md)\n"
                ),
            )
            _write(
                repo / "okf" / "decisions_and_gaps.md",
                (
                    "---\n"
                    "type: decision-log\n"
                    "title: Decisions and Gaps\n"
                    "description: Log.\n"
                    "status: active\n"
                    "---\n\n"
                    "## D-10: One\n\n## D-10: Duplicate\n"
                ),
            )
            res = check_okf.check_hygiene(repo)
            self.assertEqual([(e.code, e.path) for e in res.errors], [("duplicate-decision-id", "okf/decisions_and_gaps.md")])

    def test_vendored_script_standalone_execution_and_github_env(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td), extra_okf_toml='schema_version = 1\n')
            vendored = repo / "scripts" / "check-okf.py"
            vendored.parent.mkdir(parents=True, exist_ok=True)
            vendored.write_bytes(Path(check_okf.__file__).read_bytes())

            # Running vendored script with no --root from an unrelated cwd auto-detects repo via okf.toml
            proc = subprocess.run(
                [sys.executable, str(vendored)],
                cwd="/tmp",
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertIn("OK: OKF v0.3 hygiene passed", proc.stdout)

            # GITHUB_ACTIONS=true auto-enables ::error annotations
            _write(repo / "stray_env.md", "# Stray\n")
            env = {**os.environ, "GITHUB_ACTIONS": "true"}
            proc2 = subprocess.run(
                [sys.executable, str(vendored)],
                cwd="/tmp",
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc2.returncode, 1)
            self.assertIn("::error file=stray_env.md,title=OKF stray-markdown::", proc2.stdout)

    def test_git_aware_discovery_local_files_polyglot_pruning_secrets_and_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(Path(td))
            _write(repo / ".gitignore", ".agents.local.md\nCLAUDE.local.md\nscratch/\n")
            # Local personal files with hardcoded /home/bruno/... paths MUST NOT fail stray-markdown or personal-path-leak!
            _write(repo / ".agents.local.md", "# Local Refs\nSibling repo: /home/bruno/Work/ref/\n")
            _write(repo / "CLAUDE.local.md", "# Local Claude\nLocal data: /home/bruno/Work/ref/\n")
            # Gitignored scratch markdown must be ignored; unstaged non-ignored stray MUST be caught
            _write(repo / "scratch" / "draft.md", "# Ignored draft\n")
            # fnmatch *.Rcheck pruning & _pkgdown.yml docs/ auto-pruning
            _write(repo / "okf.toml", '[paths]\nprune_dirs = [".git", "*.Rcheck"]\n')
            _write(repo / "demo.Rcheck" / "00check.md", "# R CMD check output\n")
            _write(repo / "_pkgdown.yml", "url: https://example.org\n")
            _write(repo / "docs" / "articles" / "intro.md", "# Generated pkgdown doc\n")
            # Subdir README/NEWS/ORIGIN & AI tool configs allowed by default
            _write(repo / "r" / "README.md", "# R Package\n")
            _write(repo / "api" / "README.md", "# API\n")
            _write(repo / "r" / "NEWS.md", "# News\n")
            _write(repo / "data" / "ORIGIN.md", "# Origin\n")
            _write(repo / "GEMINI.md", "# Gemini\n")
            _write(repo / ".cursor" / "rules" / "style.md", "# Cursor rule\n")
            _write(repo / ".claude" / "notes.md", "# Claude config\n")
            # Safe .env.example and test fixture key allowed
            _write(repo / ".env.example", "API_KEY=changeme\n")
            _write(repo / "tests" / "fixtures" / "mock.key", "dummy\n")

            _git(repo, "init")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "clean polyglot repo")

            res_clean = check_okf.check_hygiene(repo)
            self.assertEqual(res_clean.errors, [], [e.format_human() for e in res_clean.errors])
            self.assertEqual(res_clean.warnings, [], [w.format_human() for w in res_clean.warnings])

            # Unstaged non-ignored stray .md IS still caught
            _write(repo / "notes" / "untracked_stray.md", "# Stray\n")
            # Core tracked-env-secret blocks tracked .env and .pem/.key
            _write(repo / ".env", "SECRET=live\n")
            _write(repo / "certs" / "prod.pem", "PRIVATE KEY\n")
            _git(repo, "add", "-f", ".env", "certs/prod.pem")
            # Unedited template placeholder triggers non-blocking warning (outside code fences)
            _write(
                repo / "okf" / "now.md",
                (
                    "---\n"
                    "title: Active\n"
                    "status: active\n"
                    "---\n\n"
                    "<!-- Replace with real goals -->\n"
                    "Repo: https://github.com/your-org/demo\n"
                    "Status: Pending Population\n"
                    "`your-org/ignored-inline`\n"
                ),
            )

            res_issues = check_okf.check_hygiene(repo)
            err_pairs = {(e.code, e.path) for e in res_issues.errors}
            self.assertIn(("stray-markdown", "notes/untracked_stray.md"), err_pairs)
            self.assertIn(("tracked-env-secret", ".env"), err_pairs)
            self.assertIn(("tracked-env-secret", "certs/prod.pem"), err_pairs)
            self.assertNotIn(("tracked-env-secret", ".env.example"), err_pairs)
            self.assertNotIn(("tracked-env-secret", "tests/fixtures/mock.key"), err_pairs)

            placeholders = [w for w in res_issues.warnings if w.code == "template-placeholder"]
            self.assertEqual(len(placeholders), 3)

    def test_round2_additive_paths_unquote_zero_indent_yaml_repo_files_and_pkgdown_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_minimal_okf_repo(
                Path(td),
                extra_okf_toml=(
                    "[project]\n"
                    'repo = "your-org/sample"\n\n'
                    "[paths]\n"
                    'allowed_exact_md = ["CODE_OF_CONDUCT.md"]\n'
                    'prune_dirs = ["output"]\n'
                ),
            )
            # Additive [paths] unioning: CODE_OF_CONDUCT.md allowed AND default CLAUDE.md STILL allowed!
            _write(repo / "CODE_OF_CONDUCT.md", "# Code of Conduct\n")
            _write(repo / "CLAUDE.md", "@AGENTS.md\n")
            # output/ pruned AND default node_modules/ STILL pruned!
            _write(repo / "output" / "report.md", "# Generated output\n")
            _write(repo / "node_modules" / "pkg" / "NOTES.md", "# Dependency notes\n")
            # Subdir _pkgdown.yaml auto-prunes pkg/docs/
            _write(repo / "pkg" / "_pkgdown.yaml", "url: https://example.org\n")
            _write(repo / "pkg" / "docs" / "reference" / "fn.md", "# Pkgdown generated\n")
            # URL-encoded relative link [Spec](CAD%20Spec.md) + 0-indent YAML block list (`tags:\n- foo`)
            _write(
                repo / "okf" / "CAD Spec.md",
                (
                    "---\n"
                    "title: CAD Spec\n"
                    "status: active\n"
                    "tags:\n"
                    "- geometry\n"
                    "- tolerances\n"
                    "---\n\n"
                    "# CAD Spec\n"
                ),
            )
            _write(
                repo / "okf" / "index.md",
                (
                    "---\n"
                    'okf_version: "0.3"\n'
                    "title: Sample\n"
                    "description: Root\n"
                    "---\n"
                    "- [Now](now.md)\n"
                    "- [Decisions](decisions.md)\n"
                    "- [Spec](CAD%20Spec.md)\n"
                ),
            )
            # Plugin verifying repo_files is passed in context and respects .gitignore + prune_dirs
            _write(repo / ".gitignore", "ignored_dir/\n")
            _write(repo / "ignored_dir" / "secret.txt", "ignored\n")
            _write(repo / "src" / "app.py", "print('ok')\n")
            _write(
                repo / "scripts" / "okf_checks.d" / "verify_context.py",
                (
                    "def check(ctx):\n"
                    "    rf = ctx.get('repo_files')\n"
                    "    if not isinstance(rf, list):\n"
                    "        return [{'severity': 'error', 'code': 'missing-repo-files', 'message': 'no repo_files'}]\n"
                    "    issues = []\n"
                    "    if 'src/app.py' not in rf:\n"
                    "        issues.append({'severity': 'error', 'code': 'missing-app', 'message': f'missing src/app.py in {rf}'})\n"
                    "    if 'ignored_dir/secret.txt' in rf:\n"
                    "        issues.append({'severity': 'error', 'code': 'leaked-ignored', 'message': 'gitignored file leaked'})\n"
                    "    if 'output/report.md' in rf or 'node_modules/pkg/NOTES.md' in rf:\n"
                    "        issues.append({'severity': 'error', 'code': 'leaked-pruned', 'message': 'pruned file leaked'})\n"
                    "    return issues\n"
                ),
            )
            _git(repo, "init")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "round2 check_okf fixture")

            # Verify 0-indent YAML list parses into Python list
            fm, _body, fm_err = check_okf.parse_yaml_frontmatter((repo / "okf" / "CAD Spec.md").read_text(encoding="utf-8"))
            self.assertIsNone(fm_err)
            self.assertEqual(fm.get("tags"), ["geometry", "tolerances"])

            res = check_okf.check_hygiene(repo)
            self.assertEqual(res.errors, [], [e.format_human() for e in res.errors])
            # your-org/ in okf.toml triggers template-placeholder warning
            warn_pairs = {(w.code, w.path) for w in res.warnings}
            self.assertIn(("template-placeholder", "okf.toml"), warn_pairs)
            self.assertIn(("filename-space", "okf/CAD Spec.md"), warn_pairs)

            # Opt-out: [paths] replace_defaults = true replaces defaults instead of unioning
            _write(
                repo / "okf.toml",
                (
                    "[paths]\n"
                    "replace_defaults = true\n"
                    'allowed_exact_md = ["CODE_OF_CONDUCT.md", "AGENTS.md"]\n'
                    'prune_dirs = [".git", "output"]\n'
                ),
            )
            res_replace = check_okf.check_hygiene(repo)
            err_pairs = {(e.code, e.path) for e in res_replace.errors}
            self.assertIn(("stray-markdown", "CLAUDE.md"), err_pairs)
            self.assertIn(("stray-markdown", "node_modules/pkg/NOTES.md"), err_pairs)

        # Also verify .agents.local.md / CLAUDE.local.md ignored even outside git repos
        with tempfile.TemporaryDirectory() as td:
            repo_nogit = _make_minimal_okf_repo(Path(td))
            _write(repo_nogit / ".agents.local.md", "Local: /home/bruno/Work/ref/\n")
            _write(repo_nogit / "CLAUDE.local.md", "Local: /home/bruno/Work/ref/\n")
            res_nogit = check_okf.check_hygiene(repo_nogit)
            self.assertEqual(res_nogit.errors, [], [e.format_human() for e in res_nogit.errors])


if __name__ == "__main__":
    unittest.main()
