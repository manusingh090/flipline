# Decision log

Decisions not already in `SPEC.md`, one line each.

- Step 1: dev tools are capped at the next breaking release, so a new `ruff` or `mypy` cannot turn CI red on its own.
- Step 1: `ruff` skips Markdown; it would otherwise reformat the code blocks in `SPEC.md`, which nobody may edit.
- Step 1: CI runs on every push to any branch, on Python 3.11 (the minimum) and 3.14.
- Step 1: internal errors use the common `error: ` prefix too: `error: internal error, please report`.
- Step 1: `cli.main` also accepts no argument (then it reads `sys.argv`), because the `flipline` console script calls it that way.
- Step 1: results go to stdout; usage lines and errors go to stderr.
- Step 1: option names cannot be shortened (`--budg` is an error), so adding an option later never changes what an existing command means.
- Step 1: `src/flipline/__main__.py` is added to the layout in `SPEC.md` section 9, so `python -m flipline` works as `BUILD_STEPS.md` step 2 expects.
- Step 1: Ctrl-C exits with 130 and prints nothing (decided by the human; `SPEC.md` section 5.4 does not cover it).
