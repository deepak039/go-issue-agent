# Go contribution conventions

These rules are injected into the agent's system prompt. Edit freely — they are
your "project rules" knob for steering style and behaviour without touching code.

## Code style
- All code must be `gofmt`-clean. Run `gofmt_check` before finishing.
- Follow the conventions already present in the file you are editing. When in
  doubt, mirror the nearest similar function.
- Keep exported identifiers documented with a comment that starts with the
  identifier name (standard Go doc-comment form).
- Wrap errors with context using `fmt.Errorf("...: %w", err)` rather than
  returning bare errors, when the surrounding code already does so.

## Tests
- Add or update tests for any behavioural change.
- Prefer table-driven tests (`tests := []struct{...}{...}` then a loop, often
  with `t.Run(tc.name, func(t *testing.T) {...})`).
- Test files live next to the code as `*_test.go`.
- Validate with `go test` on the affected package before `go test ./...`.

## Scope discipline
- Change as little as possible. A reviewer should be able to read the whole diff
  quickly and see exactly why each line changed.
- Do not reformat, rename, or "clean up" code unrelated to the issue.
- Do not add new module dependencies unless the issue cannot be solved without
  one. If you must, explain why in the finish summary.

## Project-specific notes
- gin-gonic/gin: middleware and routing live under the repo root; rendering is
  in `render/`, binding in `binding/`. Benchmarks exist — don't break them.
- spf13/cobra: command construction and flag handling are the core; check
  `command.go` and `*_test.go` siblings.
- go-playground/validator: validation tags and their handlers are central;
  add tests in the existing translation/validation test tables.
- golangci-lint: linters live under `pkg/`; respect the existing plugin and
  config structure, and keep changes consistent with `.golangci.yml`.
