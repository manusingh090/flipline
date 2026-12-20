# Flipline

**Discipline: Precision** (Code Olympics Winter Championship 2026)

[![CI](https://github.com/manusingh090/flipline/actions/workflows/ci.yml/badge.svg)](https://github.com/manusingh090/flipline/actions/workflows/ci.yml) Test coverage: 98% of lines and branches ([how it is measured](#numbers)).

Flipline checks whether two versions of a Python `if`, `elif` or `while` condition agree for every value in its model of Python values; where they don't, it gives an input you can run in plain Python, and it finds the commit where the answer for an input changed.

**Try it in your browser, nothing to install:** <https://manusingh090.github.io/flipline/>, with a second tab that walks the real Celery and Django versions back to the commit that changed the answer.

The `if` that a Celery commit rewrote in 2016 ([the story](#the-celery-story)):

```
$ flipline check "not exchange or (not routing_key and exchange_type == 'direct')" "(not exchange or not routing_key) and exchange_type == 'direct'" --verify
DIFFERENT (boundary)
  exchange=False, routing_key=False, exchange_type=False
  old: True
  new: False
...
  verified: OK, Python gives True and False
```

**Test command,** from a clean checkout: `python3 scripts/test.py` (`python` on Windows). It runs 2,481 tests: 9 minutes on a Windows laptop from a fresh clone, 2 to 3 minutes in CI ([more](#five-minute-tour)).

![The playground in a browser: the Celery condition gives DIFFERENT for exchange=False, routing_key=False, exchange_type=False with the replay checked; the NaN example gives DIFFERENT for age=float("nan"); the timeline tab shows the Celery condition in four commits, flipping in September 2016 and back in July 2017](docs/images/demo.gif)

*The [playground](https://manusingh090.github.io/flipline/), recorded in headless Chrome: two `check` examples, then the commits where the Celery answer flipped.*

[Tour](#five-minute-tour) · [Real commits](#on-4000-real-commits) · [Commands](#the-three-commands) · [How it works](#how-it-works) · [Compared with other tools](#compared-with-other-tools) · [Guarantees](#guarantees) · [Not handled](#not-handled) · [Numbers](#numbers) · [AI use](#how-ai-tools-were-used) · [Licence](#licence) · [Tests and measurements](docs/TESTS.md)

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

## A second real bug: Django

In June 2022, Django's `bulk_update()` checked `batch_size is not None and batch_size < 0`, under the message "Batch size must be a positive integer". So `0` got through, until commit `4996eaa7b5` changed `<` to `<=`:

```
$ flipline check 'batch_size is not None and batch_size < 0' 'batch_size is not None and batch_size <= 0'
DIFFERENT (boundary)
  batch_size=False
  old: False
  new: True
...
```

To Python `False` is `0`, and it is simpler than `0`, so Flipline shows it. Both versions of the file are in `tests/fixtures/django`.

## Five-minute tour

1. Install and run the tests. Flipline needs Python 3.11 or newer and `git`, and nothing else at runtime.

Test command, from a clean checkout: `python3 scripts/test.py`, as above. It makes `.venv` if it is missing, installs `.[test]` into it, runs pytest with your arguments and ends with its exit code. The long random runs are left out because they are slow: `--all` runs all 2,502 tests, and its 21 random parts add about 52 minutes on the laptop (their times added up). By hand:

```
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[test]"
python3 -m pytest
```

`.[test]` installs only `pytest` and `hypothesis`; `.[dev]` adds the linters and `coverage` that CI uses. `python3 scripts/check_all.py` runs the tests and every other check (linters, README examples, the playground bundle, planted bugs) and prints one line for each.

2. Check one pair, and let plain Python confirm the answer: `flipline check "x is not None and x.flag" "x.flag and x is not None" --verify`. The output is under [`check`](#check-do-two-conditions-always-agree).
3. Run `diff` on the small Celery repository from the story: `flipline diff HEAD --repo ../celery-demo --verify`. The output is under [`diff`](#diff-what-did-a-commit-change).
4. `blame` is the command in the story above.
5. Throw bad input at it: `python3 -m pytest tests/test_hostile.py -v` runs 63 tests with hostile input and broken repositories.

**On Windows**, use `python` instead of `python3`, and `.venv\Scripts\activate` to activate. The examples in this README and `scripts/acceptance.sh` are written for a POSIX shell, so run them in Git Bash or WSL. The printed `replay` command is quoted for a POSIX shell too; on Windows, `--verify` runs the same check without copying anything. In PowerShell all of it works as shown, except that Windows PowerShell 5.1 drops double quotes inside an argument: write the texts in `--case` with single quotes, as in `--case "exchange='', routing_key='xyz', exchange_type='fanout'"`.

## Guarantees

The tests take their expected answers from real Python, not from what Flipline prints: [`tests/oracle.py`](tests/oracle.py) runs both conditions with `eval` on values it makes up itself, and doesn't import Flipline.

| Guarantee | Test | Run it |
|---|---|---|
| `DIFFERENT` comes with an input that gives different answers in real Python | `test_verdicts_hold_in_real_python`, `test_case_55_replay` | `python3 -m pytest tests/test_fuzz.py tests/test_matrix.py -k "verdicts_hold or case_55"` |
| `SAME` holds in plain Python for every combination of tricky values: `NaN`, `-0.0`, infinities, `None`, `True`, `""`, `[]`, `{}`, `()`, objects that count as false | `test_same_holds_on_every_tricky_value`, which does not import Flipline's value model, and `test_judge_fuzz` on 14,000 random pairs | `python3 -m pytest tests/test_same_brute_force.py tests/test_judge_fuzz.py` |
| `--verify` accepts a correct input and refuses a wrong one, and never runs your code | `test_verify_confirms_every_kind_of_witness`, `test_verify_refuses_a_wrong_witness`, `test_verify_never_runs_a_call_of_the_condition` | `python3 -m pytest tests/test_verify.py` |
| The analysed project is never imported or run | `test_the_analysed_project_is_never_run`, `test_a_git_program_in_the_analysed_folder_never_runs` | `python3 -m pytest tests/git -k never_run` |
| Hostile input gives a clear answer, never a crash | the 63 tests in `tests/test_hostile.py` | `python3 -m pytest tests/test_hostile.py` |
| The tests notice when the code is wrong | 19 of 19 planted bugs caught | `python3 scripts/planted_bugs.py` |
| The examples in this README are real output | `scripts/check_readme.py` runs them and compares | `python3 scripts/check_readme.py` |

**Tested, not proven:** that the model misses nothing is tested with random conditions and random values (`test_verdicts_hold_in_real_python`, `test_no_value_is_missed_by_the_candidates`). `test_candidates_cover_every_behaviour` checks this: for a random condition, every random value that is not in Flipline's list must give the same result as some value in the list. The known exceptions are listed under "Not handled".

Every other guarantee with its tests, and the assumptions Flipline prints, are in [docs/TESTS.md](docs/TESTS.md).

## On 4,000 real commits

Flipline ran `diff` on the last 500 commits of eight projects (Django, Celery, pytest, Flask, Black, httpx, Requests and Scrapy) and compared the 908 conditions that changed. What that shows:

![Answers for 908 changed conditions: MAYBE 494, DIFFERENT 351, UNSUPPORTED 54, SAME 9, UNKNOWN 0](docs/images/real-commits.svg)

- **A quarter can be decided completely.** 23.7% have no unknown part, so the answer is a definite `SAME` or `DIFFERENT`. None of them went over the budget.
- **Most others need a guess, and Flipline won't make it.** They contain calls such as `is_valid(x)` or comparisons such as `a < b`. Without a call, Flipline first tries real values, which found 139 differences. Otherwise it answers `MAYBE` and prints what it assumed: 54% of all the answers.
- **Every difference is real.** 351 answers were `DIFFERENT`, and plain Python confirmed all 351 with `--verify`.
- **Little is refused.** Only 5.9% were `UNSUPPORTED`, mostly generator expressions and `:=`.

So `check` and `blame` are the precise tools, and `diff` is a list of what to look at. The tables and the command are under [Numbers](#numbers).

Three more of the 351 confirmed changes, besides Django's above. A difference is not always a bug: these were intended.

| Project | Commit | Before | After | Input where they differ |
|---|---|---|---|---|
| Celery | `b32915afe` | `self.host and self.port` | `self.host and self.port and (self.port != 8091)` | `self=N(host=True, port=8091)` |
| pytest | `32f60ccfe` | `len(data) != 24` | `len(data) != 16` | `data` of 16 letters |
| Requests | `b1d73ddb50` | `verify is True` | `verify is True and (not has_poolmanager_ssl_context)` | `verify=True, has_poolmanager_ssl_context=True` |

## What the answers promise

`DIFFERENT` always comes with a real input, and the replay shows the difference in plain Python. `SAME` means "the same for every value in Flipline's model": numbers on both sides of every literal, `NaN` and infinities, text, `None`, `True` and `False`, objects and dicts with and without each attribute or key, objects that count as false, and values of the wrong type. It covers `int`, `float`, `bool`, text, `None`, objects and dicts, and can be wrong for `complex`, `Decimal` and `Fraction`: a `SAME` that orders a name against a number says so in a note. It is not a proof for every Python object: when an object with its own `==` or truth value would break it, the `SAME` says so in a note. Unknown calls that raise, and the other cases under [Not handled](#not-handled) can make it wrong, and an answer that relies on an assumption prints it.

## The three commands

The examples use a POSIX shell. Every command also takes `--json`, and `flipline --version` prints the version.

### `check`: do two conditions always agree?

De Morgan's law looks safe here, but `NaN` is neither below 18 nor at least 18:

```
$ flipline check "not (age < 18 or banned)" "age >= 18 and not banned"
DIFFERENT (NaN), only if age is NaN
  age=float("nan"), banned=False
  old: True
  new: False
  replay: python3 -c 'import types; N = types.SimpleNamespace
...
```

`only if age is NaN` says that every input where the two differ has a `NaN` age, so for ordinary numbers they agree.

Moving a `None` guard after the attribute it protects turns `False` into a crash. **You don't have to trust Flipline for this.** The `replay` command runs both conditions in plain Python, without Flipline. `--verify` does that for you, in a separate Python process that can't load Flipline or your project, and exits with 70 if the answers are not the ones shown. `--emit-test PATH` writes the same input as a pytest file, which needs only `pytest`:

```
$ flipline check "x is not None and x.flag" "x.flag and x is not None" --verify --emit-test test_guard.py
DIFFERENT (crash)
  x=None
  old: False
  new: ERROR(AttributeError)
  replay: python3 -c 'import types; N = types.SimpleNamespace
...
  verified: OK, Python gives False and ERROR(AttributeError)
wrote 1 test to test_guard.py
$ cat test_guard.py
...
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

`--case` takes one `name=value` for each name in the condition, separated by commas:

| The condition uses | Write |
|---|---|
| a number, a text, `None` | `age=18, role="admin", owner=None` |
| an attribute, `user.age` | `user=N(age=18)`, where `N(...)` is an object with these attributes |
| a key, `data["event"]` | `data={"event": "push"}` |
| a list | `tags=["a", "b"]` |
| `NaN` or infinity | `age=float("nan")`, `age=float("inf")` |
| a call, `is_valid(x)` | `is_valid(x)=True`: its answer, since Flipline never runs it |

Tests: `test_case_62_object_dict_and_list`, `test_case_89_call_answer`.

### Answers and exit codes

| Answer | Meaning | Exit code |
|---|---|---|
| `SAME` | every case agrees | 0 |
| `DIFFERENT` | a shown input gives different answers | 1 |
| `MAYBE` | they differ if a part that Flipline cannot evaluate gives the answers shown | 2 |
| `UNKNOWN` | Flipline cannot decide, and says why | 3 |
| `UNSUPPORTED` | the condition uses syntax Flipline does not handle, and it says which | 4 |

`diff` exits with the first of 1, 2, 3 and 4 that applies to any condition. It also exits with 3 for a skipped file (one that does not parse or is over 5 MB) and for conditions it cannot pair with certainty (`UNKNOWN: ambiguous condition match`, `possibly rewritten, not compared` or `duplicate conditions`). `blame` exits with 1 if the answer ever flipped. Errors use 64 (bad input), 66 (Git), 70 (a bug in Flipline) and 73 (a file such as the one for `--emit-test` can't be written). With `--json`, an error also prints `{"verdict": "ERROR", "error": ..., "exit_code": ...}` on stdout.

## How it works

What is new here: one value per piece of the number line, answers that say what they assume, real values tried before `MAYBE`, and inputs that plain Python confirms.

**One value per piece is enough.** In `age > 18`, every number above 18 gives the same answer. The literals in both conditions cut the number line into a few such pieces, so one value from each piece stands for all of them. Flipline does the same for text, lengths, `None`, missing attributes and keys, and values of the wrong type. It then evaluates both conditions on every combination of these values. If the number of combinations goes over a budget, Flipline still tries the 20,000 simplest ones, unless one name alone has more than 50,000 values, such as an object with 15 attributes: a difference found there is shown as usual, and otherwise the answer is `UNKNOWN`, never `SAME`. A part made only of literals, such as `0`, `1 < 2` or `[] in {1}`, gets the answer Python gives it, including the error. Arithmetic on number literals (`60 * 60`, `2**64`), `float("inf")` and `float("nan")` stand for their value, `x in {}` and `x in set()` are a set without elements, and a step between two literals in a chain (`x < 1 < 2`) is decided at once, after `x` is compared.

**Real values before `MAYBE`.** If the only parts Flipline can't model are ones like `a < b`, `x + y > 10` or `s < "b"`, with no call, it first tries a fixed list of real values, simplest first: 0, 1, -1 and 2, the literals of both conditions and their neighbours, then text, `None`, `NaN`, tuples, lists and dicts. It makes at most 4,000 tries and runs both conditions for real on each. If both answer and disagree, the answer is `DIFFERENT` with that input and the note `found by trying values`; otherwise it stays `MAYBE`. The list never changes, so every computer gives the same answer.

**First-parent history.** `blame` follows the main line, so it shows when an answer changed for the people using that branch, even if the commit was written earlier on another one.

**`UNKNOWN` instead of a guess.** If two old conditions could both be the one you asked about, Flipline stops and says so.

Every further decision is in [docs/NOTES.md](docs/NOTES.md), the full rules are in [SPEC.md](SPEC.md), and the modules and what each one does are in [docs/HOW_IT_IS_BUILT.md](docs/HOW_IT_IS_BUILT.md).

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

To be fair: with a 64-bit float encoding (`Float64`), z3 does find `age = NaN`. The point is that someone must first write Python's rules into the encoding. The installed `z3` package takes 22 MB; Flipline's source is 170 KB with no dependencies.

A solver can do what Flipline cannot: it can prove that two conditions agree for every value of the types it models, also with arithmetic on variables and comparisons between two variables. Flipline finds a difference there only if one of the values it tries shows it, and its `SAME` still rests on the assumption it prints.

## Edge cases

| Case | What Flipline does | Test |
|---|---|---|
| `NaN` | `x < 5` against `not x >= 5`: differ only for `NaN`, and it says so | `test_case_2_only_nan` |
| Crash from short-circuiting | `x is not None and x.flag` against the reverse: `AttributeError` for `x=None` | `test_case_11_guard_after_use` |
| Missing key or attribute | `data["a"] and data["b"]` against the reverse: `KeyError`; a missing `x.b`: `AttributeError` | `test_case_40_missing_key`, `test_case_114_object_that_counts_as_false` |
| `True == 1` | `x == 1` against `x is True`: differ for `x=1` | `test_case_9_equality_or_identity` |
| Huge numbers | exact past 2^53, and up to `inf` | `test_case_45_ints_past_2_to_53`, `test_case_35_infinity` |
| Merge commits | a flip on a merged branch shows at the merge | `test_case_64_merge_commit` |
| Renamed files | followed by `blame` and `diff` | `test_case_66_file_rename` |
| Shallow clone | says the history is cut short | `test_case_47_shallow_clone` |
| A file that doesn't parse | skipped, with its line; others are compared | `test_case_59_file_does_not_parse` |
| An ambiguous match | `UNKNOWN: ambiguous condition match` | `test_diff_unmatched_conditions_exit_code` |

All of them, with every test, are in the [table of edge cases](docs/TESTS.md#edge-cases-covered).

## Not handled

- Whether code ever reaches a condition (earlier `elif`s, reassigned variables). Test: `test_not_handled_reachability_is_not_checked`.
- Comparing two variables, arithmetic on variables, text ordering, substring `in` and similar parts in `check` and `diff`. A difference is found only if a tried value shows it (`a < b` against `a <= b` is `DIFFERENT` for `a=0, b=0`); otherwise they are treated as fixed yes/no answers, so the result is `SAME` with that assumption printed, or `MAYBE`. `blame` evaluates them for real. Tests: `test_case_17_mirrored_opaque_part`, `test_case_18_arithmetic_found_by_trying`, `test_case_28_text_ordering_found_by_trying`, `test_case_30_substring_found_by_trying`, `test_case_107_opaque_parts_are_evaluated`.
- Custom objects with their own `==` or truth value, and values outside the value model. For example, `x != None` against `x is not None` is `SAME`, but a NumPy array with several elements raises `ValueError` for the first one. The answer says so itself: Flipline tries five stand-in objects of its own, and if one of them makes the two answer differently, the `SAME` carries the note `holds for built-in values, not for objects with their own == or truth value, such as NumPy arrays`. The verdict and exit code stay the same. Tests: `test_not_handled_custom_equality_can_make_same_wrong`, and the pairs in `tests/test_hostile_objects.py`.
- A value compared with a number or text that also has attributes or keys in the same pair (`x > 0 and x.real == 5`) is `UNSUPPORTED`, because no value in the model is both. Test: `test_case_115_number_or_text_with_steps`.
- Unknown calls that raise, have side effects, or return different answers on repeated calls. Test: `test_not_handled_unknown_calls_that_raise_or_change_their_answer`.
- Conditions moved between functions, or between files beyond what `git log --follow` tracks. Tests: `test_case_49_moved_condition`, `test_not_handled_condition_moved_to_another_file`.
- List and tuple indexing (`IndexError`). Integer subscripts are modelled as dict keys. Test: `test_not_handled_list_indexing_is_a_dict_key`.
- Unknown calls in `blame` need their answer in `--case`. Without it the walk stops with `UNKNOWN`. Test: `test_case_89_call_answer`.
- Unknown calls compared with numbers are tried with fractions too, so they usually give `MAYBE`. Test: `test_case_81_call_compared_with_ints`.
- `len()` together with a key or attribute of the same reference is `UNSUPPORTED`. Tests: `test_case_101_length_and_key`, `test_case_110_length_and_attribute`.
- Complex numbers, `Decimal` and `Fraction` are not in the value model, so `SAME` can be wrong for them: `x == 1 or x > 1` against `x >= 1` differs for `1+0j`, and `x == x and x >= 1` against `x >= 1` for `Decimal("NaN")`. Test: `test_not_handled_other_number_types`.
- Conditions outside `if`, `elif` and `while`: `assert`, `b if a else c` as a statement's value, comprehension filters and `match` guards (`case ... if`). `diff` does not look at them, and says `no if, elif or while condition changed`. Test: `test_not_handled_conditions_outside_if_elif_while`.
- Arithmetic on literals that raises outside a comparison (`x or 1 / 0`) or is too large to compute (`9**9**9`) is treated as a fixed yes/no without error, although `1 / 0` always fails. In a comparison, `x == 1 / 0` gives its `ZeroDivisionError`. Tests: `test_not_handled_arithmetic_on_literals`, `test_comparison_with_a_raising_literal_gives_its_error`.
- Conditions rewritten so much that their texts are less than 0.6 alike, unless they have the same parts in another order or are the only ones left and share a part: `diff` lists them as removed and added, and `blame` says `possibly rewritten`. Tests: `test_not_handled_conditions_rewritten_beyond_pairing`, `test_a_rewritten_condition_names_what_it_may_come_from`.
- Over the budget, nothing is tried if one name alone has more than 50,000 values, such as an object with 15 attributes: the answer is `UNKNOWN`. Test: `test_over_budget_nothing_is_tried_for_a_very_long_list`.
- Membership in a dict, a text or a list of lists (`x in {"a": 1}`, `x in ""`, `x in [[]]`), and `x == []`: each is treated as one fixed yes/no answer unless a tried value shows a difference, so `x in ""` against `x == ""` is `MAYBE`, although the two agree whenever both answer. Tests: `test_not_handled_parts_treated_as_a_fixed_answer`, `test_not_handled_parts_found_by_trying`.

What Flipline prints for each of the last ones is in [docs/TESTS.md](docs/TESTS.md#not-handled-the-real-output-of-each).

## Numbers

Measured on 19 and 20 December 2026; each number's command, and the tables, are in [docs/TESTS.md](docs/TESTS.md#numbers).

- **Random pairs:** 120,000 random condition pairs compared with Python's `eval` (`python3 -m pytest -m slow`): no wrong answer after the one fixed as row 121. They run in 20 parts. One of them, `python3 -m pytest -m slow "tests/test_fuzz.py::test_verdicts_hold_in_real_python_at_length[0]"` (7,500 pairs), takes about 3 minutes on a laptop, and CI runs that part on every push to `main`; all 20 can be started by hand.
- **Real commits:** `diff` on 4,000 commits of eight projects compared 908 changed conditions without a failure, and plain Python confirmed all 351 `DIFFERENT` answers, 139 of them found by trying values (`python3 scripts/real_world.py --verify`).
- **Speed:** `diff` of a file with 10,000 `if`s takes 3 s, `blame` 4 s; the 2,481 tests take 2 to 3 minutes in CI and 5 to 9 minutes on a Windows laptop.
- **Coverage:** 98% of the lines and branches in `src/`: `pip install -e ".[dev]"`, then `coverage run -m pytest && coverage report`. It takes under 3 minutes in CI and 12 on a Windows laptop. CI fails under 95%, and leaves out the three tests with a time limit, because tracing slows the code.
- **Planted bugs:** 19 of 19 caught by the tests (`python3 scripts/planted_bugs.py`).

## Using it in CI

This workflow fails a pull request if a condition gives a different answer for some input, and shows each such condition next to its line in the pull request:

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
      - uses: manusingh090/flipline@v1
```

The action runs Flipline from its own files with the runner's Python (3.11 or later; add `actions/setup-python` for another), and installs nothing. Its inputs: `fail-on: maybe` also fails when Flipline can't tell, `fail-on: never` only reports, `verify: "true"` also runs each input in plain Python, and `revisions` names other commits. Its output `exit-code` is that of `flipline diff`: 1 for a changed answer, 2 to 4 for "cannot tell", 64 and above for an error, which always fails the step. CI runs it on this repository (`uses: ./`).

Since Flipline tries real values for parts such as `a < b` before it says `MAYBE`, the action fails on more pull requests than a check of the model alone would. Each failure comes with an input that shows the difference.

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
