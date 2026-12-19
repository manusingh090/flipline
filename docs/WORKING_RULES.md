# Working on Flipline

The rules that people and AI sessions follow when they change this repository. Read `SPEC.md` before doing anything. It is the contract. This file says how to work.

## Ground rules

- Do only the step you were given (see `BUILD_STEPS.md`). Stop when its "done when" checks pass.
- If `SPEC.md` is unclear or seems wrong, stop and ask the human. Never guess, and never change `SPEC.md` yourself.
- Runtime code uses the Python standard library only. Python 3.11+.
- Never use `eval`, `exec` or `compile` in `src/`.
- Never import or run code from a repository being analysed. Read files only through `git show`.
- Comments only where the reason isn't obvious from the code, mainly in `values/` (why a value is needed) and `match.py` (why a match is accepted). No comments that repeat what the code does.
- Every public function has type hints. `mypy --strict src` must pass.
- No raw traceback ever reaches the user unless `--debug` is given.
- Output must be deterministic: sort anything that comes from a set or dict before printing.

## Roles

You are in exactly one role per session. The human tells you which.

| Role | May edit | Must not |
|---|---|---|
| Builder (main or Git; Git builder owns only `history.py`, `match.py`, the blame/diff CLI code and `tests/git/`) | `src/`, `pyproject.toml`, `scripts/`, CI config, `tests/unit/`, `tests/git/`, `tests/fixtures/` | Edit other files in `tests/` (the matrix, CLI, oracle and fuzz tests) |
| Test writer | `tests/` (except `oracle.py`, `test_fuzz*.py`) | Read `src/` (it is not on disk in this worktree) |
| Oracle | `tests/oracle.py`, `tests/test_fuzz*.py` | Read `src/`; import from `flipline.values` |
| Reviewer | Nothing; writes findings in chat | Add features |
| Docs | `README.md`, `docs/` | Write any claim without a test or a measured command behind it |

Tests derive expected results from `SPEC.md` and plain Python reasoning, never from what the program prints.

## When a test fails

1. Check `SPEC.md`.
2. If the test contradicts the spec, report it to the human; the test writer fixes it.
3. If the code contradicts the spec, the builder fixes the code.
4. Never change a test just to make it pass.

## Before every commit

```
ruff check . && ruff format --check . && mypy --strict src && python -m pytest
```

All four must pass. After a change in `src/`, run `python3 scripts/build_playground.py` first, so the browser playground gets it too (a test checks this).

## Commit rhythm

The competition rules require the commit history to show the build. Never do a whole step in one commit.

- One commit per small, working piece: a module, a rule group, a function with its tests, a batch of matrix rows turning green. Typical size: under ~200 changed lines.
- Commit as soon as a piece passes the checks above; don't wait for the step to finish.
- At least one commit for every ~30–45 minutes of work, even if the piece is small.
- Never rewrite history: no `--amend` on pushed commits, no rebase, no squash, no force-push.
- Push after every commit (`git push`), so the remote shows steady progress with real timestamps.
- Never commit generated or bulk-copied files together with code; fixtures get their own commit.

Author and trailers:

- Every commit is authored as the human's Git identity (`manusingh090`), set once in the repository's Git config. Never change `user.name`, `user.email` or the author of a commit, and never pass `--author`.
- No `Co-Authored-By`, `Claude-Session` or any other trailer, and no "Generated with" line. The message is only the format below.
- AI use is disclosed in the README instead, as the competition rules require.

Message format:

```
<what changed> [<role>]
```

Example: `witness ranking and labels [builder]`. Never put a step number in a commit message.

Add one line to `docs/NOTES.md` for any decision not already in `SPEC.md`.

## Never commit

Passwords, keys, tokens, `.env` files, or anything from outside this repository except the fixture files named in `SPEC.md` section 11 (with their licence notices).
