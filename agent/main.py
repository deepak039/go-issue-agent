"""CLI entrypoint.

Example:
    python -m agent.main --issue https://github.com/spf13/cobra/issues/2000
    python -m agent.main --issue "spf13/cobra#2000" --no-lint --max-turns 30
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import github_issue, orchestrator, repo
from .config import load_config
from .llm import LLM
from .tools import Toolbox


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agentic AI contributor for Go projects.")
    parser.add_argument("--issue", required=True,
                        help="GitHub issue URL or 'owner/repo#number'.")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--no-lint", action="store_true", help="Skip golangci-lint.")
    parser.add_argument("--max-turns", type=int, default=None,
                        help="Override the agent turn budget.")
    parser.add_argument("--ref", default=None, help="Branch/tag to clone (default: repo default).")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    if args.no_lint:
        cfg.run_lint = False
    if args.max_turns:
        cfg.max_turns = args.max_turns
    cfg.ensure_dirs()

    # 1. Fetch the issue.
    print(f"Fetching issue {args.issue} ...")
    try:
        issue = github_issue.fetch_issue(args.issue, token=cfg.github_token)
    except Exception as exc:
        print(f"Failed to fetch issue: {exc}", file=sys.stderr)
        return 2

    if not cfg.is_allowed(issue.slug):
        print(f"Repository {issue.slug} is not in the allow-list ({cfg.allowed_repos}).",
              file=sys.stderr)
        return 3
    print(f"  {issue.slug} #{issue.number}: {issue.title}")

    # 2. Clone + branch.
    print(f"Cloning {issue.slug} ...")
    repo_path = repo.clone(issue.owner, issue.repo, cfg.work_dir, ref=args.ref)
    branch = f"agent/issue-{issue.number}"
    repo.create_branch(repo_path, branch)
    base_sha = repo.head_sha(repo_path)
    print(f"  checkout at {repo_path} (branch {branch}, base {base_sha[:8]})")

    # 3. Repo map.
    repo_map = repo.build_repo_map(repo_path)

    # 4. Agent loop.
    llm = LLM(cfg.anthropic_api_key, cfg.model, cfg.max_tokens)
    toolbox = Toolbox(repo_path, run_lint=cfg.run_lint, timeout=cfg.command_timeout)
    print(f"Starting agent (model={cfg.model}, max_turns={cfg.max_turns}) ...")
    result = orchestrator.run_agent(
        llm, toolbox, issue.as_prompt(), repo_map, cfg.max_turns
    )

    # 5. Collect the diff.
    diff = repo.get_diff(repo_path)
    files = repo.changed_files(repo_path)
    print(f"\nAgent finished after {result.turns} turn(s). "
          f"{len(files)} file(s) changed.")

    # 6. PR summary.
    print("Generating PR summary ...")
    pr = orchestrator.summarize_pr(
        llm, issue.number, issue.title, diff, result.finish_summary
    )

    # 7. Write outputs.
    out = Path(cfg.output_dir)
    issue_tag = f"{issue.repo}-{issue.number}"
    patch_path = out / f"{issue_tag}.patch"
    summary_path = out / f"{issue_tag}.pr.md"
    log_path = out / f"{issue_tag}.log.md"

    patch_path.write_text(diff, encoding="utf-8")
    summary_path.write_text(
        f"# {pr.get('title', '')}\n\n{pr.get('body', '')}\n", encoding="utf-8"
    )
    log_path.write_text(
        f"# Run log for {issue.slug} #{issue.number}\n\n"
        f"Branch: `{branch}`  |  Base: `{base_sha}`  |  Turns: {result.turns}\n\n"
        f"Changed files:\n" + "\n".join(f"- {f}" for f in files) + "\n\n"
        "## Transcript\n\n```\n" + "\n".join(result.transcript) + "\n```\n",
        encoding="utf-8",
    )

    print("\n=== Outputs ===")
    print(f"  Patch:   {patch_path}")
    print(f"  PR text: {summary_path}")
    print(f"  Log:     {log_path}")
    print(f"  Branch:  {branch} in {repo_path}")
    if not files:
        print("\nNote: no files changed — see the log for what the agent attempted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
