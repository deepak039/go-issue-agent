"""Repository operations: clone, branch, build a repo map, and produce a diff.

All git interaction goes through ``subprocess`` so there is no extra dependency.
The "repo map" is intentionally lightweight: a bounded directory tree plus the
presence/headers of key convention files (README, CONTRIBUTING, .golangci.yml,
go.mod). Deeper understanding is delegated to the agent's ``search_code`` /
``read_file`` tools, which scales better than dumping every symbol into context.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

# Directories that add noise to the map and to search.
SKIP_DIRS = {".git", "vendor", "node_modules", ".idea", ".vscode", "dist", "bin"}
MAX_TREE_ENTRIES = 500


def _run(args: list[str], cwd: str | None = None, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
    )


def clone(owner: str, repo: str, work_dir: str, ref: str | None = None, depth: int = 50) -> str:
    """Shallow-clone a repo into work_dir/repo and return the local path.

    If the directory already exists it is reused (handy for repeat runs).
    """
    dest = Path(work_dir) / repo
    url = f"https://github.com/{owner}/{repo}.git"
    if dest.exists() and (dest / ".git").exists():
        _run(["git", "fetch", "--depth", str(depth), "origin"], cwd=str(dest))
    else:
        args = ["git", "clone", "--depth", str(depth)]
        if ref:
            args += ["--branch", ref]
        args += [url, str(dest)]
        cp = _run(args, timeout=600)
        if cp.returncode != 0:
            raise RuntimeError(f"git clone failed:\n{cp.stderr}")
    return str(dest)


def create_branch(repo_path: str, branch: str) -> None:
    # Delete a stale branch of the same name, then create fresh from HEAD.
    _run(["git", "checkout", "-B", branch], cwd=repo_path)


def head_sha(repo_path: str) -> str:
    cp = _run(["git", "rev-parse", "HEAD"], cwd=repo_path)
    return cp.stdout.strip()


def get_diff(repo_path: str) -> str:
    """Return a unified diff of all working-tree changes (including new files)."""
    _run(["git", "add", "-A"], cwd=repo_path)
    cp = _run(["git", "diff", "--cached"], cwd=repo_path)
    return cp.stdout


def changed_files(repo_path: str) -> list[str]:
    _run(["git", "add", "-A"], cwd=repo_path)
    cp = _run(["git", "diff", "--cached", "--name-only"], cwd=repo_path)
    return [line for line in cp.stdout.splitlines() if line.strip()]


def _read_head(path: Path, max_chars: int = 600) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[:max_chars]


def build_repo_map(repo_path: str) -> str:
    """Produce a compact, human-readable map of the repository."""
    root = Path(repo_path)
    lines: list[str] = ["## Repository map", ""]

    # Convention / metadata files first — these drive "follows conventions".
    notable = ["go.mod", "README.md", "CONTRIBUTING.md", ".golangci.yml",
               ".golangci.yaml", "Makefile"]
    found = [n for n in notable if (root / n).exists()]
    lines.append(f"Key files: {', '.join(found) if found else '(none at root)'}")

    gomod = root / "go.mod"
    if gomod.exists():
        first = _read_head(gomod, 200).splitlines()
        module_line = next((l for l in first if l.startswith("module ")), "")
        if module_line:
            lines.append(module_line)

    contrib = root / "CONTRIBUTING.md"
    if contrib.exists():
        lines.append("\nCONTRIBUTING.md (excerpt):")
        lines.append(_read_head(contrib, 500))

    # Bounded directory tree.
    lines.append("\n## File tree (truncated)")
    count = 0
    for dirpath, dirnames, filenames in __import__("os").walk(repo_path):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        rel = Path(dirpath).relative_to(root)
        depth = 0 if str(rel) == "." else len(rel.parts)
        indent = "  " * depth
        if str(rel) != ".":
            lines.append(f"{indent}{rel.parts[-1]}/")
            count += 1
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            lines.append(f"{indent}  {fn}")
            count += 1
            if count >= MAX_TREE_ENTRIES:
                lines.append(f"{indent}  ... (tree truncated at {MAX_TREE_ENTRIES} entries)")
                return "\n".join(lines)
    return "\n".join(lines)
