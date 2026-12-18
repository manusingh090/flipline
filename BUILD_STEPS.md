# Build steps

How to hand Flipline to Claude Code, one step at a time. Give each session one prompt from below. Every session reads `SPEC.md` and `CLAUDE.md` first.

No project code before kickoff (Fri 18 Dec 2026, 18:00 UTC). Submissions close Mon 21 Dec 2026, 18:00 UTC.

## Setup (human, once, after kickoff)

```bash
mkdir flipline && cd flipline && git init
git config user.name "manusingh090"
git config user.email "<an email verified on your GitHub account>"
cp /path/to/SPEC.md /path/to/CLAUDE.md /path/to/BUILD_STEPS.md .
mkdir -p .claude && cp /path/to/.claude/settings.json .claude/
git add . && git commit -m "step 0: spec, working rules, build steps [human]"
git remote add origin https://github.com/<you>/flipline.git && git push -u origin main

git worktree add ../wt-build -b build
git worktree add ../wt-tests -b tests
git worktree add ../wt-oracle -b oracle
for wt in ../wt-tests ../wt-oracle; do
  git -C "$wt" sparse-checkout set --no-cone '/*' '!/src/'
done
```

Worktrees share the repository's Git config, so every session commits as `manusingh090`. Check once with `git log -1 --format='%an <%ae>%n%b'`: your name and email, and an empty body after the message, with no trailer.

Run each role's Claude Code session inside its own worktree. Merge branches into `main` yourself after reading the diff, often (after every few commits, not once per step), always with `git merge --no-ff <branch>` and never with squash, so every agent commit and its timestamp stays in the history. Push `main` after every merge. Push each branch too (`git push -u origin <branch>`). After each merge, `git -C ../wt-<role> merge main` to bring the others up to date.

Start every session fresh. A prompt below is the whole first message.

## Core and extras

**Core** (the project is not submittable without it): `check` with one witness, `diff <commit>`, `blame`, the matrix rows for those, the oracle and fuzzing, the Celery test, the README.

**Extras:** `--witnesses N` above 1, `--emit-test`, `diff <rev1>..<rev2>`, `scripts/real_world.py`.

An extra ships only when every matrix row for it passes. An extra that is not finished is removed completely before submitting: its code, its CLI option, its matrix rows and tests, and every README mention, in one commit named `remove unfinished <extra>`. Nothing half-built is submitted.

## Parallel Git work

Git (`diff`, `blame`) is the riskiest part, so it is not left to the end. As soon as step 4 is merged, start a **second builder session** in its own worktree (`git worktree add ../wt-git -b git`) on steps 7 and 8, while the first builder does step 5. Both read the same frozen `types.py`; neither edits the other's modules (`history.py`, `match.py` and blame code belong to the Git builder).

---

## Step 1 · Skeleton [builder, in wt-build]

```
Role: builder. Read SPEC.md and CLAUDE.md.
Do step 1 only:
- pyproject.toml: package "flipline", src layout, console script "flipline = flipline.cli:main", Python >= 3.11, no runtime dependencies, dev extra with pytest, hypothesis, ruff, mypy. Register a pytest marker "slow" and exclude it by default.
- src/flipline/types.py exactly as SPEC.md section 9.
- src/flipline/errors.py: error classes and the exit-code mapping from section 5.4.
- cli.py with the three subcommands and their arguments from sections 6-8, each printing "not implemented" with exit 70 for now. --help must work.
- GitHub Actions CI running the four checks in CLAUDE.md.
Done when: pip install -e ".[dev]" works, flipline --help shows check, diff and blame, and CI passes.
Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 1:'); never one commit for the whole step.
```

## Step 2 · Matrix tests [test writer, in wt-tests]

Run in parallel with steps 3-5.

```
Role: test writer. Read SPEC.md and CLAUDE.md. src/ is not on disk; do not look for it.
Write tests/test_matrix.py: one test per row of SPEC.md section 10, named test_case_<n>_<short_name>, calling the CLI through subprocess ("python -m flipline ..." or the console script) and checking exit code, verdict line and label. Where a row gives a witness, check it. For every DIFFERENT, extract the replay command, run it, and check its two lines differ and match old/new.
Write tests/test_cli.py: every exit code in section 5.4 and the diff/blame exit rules in sections 7 and 8; no command prints "Traceback" without --debug; --json has exactly the keys in 6.4 in that order; each command run twice gives byte-identical output.
Work out every expected result from SPEC.md and by reasoning in plain Python. Never run the program to decide an expected value.
Done when: the tests collect and run (they will fail until the builder finishes). Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 2:'); never one commit for the whole step.
```

