"""The agent's tools.

Two responsibilities:
  1. ``TOOL_SPECS`` — the JSON schemas advertised to the model.
  2. ``Toolbox``    — executes a tool call and returns a string result.

Design notes:
  * File edits use str-replace semantics (a unique ``old_str`` -> ``new_str``),
    which forces the model to ground every change in real file content.
  * Shell access is deliberately *not* exposed. Instead, validation is a small
    allow-list of Go commands (build/test/vet/fmt/lint). This keeps runs safe
    and predictable, and makes "runs appropriate validation" auditable.
  * Every tool returns a string. Errors are returned as text (not raised) so the
    agent can read the failure and react, just like a developer would.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

MAX_READ_LINES = 600
MAX_SEARCH_HITS = 80
MAX_OUTPUT_CHARS = 12000


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... (output truncated at {limit} chars)"


TOOL_SPECS = [
    {
        "name": "list_directory",
        "description": "List files and subdirectories of a path within the repo "
                       "(relative to the repo root). Use to explore structure.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Relative path; '.' for root."}},
            "required": ["path"],
        },
    },
    {
        "name": "read_file",
        "description": "Read a UTF-8 text file (relative to repo root), with line "
                       f"numbers. Returns at most {MAX_READ_LINES} lines; use "
                       "start_line/end_line to page through larger files.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer", "description": "1-based, optional."},
                "end_line": {"type": "integer", "description": "1-based inclusive, optional."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "search_code",
        "description": "Search the repo for a regex/text pattern (ripgrep if "
                       "available, else a pure-Python fallback). Returns "
                       "file:line:match. Best first step for locating code.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "glob": {"type": "string", "description": "Optional file glob, e.g. '*.go'."},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "edit_file",
        "description": "Edit a file by replacing an exact, unique snippet. 'old_str' "
                       "must match the current file content verbatim and appear "
                       "exactly once. To create a new file, pass an empty 'old_str' "
                       "and a path that does not yet exist.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_str": {"type": "string", "description": "Exact snippet to replace (empty = create file)."},
                "new_str": {"type": "string", "description": "Replacement text."},
            },
            "required": ["path", "old_str", "new_str"],
        },
    },
    {
        "name": "go_build",
        "description": "Run 'go build ./...' in the repo. Use to confirm code compiles.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "go_test",
        "description": "Run 'go test' on a package (e.g. './...' or './binding'). "
                       "Defaults to './...'. Use to validate behavior.",
        "input_schema": {
            "type": "object",
            "properties": {"target": {"type": "string", "description": "Package path; default './...'."}},
        },
    },
    {
        "name": "go_vet",
        "description": "Run 'go vet ./...' to catch suspicious constructs.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "gofmt_check",
        "description": "Run 'gofmt -l .' to list files that are not gofmt-clean. "
                       "Empty output means all files are formatted.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "golangci_lint",
        "description": "Run 'golangci-lint run' if installed. Returns lint findings.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "finish",
        "description": "Call when the change is complete (or you cannot proceed). "
                       "Provide a short summary of what you changed and the "
                       "validation results.",
        "input_schema": {
            "type": "object",
            "properties": {"summary": {"type": "string"}},
            "required": ["summary"],
        },
    },
]


class Toolbox:
    """Executes tool calls against a single repository checkout."""

    def __init__(self, repo_path: str, run_lint: bool = True, timeout: int = 600):
        self.root = Path(repo_path).resolve()
        self.run_lint = run_lint
        self.timeout = timeout
        self.finished = False
        self.finish_summary = ""

    # ---- path safety -----------------------------------------------------
    def _resolve(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if not str(p).startswith(str(self.root)):
            raise ValueError(f"Path escapes repository root: {rel}")
        return p

    # ---- dispatch --------------------------------------------------------
    def dispatch(self, name: str, tool_input: dict) -> str:
        handler = getattr(self, f"_t_{name}", None)
        if handler is None:
            return f"ERROR: unknown tool {name!r}"
        try:
            return _truncate(handler(tool_input))
        except Exception as exc:  # surface as text, never crash the loop
            return f"ERROR running {name}: {exc}"

    # ---- file tools ------------------------------------------------------
    def _t_list_directory(self, args: dict) -> str:
        path = self._resolve(args.get("path", "."))
        if not path.exists():
            return f"ERROR: path does not exist: {args.get('path')}"
        if path.is_file():
            return f"{path.relative_to(self.root)} (file)"
        entries = []
        for child in sorted(path.iterdir()):
            if child.name in {".git"}:
                continue
            entries.append(f"{child.name}/" if child.is_dir() else child.name)
        return "\n".join(entries) or "(empty directory)"

    def _t_read_file(self, args: dict) -> str:
        path = self._resolve(args["path"])
        if not path.exists():
            return f"ERROR: file not found: {args['path']}"
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(args.get("start_line", 1)))
        end = int(args.get("end_line", start + MAX_READ_LINES - 1))
        end = min(end, len(lines), start + MAX_READ_LINES - 1)
        out = [f"{i:>5}\t{lines[i - 1]}" for i in range(start, end + 1)]
        header = f"# {args['path']} (lines {start}-{end} of {len(lines)})\n"
        return header + "\n".join(out)

    def _t_search_code(self, args: dict) -> str:
        pattern = args["pattern"]
        glob = args.get("glob")
        if shutil.which("rg"):
            cmd = ["rg", "--line-number", "--no-heading", "-S", pattern]
            if glob:
                cmd += ["-g", glob]
            cp = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=120)
            hits = cp.stdout.splitlines()
        else:
            hits = self._py_search(pattern, glob)
        if not hits:
            return "(no matches)"
        if len(hits) > MAX_SEARCH_HITS:
            hits = hits[:MAX_SEARCH_HITS] + [f"... ({len(hits) - MAX_SEARCH_HITS} more matches)"]
        return "\n".join(hits)

    def _py_search(self, pattern: str, glob: str | None) -> list[str]:
        import fnmatch
        import re
        rx = re.compile(pattern)
        hits: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in {".git", "vendor", "node_modules"}]
            for fn in filenames:
                if glob and not fnmatch.fnmatch(fn, glob):
                    continue
                fp = Path(dirpath) / fn
                try:
                    for n, line in enumerate(fp.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                        if rx.search(line):
                            rel = fp.relative_to(self.root)
                            hits.append(f"{rel}:{n}:{line.strip()[:200]}")
                            if len(hits) > MAX_SEARCH_HITS * 2:
                                return hits
                except (OSError, UnicodeError):
                    continue
        return hits

    def _t_edit_file(self, args: dict) -> str:
        path = self._resolve(args["path"])
        old = args.get("old_str", "")
        new = args["new_str"]

        if old == "":
            if path.exists():
                return (f"ERROR: {args['path']} already exists. To modify it, pass a "
                        "non-empty old_str.")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new, encoding="utf-8")
            return f"Created {args['path']} ({len(new.splitlines())} lines)."

        if not path.exists():
            return f"ERROR: file not found: {args['path']}"
        content = path.read_text(encoding="utf-8")
        occurrences = content.count(old)
        if occurrences == 0:
            return ("ERROR: old_str not found. Re-read the file and copy the exact "
                    "snippet (including whitespace).")
        if occurrences > 1:
            return (f"ERROR: old_str matches {occurrences} times. Add surrounding "
                    "context so it is unique.")
        path.write_text(content.replace(old, new, 1), encoding="utf-8")
        return f"Edited {args['path']}."

    # ---- validation tools -----------------------------------------------
    def _go(self, args_list: list[str]) -> str:
        if not shutil.which("go"):
            return ("SKIPPED: the Go toolchain is not installed on this machine, so "
                    "this check could not run. Install Go to enable validation.")
        cp = subprocess.run(["go", *args_list], cwd=self.root, capture_output=True,
                            text=True, timeout=self.timeout)
        status = "PASS" if cp.returncode == 0 else f"FAIL (exit {cp.returncode})"
        return f"$ go {' '.join(args_list)}\n[{status}]\n{cp.stdout}\n{cp.stderr}".strip()

    def _t_go_build(self, args: dict) -> str:
        return self._go(["build", "./..."])

    def _t_go_test(self, args: dict) -> str:
        target = args.get("target") or "./..."
        return self._go(["test", target])

    def _t_go_vet(self, args: dict) -> str:
        return self._go(["vet", "./..."])

    def _t_gofmt_check(self, args: dict) -> str:
        if not shutil.which("gofmt"):
            return "SKIPPED: gofmt not installed."
        cp = subprocess.run(["gofmt", "-l", "."], cwd=self.root, capture_output=True,
                            text=True, timeout=self.timeout)
        unformatted = cp.stdout.strip()
        if not unformatted:
            return "All files are gofmt-clean."
        return "Files needing gofmt:\n" + unformatted

    def _t_golangci_lint(self, args: dict) -> str:
        if not self.run_lint:
            return "SKIPPED: linting disabled via config/--no-lint."
        if not shutil.which("golangci-lint"):
            return "SKIPPED: golangci-lint not installed."
        cp = subprocess.run(["golangci-lint", "run"], cwd=self.root, capture_output=True,
                            text=True, timeout=self.timeout)
        status = "clean" if cp.returncode == 0 else "found issues"
        return f"[golangci-lint {status}]\n{cp.stdout}\n{cp.stderr}".strip()

    # ---- control ---------------------------------------------------------
    def _t_finish(self, args: dict) -> str:
        self.finished = True
        self.finish_summary = args.get("summary", "")
        return "Acknowledged."
