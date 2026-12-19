# Flipline

**Discipline: Precision** (Code Olympics Winter Championship 2026)

`git blame` shows who changed a line. Flipline shows which commit changed the answer.

Flipline reads the `if`, `elif` and `while` conditions of Python code. It checks whether two versions of a condition agree for every value in its model of Python values, and if not, gives an input where they differ that you can run in plain Python.

**What the answers promise.** `DIFFERENT` always comes with a real input, and the replay shows the difference in plain Python. `SAME` means "the same for every value in Flipline's model": numbers on both sides of every literal, `NaN` and infinities, text, `None`, `True` and `False`, objects and dicts with and without each attribute or key, objects that count as false, and values of the wrong type. It is not a proof for every Python object. Custom `==`, unknown calls that raise, and the other cases under [Not handled](#not-handled) can make it wrong, and an answer that relies on an assumption prints it.

## The Celery story

In September 2016, a Celery commit rewrote one `if` in `celery/app/amqp.py`. Because `and` binds tighter than `or`, messages sent with `exchange=""` to a fanout exchange now took the wrong branch. Ten months later another commit added the missing brackets, to "restore behavior so Broadcast queues work". Today `git blame` on that line names only the commit that repaired it. Flipline finds both:

```
$ git clone https://github.com/celery/celery
$ flipline blame celery/app/amqp.py:587 --repo celery --rev 0e500e09c --case 'exchange="", routing_key="xyz", exchange_type="fanout"'
2017-12-14  3af6a635c  False   <- answer flipped
2016-09-07  791a39d87  True    <- answer flipped
2015-12-14  6946fb74b  False
2015-11-27  37afd26c3  False   introduced
```

The repair, `767e6b994`, reached the main line through the merge `3af6a635c`, so that is where the answer flipped back.

## Install and test

Flipline needs Python 3.11 or newer and `git`. It has no other runtime dependencies. From a clone of this repository, preferably in a virtual environment:

```
pip install -e ".[dev]"
```

Run all tests:

```
python -m pytest
```

## Try it without cloning anything else

You don't need Celery or Django to try Flipline. This repository contains the four real versions of the Celery file from the story above. One script turns them into a small Git repository with the original dates, without using the network:

```
$ python scripts/celery_history.py ../celery-demo
$ flipline blame celery/app/amqp.py:524 --repo ../celery-demo --case 'exchange="", routing_key="xyz", exchange_type="fanout"'
2017-07-18  40b83dd0d  False   <- answer flipped
2016-09-07  1412c5796  True    <- answer flipped
2015-12-14  54183c59e  False
2015-11-27  35be6a4d4  False   introduced
```

`flipline diff HEAD --repo ../celery-demo` shows what the last of these commits changed. The commit names differ from Celery's own because this small repository holds only the one file.

## The three commands

The examples use a POSIX shell. Every command also takes `--json`. The `diff` example uses a full clone of Django, and the Celery story a full clone of Celery. Both are optional.

### `check`: do two conditions always agree?

De Morgan's law looks safe here, but `NaN` is neither below 18 nor at least 18:

```
$ flipline check "not (age < 18 or banned)" "age >= 18 and not banned"
DIFFERENT (NaN), only if age is NaN
  age=float("nan"), banned=False
  old: True
  new: False
  replay: python3 -c 'import types; N = types.SimpleNamespace
def r(f):
  try: return bool(f())
  except Exception as e: return f"ERROR({type(e).__name__})"
age = float("nan")
banned = False
print(r(lambda: (not (age < 18 or banned))))
print(r(lambda: (age >= 18 and not banned)))'
```

`only if age is NaN` says that every input where the two differ has a `NaN` age, so for ordinary numbers they agree.

Moving a `None` guard after the attribute it protects turns `False` into a crash:

```
$ flipline check "x is not None and x.flag" "x.flag and x is not None"
DIFFERENT (crash)
  x=None
  old: False
  new: ERROR(AttributeError)
  replay: python3 -c 'import types; N = types.SimpleNamespace
def r(f):
  try: return bool(f())
  except Exception as e: return f"ERROR({type(e).__name__})"
x = None
print(r(lambda: (x is not None and x.flag)))
print(r(lambda: (x.flag and x is not None)))'
```

The `replay` command runs both conditions in plain Python, without Flipline. `--emit-test PATH` writes the same input as a pytest file, which needs only `pytest`:

```
$ flipline check "x is not None and x.flag" "x.flag and x is not None" --emit-test test_guard.py
DIFFERENT (crash)
  ...
wrote 1 test to test_guard.py
$ cat test_guard.py
"""Regression tests written by `flipline check`, one per witness it showed."""

import types

import pytest

N = types.SimpleNamespace


def test_witness_1() -> None:
    x = None
    assert bool((x is not None and x.flag)) is False
    with pytest.raises(AttributeError):
        bool((x.flag and x is not None))
```

```
$ flipline check "not (a or b)" "not a and not b"
SAME
  checked 4 cases
```

### `diff`: what did a commit change?

```
$ flipline diff 4996eaa7b5 --repo django
django/db/models/query.py:848  QuerySet.bulk_update
  old: batch_size is not None and batch_size < 0
  new: batch_size is not None and batch_size <= 0
  DIFFERENT (boundary)
    batch_size=False
    old: False
    new: True
```

(`False` counts as `0` in Python, and Flipline shows the simplest input it finds.) `flipline diff main..my-branch` compares two revisions.

### `blame`: when did the answer change for this input?

See the Celery example above. `--case` gives the input, and `--rev` the revision that the line number refers to.

### Answers and exit codes

| Answer | Meaning | Exit code |
|---|---|---|
| `SAME` | every case agrees | 0 |
| `DIFFERENT` | a shown input gives different answers | 1 |
| `MAYBE` | they differ if a part that Flipline cannot evaluate gives the answers shown | 2 |
| `UNKNOWN` | Flipline cannot decide, and says why | 3 |
| `UNSUPPORTED` | the condition uses syntax Flipline does not handle, and it says which | 4 |

`diff` exits with the first of 1, 2, 3 and 4 that applies to any condition. `blame` exits with 1 if the answer ever flipped. Errors use 64 (bad input), 66 (Git) and 70 (a bug in Flipline).

## How it works

**One value per piece is enough.** In `age > 18`, every number above 18 gives the same answer. The literals in both conditions cut the number line into a few such pieces, so one value from each piece stands for all of them. Flipline does the same for text, lengths, `None`, missing attributes and keys, and values of the wrong type. It then evaluates both conditions on every combination of these values. If the number of combinations goes over a budget, the answer is `UNKNOWN`.

**Its own evaluator instead of an SMT solver.** Users have nothing extra to install. A solver encoding would have to reimplement Python's behaviour for `NaN`, type errors and short-circuiting. Flipline's inputs are ordinary Python values, so they can be replayed in plain Python.

**First-parent history.** `blame` follows the main line, so it shows when an answer changed for the people using that branch, even if the commit was written earlier on another one.

**`UNKNOWN` instead of a guess.** If two old conditions could both be the one you asked about, Flipline stops and says so.

Every further decision is in [docs/NOTES.md](docs/NOTES.md), and the full rules are in [SPEC.md](SPEC.md).

## Guarantees and the tests behind them

| Guarantee | Test |
|---|---|
| `DIFFERENT` comes with an input that gives different answers in real Python | `test_verdicts_hold_in_real_python`, `test_case_55_replay` |
| Labels, the order of the inputs shown and the `only if` notes follow `SPEC.md` | `test_verdicts_hold_in_real_python`, `test_reported_outcomes_are_pythons_own` |
| The evaluator gives the same answers and errors as Python's `eval` | `test_model_mode_agrees_with_eval`, `test_concrete_mode_agrees_with_eval` |
| The analysed project is never imported or run | `test_the_analysed_project_is_never_run`, `test_no_source_file_can_run_text_as_code` |
| A `git` program inside the analysed project is never run | `test_a_git_program_in_the_analysed_folder_never_runs` |
| Nothing but the standard library is needed at runtime | `test_runtime_has_no_dependencies` |
| The same question always gives the same output | `test_check_is_repeatable`, `test_diff_and_blame_are_repeatable` |
| Bad input gives an error message, not a traceback | `test_hostile_condition_never_crashes`, `test_random_text_never_crashes` |
| Exit codes are as listed above | `test_case_68_exit_codes`, `test_check_exit_code`, `test_diff_exit_code` |

**Tested, not proven:** `SAME` means that every case in the value model agreed. That the model misses nothing is tested with random conditions and random values (`test_verdicts_hold_in_real_python`, `test_no_value_is_missed_by_the_candidates`, `test_candidates_cover_every_behaviour`). The known exceptions are listed under "Not handled".

**Assumptions:** an unknown call such as `is_valid(x)` is assumed to return the same answer every time and not to raise. A comparison written both ways in one pair, such as `a < b` and `b > a`, is assumed to give the same answer both ways. Every answer that relies on this prints it.

## Edge cases covered

Each row names the tests that check it. Rows called `test_case_<n>` are row `n` of the edge-case matrix in [SPEC.md](SPEC.md), section 10.

| Group | Example | Tests |
|---|---|---|
| NaN and negation | `x < 5` against `not x >= 5` differ only for `NaN`; `x == x` is false for `NaN` | `test_case_2_only_nan`, `test_case_5_negated_comparison`, `test_case_6_self_equality`, `test_case_71_every_witness_is_nan`, `test_case_104_nan_note_with_one_witness`, `test_only_nan_separates_a_negated_comparison` |
| Neighbouring floats | nothing lies between `1.0` and `1.0000000000000002`, so `x > 1.0` and `x >= 1.0000000000000002` are `SAME` | `test_case_44_neighbouring_floats`, `test_nothing_lies_between_neighbouring_floats`, `test_case_34_huge_float`, `test_case_35_infinity` |
| Ints past 2^53 | `x > 9007199254740993` against `x >= 9007199254740994` is `SAME`; an int above every float is still exact | `test_case_45_ints_past_2_to_53`, `test_big_ints_are_exact`, `test_case_113_int_past_every_float` |
| Short-circuit crashes: `AttributeError` | a `None` guard moved after `x.flag`, or a `None` inside a path | `test_case_11_guard_after_use`, `test_case_96_none_inside_path` |
| Short-circuit crashes: `KeyError` | `data["a"] and data["b"]` against the reverse order | `test_case_40_missing_key` |
| Short-circuit crashes: `TypeError` | `0 < x < 1` with text, `x < 5 or x is None` with `None`, `len(x)` of `False` or `True` | `test_case_4_text_before_fraction`, `test_case_87_none_check_after_use`, `test_case_78_length_of_bool`, `test_case_93_truthy_without_length` |
| Unhashable values in sets | `x in {1, 2}` raises `TypeError` for `[]`, `x in (1, 2)` does not | `test_case_41_unhashable_in_set`, `test_case_52_not_in_set`, `test_case_105_length_and_set`, `test_case_111_set_and_key` |
| Objects that count as false | `x.a and x` against `x.a` differs for an object with `a=True` that is false | `test_case_114_object_that_counts_as_false`, `test_an_object_used_alone_also_counts_as_false`, `test_replay_defines_the_false_class_when_used` |
| Numbers and text with attributes | `x > 0 and x.real == 5` is `UNSUPPORTED`, since no stand-in object is also a number | `test_case_115_number_or_text_with_steps`, `test_numbers_compared_with_keyed_values_are_unsupported` |
| Nested paths | `self.user.age`, `self.user["x"]`, objects and dicts with each child missing in turn | `test_case_32_attribute_path`, `test_case_92_attribute_then_key`, `test_case_36_two_attributes`, `test_case_83_int_key`, `test_case_98_attribute_and_key`, `test_five_children_give_all_present_and_each_one_missing` |
| Hostile input | a million characters, `not` 5,000 times, null bytes, random text, too many cases, a length of 10^10 | `test_case_50_huge_condition`, `test_case_22_deep_nesting`, `test_case_23_bad_input`, `test_case_20_over_budget`, `test_case_33_length_too_large`, `test_hostile_condition_never_crashes`, `test_random_text_never_crashes` |
| Shallow clones | `blame` says the history is cut short; `diff` asks for `git fetch --unshallow` | `test_case_47_shallow_clone`, `test_case_85_diff_in_shallow_clone`, `test_shallow_clone` |
| Merge commits | a flip made on a merged branch shows at the merge, on the first-parent line | `test_case_64_merge_commit`, `test_a_flip_on_a_merged_branch_shows_at_the_merge`, `test_file_history_follows_renames_and_first_parents` |
| Renamed files | `blame` goes on before the rename; `diff` compares the old path with the new one | `test_case_66_file_rename`, `test_case_76_renamed_file`, `test_a_multi_line_condition_and_a_renamed_file` |
| Odd file names and encodings | names with escape codes, newlines, `*` or `[1]`; Latin-1 with a coding cookie; invalid UTF-8 | `test_file_names_that_are_not_plain_text`, `test_a_path_is_never_a_pattern`, `test_case_86_source_encodings`, `test_encodings` |
| A `git` program planted in the project | a `git` program in the analysed folder is never started; a slow `git` is stopped after the timeout | `test_a_git_program_in_the_analysed_folder_never_runs`, `test_case_67_git_timeout`, `test_the_analysed_project_is_never_run` |

## Not handled

- Whether code ever reaches a condition (earlier `elif`s, reassigned variables).
- Comparing two variables, arithmetic, text ordering, substring `in` and similar parts in `check` and `diff`. They are treated as fixed yes/no answers, so the result is `SAME` with that assumption printed, or `MAYBE`. `blame` evaluates them for real.
- Custom objects with their own `==`, and values outside the value model.
- A value compared with a number or text that also has attributes or keys in the same pair (`x > 0 and x.real == 5`) is `UNSUPPORTED`, because no value in the model is both.
- Unknown calls that raise, have side effects, or return different answers on repeated calls.
- Conditions moved between functions, or between files beyond what `git log --follow` tracks.
- List and tuple indexing (`IndexError`). Integer subscripts are modelled as dict keys.
- Unknown calls in `blame` need their answer in `--case`. Without it the walk stops with `UNKNOWN`.
- Unknown calls compared with numbers are tried with fractions too, so they usually give `MAYBE`.

## Numbers

Measured on 19 December 2026 with Python 3.11 on one Windows laptop.

- **Tests:** 1,284 tests pass, on Python 3.11 and 3.14 in CI. `python -m pytest` on its own takes 76 s on Python 3.11 and 78 s on Python 3.14 in CI (from the log of the run on `build`), and 442 s on this laptop.
- **Slow fuzz run:** `python -m pytest -m slow` compares 120,000 random condition pairs with real Python, including the label, order and notes of the inputs shown. It found no wrong answer.
- **Acceptance:** `bash scripts/acceptance.sh` makes a fresh clone and environment, runs all tests and then each command for real: `ACCEPTANCE PASSED in 512 s` on this laptop, with the 1,088 tests there were at the time.
- **Real commits:** `python scripts/real_world.py --commits 500 --jobs 8 django celery pytest flask black httpx requests scrapy` ran `flipline diff` on the last 500 commits touching `.py` files of each project, 4,000 in all, without a failure. It needs a clone of each project in the current folder, made with `git clone --no-checkout`.

| Changed conditions | `SAME` | `DIFFERENT` | `MAYBE` | `UNKNOWN` | `UNSUPPORTED` |
|---|---|---|---|---|---|
| Django | 0 | 32 | 56 | 0 | 12 |
| Celery | 0 | 12 | 23 | 0 | 1 |
| pytest | 3 | 23 | 67 | 0 | 10 |
| Flask | 0 | 25 | 48 | 0 | 2 |
| Black | 2 | 14 | 185 | 8 | 18 |
| httpx | 0 | 36 | 49 | 0 | 0 |
| Requests | 0 | 30 | 68 | 0 | 1 |
| Scrapy | 0 | 31 | 71 | 0 | 5 |
| **Total** | 5 | 203 | 567 | 8 | 49 |

Of these 832 changed conditions, 55.9% are fully modelled, 38.2% contain parts treated as a fixed yes/no, and 5.9% are unsupported, mostly because of generator expressions and `:=`. Conditions that were rewritten too much to pair up are not compared: `diff` listed 6,753 as added, 4,075 as removed and 542 as ambiguous or duplicate.

## Using it in CI

This GitHub Actions workflow fails a pull request if a condition gives a different answer for some input:

```yaml
name: conditions
on: pull_request
jobs:
  flipline:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v7
        with:
          python-version: "3.14"
      - run: pip install git+https://github.com/manusingh090/flipline
      - run: |
          code=0
          flipline diff "origin/${{ github.base_ref }}..HEAD" || code=$?
          # 2, 3 and 4 mean "cannot tell"; 64 and above are errors.
          [ "$code" -ne 1 ] && [ "$code" -lt 64 ]
```

## How AI tools were used

Flipline was built with Claude Code. Separate sessions had separate roles: builders wrote the code, a test writer wrote the matrix and command tests, an oracle session wrote the fuzz tests, and a reviewer read the result.

- The test writer and oracle sessions worked from `SPEC.md` in folders without `src/`. One exception: a two-line fix in `tests/oracle.py` was made by a session that had read the code.
- Claude also coordinated the sessions, reviewed their changes and merged them, following the human's instructions. The human approved the changes made to `SPEC.md` during the build.

## Demo and team

- Demo video: _link to be added_
- Team: [manusingh090](https://github.com/manusingh090)