## Step 3 · Parser [builder]

```
Role: builder. Read SPEC.md and CLAUDE.md. Do step 3 only.
Implement parse.py per SPEC.md section 3: length check first, then ast.parse in eval mode, then a depth check without recursion (iterative), then a whitelist walk that raises Unsupported(node kind, text, line, column) for anything outside section 3. Collect references, literals per reference, uses per reference, and unknown calls (normalised with ast.unparse).
Map syntax errors, empty input and null bytes to input errors (exit 64) with line and column.
Add unit tests for the parser in tests/unit/test_parse.py (builder may add unit tests under tests/unit/ only).
Done when: matrix rows 19, 22, 23, 50, 98, 101 pass, and unit tests show opaque parts (3.1) are found and normalised (`b > a` → `a < b`). Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 3:'); never one commit for the whole step.
```

## Step 4 · Values and evaluator [builder]

```
Role: builder. Read SPEC.md and CLAUDE.md. Do step 4 only.
Implement values/ per SPEC.md section 4, one module per rule group, with values_for(ref, uses) -> list[Value] in values/__init__.py. Each Value gets its replay text and rank from section 6.1.
Implement evaluate.py per section 5.1: a tree-walk evaluator with model mode and concrete mode, using the operator module, returning Ok or Err. No eval/exec/compile.
Unit tests in tests/unit/: one test per rule in section 4 asserting the needed values are present (e.g. 0.5 for 0 < x < 1; nothing between 1.0 and its nextafter; "a" for numeric ordering; [] for set membership; every present/missing pattern for 3 keys), and evaluator tests comparing against real eval on hand-picked inputs.
Done when: unit tests pass and mypy --strict passes. Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 4:'); never one commit for the whole step.
```

## Step 5 · check [builder]

```
Role: builder. Read SPEC.md and CLAUDE.md. Do step 5 only.
Implement enumerate.py (budget computed before enumerating, simplicity order), witness.py (witness choice, labels from 5.5, several witnesses from 5.6, replay program from 6.3), compare.py (check -> Verdict, MAYBE rule from 5.4), emit.py (regression test file from 5.7), and the check subcommand with text and --json output.
Done when: every check row of the matrix passes (rows 1-36, 38-42, 44, 45, 50-53, 55-57, 69-72, 75, 77-83, 87, 88, 91-98, 100-106, 108, 109) and the replay tests pass. Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 5:'); never one commit for the whole step.
```

## Step 6 · Oracle and fuzzing [oracle, in wt-oracle]

Can start right after step 1.

```
Role: oracle. Read SPEC.md and CLAUDE.md. src/ is not on disk.
Write tests/oracle.py and tests/test_fuzz.py per SPEC.md section 12, including property (e), the value-model soundness test, in tests/test_soundness.py. The oracle uses real eval and generates its own values; it must not import flipline.values. Use Hypothesis strategies that build conditions from the section 3 grammar and near-miss mutations.
Normal run: derandomize=True, a few hundred examples. Slow run under @pytest.mark.slow: 100,000+ pairs, printing counts per construct.
Done when: the tests collect; once merged with the builder's step 5 the normal run passes in under 2 minutes. Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 6:'); never one commit for the whole step.
```

After merging, run `python -m pytest -m slow`. Each failure → give the failing input to the test writer as a new matrix row, then to the builder to fix.

## Step 7 · diff [builder]

```
Role: builder. Read SPEC.md and CLAUDE.md. Do step 7 only.
Implement history.py (git subprocess calls with timeout, clear exit-66 errors, shallow detection) and match.py (condition collection with enclosing qualified names, pairing rule from section 7), then the diff subcommand in both forms: one commit, and rev1..rev2.
Tests in tests/unit/ and tests/git/: build small repos with git init in tmp_path (set user.name and user.email locally) for: a real change, a pure rename, a multi-line condition, duplicates (row 46), delete-and-add (row 37), not a repo and unknown commit (row 48).
Done when: those tests and matrix rows 37, 46, 48, 58, 59, 68 (diff part), 73, 74, 76, 84-86, 99 pass. Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 7:'); never one commit for the whole step.
```

