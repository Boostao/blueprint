"""Unit & integration tests for blueprint.harvest."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from blueprint import harvest


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Harvest Tester",
        "GIT_AUTHOR_EMAIL": "tester@example.com",
        "GIT_COMMITTER_NAME": "Harvest Tester",
        "GIT_COMMITTER_EMAIL": "tester@example.com",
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


class TestStackAndTraitDetection(unittest.TestCase):
    def test_pure_generic_repo_zero_traits_core_tier(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(repo / "README.md", "# Plain Repo\n\nJust notes and text.\n")
            _write(repo / "notes.txt", "hello world\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "core")
            self.assertEqual(rec["recommended_tier"], "core")
            self.assertEqual(rec["traits"], [])
            self.assertEqual(rec["recommended_traits"], [])
            self.assertFalse(rec["legacy_okf_migration"])

    def test_r_package_detection_pkgdown_and_inst_examples_qmd_not_batch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(
                repo / "DESCRIPTION",
                "Package: demoR\nTitle: Demo R Package\nVersion: 0.4.2\n",
            )
            _write(repo / "NAMESPACE", "export(compute_score)\n")
            _write(repo / "R" / "score.R", "compute_score <- function(x) x + 1\n")
            _write(repo / "_pkgdown.yml", "url: https://example.org/demoR\n")
            _write(repo / "docs" / "reference" / "score.md", "# Generated pkgdown\n")
            # inst/examples/*.qmd and tests/*.qmd MUST NOT trigger batch-data!
            _write(repo / "inst" / "examples" / "demo.qmd", "# Example\n")
            _write(repo / "tests" / "test_report.qmd", "# Test\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "core")
            self.assertEqual(rec["traits"], ["r-pkg"])
            self.assertNotIn("batch-data", rec["traits"])
            self.assertTrue(rec["signals"]["r"]["package_detected"])
            self.assertEqual(rec["r_pkg_dirs"], ["."])
            self.assertTrue(rec["has_pkgdown"])
            self.assertEqual(rec["manifest_metadata"]["r_packages"][0]["package"], "demoR")
            self.assertEqual(rec["manifest_metadata"]["r_packages"][0]["version"], "0.4.2")
            # pkgdown docs/ should be pruned so 0 stray markdown
            self.assertEqual(rec["signals"]["docs_okf"]["stray_markdown_files"], [])

    def test_cad_money_supply_julia_dir_and_svg_charts_never_trigger_cad_design(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "cad_money_supply_julia"
            _write(repo / "Project.toml", 'name = "CADMoneySupply"\n')
            _write(repo / "scripts" / "plot_m2.jl", 'println("plot")\n')
            _write(repo / "cad" / "m2_supply_chart.svg", "<svg></svg>\n")
            _write(repo / "output" / "cad_cpi_chart.svg", "<svg></svg>\n")
            _write(repo / "charts" / "cad_rates.svg", "<svg></svg>\n")
            _write(repo / "charts" / "gdp.svg", "<svg></svg>\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "core")
            self.assertIn("batch-data", rec["traits"])
            self.assertNotIn("cad-design", rec["traits"])
            self.assertFalse(rec["signals"]["cad_design"]["detected"])

    def test_go_wails_and_svelte_with_subdir_go_mod_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(
                repo / "app" / "go.mod",
                "module example.com/deskapp\n\ngo 1.23\n\nrequire github.com/wailsapp/wails/v3 v3.0.0\n",
            )
            _write(repo / "app" / "wails.json", '{"name": "deskapp"}\n')
            _write(repo / "app" / "Taskfile.yml", "version: '3'\n")
            _write(repo / "app" / "main.go", "package main\nfunc main() {}\n")
            _write(
                repo / "app" / "frontend" / "package.json",
                json.dumps({"name": "desk-ui", "dependencies": {"svelte": "^5.0.0"}}),
            )
            _write(repo / "app" / "frontend" / "svelte.config.js", "export default {};\n")
            for i in range(4):
                _write(repo / "app" / "frontend" / "icons" / f"icon_{i}.svg", "<svg></svg>\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "system")
            self.assertIn("go-wails", rec["traits"])
            self.assertNotIn("cad-design", rec["traits"])
            self.assertEqual(rec["go_mod_dirs"], ["app"])
            self.assertTrue(rec["signals"]["go_wails"]["wails_detected"])
            self.assertTrue(rec["signals"]["js_ts_svelte"]["svelte_detected"])

    def test_service_deploy_docker_helm_api_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(repo / "Dockerfile", "FROM python:3.12-slim\n")
            _write(repo / "docker-compose.yml", "services:\n  api:\n    build: .\n")
            _write(repo / "helm" / "app" / "Chart.yaml", "apiVersion: v2\nname: app\n")
            _write(repo / "api" / "server.py", "def app(): pass\n")
            _write(repo / "Caddyfile", ':80 {\n  respond "ok"\n}\n')

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "core")
            self.assertIn("service-deploy", rec["traits"])
            self.assertTrue(rec["signals"]["service_deploy"]["detected"])
            self.assertIn("Dockerfile", rec["signals"]["service_deploy"]["manifests"])
            self.assertIn("helm", rec["signals"]["service_deploy"]["dirs"])

    def test_cad_design_hard_files_and_explicit_merch_svg_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(repo / "enclosure.scad", "cube([10, 20, 5]);\n")
            _write(repo / "pcb" / "board.kicad_pro", "{}\n")
            _write(repo / "export" / "case.step", "ISO-10303-21;\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "core")
            self.assertEqual(rec["traits"], ["cad-design"])
            self.assertEqual(rec["signals"]["cad_design"]["cad_file_count"], 3)

        with tempfile.TemporaryDirectory() as td:
            repo2 = Path(td)
            _write(repo2 / "merch" / "badge_front.svg", "<svg></svg>\n")
            rec2 = harvest.detect_stack_and_recommendations(repo2)
            self.assertIn("cad-design", rec2["traits"])
            self.assertTrue(rec2["signals"]["cad_design"]["artwork_svg_pipeline"])

    def test_batch_data_quarto_and_julia_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(repo / "_quarto.yml", "project:\n  type: default\n")
            _write(repo / "reports" / "monthly.qmd", "# Report\n")
            _write(repo / "scripts" / "etl.jl", 'println("ok")\n')
            _write(repo / "data" / "sample.csv", "a,b\n1,2\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "core")
            self.assertIn("batch-data", rec["traits"])
            self.assertTrue(rec["signals"]["batch_data"]["detected"])

    def test_polyglot_system_repo_okf_toml_respect_and_no_viewer_client_false_positive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(
                repo / "okf.toml",
                (
                    "[project]\n"
                    'tier = "system"\n'
                    "[paths]\n"
                    'prune_dirs = [".git", "src/templates", "*.Rcheck"]\n'
                    "[viewer]\n"
                    "enabled = true\n"
                ),
            )
            _write(repo / "r" / "DESCRIPTION", "Package: poly\nVersion: 1.0.0\n")
            _write(repo / "r" / "R" / "core.R", "f <- function() 1\n")
            _write(repo / "deploy" / "Dockerfile", "FROM rocker/r-ver:4.4.0\n")
            _write(repo / "reports" / "summary.qmd", "# Summary\n")
            # Pruned via okf.toml & defaults
            _write(repo / "src" / "templates" / "sample.md", "# Pruned template\n")
            _write(repo / "poly.Rcheck" / "00check.md", "# Pruned Rcheck\n")
            _write(repo / "r" / "README.md", "# Subdir README allowed\n")
            _write(repo / ".agents.local.md", "# Local secret path /home/bruno/Work/x\n")
            _write(repo / "node_modules" / "fake" / "package.json", '{"name":"ignored"}\n')
            _write(repo / ".venv" / "lib" / "mod.py", "x = 1\n")

            rec = harvest.detect_stack_and_recommendations(repo)
            self.assertEqual(rec["tier"], "system")
            self.assertEqual(rec["r_pkg_dirs"], ["r"])
            self.assertIn("r-pkg", rec["traits"])
            self.assertIn("service-deploy", rec["traits"])
            self.assertIn("batch-data", rec["traits"])
            # viewer.enabled alone MUST NOT trigger client-delivery
            self.assertNotIn("client-delivery", rec["traits"])
            self.assertEqual(rec["signals"]["docs_okf"]["stray_markdown_files"], [])
            self.assertFalse(rec["signals"]["js_ts_svelte"]["detected"])
            self.assertFalse(rec["signals"]["python"]["detected"])

    def test_legacy_okf_00_index_detection_and_offline_bootstrap_checklist(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(repo / "okf" / "00_index.md", "# Legacy Index\n")
            _write(repo / "okf" / "01_history" / "story.md", "# Story\n")
            _write(repo / "okf" / "02_present" / "arch.md", "# Arch\n")
            _write(repo / "notes" / "stray.md", "# Stray\n")
            _write(repo / ".github" / "workflows" / "test.yml", "name: Unit Tests\non: push\n")

            dossier = harvest.harvest_repo(repo, skip_gh=True)
            self.assertTrue(dossier["stack"]["legacy_okf_migration"])
            self.assertEqual(dossier["docs_inventory"]["okf_status"]["mode"], "legacy_v0_migration")
            self.assertIn("notes/stray.md", dossier["docs_inventory"]["stray_markdown_files"])
            self.assertEqual(len(dossier["docs_inventory"]["workflows"]), 1)
            self.assertEqual(dossier["docs_inventory"]["workflows"][0]["name"], "Unit Tests")
            # Sharp context-specific gaps capped at <= 5
            self.assertLessEqual(len(dossier["knowledge_gaps"]), 5)
            self.assertGreaterEqual(len(dossier["knowledge_gaps"]), 3)
            # Default write_json=False -> dossier.json NOT written
            self.assertIsNone(dossier["dossier_json_path"])
            self.assertFalse((repo / ".blueprint-harvest" / "dossier.json").exists())

            md_text = Path(dossier["dossier_md_path"]).read_text(encoding="utf-8")
            self.assertIn("LEGACY OKF MIGRATION MODE DETECTED", md_text)
            self.assertIn("Bootstrap Protocol", md_text)
            # Zero personal paths leaked in dossier.md
            self.assertIsNone(re.search(r"/(?:home|Users)/[A-Za-z0-9._-]+/", md_text))


class TestGitGithubAndHarvestWorkflow(unittest.TestCase):
    def test_git_history_exclude_zero_dirt_sanitization_and_no_personal_path_leak(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "demo-cli"
            _write(repo / "pyproject.toml", '[project]\nname = "demo-cli"\nversion = "0.1.0"\n')
            _write(repo / "src" / "app.py", "print(1)\n")
            _write(repo / "README.md", "# Demo CLI\n")

            _git(repo, "init")
            _git(repo, "remote", "add", "origin", "https://token:secret123@github.com/ExampleOrg/demo-cli.git")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "feat: initial commit")
            _git(repo, "tag", "-a", "v0.1.0", "-m", "First release")

            _write(repo / "src" / "app.py", "print(2)\n")
            _git(repo, "add", "src/app.py")
            _git(repo, "commit", "-m", "fix: bump output")

            dossier = harvest.harvest_repo(repo, skip_gh=True, max_commits=10, write_json=True)
            git_info = dossier["git"]
            self.assertTrue(git_info["is_git_repo"])
            self.assertEqual(git_info["status"], "ok")
            self.assertEqual(git_info["total_commits"], 2)
            self.assertEqual(len(git_info["commits"]), 2)
            self.assertEqual(git_info["commits"][0]["subject"], "fix: bump output")
            self.assertEqual(git_info["github_repo"], "ExampleOrg/demo-cli")
            self.assertEqual(git_info["remotes"][0]["url"], "https://github.com/ExampleOrg/demo-cli.git")
            self.assertNotIn("secret123", json.dumps(dossier))
            self.assertEqual(git_info["recent_tags"][0]["tag"], "v0.1.0")
            self.assertEqual(git_info["top_churn_files"][0]["path"], "src/app.py")
            self.assertEqual(git_info["top_churn_files"][0]["touches"], 2)
            self.assertEqual(git_info["contributors"][0]["author"], "Harvest Tester")

            # .git/info/exclude ensures zero git status dirt after default harvest
            exclude_text = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
            self.assertIn(".blueprint-harvest/", exclude_text)
            status_out = _git(repo, "status", "--porcelain").stdout.strip()
            self.assertEqual(status_out, "")

            # Verify dossier.json & dossier.md written with zero personal paths
            json_path = Path(dossier["dossier_json_path"])
            md_path = Path(dossier["dossier_md_path"])
            self.assertTrue(json_path.is_file())
            self.assertTrue(md_path.is_file())
            md_text = md_path.read_text(encoding="utf-8")
            json_text = json_path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"/(?:home|Users)/[A-Za-z0-9._-]+/", md_text))
            self.assertIsNone(re.search(r"/(?:home|Users)/[A-Za-z0-9._-]+/", json_text))
            loaded = json.loads(json_text)
            self.assertEqual(loaded["recommended_tier"], "core")

            # Repeated harvest is idempotent
            dossier2 = harvest.harvest_repo(repo, skip_gh=True, max_commits=10)
            self.assertEqual(
                dossier["stack"]["stats"]["total_files"],
                dossier2["stack"]["stats"]["total_files"],
            )

    def test_graceful_non_git_and_github_offline_or_missing_gh(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _write(repo / "README.md", "# No Git\n")

            git_info = harvest.extract_git_info(repo)
            self.assertFalse(git_info["is_git_repo"])
            self.assertEqual(git_info["status"], "not_a_git_repo")

            gh_skip = harvest.extract_github_info(repo, skip_gh=True, github_repo="org/repo")
            self.assertEqual(gh_skip["status"], "skipped")

            gh_no_remote = harvest.extract_github_info(repo, skip_gh=False, github_repo=None)
            self.assertIn(gh_no_remote["status"], {"no_github_remote", "unavailable"})

            with mock.patch("blueprint.harvest.shutil.which", return_value=None):
                gh_missing = harvest.extract_github_info(repo, skip_gh=False, github_repo="org/repo")
                self.assertEqual(gh_missing["status"], "unavailable")

            with (
                mock.patch("blueprint.harvest.shutil.which", return_value="/usr/bin/gh"),
                mock.patch(
                    "blueprint.harvest._run_cmd",
                    return_value=(1, "", "not logged into any GitHub hosts", None),
                ),
            ):
                gh_unauth = harvest.extract_github_info(repo, skip_gh=False, github_repo="org/repo")
                self.assertEqual(gh_unauth["status"], "unauthenticated")

            with (
                mock.patch("blueprint.harvest.shutil.which", return_value="/usr/bin/gh"),
                mock.patch(
                    "blueprint.harvest._run_cmd",
                    return_value=(None, "", "", "Command timed out after 10s: gh auth status"),
                ),
            ):
                gh_timeout = harvest.extract_github_info(repo, skip_gh=False, github_repo="org/repo")
                self.assertEqual(gh_timeout["status"], "error")
                self.assertTrue(gh_timeout["errors"])

    def test_cli_entrypoint_json_and_missing_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            out_dir = Path(td) / "out"
            _write(repo / "README.md", "# CLI Test\n")

            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                rc = harvest.main(["--root", str(repo), "--output", str(out_dir), "--skip-gh", "--json"])
            self.assertEqual(rc, 0)
            parsed = json.loads(out_buf.getvalue())
            self.assertEqual(parsed["recommended_tier"], "core")
            self.assertTrue((out_dir / "dossier.md").is_file())
            self.assertTrue((out_dir / "dossier.json").is_file())

            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_bad = harvest.main(["--root", str(Path(td) / "does-not-exist"), "--skip-gh"])
            self.assertEqual(rc_bad, 2)


if __name__ == "__main__":
    unittest.main()
