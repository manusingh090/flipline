# Flipline

**Discipline: Precision** (Code Olympics Winter Championship 2026)

[![CI](https://github.com/manusingh090/flipline/actions/workflows/ci.yml/badge.svg)](https://github.com/manusingh090/flipline/actions/workflows/ci.yml) Test coverage: 98% of lines and branches.

`git blame` shows who changed a line. Flipline shows which commit changed the answer.

Flipline reads the `if`, `elif` and `while` conditions of Python code. It checks whether two versions of a condition agree for every value in its model of Python values, and if not, gives an input where they differ that you can run in plain Python.

- **Try it in your browser, nothing to install:** <https://manusingh090.github.io/flipline/>
<!-- The link works once GitHub Pages is on: Settings > Pages > Deploy from a branch > main, /docs. -->
- **Demo video:** _link to be added_

[Tour](#five-minute-tour) · [Real commits](#on-4000-real-commits) · [Commands](#the-three-commands) · [How it works](#how-it-works) · [Compared with other tools](#compared-with-other-tools) · [Guarantees](#guarantees-and-the-tests-behind-them) · [Not handled](#not-handled) · [Numbers](#numbers) · [AI use](#how-ai-tools-were-used) · [Licence](#licence)

## The Celery story

In September 2016, a Celery commit rewrote one `if` in `celery/app/amqp.py`. Because `and` binds tighter than `or`, messages sent with `exchange=""` to a fanout exchange now took the wrong branch. Ten months later another commit added the missing brackets, to "restore behavior so Broadcast queues work". Today `git blame` on that line names only the commit that repaired it. Flipline finds both.

You can try this in a few seconds, without a network or a clone of Celery. This repository contains the four real versions of the file, and a script turns them into a small Git repository with the original dates:

```
$ python3 scripts/celery_history.py ../celery-demo
$ flipline blame celery/app/amqp.py:524 --repo ../celery-demo --case 'exchange="", routing_key="xyz", exchange_type="fanout"'
2017-07-18  40b83dd0d  False   <- answer flipped
2016-09-07  1412c5796  True    <- answer flipped
2015-12-14  54183c59e  False
2015-11-27  35be6a4d4  False   introduced
```

The commit names differ from Celery's own because the small repository holds only this file.

<details>
<summary>The same in a full clone of Celery (optional)</summary>

```
$ git clone https://github.com/celery/celery
$ flipline blame celery/app/amqp.py:587 --repo celery --rev 0e500e09c --case 'exchange="", routing_key="xyz", exchange_type="fanout"'
2017-12-14  3af6a635c  False   <- answer flipped
2016-09-07  791a39d87  True    <- answer flipped
2015-12-14  6946fb74b  False
2015-11-27  37afd26c3  False   introduced
```

The repair, `767e6b994`, reached the main line through the merge `3af6a635c`, so that is where the answer flipped back.

</details>

## Five-minute tour

1. Install and run the tests. Flipline needs Python 3.11 or newer and `git`, and nothing else at runtime. From a clone of this repository:

```
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[test]"
python3 -m pytest
```

`.[test]` installs only `pytest` and `hypothesis`; `.[dev]` adds the linters and `coverage` that CI uses.

2. Check one pair, and let plain Python confirm the answer: `flipline check "x is not None and x.flag" "x.flag and x is not None" --verify`. The output is under [`check`](#check-do-two-conditions-always-agree).
3. Run `diff` on the small Celery repository from the story: `flipline diff HEAD --repo ../celery-demo --verify`. The output is under [`diff`](#diff-what-did-a-commit-change).
4. `blame` is the command in the story above.
5. Throw bad input at it: `python3 -m pytest tests/test_hostile.py -v` runs 63 tests with hostile input and broken repositories.

**On Windows**, use `python` instead of `python3`, and `.venv\Scripts\activate` to activate. The examples in this README and `scripts/acceptance.sh` are written for a POSIX shell, so run them in Git Bash or WSL. The printed `replay` command is quoted for a POSIX shell too; on Windows, `--verify` runs the same check without copying anything. In PowerShell, `check`, `diff`, `blame`, `--verify` and `--emit-test` work as shown, except that Windows PowerShell 5.1 drops double quotes inside an argument: write the texts in `--case` with single quotes, as in `--case "exchange='', routing_key='xyz', exchange_type='fanout'"`.

## A second real bug: Django

In June 2022, Django's `bulk_update()` checked its `batch_size` with `batch_size is not None and batch_size < 0`, under the message "Batch size must be a positive integer". So `0` got through. Commit `4996eaa7b5` changed `<` to `<=`:

```
$ flipline check 'batch_size is not None and batch_size < 0' 'batch_size is not None and batch_size <= 0'
DIFFERENT (boundary)
  batch_size=False
  old: False
  new: True
  replay: python3 -c 'import types; N = types.SimpleNamespace
def r(f):
  try: return bool(f())
  except Exception as e: return f"ERROR({type(e).__name__})"
batch_size = False
print(r(lambda: (batch_size is not None and batch_size < 0)))
print(r(lambda: (batch_size is not None and batch_size <= 0)))'
```

To Python `False` is `0`, and it is simpler than `0`, so Flipline shows it. Both versions of the file are in `tests/fixtures/django`.

## On 4,000 real commits

Flipline ran `diff` on the last 500 commits of eight projects (Django, Celery, pytest, Flask, Black, httpx, Requests and Scrapy) and compared the 832 conditions that changed. What that shows:

- **A quarter can be decided completely.** 24.8% have no unknown part, so the answer is `SAME`, `DIFFERENT` or, for a few, over budget.
- **Most others need a guess, and Flipline won't make it.** They contain calls such as `is_valid(x)` or comparisons such as `a < b`, so Flipline answers `MAYBE` and prints what it assumed: 69% of all the answers.
- **Every difference is real.** 203 answers were `DIFFERENT`, and plain Python confirmed all 203 with `--verify`.
- **Little is refused.** Only 5.9% were `UNSUPPORTED`, mostly generator expressions and `:=`.

So `check` and `blame` are the precise tools, and `diff` is a list of what to look at. The tables and the command are under [Numbers](#numbers).

## What the answers promise

`DIFFERENT` always comes with a real input, and the replay shows the difference in plain Python. `SAME` means "the same for every value in Flipline's model": numbers on both sides of every literal, `NaN` and infinities, text, `None`, `True` and `False`, objects and dicts with and without each attribute or key, objects that count as false, and values of the wrong type. It is not a proof for every Python object. Custom `==`, unknown calls that raise, and the other cases under [Not handled](#not-handled) can make it wrong, and an answer that relies on an assumption prints it.

## The three commands

The examples use a POSIX shell. Every command also takes `--json`.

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

**You don't have to trust Flipline for this.** The `replay` command runs both conditions in plain Python, without Flipline. `--verify` does that for you, in a separate Python process that can't load Flipline or your project, and exits with 70 if the answers are not the ones shown. `--emit-test PATH` writes the same input as a pytest file, which needs only `pytest`:

```
$ flipline check "x is not None and x.flag" "x.flag and x is not None" --verify --emit-test test_guard.py
DIFFERENT (crash)
  ...
  verified: OK, Python gives False and ERROR(AttributeError)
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

Two spellings of the same condition:

```
$ flipline check "not (a or b)" "not a and not b"
SAME
  checked 4 cases
```

### `diff`: what did a commit change?

The last commit of the small Celery repository from above. It also adds and removes other conditions, which `diff` lists too; this is the one from the story:

```
$ flipline diff HEAD --repo ../celery-demo --verify
...
celery/app/amqp.py:524  AMQP._create_task_sender.send_task_message
  old: not exchange or (not routing_key and exchange_type == 'direct')
  new: (not exchange or not routing_key) and exchange_type == 'direct'
  DIFFERENT (boundary)
    exchange=False, routing_key=False, exchange_type=False
    old: True
    new: False
    verified: OK, Python gives True and False
...
```

Flipline shows the simplest input it finds, and to Python `False` is simpler than a text. `flipline diff main..my-branch` compares two revisions.

### `blame`: when did the answer change for this input?

See [the Celery story](#the-celery-story) above. `--case` gives the input, and `--rev` the revision that the line number refers to.

### Answers and exit codes

| Answer | Meaning | Exit code |
|---|---|---|
| `SAME` | every case agrees | 0 |
| `DIFFERENT` | a shown input gives different answers | 1 |
| `MAYBE` | they differ if a part that Flipline cannot evaluate gives the answers shown | 2 |
| `UNKNOWN` | Flipline cannot decide, and says why | 3 |
| `UNSUPPORTED` | the condition uses syntax Flipline does not handle, and it says which | 4 |

`diff` exits with the first of 1, 2, 3 and 4 that applies to any condition. It also exits with 3 for a skipped file (one that does not parse or is over 5 MB) and for conditions it cannot pair with certainty (`UNKNOWN: ambiguous condition match` or `duplicate conditions`). `blame` exits with 1 if the answer ever flipped. Errors use 64 (bad input), 66 (Git) and 70 (a bug in Flipline).

## How it works

What is new here, in three points:

- **One value per piece of the number line.** A few values stand for every number, text and missing attribute, so the check is complete for the model and fast.
- **Answers that say what they assume.** Besides `SAME` and `DIFFERENT` there are `MAYBE`, `UNKNOWN` and `UNSUPPORTED`, and `only if` notes say which inputs a difference needs.
- **Inputs that plain Python confirms.** Every `DIFFERENT` comes with an input that runs without Flipline (`--verify`, `--emit-test`).

**One value per piece is enough.** In `age > 18`, every number above 18 gives the same answer. The literals in both conditions cut the number line into a few such pieces, so one value from each piece stands for all of them. Flipline does the same for text, lengths, `None`, missing attributes and keys, and values of the wrong type. It then evaluates both conditions on every combination of these values. If the number of combinations goes over a budget, Flipline still tries the 20,000 simplest ones: a difference found there is shown as usual, and otherwise the answer is `UNKNOWN`, never `SAME`. A part made only of literals, such as `0`, `1 < 2` or `[] in {1}`, gets the answer Python gives it, including the error.

**Its own evaluator instead of an SMT solver.** Users have nothing extra to install. A solver encoding would have to reimplement Python's behaviour for `NaN`, type errors and short-circuiting. Flipline's inputs are ordinary Python values, so they can be replayed in plain Python.

**First-parent history.** `blame` follows the main line, so it shows when an answer changed for the people using that branch, even if the commit was written earlier on another one.

**`UNKNOWN` instead of a guess.** If two old conditions could both be the one you asked about, Flipline stops and says so.

Every further decision is in [docs/NOTES.md](docs/NOTES.md), and the full rules are in [SPEC.md](SPEC.md).

## How it is built

`check` goes through `parse → values → enumerate → evaluate → witness → compare → report`:

- `parse.py` reads a condition with `ast`, refuses what it does not support, and collects each reference, how it is used, and the parts it cannot model.
- `values/` gives each reference its candidate values: numbers around every literal, text, `None`, objects and dicts with and without each child, values of the wrong type.
- `enumerate.py` walks every combination of candidates, simplest first.
- `evaluate.py` runs a condition on one combination with Python's own operators, and turns an exception into `ERROR(<type>)`.
- `witness.py` chooses the inputs to show, labels them and writes the replay.
- `compare.py` puts these together into a verdict with its assumptions and notes, and `report.py` prints it as text or JSON.

`diff` and `blame` add `history → match → diff / blame`: `history.py` reads commits and files through `git` alone, with a time limit; `match.py` finds the conditions in each version of a file and pairs them, first by text and then by similarity; `diff.py` runs `check` on each changed pair, and `blame.py` walks back along the first-parent line and evaluates the condition for the `--case` given.

## Compared with other tools

Flipline evaluates with Python's own operators, gives an input as a `python3 -c` command or a pytest file, and needs only Python 3.11+ and `git`. Other ways to catch a changed condition:

| | Python's own `NaN`, `None` and short-circuit behaviour | An input you can replay | What must be installed |
|---|---|---|---|
| An SMT solver such as z3 | only as far as you encode it (below) | a model in the solver's terms, to translate back into Python | the `z3-solver` package, and an encoding of each condition |
| Mutation testing | yes, it runs your real code, but only on the inputs your tests already use | no new input: it reports changes that no test noticed | the tool, and tests that reach the condition |
| Code review | as far as the reviewer remembers them | no | nothing |

Tried with `z3-solver` 5.5.0, using [docs/z3_comparison.py](docs/z3_comparison.py), which says how to install z3 (it is not a dependency of Flipline or its tests):

| Pair | z3, the usual encoding | Flipline |
|---|---|---|
| `not (age < 18 or banned)` against `age >= 18 and not banned` | `age` as a real number: equal | `DIFFERENT`, `age=NaN` |
| `x is not None and x.flag` against `x.flag and x is not None` | the parts as booleans: equal | `DIFFERENT`, `AttributeError` for `x=None` |

To be fair: with a 64-bit float encoding (`Float64`), z3 does find `age = NaN`. The point is that someone must first write Python's rules into the encoding. The installed `z3` package takes 22 MB; Flipline's source is 144 KB with no dependencies.

A solver can do what Flipline cannot: it can prove that two conditions agree for every value of the types it models, and it handles arithmetic and comparisons between two variables, which Flipline treats as fixed yes/no answers.

## Guarantees and the tests behind them

| Guarantee | Test |
|---|---|
| `DIFFERENT` comes with an input that gives different answers in real Python | `test_verdicts_hold_in_real_python`, `test_case_55_replay` |
| `--verify` accepts a correct input and refuses a wrong one, and never runs your code | `test_verify_confirms_every_kind_of_witness`, `test_verify_refuses_a_wrong_witness`, `test_verify_loads_nothing_from_the_current_folder`, `test_verify_never_runs_a_call_of_the_condition` |
| `SAME` holds in plain Python for every combination of tricky values: `NaN`, `-0.0`, infinities, `None`, `True`, `""`, `[]`, `{}`, `()`, objects that count as false | `test_same_holds_on_every_tricky_value`, which does not import Flipline's value model, and `test_the_values_find_known_differences` |
| Every example in this README prints what is shown | `scripts/check_readme.py`, run by `scripts/acceptance.sh` |
| The test written by `--emit-test` passes without Flipline | `test_emitted_test_passes_without_flipline` |
| The playground runs the same source as the command line | `test_the_bundle_holds_every_source_file_as_it_is_now` |
| Labels, the order of the inputs shown and the `only if` notes follow `SPEC.md` | `test_verdicts_hold_in_real_python`, `test_reported_outcomes_are_pythons_own` |
| The evaluator gives the same answers and errors as Python's `eval` | `test_model_mode_agrees_with_eval`, `test_concrete_mode_agrees_with_eval` |
| The analysed project is never imported or run | `test_the_analysed_project_is_never_run`, `test_no_source_file_can_run_text_as_code` |
| A `git` program inside the analysed project is never run | `test_a_git_program_in_the_analysed_folder_never_runs` |
| Nothing but the standard library is needed at runtime | `test_runtime_has_no_dependencies` |
| The same question always gives the same output | `test_check_is_repeatable`, `test_diff_and_blame_are_repeatable` |
| Bad input gives an error message, not a traceback | every test in `tests/test_hostile.py`, `test_random_text_never_crashes` |
| Exit codes are as listed above | `test_case_68_exit_codes`, `test_check_exit_code`, `test_diff_exit_code` |

**Tested, not proven:** `SAME` means that every case in the value model agreed. That the model misses nothing is tested with random conditions and random values (`test_verdicts_hold_in_real_python`, `test_no_value_is_missed_by_the_candidates`). In plain words, `test_candidates_cover_every_behaviour` checks this: for a random condition, every random value that is not in Flipline's list must give the same result as some value in the list. The known exceptions are listed under "Not handled".

**Assumptions:** an unknown call such as `is_valid(x)` is assumed to return the same answer every time and not to raise. A comparison written both ways in one pair, such as `a < b` and `b > a`, is assumed to give the same answer both ways. Every answer that relies on this prints it.

## Edge cases covered

Realistic conditions with several variables, such as an access guard that loses its brackets or a retry limit that is off by one, are in `tests/test_real_bugs.py`. Each row below names the tests that check it. Rows called `test_case_<n>` are row `n` of the edge-case matrix in [SPEC.md](SPEC.md), section 10.

| Group | Example | Tests |
|---|---|---|
| NaN and negation | `x < 5` against `not x >= 5` differ only for `NaN`; `x == x` is false for `NaN` | `test_case_2_only_nan`, `test_case_5_negated_comparison`, `test_case_6_self_equality`, `test_case_71_every_witness_is_nan`, `test_case_104_nan_note_with_one_witness`, `test_only_nan_separates_a_negated_comparison` |
| Literals | `0` against `False` and `x and 0` against `False` are `SAME` with no assumption; `1 < "a"` and `[] in {1}` raise `TypeError` | `test_case_116_constant`, `test_case_117_constant_operand`, `test_case_118_comparison_of_constants`, `test_case_119_constant_comparison_raises`, `test_literal_operands_are_pythons_own` |
| Neighbouring floats | nothing lies between `1.0` and `1.0000000000000002`, so `x > 1.0` and `x >= 1.0000000000000002` are `SAME` | `test_case_44_neighbouring_floats`, `test_nothing_lies_between_neighbouring_floats`, `test_case_34_huge_float`, `test_case_35_infinity` |
| Ints past 2^53 | `x > 9007199254740993` against `x >= 9007199254740994` is `SAME`; an int above every float is still exact | `test_case_45_ints_past_2_to_53`, `test_big_ints_are_exact`, `test_case_113_int_past_every_float` |
| Short-circuit crashes: `AttributeError` | a `None` guard moved after `x.flag`, or a `None` inside a path | `test_case_11_guard_after_use`, `test_case_96_none_inside_path` |
| Short-circuit crashes: `KeyError` | `data["a"] and data["b"]` against the reverse order | `test_case_40_missing_key` |
| Short-circuit crashes: `TypeError` | `0 < x < 1` with text, `x < 5 or x is None` with `None`, `len(x)` of `False` or `True` | `test_case_4_text_before_fraction`, `test_case_87_none_check_after_use`, `test_case_78_length_of_bool`, `test_case_93_truthy_without_length` |
| Unhashable values in sets | `x in {1, 2}` raises `TypeError` for `[]`, `x in (1, 2)` does not | `test_case_41_unhashable_in_set`, `test_case_52_not_in_set`, `test_case_105_length_and_set`, `test_case_111_set_and_key` |
| Objects that count as false | `x.a and x` against `x.a` differs for an object with `a=True` that is false; `len(s)` raises for a false object without a length | `test_case_114_object_that_counts_as_false`, `test_case_121_false_object_without_length`, `test_an_object_used_alone_also_counts_as_false`, `test_replay_defines_the_false_class_when_used` |
| Numbers and text with attributes | `x > 0 and x.real == 5` is `UNSUPPORTED`, since no stand-in object is also a number | `test_case_115_number_or_text_with_steps`, `test_numbers_compared_with_keyed_values_are_unsupported` |
| Nested paths | `self.user.age`, `self.user["x"]`, objects and dicts with each child missing in turn | `test_case_32_attribute_path`, `test_case_92_attribute_then_key`, `test_case_36_two_attributes`, `test_case_83_int_key`, `test_case_98_attribute_and_key`, `test_five_children_give_all_present_and_each_one_missing` |
| Hostile input | a million characters, `not` 5,000 times, null bytes, random text, too many cases, a length of 10^10 | `test_case_50_huge_condition`, `test_case_22_deep_nesting`, `test_case_23_bad_input`, `test_case_20_over_budget`, `test_case_33_length_too_large`, `test_hostile_condition_never_crashes`, `test_random_text_never_crashes` |
| Shallow clones | `blame` says the history is cut short; `diff` asks for `git fetch --unshallow` | `test_case_47_shallow_clone`, `test_case_85_diff_in_shallow_clone`, `test_shallow_clone` |
| Merge commits | a flip made on a merged branch shows at the merge, on the first-parent line | `test_case_64_merge_commit`, `test_a_flip_on_a_merged_branch_shows_at_the_merge`, `test_file_history_follows_renames_and_first_parents` |
| Renamed files | `blame` goes on before the rename; `diff` compares the old path with the new one | `test_case_66_file_rename`, `test_case_76_renamed_file`, `test_a_multi_line_condition_and_a_renamed_file` |
| Odd file names and encodings | names with escape codes, newlines, `*` or `[1]`; Latin-1 with a coding cookie; invalid UTF-8 | `test_file_names_that_are_not_plain_text`, `test_a_path_is_never_a_pattern`, `test_case_86_source_encodings`, `test_encodings` |
| A `git` program planted in the project | a `git` program in the analysed folder is never started; a slow `git` is stopped after the timeout | `test_a_git_program_in_the_analysed_folder_never_runs`, `test_case_67_git_timeout`, `test_the_analysed_project_is_never_run` |

### When Flipline refuses to guess

| Input | Answer | Test |
|---|---|---|
| Not a condition: empty, `a and`, `if x:`, `a = 1`, null bytes | error with line and column, exit code 64 | `test_not_a_condition` |
| `:=`, `await`, `yield`, `lambda`, comprehensions | `UNSUPPORTED`, names the part and its place | `test_unsupported_syntax_is_named` |
| 500 nested brackets, 20,000 `or`s, a number of 100,000 digits | `UNSUPPORTED`, at once | `test_too_big_is_refused` |
| A condition of 200,000 characters, or a `match` statement, in a file given to `diff` | `UNSUPPORTED: input too long` for that condition; the `if`s inside `match` cases are compared | `test_huge_condition_in_a_file`, `test_match_statement_in_a_file` |
| A changed file that does not parse, or is over 5 MB | listed as skipped, exit code 3 | `test_diff_skipped_file_alone_exits_3` |
| 35 independent variables (34 billion cases) | `UNKNOWN: over budget`, in under a second | `test_too_many_cases_is_unknown_at_once` |
| `v0 or v1 or ... or v19` against `v0` (a million cases) | `DIFFERENT`, found among the 20,000 simplest cases | `test_case_120_short_search_over_budget`, `test_over_budget_the_simplest_cases_are_still_tried` |
| `len(x) > 10000000000` | `UNKNOWN`, such a value can't be built | `test_a_length_no_computer_can_build` |
| `f(x)` against `g(x)`, or `eval(x)` against `x` | `MAYBE`, the call is never run | `test_an_unknown_part_gives_maybe` |
| `is_valid(x) and y` against `y and is_valid(x)` | `SAME`, and prints that it assumes a fixed answer of `is_valid(x)` | `test_same_with_a_call_always_prints_its_assumption` |
| Two old conditions that could both be the changed one | `UNKNOWN: ambiguous condition match` | `test_diff_ambiguous_match_exit_code` |
| A file that is not Python, next to one that is | the first is listed as skipped, the second is compared | `test_files_that_are_not_python_text` |
| A missing folder, no repository, no commits, an unknown revision | one error line, exit code 66 | `test_places_that_are_no_repository`, `test_a_repository_without_commits`, `test_bad_revisions_and_places` |

## Not handled

- Whether code ever reaches a condition (earlier `elif`s, reassigned variables). Test: `test_not_handled_reachability_is_not_checked`.
- Comparing two variables, arithmetic, text ordering, substring `in` and similar parts in `check` and `diff`. They are treated as fixed yes/no answers, so the result is `SAME` with that assumption printed, or `MAYBE`. `blame` evaluates them for real. Tests: `test_case_17_mirrored_opaque_part`, `test_case_18_arithmetic_is_opaque`, `test_case_28_text_ordering_is_opaque`, `test_case_30_substring_is_opaque`, `test_case_107_opaque_parts_are_evaluated`.
- Custom objects with their own `==`, and values outside the value model. Test: `test_not_handled_custom_equality_can_make_same_wrong`.
- A value compared with a number or text that also has attributes or keys in the same pair (`x > 0 and x.real == 5`) is `UNSUPPORTED`, because no value in the model is both. Test: `test_case_115_number_or_text_with_steps`.
- Unknown calls that raise, have side effects, or return different answers on repeated calls. Test: `test_not_handled_unknown_calls_that_raise_or_change_their_answer`.
- Conditions moved between functions, or between files beyond what `git log --follow` tracks. Tests: `test_case_49_moved_condition`, `test_not_handled_condition_moved_to_another_file`.
- List and tuple indexing (`IndexError`). Integer subscripts are modelled as dict keys. Test: `test_not_handled_list_indexing_is_a_dict_key`.
- Unknown calls in `blame` need their answer in `--case`. Without it the walk stops with `UNKNOWN`. Test: `test_case_89_call_answer`.
- Unknown calls compared with numbers are tried with fractions too, so they usually give `MAYBE`. Test: `test_case_81_call_compared_with_ints`.
- `len()` together with a key or attribute of the same reference is `UNSUPPORTED`. Tests: `test_case_101_length_and_key`, `test_case_110_length_and_attribute`.
- `b if a else c`, `x > float("nan")`, and membership in a dict, an empty collection, a text or a list of lists (`x in {"a": 1}`, `x in {}`, `x in set()`, `x in ""`, `x in [[]]`), and `x == []`: each is treated as one fixed yes/no answer, so the result is `SAME` with that assumption printed, or `MAYBE`. Test: `test_not_handled_parts_treated_as_a_fixed_answer`.

The real output of each, cut with `...`:

```
$ flipline check 'len(d) > 0 and d["a"]' 'd["a"]'
UNSUPPORTED: d used both with len() and with a key: d["a"] at line 1, column 16
$ flipline check 'a if c else b' 'a'
MAYBE (boundary)
...
  assumes a if c else b gives a fixed yes/no without error
$ flipline check 'x > float("nan")' 'False'
MAYBE (boundary)
...
  assumes x > float('nan') gives a fixed yes/no without error
$ flipline check 'x in {"a": 1}' 'x == "a"'
MAYBE (membership)
...
  assumes x in {'a': 1} gives a fixed yes/no without error
$ flipline check 'x in {}' 'False'
MAYBE (membership)
...
  assumes x in {} gives a fixed yes/no without error
$ flipline check 'x in set()' 'False'
MAYBE (membership)
...
  assumes x in set() gives a fixed yes/no without error
$ flipline check 'x in ""' 'False'
MAYBE (membership)
...
  assumes x in '' gives a fixed yes/no without error
$ flipline check 'x in [[]]' 'False'
MAYBE (membership)
...
  assumes x in [[]] gives a fixed yes/no without error
$ flipline check 'x == []' 'False'
MAYBE (boundary)
...
  assumes x == [] gives a fixed yes/no without error
```

`x in {}` is not simply `False`: `[] in {}` raises `TypeError`, because a list can't be hashed. Treating it as a fixed answer keeps Flipline from giving a wrong `SAME`.

## Testing it yourself

| Command | What it does | Time |
|---|---|---|
| `python3 -m pytest` | all 1,592 tests except the slow fuzz run | 80 to 131 s in CI, on Python 3.11, 3.12, 3.13 and 3.14 |
| `python3 -m pytest tests/test_hostile.py -v` | 63 tests with hostile input and broken repositories | 4.4 s in CI, together with the 43 `--verify` and realistic tests |
| `coverage run -m pytest && coverage report` | after `pip install -e ".[dev]"`: the same tests, counting the lines and branches of `src/` they reach | 112 s in CI, where it fails under 95% |
| `python3 -m pytest -m slow` | compares 120,000 random condition pairs with Python's `eval`, including the label, order and notes of the inputs shown | 6 minutes on the laptop with its 20 parts split over 14 processes. In CI, one pair part (7,500 pairs) and one soundness part run on every push, in 70 s, and all 20 parts can be started by hand |
| `python3 scripts/planted_bugs.py` | plants 18 bugs in a copy of the source, one at a time, and checks that the tests notice | 39 s in CI, in a job of its own |
| `python3 scripts/check_readme.py` | runs every `$ flipline` example in this README and compares the output with the one shown | 9 s on the laptop |
| `bash scripts/acceptance.sh --quick` | fresh clone and environment, the hostile-input, `--verify` and realistic tests, the README examples, then each command for real | 14 s in CI |
| `bash scripts/acceptance.sh` | the same with all tests | |

## Numbers

Measured on 19 December 2026 with Python 3.11 on one Windows laptop.

- **Random pairs:** the slow fuzz run found one wrong answer: a `SAME` that missed an object which counts as false and has no length. It is fixed and is row 121 of the matrix. After the fix, all 20 parts passed: 120,000 pairs with no wrong answer.
- **Performance:** a file of 20,000 lines with 10,000 `if`s takes 3 s for `diff` of a commit that changes one of them, and 4 s for `blame` on that line (`test_ten_thousand_conditions_in_one_file`).
- **Coverage:** 98% of the lines and branches in `src/`, measured in CI, which fails under 95%.
- **Planted bugs:** 18 of 18 caught. They include `>=` evaluated as `>`, `NaN` never tried, every object counted as true, a literal treated as unknown, and a missing assumption.
- **Real commits:** `python3 scripts/real_world.py --commits 500 --jobs 12 --verify django celery pytest flask black httpx requests scrapy` ran `flipline diff` on the last 500 commits touching `.py` files of each project, 4,000 in all, without a failure. With `--verify`, plain Python confirmed all 203 `DIFFERENT` answers, and none failed. It needs a clone of each project in the current folder, made with `git clone --no-checkout`. A smaller sample runs with the normal tests and needs no network: `test_diff_of_every_real_commit` runs `diff` on every bundled version of the Celery and Django files, and `test_every_real_condition_agrees_with_itself` checks each of their conditions against itself.

Three real changes, as Flipline reports them:

| Commit | Before | After | Input where they differ |
|---|---|---|---|
| Django `4996eaa7b5` | `batch_size is not None and batch_size < 0` | `batch_size is not None and batch_size <= 0` | `batch_size=False`, which counts as `0` |
| Celery `b32915afe` | `self.host and self.port` | `self.host and self.port and (self.port != 8091)` | `self=N(host=True, port=8091)` |
| pytest `32f60ccfe` | `len(data) != 24` | `len(data) != 16` | `data="aaaaaaaaaaaaaaaa"` (16 letters) |

A difference is not always a bug: these three were intended. Flipline shows what changed, and you decide.

| Changed conditions | `SAME` | `DIFFERENT` | `MAYBE` | `UNKNOWN` | `UNSUPPORTED` |
|---|---|---|---|---|---|
| Django | 0 | 32 | 56 | 0 | 12 |
| Celery | 0 | 12 | 23 | 0 | 1 |
| pytest | 3 | 23 | 67 | 0 | 10 |
| Flask | 0 | 25 | 48 | 0 | 2 |
| Black | 2 | 14 | 193 | 0 | 18 |
| httpx | 0 | 36 | 49 | 0 | 0 |
| Requests | 0 | 30 | 68 | 0 | 1 |
| Scrapy | 0 | 31 | 71 | 0 | 5 |
| **Total** | 5 | 203 | 575 | 0 | 49 |

69% of these answers are `MAYBE`, because real conditions are full of calls that Flipline does not run. By what they contain, the 832 changed conditions split like this:

| Part | Count | Share |
|---|---|---|
| no unknown parts, so the answer is definite or over budget | 206 | 24.8% |
| only unknown calls | 259 | 31.1% |
| other parts treated as a fixed yes/no (`a < b`, `x in "abc"`) | 318 | 38.2% |
| unsupported, mostly generator expressions and `:=` | 49 | 5.9% |

Conditions that were rewritten too much to pair up are not compared: `diff` listed 6,753 as added, 4,075 as removed and 542 as ambiguous or duplicate.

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

Flipline was built with Claude Code. The rules the sessions followed are in [docs/WORKING_RULES.md](docs/WORKING_RULES.md), and the plan in [docs/BUILD_STEPS.md](docs/BUILD_STEPS.md). Separate sessions had separate roles: builders wrote the code, a test writer wrote the matrix and command tests, an oracle session wrote the fuzz tests, and a reviewer read the result.

- The test writer and oracle sessions worked from `SPEC.md` in folders without `src/`. One exception: a two-line fix in `tests/oracle.py` was made by a session that had read the code.
- `--verify`, the playground and their tests, and the hostile-input and realistic tests, were written by one session that had read the code.
- Claude also coordinated the sessions, reviewed their changes and merged them, following the human's instructions. The human approved the changes made to `SPEC.md` during the build.
- Commits tagged `[human]` record the human's own decisions, such as a `SPEC.md` change they approved. Claude drafted the wording of some of them. The other tags name the session role that made the change.

## Team

[manusingh090](https://github.com/manusingh090)

## Licence

Flipline is under the [MIT licence](LICENSE). The files in `tests/fixtures` come from Celery and Django and keep their own licences, which are next to them.