## Step 8 · blame [builder]

```
Role: builder. Read SPEC.md and CLAUDE.md. Do step 8 only.
Implement the --case parser (section 8, no eval), the history walk and flip report using concrete mode, and the blame subcommand.
Write scripts/fetch_fixtures.sh that clones celery and django once and copies the exact file versions named in section 11 into tests/fixtures/, together with each project's licence file. Run it once and commit the fixtures.
Tests in tests/git/: the Celery timeline (exact output from section 8), the Django flip, and every synthetic scenario in section 11, plus rows 43, 47, 49, 54, 60-67, 68 (blame part), 89, 90, 107.
Done when: all of those pass. Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 8:'); never one commit for the whole step.
```

## Step 9 · Review [reviewer, fresh session on main]

Repeat after any large merge.

```
Role: reviewer. Read SPEC.md and CLAUDE.md, then the code in src/.
List, with file and line: (1) any place the code disagrees with SPEC.md; (2) any input that could give a wrong SAME; (3) any path that could print a raw traceback or hang; (4) unclear names or functions longer than about 40 lines. Do not edit files. Do not suggest new features.
```

## Step 10 · Evidence [builder]

```
Role: builder. Read SPEC.md and CLAUDE.md.
1. Write scripts/acceptance.sh: clone the repo into a temp folder, create a fresh venv, pip install -e ".[dev]", run python -m pytest, run one real check, diff and blame (blame on the Celery fixture repo built by a helper). It stops at the first failure with a non-zero exit, and on success prints exactly `ACCEPTANCE PASSED in <seconds> s` (plus the blame time on its own line), which is the number the README quotes.
2. Write scripts/real_world.py: given local clones of repos, run flipline diff over the last N commits touching .py files and print counts of SAME, DIFFERENT, MAYBE, UNKNOWN, UNSUPPORTED. Do not commit the clones.
Done when: both scripts run end to end. Commit after each working piece, as described in CLAUDE.md under Commit rhythm (messages start with 'step 10:'); never one commit for the whole step.
```

## Step 11 · README [docs]

```
Role: docs. Read SPEC.md, CLAUDE.md, NOTES.md, and the test names in tests/.
Write README.md with these sections in order:
1. Discipline: Precision. One-line pitch: "git blame shows who changed a line. Flipline shows which commit changed the answer."
2. The Celery story (5 lines) and the real blame output.
3. Install (one command) and run tests (one command), written exactly.
4. The three commands with real output (run them; paste real output).
5. How it works: the value model and why one value per piece is enough (short). Main decisions: why its own evaluator instead of an SMT solver (no install for users, exact Python behaviour for NaN, type errors and short-circuiting, which solver encodings would have to reimplement, and witnesses that replay in plain Python); why first-parent history; why UNKNOWN instead of guessing.
6. Guarantees / Assumptions / Tested / Not handled. Every guarantee names the test that proves it. Not handled = SPEC.md section 13.
7. Numbers: test count, slow fuzz result with the exact command and date, real-world counts from scripts/real_world.py with date, acceptance time.
8. Using it in CI: a short GitHub Actions example that runs `flipline diff origin/main..HEAD` on pull requests and fails on exit 1. Only state what the exit-code tests prove.
9. How AI tools were used: separate Claude Code sessions for builder, test writer, oracle and reviewer; tests written without access to src/; the human reviewed and merged every change.
10. Demo video link (placeholder for the human) and team members.
Never state a number you did not just measure.
Done when: every command in the README works when copied from a fresh clone.
```

## Before submitting (human)

- [ ] Repository public, opens in a private browser window, stays public until 8 Jan
- [ ] README names the discipline and the commands
- [ ] `scripts/acceptance.sh` passes from a fresh clone
- [ ] One command runs all tests
- [ ] No passwords, keys or tokens in the repo or its history
- [ ] Demo video or live link added
- [ ] Every team member registered; submission lists each with their registered email
- [ ] You can explain every file in `src/`
