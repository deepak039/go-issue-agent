# fix: trim surrounding whitespace in `--flag=value` parsing

> Illustrative example of the generated `*.pr.md` output. Numbers and paths are
> placeholders — real runs produce content grounded in the actual diff.

## Summary
Flag values passed as `--name=  value  ` retained leading/trailing spaces,
causing downstream lookups to miss. This trims the value during parse.

## Motivation
Fixes #1234. Users reported that quoting around `=` produced inconsistent
behaviour between shells.

## Changes
- `flag.go`: trim whitespace from the value side of `--key=value` before storing.
- `flag_test.go`: add table-driven cases covering padded, empty, and `=`-in-value inputs.

## Testing
- `go build ./...` — PASS
- `go test ./...` — PASS (new cases included)
- `go vet ./...` — PASS
- `gofmt -l .` — clean

## Notes
Behaviour for values that intentionally contain trailing spaces is unchanged
when quoted; see the new test case `quoted_trailing_space`.
