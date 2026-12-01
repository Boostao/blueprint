"""End-to-end integration tests for distilled blueprint.scaffold, blueprint.cli, and trait plugins."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest

_SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from blueprint import __version__, check_okf, cli, scaffold

ALL_TIERS = ("core", "system")
ALL_TRAITS = (
    "r-pkg",
    "go-wails",
    "batch-data",
    "cad-design",
    "service-deploy",
    "client-delivery",
)


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Scaffold Tester",
        "GIT_AUTHOR_EMAIL": "tester@example.com",
        "GIT_COMMITTER_NAME": "Scaffold Tester",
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


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli.main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


class TestScaffoldMatrixAndPureSignalDefaults(unittest.TestCase):
    def test_two_canonical_tiers_zero_traits_lean_defaults_and_aliases(self) -> None:
        for tier in ALL_TIERS:
            with self.subTest(tier=tier), tempfile.TemporaryDirectory() as td:
                repo = Path(td) / f"generic-{tier}"
                res_init = scaffold.init_repo(repo, tier=tier, traits=[], name=f"generic-{tier}")
                self.assertEqual(res_init["tier"], tier)
                self.assertEqual(res_init["traits"], [])
                self.assertFalse(res_init["vendor_viewer"])

                # Pure-signal pruning assertions:
                # - ZERO blueprint-lock.json
                # - ZERO blueprint-bootstrap / decision-record / session-handoff skills
                # - ONLY single terse okf-curator skill
                # - ZERO default okf/now.md or okf/log.md
                # - ZERO vendored build-okf-viewer.py unless --vendor-viewer
                self.assertFalse((repo / ".agents" / "blueprint-lock.json").exists())
                self.assertFalse((repo / ".agents" / "skills" / "blueprint-bootstrap").exists())
                self.assertFalse((repo / ".agents" / "skills" / "decision-record").exists())
                self.assertFalse((repo / ".agents" / "skills" / "session-handoff").exists())
                self.assertTrue((repo / ".agents" / "skills" / "okf-curator" / "SKILL.md").is_file())
                self.assertFalse((repo / "okf" / "now.md").exists())
                self.assertFalse((repo / "okf" / "log.md").exists())
                self.assertFalse((repo / "scripts" / "build-okf-viewer.py").exists())

                # Header-stamped executable scripts/check-okf.py
                check_script = repo / "scripts" / "check-okf.py"
                self.assertTrue(check_script.is_file())
                self.assertTrue(bool(check_script.stat().st_mode & stat.S_IXUSR))
                meta, body = scaffold.parse_managed_script(check_script.read_bytes())
                self.assertIsNotNone(meta)
                assert meta is not None
                self.assertEqual(meta["source"], "check_okf.py")
                self.assertEqual(meta["version"], __version__)
                self.assertEqual(body, Path(check_okf.__file__).read_bytes())

                # Sparse okf.toml (< 20 lines for generic repo, no dumped default keys)
                toml_text = (repo / "okf.toml").read_text(encoding="utf-8")
                self.assertLessEqual(len(toml_text.splitlines()), 20)
                self.assertNotIn("max_rule_bytes", toml_text)

                # .gitattributes linguist-vendored
                gitattrs = (repo / ".gitattributes").read_text(encoding="utf-8")
                self.assertIn("scripts/check-okf.py linguist-vendored", gitattrs)
                self.assertIn("scripts/build-okf-viewer.py linguist-vendored", gitattrs)

                if tier == "core":
                    self.assertFalse((repo / ".agents.local.md.example").exists())
                    self.assertFalse((repo / ".github" / "PULL_REQUEST_TEMPLATE.md").exists())
                else:
                    self.assertTrue((repo / ".agents.local.md.example").is_file())
                    self.assertTrue((repo / ".github" / "PULL_REQUEST_TEMPLATE.md").is_file())
                    self.assertTrue((repo / "okf" / "present" / "architecture.md").is_file())
                    self.assertTrue((repo / "okf" / "present" / "domain.md").is_file())
                    self.assertTrue((repo / "okf" / "history" / "evolution.md").is_file())

                # Every scaffolded tier passes check_hygiene with ZERO errors
                hyg = check_okf.check_hygiene(repo)
                self.assertEqual(
                    hyg.errors,
                    [],
                    f"tier={tier} failed hygiene: {[e.format_human() for e in hyg.errors]}",
                )

        # Backwards-compatible CLI/API aliases: lite & package -> core
        for alias in ("lite", "package"):
            with self.subTest(alias=alias), tempfile.TemporaryDirectory() as td:
                repo = Path(td) / f"alias-{alias}"
                rc, out, err = _run_cli(["init", str(repo), "--tier", alias])
                self.assertEqual(rc, 0, err)
                self.assertIn("alias", err.lower())
                cfg = tomllib.loads((repo / "okf.toml").read_text(encoding="utf-8"))
                self.assertEqual(cfg["project"]["tier"], "core")

    def test_all_tiers_each_individual_trait_all_stacked_and_vendor_viewer_opt_in(self) -> None:
        self.assertEqual(set(scaffold.available_traits()), set(ALL_TRAITS))

        for tier in ALL_TIERS:
            for trait in ALL_TRAITS:
                with self.subTest(tier=tier, trait=trait), tempfile.TemporaryDirectory() as td:
                    repo = Path(td) / f"repo-{tier}-{trait}"
                    res_init = scaffold.init_repo(repo, tier=tier, traits=[trait], name=f"demo-{trait}")
                    self.assertEqual(res_init["traits"], [trait])

                    hyg = check_okf.check_hygiene(repo)
                    self.assertEqual(
                        hyg.errors,
                        [],
                        f"tier={tier} trait={trait} errors: {[e.format_human() for e in hyg.errors]}",
                    )

                    if trait == "r-pkg":
                        rbi = (repo / ".Rbuildignore").read_text(encoding="utf-8")
                        self.assertIn("^AGENTS\\.md$", rbi)
                        self.assertIn("^okf/", rbi)
                        self.assertTrue((repo / "scripts" / "okf_checks.d" / "r_namespace_parity.py").is_file())
                    elif trait == "go-wails":
                        self.assertTrue((repo / "Taskfile.yml").is_file())
                        self.assertTrue((repo / "scripts" / "okf_checks.d" / "code_hygiene.py").is_file())
                    elif trait == "batch-data":
                        self.assertTrue((repo / "okf" / "oracles" / "example_oracle.md").is_file())
                    elif trait == "cad-design":
                        self.assertTrue((repo / "okf" / "invariants_and_taste.md").is_file())
                        cfg = tomllib.loads((repo / "okf.toml").read_text(encoding="utf-8"))
                        self.assertEqual(cfg["hygiene"]["filename_spaces_mode"], "off")
                    elif trait == "service-deploy":
                        self.assertTrue((repo / "okf" / "deploy_runbook.md").is_file())
                        self.assertTrue((repo / "scripts" / "okf_checks.d" / "service_deploy_hygiene.py").is_file())
                    elif trait == "client-delivery":
                        # Artifact-first workflow, NO vendored viewer by default, NO duplicate Boostao badge in README
                        self.assertTrue((repo / ".github" / "workflows" / "okf-viewer-artifact.yml").is_file())
                        self.assertFalse((repo / ".github" / "workflows" / "okf-pages.yml").exists())
                        self.assertFalse((repo / "scripts" / "build-okf-viewer.py").exists())
                        readme = (repo / "README.md").read_text(encoding="utf-8")
                        self.assertIn("Working with AI Agents", readme)
                        self.assertNotIn("Structured with [Boostao Blueprint]", readme)

            # All 6 traits stacked simultaneously + --vendor-viewer opt-in
            with self.subTest(tier=tier, traits="ALL_6"), tempfile.TemporaryDirectory() as td:
                repo = Path(td) / f"polyglot-{tier}"
                scaffold.init_repo(
                    repo,
                    tier=tier,
                    traits=list(ALL_TRAITS),
                    name=f"poly-{tier}",
                    vendor_viewer=True,
                )
                self.assertTrue((repo / "scripts" / "build-okf-viewer.py").is_file())
                hyg = check_okf.check_hygiene(repo)
                self.assertEqual(
                    hyg.errors,
                    [],
                    f"tier={tier} ALL_6 errors: {[e.format_human() for e in hyg.errors]}",
                )
                proc_check = subprocess.run(
                    [sys.executable, str(repo / "scripts" / "check-okf.py")],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc_check.returncode, 0, proc_check.stderr + proc_check.stdout)
                proc_view = subprocess.run(
                    [sys.executable, str(repo / "scripts" / "build-okf-viewer.py")],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc_view.returncode, 0, proc_view.stderr + proc_view.stdout)
                self.assertTrue((repo / "site" / "okf" / "index.html").is_file())

    def test_legacy_00_index_refusal_existing_agents_warning_and_r_subdir_rbuildignore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. Legacy okf/00_index.md refuses cleanly unless --force
            legacy_repo = Path(td) / "legacy"
            _write(legacy_repo / "okf" / "00_index.md", "# Old Index\n")
            rc_refuse, _out, err_refuse = _run_cli(["init", str(legacy_repo)])
            self.assertEqual(rc_refuse, 1)
            self.assertIn("okf/00_index.md", err_refuse)

            # 2. Existing AGENTS.md warns and is preserved; existing README preserved
            existing_repo = Path(td) / "existing"
            _write(existing_repo / "AGENTS.md", "# Custom Existing Agents\n")
            _write(existing_repo / "README.md", "# Custom README\n\nKeep me.\n")
            res = scaffold.init_repo(existing_repo, tier="core", traits=[])
            self.assertIn("AGENTS.md", res["skipped"])
            self.assertTrue(any("AGENTS.md" in w for w in res["warnings"]))
            self.assertEqual((existing_repo / "AGENTS.md").read_text(encoding="utf-8"), "# Custom Existing Agents\n")
            self.assertEqual(res["readme_status"], "preserved")

            # 3. Subdirectory r/DESCRIPTION + r/_pkgdown.yml puts .Rbuildignore in r/ and prunes r/docs
            r_mono = Path(td) / "vpro-like"
            _write(r_mono / "r" / "DESCRIPTION", "Package: vpro\nVersion: 1.0.0\n")
            _write(r_mono / "r" / "_pkgdown.yml", "url: https://example.org\n")
            _write(r_mono / "r" / "docs" / "reference" / "foo.md", "# Generated pkgdown\n")
            res_r = scaffold.init_repo(r_mono, tier="core", traits=["r-pkg"])
            self.assertEqual(res_r["rbuildignore_paths"], ["r/.Rbuildignore"])
            self.assertTrue((r_mono / "r" / ".Rbuildignore").is_file())
            self.assertFalse((r_mono / ".Rbuildignore").exists())
            cfg_r = tomllib.loads((r_mono / "okf.toml").read_text(encoding="utf-8"))
            self.assertIn("r/docs", cfg_r["paths"]["prune_dirs"])
            hyg_r = check_okf.check_hygiene(r_mono)
            self.assertEqual(hyg_r.errors, [], [e.format_human() for e in hyg_r.errors])

            # 4. --dry-run writes nothing yet accurately reports planned indexed docs
            dry_repo = Path(td) / "dry"
            dry_repo.mkdir()
            res_dry = scaffold.init_repo(dry_repo, tier="system", traits=["batch-data"], dry_run=True)
            self.assertEqual(list(dry_repo.iterdir()), [])
            self.assertIn("present/architecture.md", res_dry["indexed"])
            self.assertIn("oracles/example_oracle.md", res_dry["indexed"])


class TestAddTraitPromoteAndHeaderUpgrade(unittest.TestCase):
    def test_add_trait_updates_agents_delimited_blocks_and_passes_hygiene(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "evolving"
            scaffold.init_repo(repo, tier="core", traits=[])
            agents_path = repo / "AGENTS.md"
            # Add custom user prose outside delimited blocks
            agents_path.write_text(
                agents_path.read_text(encoding="utf-8") + "\n## Team Notes\nCUSTOM_PROSE_MUST_SURVIVE\n",
                encoding="utf-8",
            )

            for trait in ALL_TRAITS:
                res = scaffold.add_trait(repo, trait)
                self.assertIn(trait, res["traits"])
                hyg = check_okf.check_hygiene(repo)
                self.assertEqual(
                    hyg.errors,
                    [],
                    f"After add_trait({trait}): {[e.format_human() for e in hyg.errors]}",
                )

            agents_after = agents_path.read_text(encoding="utf-8")
            self.assertIn("CUSTOM_PROSE_MUST_SURVIVE", agents_after)
            # Delimited traits & validation blocks updated with R / Go / deploy guardrails
            self.assertIn("R CMD check", agents_after)
            self.assertIn("go test", agents_after)

            cfg = tomllib.loads((repo / "okf.toml").read_text(encoding="utf-8"))
            self.assertEqual(cfg["project"]["traits"], list(ALL_TRAITS))

    def test_promote_core_to_system_is_additive_zero_duplicates_and_updates_agents_routing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "grow"
            scaffold.init_repo(repo, tier="core", traits=[])

            custom_marker = "CUSTOM_USER_INVARIANT_KEEP_ME"
            dec_path = repo / "okf" / "decisions.md"
            dec_path.write_text(
                dec_path.read_text(encoding="utf-8") + f"\n### D-01: {custom_marker}\n\nSettled.\n",
                encoding="utf-8",
            )
            play_path = repo / "okf" / "playbook.md"
            play_path.write_text(play_path.read_text(encoding="utf-8") + f"\n- {custom_marker}\n", encoding="utf-8")
            agents_path = repo / "AGENTS.md"
            agents_path.write_text(agents_path.read_text(encoding="utf-8") + f"\n<!-- {custom_marker} -->\n", encoding="utf-8")

            p = scaffold.promote_repo(repo, "system")
            self.assertEqual(p["previous_tier"], "core")
            self.assertEqual(p["tier"], "system")
            self.assertIn("AGENTS.md", p["updated"])
            self.assertTrue((repo / "okf" / "present" / "architecture.md").is_file())
            self.assertTrue((repo / "okf" / "present" / "domain.md").is_file())
            self.assertTrue((repo / "okf" / "history" / "evolution.md").is_file())
            self.assertTrue((repo / ".agents.local.md.example").is_file())
            self.assertTrue((repo / ".github" / "PULL_REQUEST_TEMPLATE.md").is_file())

            # ZERO duplicate decisions.md or playbook.md anywhere under okf/!
            decisions_files = list((repo / "okf").rglob("decisions*.md"))
            playbook_files = list((repo / "okf").rglob("playbook*.md"))
            self.assertEqual([f.relative_to(repo).as_posix() for f in decisions_files], ["okf/decisions.md"])
            self.assertEqual([f.relative_to(repo).as_posix() for f in playbook_files], ["okf/playbook.md"])

            # Existing user edits preserved + AGENTS.md routing block updated to include system docs
            self.assertIn(custom_marker, dec_path.read_text(encoding="utf-8"))
            self.assertIn(custom_marker, play_path.read_text(encoding="utf-8"))
            agents_text = agents_path.read_text(encoding="utf-8")
            self.assertIn(custom_marker, agents_text)
            self.assertIn("okf/present/architecture.md", agents_text)
            self.assertIn("okf/present/domain.md", agents_text)
            self.assertIn("okf/history/evolution.md", agents_text)

            hyg = check_okf.check_hygiene(repo)
            self.assertEqual(hyg.errors, [], [e.format_human() for e in hyg.errors])

            # Demotion must raise ValueError
            with self.assertRaises(ValueError):
                scaffold.promote_repo(repo, "core")

    def test_header_stamped_upgrade_updates_unmodified_preserves_customized_and_force_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "upgrader"
            scaffold.init_repo(repo, tier="core", traits=["r-pkg"], vendor_viewer=True)

            # 1. Simulate unmodified older scripts/check-okf.py (valid # blueprint:managed header matching body SHA)
            check_dest = repo / "scripts" / "check-okf.py"
            old_body = b"#!/usr/bin/env python3\n# older blueprint check-okf\n"
            check_dest.write_bytes(scaffold.stamp_managed_script(old_body, "check_okf.py", "0.9.0"))

            # 2. Simulate user-customized scripts/build-okf-viewer.py (body modified -> SHA mismatch vs header)
            viewer_dest = repo / "scripts" / "build-okf-viewer.py"
            custom_viewer_bytes = viewer_dest.read_bytes() + b"\n# custom local tweak\n"
            viewer_dest.write_bytes(custom_viewer_bytes)

            # 3. User-owned workflow & copilot shim MUST NOT be touched by upgrade
            copilot_dest = repo / ".github" / "copilot-instructions.md"
            custom_copilot = "# Team-owned Copilot Instructions\n"
            copilot_dest.write_text(custom_copilot, encoding="utf-8")

            up1 = scaffold.upgrade_repo(repo, force=False)
            self.assertIn("scripts/check-okf.py", up1["updated"])
            _meta, new_body = scaffold.parse_managed_script(check_dest.read_bytes())
            self.assertEqual(new_body, Path(check_okf.__file__).read_bytes())

            # User-modified viewer preserved + .blueprint.new sidecar written
            self.assertEqual([c["path"] for c in up1["conflicts"]], ["scripts/build-okf-viewer.py"])
            self.assertEqual(viewer_dest.read_bytes(), custom_viewer_bytes)
            sidecar = repo / "scripts" / "build-okf-viewer.py.blueprint.new"
            self.assertTrue(sidecar.is_file())
            # User-owned copilot shim completely untouched
            self.assertEqual(copilot_dest.read_text(encoding="utf-8"), custom_copilot)

            # Doctor reports modified managed script & sidecar
            doc_report = scaffold.doctor_repo(repo)
            self.assertIn("scripts/build-okf-viewer.py", doc_report["managed_scripts"]["modified"])
            self.assertIn("scripts/build-okf-viewer.py.blueprint.new", doc_report["managed_scripts"]["sidecars"])

            # --force overwrites customized managed script and removes sidecar (still leaves copilot shim untouched!)
            up2 = scaffold.upgrade_repo(repo, force=True)
            self.assertIn("scripts/build-okf-viewer.py", up2["updated"])
            self.assertEqual(up2["conflicts"], [])
            self.assertFalse(sidecar.exists())
            self.assertEqual(copilot_dest.read_text(encoding="utf-8"), custom_copilot)


class TestWorktreeHooksDoctorAndCli(unittest.TestCase):
    def test_hooks_install_status_remove_worktree_common_dir_custom_and_nonshell(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "main-repo"
            scaffold.init_repo(repo, tier="core", traits=[])

            # Non-git directory
            st_nogit = scaffold.manage_hooks(repo, "status")
            self.assertTrue(st_nogit["ok"])
            self.assertEqual(st_nogit["status"], "not-a-git-repo")
            self.assertFalse(scaffold.manage_hooks(repo, "install")["ok"])

            # Git repo + linked git worktree -> hooks install writes to --git-common-dir!
            _git(repo, "init")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "initial")

            wt_dir = Path(td) / "linked-worktree"
            _git(repo, "worktree", "add", "-b", "wt-branch", str(wt_dir))

            inst_wt = scaffold.manage_hooks(wt_dir, "install")
            self.assertTrue(inst_wt["ok"])
            self.assertTrue(inst_wt["installed"])
            common_hook = (repo / ".git" / "hooks" / "pre-commit").resolve()
            self.assertEqual(Path(inst_wt["hook_path"]).resolve(), common_hook)
            self.assertTrue(common_hook.is_file())
            self.assertTrue(bool(common_hook.stat().st_mode & stat.S_IXUSR))
            self.assertIn("# blueprint:pre-commit-hook", common_hook.read_text(encoding="utf-8"))

            # Hook executes cleanly inside the worktree
            run_hook = subprocess.run([str(common_hook)], cwd=str(wt_dir), capture_output=True, text=True, check=False)
            self.assertEqual(run_hook.returncode, 0, run_hook.stderr + run_hook.stdout)

            # Status & remove from worktree cleanly remove the common hook
            self.assertEqual(scaffold.manage_hooks(wt_dir, "status")["status"], "installed")
            self.assertEqual(scaffold.manage_hooks(wt_dir, "remove")["status"], "removed")
            self.assertFalse(common_hook.exists())

            # Custom POSIX shell hook: append & remove-block preserve custom command
            _write(common_hook, "#!/usr/bin/env bash\necho 'custom check'\n")
            self.assertEqual(scaffold.manage_hooks(repo, "install")["status"], "appended")
            self.assertIn("echo 'custom check'", common_hook.read_text(encoding="utf-8"))
            self.assertEqual(scaffold.manage_hooks(repo, "remove")["status"], "removed-block")
            after_rem = common_hook.read_text(encoding="utf-8")
            self.assertIn("echo 'custom check'", after_rem)
            self.assertNotIn("# blueprint:pre-commit-hook", after_rem)

            # Non-shell (Python) hook refused without clobbering
            py_hook = "#!/usr/bin/env python3\nprint('custom python hook')\n"
            _write(common_hook, py_hook)
            refuse = scaffold.manage_hooks(repo, "install")
            self.assertFalse(refuse["ok"])
            self.assertEqual(refuse["status"], "refused-non-shell")
            self.assertEqual(common_hook.read_text(encoding="utf-8"), py_hook)

    def test_unified_positional_path_cli_and_doctor_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "cli-demo"
            _write(repo / "DESCRIPTION", "Package: cliDemo\nVersion: 0.1.0\n")
            _write(repo / "R" / "main.R", "run <- function() 1\n")

            # --version
            with self.assertRaises(SystemExit) as cm:
                out_v = io.StringIO()
                with contextlib.redirect_stdout(out_v):
                    cli.main(["--version"])
            self.assertEqual(cm.exception.code, 0)
            self.assertIn(__version__, out_v.getvalue())

            # Positional [path] across init, add-trait, promote, check, viewer, harvest, upgrade, hooks, doctor
            rc, out, err = _run_cli(["init", str(repo), "--auto", "--json"])
            self.assertEqual(rc, 0, err)
            init_payload = json.loads(out)
            self.assertEqual(init_payload["tier"], "core")
            self.assertIn("r-pkg", init_payload["traits"])

            rc, out, err = _run_cli(["add-trait", "batch-data", str(repo), "--json"])
            self.assertEqual(rc, 0, err)
            self.assertIn("batch-data", json.loads(out)["traits"])

            rc, out, err = _run_cli(["promote", "system", str(repo), "--json"])
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["tier"], "system")

            rc, out, err = _run_cli(["check", str(repo), "--json"])
            self.assertEqual(rc, 0, err)
            self.assertTrue(json.loads(out)["ok"])

            rc, out, err = _run_cli(["viewer", str(repo)])
            self.assertEqual(rc, 0, err)
            self.assertTrue((repo / "site" / "okf" / "index.html").is_file())

            harvest_out = Path(td) / "harvest-out"
            rc, out, err = _run_cli(["harvest", str(repo), "--output", str(harvest_out), "--skip-gh"])
            self.assertEqual(rc, 0, err)
            self.assertTrue((harvest_out / "dossier.md").is_file())
            self.assertFalse((harvest_out / "dossier.json").exists())

            rc, out, err = _run_cli(["upgrade", str(repo), "--dry-run", "--json"])
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["conflicts"], [])

            rc, out, err = _run_cli(["hooks", "status", str(repo), "--json"])
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["status"], "not-a-git-repo")

            rc, out, err = _run_cli(["doctor", str(repo), "--json"])
            self.assertEqual(rc, 0, err)
            doc_json = json.loads(out)
            self.assertTrue(doc_json["ok"])
            self.assertTrue(doc_json["hygiene"]["ok"])
            self.assertIn("scripts/check-okf.py", doc_json["managed_scripts"]["clean"])

            # Stray markdown -> doctor exits 1
            _write(repo / "stray_doc.md", "# Stray\n")
            rc_fail, out_fail, _ = _run_cli(["doctor", str(repo)])
            self.assertEqual(rc_fail, 1)
            self.assertIn("ISSUES FOUND", out_fail)


class TestDistilledTraitPlugins(unittest.TestCase):
    def test_r_namespace_parity_counts_and_backticked_symbols_with_exemptions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "rpkg"
            scaffold.init_repo(repo, tier="system", traits=["r-pkg"], name="glmap")
            _write(repo / "r" / "DESCRIPTION", "Package: glmap\nVersion: 0.2.0\n")
            _write(
                repo / "r" / "NAMESPACE",
                "# Generated by roxygen2\nexport(glmap_plot)\nexport(glmap_tile, glmap_bounds)\n",
            )

            # Matching count + exported symbol + unexported symbol in exempt decisions.md -> 0 errors
            domain_path = repo / "okf" / "present" / "domain.md"
            base_domain = domain_path.read_text(encoding="utf-8")
            domain_path.write_text(
                base_domain + "\nThe package exposes 3 exported functions including `glmap_plot()`.\n",
                encoding="utf-8",
            )
            dec_path = repo / "okf" / "decisions.md"
            dec_path.write_text(
                dec_path.read_text(encoding="utf-8") + "\n### D-01: Removed `glmap_old_fn`\n\nRemoved 99 exported functions.\n",
                encoding="utf-8",
            )
            res_ok = check_okf.check_hygiene(repo)
            self.assertEqual(res_ok.errors, [], [e.format_human() for e in res_ok.errors])

            # Mismatched count + unexported backticked glmap_* symbol in active doc -> both caught!
            domain_path.write_text(
                base_domain + "\nThe package exposes 5 exported functions including `glmap_missing()`.\n",
                encoding="utf-8",
            )
            res_bad = check_okf.check_hygiene(repo)
            self.assertEqual({e.code for e in res_bad.errors}, {"r-namespace-parity", "r-namespace-symbol"})

    def test_go_wails_code_hygiene_subdir_go_mod_and_skip_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "wailsapp"
            scaffold.init_repo(repo, tier="core", traits=["go-wails"])
            # Subdirectory app/go.mod discovery!
            _write(repo / "app" / "go.mod", "module example.com/app\n\ngo 1.23\n")
            # Skipped paths/files must NOT warn even when > 1000 LOC
            _write(repo / "app" / "handler_test.go", "package app\n" + ("// test\n" * 1100))
            _write(repo / "app" / "api.pb.go", "package app\n" + ("// pb\n" * 1100))
            _write(repo / "app" / "frontend" / "locales" / "en.ts", "// locale\n" * 1100)
            _write(repo / "app" / "frontend" / "i18n" / "fr.ts", "// i18n\n" * 1100)
            _write(repo / "app" / "frontend" / "glossary.ts", "// glossary\n" * 1100)
            _write(repo / "app" / "frontend" / "bindings" / "rpc.ts", "// generated\n" * 1100)

            res_clean = check_okf.check_hygiene(repo)
            self.assertEqual([w for w in res_clean.warnings if w.code == "code-size-cap"], [])

            # Real oversized Go file without size-override -> code-size-cap warning
            big_go = repo / "app" / "internal" / "big.go"
            _write(big_go, "package internal\n" + ("// filler\n" * 1005))
            res_warn = check_okf.check_hygiene(repo)
            self.assertEqual(
                [(w.code, w.path) for w in res_warn.warnings if w.code == "code-size-cap"],
                [("code-size-cap", "app/internal/big.go")],
            )

            # Adding size-override header in first 30 lines clears warning
            _write(big_go, "// size-override: cohesive state machine\npackage internal\n" + ("// filler\n" * 1005))
            res_ok = check_okf.check_hygiene(repo)
            self.assertEqual([w for w in res_ok.warnings if w.code == "code-size-cap"], [])

    def test_service_deploy_hygiene_dockerfile_latest_and_missing_env_example(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "svc"
            scaffold.init_repo(repo, tier="core", traits=["service-deploy"])
            _write(
                repo / "Dockerfile",
                "FROM python:3.12-slim AS builder\nFROM builder AS runner\nFROM scratch\n",
            )

            # Service manifest without .env.example -> missing-env-example warning
            res_no_env = check_okf.check_hygiene(repo)
            self.assertEqual(res_no_env.errors, [], [e.format_human() for e in res_no_env.errors])
            self.assertIn("missing-env-example", [w.code for w in res_no_env.warnings])

            # Adding .env.example clears missing-env-example
            _write(repo / ".env.example", "PORT=8080\n")
            res_clean = check_okf.check_hygiene(repo)
            self.assertNotIn("missing-env-example", [w.code for w in res_clean.warnings])
            self.assertNotIn("dockerfile-latest-tag", [w.code for w in res_clean.warnings])

            # Unpinned :latest and bare FROM -> 2 dockerfile-latest-tag warnings
            _write(repo / "Dockerfile", "FROM python:latest\nFROM alpine\n")
            res_latest = check_okf.check_hygiene(repo)
            latest_warns = [w for w in res_latest.warnings if w.code == "dockerfile-latest-tag"]
            self.assertEqual(len(latest_warns), 2)

            # Non-dotfile env.example (e.g., deploy/vpro-web/env.example) also satisfies missing-env-example
            (repo / ".env.example").unlink()
            _write(repo / "deploy" / "web" / "env.example", "PORT=8080\n")
            res_nondot = check_okf.check_hygiene(repo)
            self.assertNotIn("missing-env-example", [w.code for w in res_nondot.warnings])

    def test_round2_hardened_plugins_and_client_delivery_release_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. r_namespace_parity: S3method + subdir pkg/NAMESPACE + zero false positive on Go scalars + allow_symbols
            r_repo = Path(td) / "r-hardened"
            scaffold.init_repo(r_repo, tier="system", traits=["r-pkg"], name="vpro")
            _write(r_repo / "pkg" / "DESCRIPTION", "Package: vpro\nVersion: 0.9.0\n")
            _write(
                r_repo / "pkg" / "NAMESPACE",
                (
                    "# Generated by roxygen2\n"
                    "export(vpro_run)\n"
                    "S3method(print, vpro_model)\n"
                    "S3method(summary, vpro_model)\n"
                ),
            )
            _write(
                r_repo / "okf" / "present" / "domain.md",
                (
                    "---\n"
                    "title: Domain\n"
                    "status: active\n"
                    "---\n\n"
                    "# Domain\n\n"
                    "The R package exposes 1 exported function `vpro_run()` and S3 class `vpro_model`.\n"
                    "Go SQLite scalar columns like `vpro_unit` or `vpro_row_id` are NOT R calls.\n"
                    "Internal call `vpro:::vpro_secret()` is also skipped.\n"
                    "Explicit allowlisted call `vpro_legacy()`.\n"
                ),
            )
            with (r_repo / "okf.toml").open("a", encoding="utf-8") as fh:
                fh.write('\n[plugins.r_namespace_parity]\nallow_symbols = ["vpro_legacy"]\n')
            res_r = check_okf.check_hygiene(r_repo)
            self.assertEqual(res_r.errors, [], [e.format_human() for e in res_r.errors])

            # 2. code_hygiene: skip .spec.ts/.test.ts/third_party/Code generated + accept colon-less size-override
            go_repo = Path(td) / "go-hardened"
            scaffold.init_repo(go_repo, tier="core", traits=["go-wails"])
            _write(go_repo / "go.mod", "module example.com/app\n\ngo 1.23\n")
            _write(go_repo / "frontend" / "pulse.spec.ts", "// spec\n" * 1100)
            _write(go_repo / "frontend" / "pulse.test.ts", "// test\n" * 1100)
            _write(go_repo / "third_party" / "ibapi" / "client.go", "package ibapi\n" + ("// vendor\n" * 1100))
            _write(
                go_repo / "internal" / "gen.go",
                "// Code generated by sqlc. DO NOT EDIT.\npackage internal\n" + ("// gen\n" * 1100),
            )
            _write(
                go_repo / "internal" / "engine.go",
                "// co27:size-override cohesive matching engine\npackage internal\n" + ("// line\n" * 1100),
            )
            res_go = check_okf.check_hygiene(go_repo)
            self.assertEqual([w for w in res_go.warnings if w.code == "code-size-cap"], [])

            # 3. client-delivery workflow & README snippet
            cd_repo = Path(td) / "client-hardened"
            scaffold.init_repo(cd_repo, tier="core", traits=["client-delivery"])
            wf = (cd_repo / ".github" / "workflows" / "okf-viewer-artifact.yml").read_text(encoding="utf-8")
            self.assertIn("release:", wf)
            self.assertIn("gh release upload", wf)
            readme = (cd_repo / "README.md").read_text(encoding="utf-8")
            self.assertIn("uvx --from git+https://github.com/Boostao/blueprint blueprint viewer", readme)


class TestRound2ScaffoldPolish(unittest.TestCase):
    def test_nondestructive_agents_merge_placeholders_sparse_toml_crlf_hooks_path_and_unborn_doctor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. Fresh init (no git remote): omits fake repo = "your-org/...", emits CLAUDE.local.md + eol=lf,
            #    and unedited stubs emit template-placeholder warnings that clear once edited!
            repo = Path(td) / "round2-app"
            _write(repo / "r" / "DESCRIPTION", "Package: r2app\nVersion: 0.1.0\n")
            _write(repo / "r" / "_pkgdown.yaml", "url: https://example.org\n")
            _write(repo / "r" / "docs" / "index.md", "# Pkgdown output\n")
            _write(repo / "r" / "cran-comments.md", "# CRAN notes\n")
            _write(repo / "CLAUDE.md", "# Custom Team Claude Instructions\n")

            res_init = scaffold.init_repo(repo, tier="core", traits=["r-pkg"], name="r2app")
            # Existing customized CLAUDE.md skipped with explicit warning
            self.assertIn("CLAUDE.md", res_init["skipped"])
            self.assertTrue(any("CLAUDE.md" in w for w in res_init["warnings"]))
            self.assertEqual((repo / "CLAUDE.md").read_text(encoding="utf-8"), "# Custom Team Claude Instructions\n")

            # Sparse okf.toml: NO fake your-org/ repo, NO dumped default CLAUDE.md/node_modules, YES subdir r/docs & r/cran-comments.md
            toml_text = (repo / "okf.toml").read_text(encoding="utf-8")
            self.assertNotIn("your-org/", toml_text)
            self.assertNotIn("node_modules", toml_text)
            self.assertNotIn("CLAUDE.md", toml_text)
            cfg = tomllib.loads(toml_text)
            self.assertNotIn("repo", cfg["project"])
            self.assertIn("r/docs", cfg["paths"]["prune_dirs"])
            self.assertIn("r/cran-comments.md", cfg["paths"]["allowed_exact_md"])

            # .gitignore includes CLAUDE.local.md; .gitattributes includes eol=lf
            gitignore_text = (repo / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("CLAUDE.local.md", gitignore_text)
            gitattrs_text = (repo / ".gitattributes").read_text(encoding="utf-8")
            self.assertIn("scripts/check-okf.py linguist-vendored eol=lf", gitattrs_text)

            # Unedited init stubs trigger template-placeholder warning (0 errors) and clear once edited
            hyg_stub = check_okf.check_hygiene(repo)
            self.assertEqual(hyg_stub.errors, [], [e.format_human() for e in hyg_stub.errors])
            self.assertTrue(
                any(w.code == "template-placeholder" and w.path == "okf/playbook.md" for w in hyg_stub.warnings),
                f"Expected template-placeholder warning on unedited okf/playbook.md, got {hyg_stub.warnings}",
            )
            _write(
                repo / "okf" / "playbook.md",
                "---\ntitle: Playbook\nstatus: active\nverified_at: 2026-12-01\n---\n\n# Playbook\n\nReal runbook.\n",
            )
            hyg_edited = check_okf.check_hygiene(repo)
            self.assertFalse(any(w.code == "template-placeholder" for w in hyg_edited.warnings))

            # 2. Non-destructive promote & add-trait preserve user-added routing rows and validation commands inside AGENTS.md!
            agents_path = repo / "AGENTS.md"
            agents_text = agents_path.read_text(encoding="utf-8")
            agents_text = agents_text.replace(
                "<!-- blueprint:routing:end -->",
                "| Custom domain billing logic | `okf/billing.md` |\n<!-- blueprint:routing:end -->",
            ).replace(
                "<!-- blueprint:validation:end -->",
                "pytest -q tests/custom_suite.py\n<!-- blueprint:validation:end -->",
            )
            agents_path.write_text(agents_text, encoding="utf-8")

            scaffold.add_trait(repo, "service-deploy")
            scaffold.promote_repo(repo, "system")
            agents_after = agents_path.read_text(encoding="utf-8")
            self.assertIn("| Custom domain billing logic | `okf/billing.md` |", agents_after)
            self.assertIn("pytest -q tests/custom_suite.py", agents_after)
            self.assertIn("okf/present/architecture.md", agents_after)
            self.assertIn("okf/deploy_runbook.md", agents_after)
            self.assertIn("R CMD build", agents_after)

            # 3. CRLF-safe managed script hashing: rewriting scripts/check-okf.py with \r\n does NOT trigger false conflict!
            check_path = repo / "scripts" / "check-okf.py"
            orig_bytes = check_path.read_bytes()
            crlf_bytes = orig_bytes.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            check_path.write_bytes(crlf_bytes)
            up_crlf = scaffold.upgrade_repo(repo, dry_run=True)
            self.assertEqual(up_crlf["conflicts"], [], f"CRLF caused false conflict: {up_crlf}")
            doc_crlf = scaffold.doctor_repo(repo)
            self.assertIn("scripts/check-okf.py", doc_crlf["managed_scripts"]["clean"])
            self.assertEqual(doc_crlf["managed_scripts"]["modified"], [])

            # 4. Upgrade conflict MUST NOT bump [blueprint].version in okf.toml!
            toml_old = (repo / "okf.toml").read_text(encoding="utf-8").replace(
                f'version = "{__version__}"', 'version = "0.9.0"'
            )
            (repo / "okf.toml").write_text(toml_old, encoding="utf-8")
            check_path.write_bytes(orig_bytes + b"\n# local customization causing conflict\n")
            up_conflict = scaffold.upgrade_repo(repo, force=False)
            self.assertEqual([c["path"] for c in up_conflict["conflicts"]], ["scripts/check-okf.py"])
            cfg_after_conflict = tomllib.loads((repo / "okf.toml").read_text(encoding="utf-8"))
            self.assertEqual(cfg_after_conflict["blueprint"]["version"], "0.9.0")
            # Resolving with --force bumps version cleanly
            up_resolved = scaffold.upgrade_repo(repo, force=True)
            self.assertEqual(up_resolved["conflicts"], [])
            cfg_resolved = tomllib.loads((repo / "okf.toml").read_text(encoding="utf-8"))
            self.assertEqual(cfg_resolved["blueprint"]["version"], __version__)

            # 5. Unborn-branch doctor (fresh git init with zero commits) + core.hooksPath respect
            _git(repo, "init")
            doc_unborn = scaffold.doctor_repo(repo)
            self.assertTrue(doc_unborn["git"]["is_repo"])
            self.assertNotEqual(doc_unborn["git"]["branch"], "detached")
            self.assertTrue(bool(doc_unborn["git"]["branch"]))

            _git(repo, "config", "core.hooksPath", ".githooks")
            inst_custom = scaffold.manage_hooks(repo, "install")
            self.assertTrue(inst_custom["ok"], inst_custom)
            expected_hook = (repo / ".githooks" / "pre-commit").resolve()
            self.assertEqual(Path(inst_custom["hook_path"]).resolve(), expected_hook)
            self.assertTrue(expected_hook.is_file())
            self.assertEqual(inst_custom.get("hooks_path_config"), ".githooks")
            st_custom = scaffold.manage_hooks(repo, "status")
            self.assertEqual(st_custom["status"], "installed")
            self.assertEqual(st_custom.get("hooks_path_config"), ".githooks")
            rem_custom = scaffold.manage_hooks(repo, "remove")
            self.assertEqual(rem_custom["status"], "removed")
            self.assertFalse(expected_hook.exists())


if __name__ == "__main__":
    unittest.main()
