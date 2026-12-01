## Working with AI Agents in This Repository — Clone & Go

This repository is self-contained for both non-developer stakeholders and technical teams:

1. **Read the Knowledge Base without installing developer tools:** Download `okf-viewer.html` directly from the latest GitHub Release (or the **`okf-viewer-html`** artifact on the latest **Build OKF Viewer Artifact** workflow run in GitHub Actions) and open it in any browser — it works completely offline. Developers can also generate it locally with `uvx --from git+https://github.com/Boostao/blueprint blueprint viewer .` (or `python3 scripts/build-okf-viewer.py` if vendored).
2. **Clone and open with any AI assistant:** Open the cloned repository in Claude Code, GitHub Copilot, Cursor, Antigravity, or Codex — it reads [AGENTS.md](AGENTS.md) and [okf/index.md](okf/index.md) for current architecture, invariants, and test commands.
3. **Copy the Starter Prompt:** Paste the **Starter Prompt** from [okf/index.md](okf/index.md) (or click **Copy AI Prompt** in the HTML viewer) to orient a fresh AI session immediately.
4. **Review open sign-offs:** Check items marked `Needs Client Sign-Off` in [okf/decisions.md](okf/decisions.md) before approving scope or contract changes, and run `python3 scripts/check-okf.py` before merging updates.
