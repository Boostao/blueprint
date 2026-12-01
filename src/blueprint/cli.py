"""Boostao Blueprint — Command-line interface (`blueprint`).

Python 3.11+ stdlib only (zero third-party runtime dependencies).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tomllib
from typing import Any

from blueprint import __version__
from blueprint.check_okf import main as check_okf_main
from blueprint.scaffold import (
    TIER_ALIASES,
    VALID_TIERS,
    add_trait,
    available_traits,
    doctor_repo,
    init_repo,
    manage_hooks,
    promote_repo,
    upgrade_repo,
)

CLI_TIER_CHOICES = [*VALID_TIERS, *sorted(TIER_ALIASES)]


def _resolve_root(path_arg: Path | None, root_arg: Path | None = None) -> Path:
    if root_arg is not None:
        return root_arg
    if path_arg is not None:
        return path_arg
    return Path(".")


def _parse_traits_arg(raw_traits: list[str] | None) -> list[str]:
    if not raw_traits:
        return []
    out: list[str] = []
    for entry in raw_traits:
        for part in entry.split(","):
            cleaned = part.strip()
            if cleaned:
                out.append(cleaned)
    return out


def _cmd_init(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    traits = _parse_traits_arg(args.trait)
    result = init_repo(
        repo_root,
        tier=args.tier,
        traits=traits,
        auto=args.auto,
        name=args.name,
        title=args.title,
        repo=args.repo,
        viewer=args.viewer,
        vendor_viewer=args.vendor_viewer,
        force=args.force,
        dry_run=args.dry_run,
    )
    if args.as_json:
        print(json.dumps(result, indent=2))
        return 0

    for warn in result.get("warnings") or []:
        print(f"Warning: {warn}", file=sys.stderr)

    prefix = "[dry-run] " if result["dry_run"] else ""
    trait_str = ", ".join(result["traits"]) if result["traits"] else "none"
    print(
        f"{prefix}Initialized Boostao Blueprint v{__version__} in {result['repo_root']} "
        f"(tier={result['tier']}, traits={trait_str}, vendored-viewer={'on' if result['vendor_viewer'] else 'off'})."
    )
    if result["created"]:
        print(f"  Created ({len(result['created'])}): {', '.join(result['created'])}")
    if result["updated"]:
        print(f"  Updated ({len(result['updated'])}): {', '.join(result['updated'])}")
    if result["skipped"]:
        print(f"  Skipped existing ({len(result['skipped'])}): {', '.join(result['skipped'])}")
    if result["indexed"]:
        print(f"  Linked in okf/index.md: {', '.join(result['indexed'])}")
    print("Next step: python3 scripts/check-okf.py")
    return 0


def _cmd_add_trait(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    result = add_trait(
        repo_root,
        args.trait,
        vendor_viewer=args.vendor_viewer,
        force=args.force,
        dry_run=args.dry_run,
    )
    if args.as_json:
        print(json.dumps(result, indent=2))
        return 0

    prefix = "[dry-run] " if result["dry_run"] else ""
    note = " (already active; ensured missing files)" if result["already_present"] else ""
    print(f"{prefix}Added trait '{result['trait']}' in {result['repo_root']}{note}.")
    if result["created"]:
        print(f"  Created: {', '.join(result['created'])}")
    if result["updated"]:
        print(f"  Updated: {', '.join(result['updated'])}")
    if result["indexed"]:
        print(f"  Linked in okf/index.md: {', '.join(result['indexed'])}")
    return 0


def _cmd_harvest(args: argparse.Namespace) -> int:
    from blueprint.harvest import harvest_repo

    repo_root = _resolve_root(args.path, args.root)
    dossier = harvest_repo(
        repo_root,
        output_dir=args.output,
        skip_gh=args.skip_gh,
        write_json=bool(args.as_json),
        max_commits=args.max_commits,
        max_issues=args.max_issues,
        max_prs=args.max_prs,
    )
    if args.as_json:
        json_path = dossier.get("dossier_json_path")
        if json_path and Path(json_path).is_file():
            print(Path(json_path).read_text(encoding="utf-8").rstrip())
        else:
            sanitized = dict(dossier)
            if "dossier_md_rel" in sanitized:
                sanitized["dossier_md_path"] = sanitized["dossier_md_rel"]
            if "dossier_json_rel" in sanitized:
                sanitized["dossier_json_path"] = sanitized["dossier_json_rel"]
            print(json.dumps(sanitized, indent=2))
        return 0

    md_path = dossier.get("dossier_md_path", "")
    rec_tier = dossier.get("recommended_tier", "core")
    rec_traits = dossier.get("recommended_traits") or []
    trait_str = ", ".join(rec_traits) if rec_traits else "none"
    print(f"Harvest complete for {dossier.get('repo_name') or Path(repo_root).resolve().name}")
    print(f"  Recommended:  tier={rec_tier}, traits={trait_str}")
    if dossier.get("stack", {}).get("legacy_okf_migration"):
        print("  Migration:    LEGACY okf/00_index.md detected (migrate to OKF v0.3 okf/index.md)")
    if md_path:
        print(f"  Dossier:      {md_path}")
    if dossier.get("suggested_init_command"):
        print(f"  Next step:    {dossier['suggested_init_command']}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    argv: list[str] = ["--root", str(repo_root)]
    if args.config is not None:
        argv.extend(["--config", str(args.config)])
    if args.diff_base is not None:
        argv.extend(["--diff-base", args.diff_base])
    if args.strict_freshness:
        argv.append("--strict-freshness")
    if args.as_json:
        argv.append("--json")
    if args.github_annotations:
        argv.append("--github-annotations")
    return check_okf_main(argv)


def _cmd_upgrade(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    result = upgrade_repo(repo_root, force=args.force, dry_run=args.dry_run)
    if args.as_json:
        print(json.dumps(result, indent=2))
        return 0

    prefix = "[dry-run] " if result["dry_run"] else ""
    print(f"{prefix}Blueprint upgrade to v{result['blueprint_version']} in {result['repo_root']}:")
    print(
        f"  created={len(result['created'])}, updated={len(result['updated'])}, "
        f"unchanged={len(result['unchanged'])}, conflicts={len(result['conflicts'])}"
    )
    if result["created"]:
        print(f"  Created: {', '.join(result['created'])}")
    if result["updated"]:
        print(f"  Updated: {', '.join(result['updated'])}")
    if result["conflicts"]:
        print("  WARNING — Customized managed scripts preserved (review .blueprint.new sidecars):", file=sys.stderr)
        for item in result["conflicts"]:
            print(f"    ! {item['path']} -> {item['sidecar']}", file=sys.stderr)
        print("  Re-run with `--force` to overwrite customized managed scripts.", file=sys.stderr)
    return 0


def _cmd_promote(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    result = promote_repo(repo_root, args.tier, dry_run=args.dry_run)
    if args.as_json:
        print(json.dumps(result, indent=2))
        return 0

    for warn in result.get("warnings") or []:
        print(f"Warning: {warn}", file=sys.stderr)

    prefix = "[dry-run] " if result["dry_run"] else ""
    print(
        f"{prefix}Promoted {result['repo_root']} from tier '{result['previous_tier']}' -> '{result['tier']}'."
    )
    if result["created"]:
        print(f"  Added ({len(result['created'])}): {', '.join(result['created'])}")
    if result["updated"]:
        print(f"  Updated ({len(result['updated'])}): {', '.join(result['updated'])}")
    if result["preserved"]:
        print(f"  Preserved existing ({len(result['preserved'])}): {', '.join(result['preserved'])}")
    if result["indexed"]:
        print(f"  Linked in okf/index.md: {', '.join(result['indexed'])}")
    return 0


def _cmd_viewer(args: argparse.Namespace) -> int:
    from blueprint import viewer as viewer_mod

    repo_root = _resolve_root(args.path, args.root)
    argv: list[str] = ["--root", str(repo_root)]
    if args.output is not None:
        argv.extend(["--output", str(args.output)])
    if args.config is not None:
        argv.extend(["--config", str(args.config)])
    if args.title is not None:
        argv.extend(["--title", args.title])
    return viewer_mod.main(argv)


def _cmd_hooks(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    result = manage_hooks(repo_root, args.action)
    if args.as_json:
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1

    stream = sys.stdout if result["ok"] else sys.stderr
    print(result["message"], file=stream)
    return 0 if result["ok"] else 1


def _format_doctor_human(report: dict[str, Any]) -> str:
    py = report["python"]
    git = report["git"]
    gh = report["gh"]
    toml = report["okf_toml"]
    scripts = report["managed_scripts"]
    hooks = report["hooks"]
    hyg = report["hygiene"]

    lines: list[str] = [
        f"Boostao Blueprint Doctor (v{report['blueprint_version']}) — {report['repo_root']}",
        f"  Python:     {'OK' if py['ok'] else 'FAIL'} ({py['version']})",
        (
            f"  Git:        OK (branch={git['branch'] or 'detached'}, dirty={git['dirty_files']})"
            if git["is_repo"]
            else f"  Git:        {'not a git repository' if git['available'] else 'git CLI not found'}"
        ),
        (
            f"  GitHub CLI: {'OK (authenticated)' if gh['authenticated'] else 'WARN (not authenticated)'}"
            if gh["available"]
            else "  GitHub CLI: not installed (optional; used by `blueprint harvest`)"
        ),
        (
            f"  okf.toml:   OK (tier={toml['tier']}, traits={', '.join(toml['traits']) or 'none'})"
            if toml["valid"]
            else f"  okf.toml:   FAIL ({toml['error']})"
        ),
        (
            f"  Scripts:    clean={len(scripts['clean'])}, outdated={len(scripts['outdated'])}, "
            f"modified={len(scripts['modified'])}, missing={len(scripts['missing'])}"
            + (f", custom={len(scripts['unmanaged'])}" if scripts["unmanaged"] else "")
        ),
    ]
    if scripts["outdated"]:
        lines.append(f"              Outdated (run `blueprint upgrade`): {', '.join(scripts['outdated'])}")
    if scripts["modified"]:
        lines.append(f"              Customized locally: {', '.join(scripts['modified'])}")
    if scripts["missing"]:
        lines.append(f"              Missing managed scripts: {', '.join(scripts['missing'])}")
    if scripts["sidecars"]:
        lines.append(f"              Unresolved .blueprint.new sidecars: {', '.join(scripts['sidecars'])}")

    lines.append(f"  Pre-commit: {hooks['status']} ({hooks['message']})")

    stats = hyg.get("stats", {})
    if hyg["ok"]:
        lines.append(
            f"  Hygiene:    OK ({stats.get('okf_docs', 0)} OKF docs, "
            f"{stats.get('warnings', 0)} warning(s))"
        )
    else:
        lines.append(
            f"  Hygiene:    FAIL ({stats.get('errors', len(hyg['errors']))} error(s), "
            f"{stats.get('warnings', len(hyg['warnings']))} warning(s))"
        )
        for err in hyg["errors"]:
            loc = f"{err['path']}: " if err.get("path") else ""
            lines.append(f"              - [{err['code']}] {loc}{err['message']}")

    lines.append(f"Overall: {'HEALTHY' if report['ok'] else 'ISSUES FOUND'}")
    return "\n".join(lines)


def _cmd_doctor(args: argparse.Namespace) -> int:
    repo_root = _resolve_root(args.path, args.root)
    report = doctor_repo(repo_root)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_doctor_human(report))
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    traits_hint = ", ".join(available_traits()) or "r-pkg, go-wails, batch-data, cad-design, service-deploy, client-delivery"

    parser = argparse.ArgumentParser(
        prog="blueprint",
        description="Boostao Blueprint — OKF v0.3 scaffolding, forensic harvesting, CI hygiene, and static viewer.",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"blueprint {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    # init
    p_init = subparsers.add_parser(
        "init",
        help="Scaffold OKF v0.3 knowledge base, agent entrypoints, and header-stamped hygiene checker",
    )
    p_init.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_init.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_init.add_argument(
        "--tier",
        choices=CLI_TIER_CHOICES,
        default=None,
        help="OKF tier: core (default) or system (aliases: lite, package -> core)",
    )
    p_init.add_argument(
        "--trait",
        action="append",
        default=None,
        help=f"Composable capability trait (repeatable). Available: {traits_hint}",
    )
    p_init.add_argument("--auto", action="store_true", help="Auto-detect recommended tier and traits from repo contents")
    p_init.add_argument(
        "--viewer",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable [viewer] in okf.toml",
    )
    p_init.add_argument(
        "--vendor-viewer",
        action="store_true",
        help="Opt-in: vendor standalone scripts/build-okf-viewer.py into target repo",
    )
    p_init.add_argument("--name", type=str, default=None, help="Short project/package identifier")
    p_init.add_argument("--title", type=str, default=None, help="Human-readable project title")
    p_init.add_argument("--repo", type=str, default=None, help="Repository slug (e.g. Org/repo)")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing scaffolded files (README.md is never overwritten)")
    p_init.add_argument("--dry-run", action="store_true", help="Show planned changes without writing files")
    p_init.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_init.set_defaults(func=_cmd_init)

    # add-trait
    p_trait = subparsers.add_parser(
        "add-trait",
        help="Layer an additional capability trait onto an existing Blueprint repository",
    )
    p_trait.add_argument("trait", help=f"Trait name ({traits_hint})")
    p_trait.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_trait.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_trait.add_argument("--vendor-viewer", action="store_true", help="Also vendor standalone scripts/build-okf-viewer.py")
    p_trait.add_argument("--force", action="store_true", help="Overwrite existing trait files")
    p_trait.add_argument("--dry-run", action="store_true", help="Preview changes without writing files")
    p_trait.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_trait.set_defaults(func=_cmd_add_trait)

    # harvest
    p_harvest = subparsers.add_parser(
        "harvest",
        help="Collect deterministic git, GitHub, and stack evidence into a forensic bootstrap dossier",
    )
    p_harvest.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_harvest.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_harvest.add_argument("--output", type=Path, default=None, help="Output directory (default: <repo>/.blueprint-harvest)")
    p_harvest.add_argument("--skip-gh", action="store_true", help="Skip GitHub CLI (gh) issue/PR/release queries")
    p_harvest.add_argument("--max-commits", type=int, default=40, help="Maximum recent git commits to include (default: 40)")
    p_harvest.add_argument("--max-issues", type=int, default=30, help="Maximum GitHub issues to include (default: 30)")
    p_harvest.add_argument("--max-prs", type=int, default=30, help="Maximum GitHub PRs to include (default: 30)")
    p_harvest.add_argument("--json", dest="as_json", action="store_true", help="Write dossier.json and print JSON to stdout")
    p_harvest.set_defaults(func=_cmd_harvest)

    # check
    p_check = subparsers.add_parser(
        "check",
        help="Run OKF v0.3 hygiene, allowlist, link, budget, freshness, and plugin checks",
    )
    p_check.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_check.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_check.add_argument("--config", type=Path, default=None, help="Explicit path to okf.toml")
    p_check.add_argument("--diff-base", type=str, default=None, help="Git ref for covers: PR-diff staleness checks")
    p_check.add_argument("--strict-freshness", action="store_true", help="Treat covers: and stale_after warnings as errors")
    p_check.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_check.add_argument("--github-annotations", action="store_true", help="Emit GitHub Actions ::error/::warning annotations")
    p_check.set_defaults(func=_cmd_check)

    # upgrade
    p_upgrade = subparsers.add_parser(
        "upgrade",
        help="Safely upgrade header-stamped Blueprint executable scripts in scripts/",
    )
    p_upgrade.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_upgrade.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_upgrade.add_argument("--force", action="store_true", help="Overwrite user-modified managed scripts")
    p_upgrade.add_argument("--dry-run", action="store_true", help="Preview upgrades without writing files")
    p_upgrade.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_upgrade.set_defaults(func=_cmd_upgrade)

    # promote
    p_promote = subparsers.add_parser(
        "promote",
        help="Non-destructively promote a repository to a higher OKF tier (core -> system)",
    )
    p_promote.add_argument("tier", choices=CLI_TIER_CHOICES, help="Target OKF tier (system; aliases: lite, package -> core)")
    p_promote.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_promote.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_promote.add_argument("--dry-run", action="store_true", help="Preview promotion without writing files")
    p_promote.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_promote.set_defaults(func=_cmd_promote)

    # viewer
    p_viewer = subparsers.add_parser(
        "viewer",
        help="Build the self-contained static HTML OKF v0.3 Knowledge Base Viewer",
    )
    p_viewer.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_viewer.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_viewer.add_argument("--output", type=Path, default=None, help="Output directory (default: from okf.toml or site/okf)")
    p_viewer.add_argument("--config", type=Path, default=None, help="Explicit path to okf.toml")
    p_viewer.add_argument("--title", type=str, default=None, help="Override viewer page title")
    p_viewer.set_defaults(func=_cmd_viewer)

    # hooks
    p_hooks = subparsers.add_parser(
        "hooks",
        help="Install, remove, or check the opt-in git pre-commit OKF hygiene hook (worktree-safe)",
    )
    p_hooks.add_argument("action", choices=["install", "remove", "status"], help="Hook management action")
    p_hooks.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_hooks.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_hooks.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_hooks.set_defaults(func=_cmd_hooks)

    # doctor
    p_doctor = subparsers.add_parser(
        "doctor",
        help="Inspect environment, okf.toml, header-stamped scripts, pre-commit hook, and OKF hygiene",
    )
    p_doctor.add_argument("path", nargs="?", type=Path, default=None, help="Target repository directory (default: .)")
    p_doctor.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    p_doctor.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output")
    p_doctor.set_defaults(func=_cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError, tomllib.TOMLDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
