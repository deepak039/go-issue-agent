# go-issue-agent

An agentic AI that takes a GitHub issue from an approved open-source **Go**
project, understands it, locates the relevant code, makes a focused fix,
validates it with the Go toolchain, and emits a patch plus a pull-request
title and body.

It is a **tool-using agent**, not a one-shot prompt: Claude drives a loop of
real tools (read / search / edit / run-go-checks) the way a developer would,
and the loop is bounded, logged, and reviewable.

---

## Why this design

For a single repository and a *focused* issue, the bottleneck is not retrieval
recall over a huge corpus — it is **precise navigation, editing, and
validation**. So instead of embeddings/RAG, the agent gets tools that mirror a
developer's workflow:

```
  Issue ─▶ Understand ─▶ Locate (search/read) ─▶ Plan ─▶ Edit ─▶ Validate ─▶ PR summary
                              ▲                                    │
                              └──────────── iterate on failures ◀──┘
```

This is simpler, more debuggable, and maps directly onto how the work is graded.
Embeddings would be the natural extension for *much* larger codebases (see
[Extensibility](#extensibility)).

A few deliberate choices:

- **No raw shell.** Validation is a small allow-list of Go commands
  (`go build`, `go test`, `go vet`, `gofmt`, `golangci-lint`) exposed as
  individual tools. Runs stay safe and predictable, and "what validation ran" is
  auditable in the log.
- **str-replace edits.** A change must specify an exact, unique snippet to
  replace, which forces every edit to be grounded in real file content (no
  hallucinated line numbers).
- **Conventions as an editable artifact.** `rules/go_conventions.md` is injected
  into the system prompt — your "project rules" knob, tunable without code
  changes.
- **Bounded + transparent.** A turn budget caps cost; every tool call is printed
  and written to a run log.

---

## Project structure

```
go-issue-agent/
├── README.md
├── requirements.txt
├── .env.example            # ANTHROPIC_API_KEY (+ optional GITHUB_TOKEN)
├── config.yaml             # model, turn budget, repo allow-list, toggles
├── rules/
│   └── go_conventions.md   # injected project rules (style, tests, scope)
├── agent/
│   ├── main.py             # CLI: fetch → clone → run → diff → summary → write
│   ├── config.py           # config.yaml + env → Config
│   ├── github_issue.py     # parse + fetch issue via REST API
│   ├── repo.py             # clone, branch, repo map, diff/patch
│   ├── tools.py            # tool schemas + Toolbox executor
│   ├── llm.py              # Anthropic Messages API wrapper
│   ├── prompts.py          # system + PR-summary prompts
│   └── orchestrator.py     # the agent loop + PR summary
└── sample_outputs/
    └── example.pr.md       # illustrative output shape
```

---

## Requirements

- **Python 3.10+**
- **Git**
- **Go toolchain** (`go`, `gofmt`) — needed for validation. Without it the agent
  still runs and edits code, but the validation tools report `SKIPPED` and the
  changes are not test-verified.
- *(optional)* **golangci-lint** — used if on `PATH`.
- *(optional)* **ripgrep** (`rg`) — faster code search; a pure-Python fallback is
  used otherwise.
- An **Anthropic API key**.

---

## Setup

```bash
git clone <this-repo> && cd go-issue-agent

python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# edit .env: set ANTHROPIC_API_KEY (and optionally GITHUB_TOKEN)

# edit config.yaml: set `model` to a Claude model your key can access
```

---

## Run

```bash
# Replace the URL with a real issue from an approved repo.
python -m agent.main --issue https://github.com/spf13/cobra/issues/<number>

# Shorthand reference and flags:
python -m agent.main --issue "go-playground/validator#<number>" --no-lint --max-turns 30
```

Flags: `--issue` (required, URL or `owner/repo#number`), `--no-lint`,
`--max-turns N`, `--ref <branch/tag>`, `--config <path>`.

While it runs you will see each phase and every tool call, e.g.
`-> search_code({"pattern": "..."})`, `-> go_test({"target": "./..."})`.

### Outputs

Written to `out/` (configurable):

| File | Contents |
|------|----------|
| `<repo>-<n>.patch`  | unified diff of the change (apply with `git apply`) |
| `<repo>-<n>.pr.md`  | generated PR title + body |
| `<repo>-<n>.log.md` | branch/base SHA, changed files, full tool transcript |

The change is also left on a local branch `agent/issue-<n>` inside the cloned
repo under `.work/`, so you can inspect or push it.

---

## How it maps to the evaluation criteria

| Criterion | How the system addresses it |
|-----------|-----------------------------|
| Identifies the right files | Repo map + `search_code`/`read_file`; the prompt requires confirming the implementation and its tests before editing. |
| Produces relevant code changes | str-replace edits grounded in real content; scope-discipline rules keep the diff minimal. |
| Follows project conventions | `rules/go_conventions.md` injected into the prompt; reads `CONTRIBUTING.md`; enforces `gofmt`. |
| Runs appropriate validation | Dedicated `go build` / `go test` / `go vet` / `gofmt` / `golangci-lint` tools; the prompt forbids finishing on a failing build and loops on failures. |
| Generates a reasonable PR summary | A separate, diff-grounded summarisation step yields a conventional-commit title and a structured body. |

---

## Extensibility

- **Bigger repos →** add an embedding/symbol index as another locate tool; the
  loop is unchanged.
- **Open the PR for real →** the patch + title + body are produced; add a
  `gh pr create` (or REST) step in `main.py`.
- **New projects →** add the slug to `allowed_repos` in `config.yaml` and a note
  to `rules/go_conventions.md`.
- **Different model/provider →** `agent/llm.py` is the only file to swap; the
  tool schemas are provider-agnostic JSON.

---

## Limitations & honest notes

- The agent does **not** guarantee a correct fix. It guarantees a *grounded,
  validated attempt*: if `go test` fails and it cannot fix it, it says so in the
  finish summary and the PR text rather than faking success.
- Validation depends on a working Go toolchain on the host. CGO-heavy or
  network-dependent test suites may not run cleanly in all environments.
- It targets small/medium issues, as the assignment suggests. Large
  architectural changes are out of scope by design.
- This is a starting framework meant to be read, understood, and adapted — not a
  black box. Tune the prompts and rules for the project and issue you pick.
