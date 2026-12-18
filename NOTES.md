# Decision log

Decisions not already in `SPEC.md`, one line each.

- Step 1: dev tools are capped at the next breaking release, so a new `ruff` or `mypy` cannot turn CI red on its own.
- Step 1: `ruff` skips Markdown; it would otherwise reformat the code blocks in `SPEC.md`, which nobody may edit.
- Step 1: CI runs on every push to any branch, on Python 3.11 (the minimum) and 3.14.
- Step 1: internal errors use the common `error: ` prefix too: `error: internal error, please report`.
