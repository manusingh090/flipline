# Flipline

**Discipline: Precision** (Code Olympics Winter Championship 2026) · version 1.0.0 ([release](https://github.com/manusingh090/flipline/releases/tag/v1.0.0))

[![CI](https://github.com/manusingh090/flipline/actions/workflows/ci.yml/badge.svg)](https://github.com/manusingh090/flipline/actions/workflows/ci.yml)

`git blame` shows who last changed a line. Flipline shows which commit changed what an `if` decides. It checks whether two versions of a Python `if`, `elif` or `while` condition agree for every value in its model of Python values; where they don't, it gives an input you can run in plain Python, and it finds the commit where the answer for an input changed.

**Try it in your browser, nothing to install:** <https://manusingh090.github.io/flipline/>, with a second tab that walks the real Celery and Django versions back to the commit that changed the answer.

**Demo video, 2 minutes:** [on YouTube](https://youtu.be/wKDooh9FtXU), or download [flipline-demo.mp4](https://github.com/manusingh090/flipline/releases/download/demo-video/flipline-demo.mp4) ([release page](https://github.com/manusingh090/flipline/releases/tag/demo-video)). Every terminal output in it is real Flipline output. It was made with Claude Code, and the voice is text-to-speech (Piper), not a person.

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

**Test command,** from a clean checkout: `python3 scripts/test.py` (`python` on Windows). It runs all 2,724 tests, several files at a time: 3 to 4 minutes on a Windows laptop from a fresh clone, installing included. `python3 scripts/test.py --quick` runs the 600 tests that catch the most in 25 to 35 s ([more](#five-minute-tour)).

Why the answers can be trusted:

- **Planted bugs:** the tests catch all 19 bugs planted in the source one at a time, such as `>=` evaluated as `>` or `NaN` never tried ([how](#numbers)).
- **Random pairs:** 120,000 random condition pairs compared with Python's own `eval`, with no wrong answer after the one fixed as row 121 ([how](#numbers)).
- **Real commits:** on 4,000 commits of eight projects, plain Python confirmed all 415 `DIFFERENT` answers ([the results](#on-4000-real-commits)).
- **Coverage:** the tests reach 98% of the lines and branches in `src/`, measured on 20 December ([how it is measured](#numbers)).
- **Mutants:** 1,626 of 1,714 small automatic changes to `src/` are caught, and 73 more can't change an answer; the 15 missed are in [docs/mutants.txt](docs/mutants.txt), sorted by why under [Numbers](#numbers).
- **CI on every push to `main`:** the tests on Python 3.11 to 3.14, on Windows, and with Ubuntu 24.04's older Git, plus coverage, the planted bugs and the test command above from a fresh clone ([the workflow](.github/workflows/ci.yml)).

| To judge | Look at |
|---|---|
| Functionality | [Five-minute tour](#five-minute-tour), [the three commands](#the-three-commands), [On 4,000 real commits](#on-4000-real-commits), [Using it in CI](#using-it-in-ci) |
| Discipline mastery: Precision | [Guarantees](#guarantees), each with the test that backs it, [Try to break it](#try-to-break-it), [Edge cases](#edge-cases), [Not handled](#not-handled), [every test](docs/TESTS.md) |
| Code quality | [How it is built](docs/HOW_IT_IS_BUILT.md): one module for each step, the standard library only (`dependencies = []` in `pyproject.toml`); CI runs `ruff` and `mypy --strict src` |
| Innovation | [How it works](#how-it-works), [Compared with other tools](#compared-with-other-tools) |

Also: [Numbers](#numbers) · [AI use](#how-ai-tools-were-used) · [Licence](#licence)

![The playground in a browser: the Celery condition gives DIFFERENT for exchange=False, routing_key=False, exchange_type=False with the replay checked; the NaN example gives DIFFERENT for age=float("nan"); the timeline tab shows the Celery condition in four commits, flipping in September 2016 and back in July 2017](docs/images/demo.gif)

*The [playground](https://manusingh090.github.io/flipline/), recorded in headless Chrome: two `check` examples, then the commits where the Celery answer flipped.*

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

1. Install and run the tests. Flipline needs Python 3.11 or newer and `git`, nothing else (`python` instead of `python3` on Windows):

   ```sh
   python3 scripts/test.py           # makes .venv, installs pytest and hypothesis, runs every test
   python3 scripts/test.py --quick   # the 600 tests that catch the most, in 25 to 35 s
   python3 scripts/check_all.py      # adds the linters, the README examples, the playground bundle and the planted bugs
   ```

   Without installing anything, `cd src && python3 -m flipline check "x > 1" "x >= 1"` runs Flipline. `--all` adds the 26 slow random parts, and `python3 -m pytest` runs the tests in one process, as CI does. [Installing by hand, and Windows](docs/COMMANDS.md#installing-by-hand).
2. Check one pair, and let plain Python confirm the answer: `flipline check "x is not None and x.flag" "x.flag and x is not None" --verify`. The output is in [docs/COMMANDS.md](docs/COMMANDS.md#check-do-two-conditions-always-agree).
3. Run `diff` on the small Celery repository from the story: `flipline diff HEAD --repo ../celery-demo --verify`. The output is under [`diff`](#diff-what-did-a-commit-change).
4. `blame` is the command in the story above.
5. Throw bad input at it: [Try to break it](#try-to-break-it) lists what to try, and `python3 -m pytest tests/test_hostile.py -v` runs its 64 tests.

## Guarantees

The tests take their expected answers from real Python, not from what Flipline prints: [`tests/oracle.py`](tests/oracle.py) runs both conditions with `eval` on values it makes up itself, and doesn't import Flipline.

| Guarantee | Test | Run it |
|---|---|---|
| `DIFFERENT` comes with an input that gives different answers in real Python | `test_verdicts_hold_in_real_python`, `test_case_55_replay` | `python3 -m pytest tests/test_fuzz.py tests/test_matrix.py -k "verdicts_hold or case_55"` |
| `SAME` holds in plain Python for every combination of tricky values: `NaN`, `-0.0`, infinities, `None`, `True`, `""`, `[]`, `{}`, `()`, objects that count as false | `test_same_holds_on_every_tricky_value`, which does not import Flipline's value model, and `test_judge_fuzz` on 14,000 random pairs | `python3 -m pytest tests/test_same_brute_force.py tests/test_judge_fuzz.py` |
| `--verify` accepts a correct input and refuses a wrong one, and never runs your code | `test_verify_confirms_every_kind_of_witness`, `test_verify_refuses_a_wrong_witness`, `test_verify_never_runs_a_call_of_the_condition` | `python3 -m pytest tests/test_verify.py` |
| The analysed project is never imported or run | `test_the_analysed_project_is_never_run`, `test_a_git_program_in_the_analysed_folder_never_runs` | `python3 -m pytest tests/git -k never_run` |
| Hostile input gives a clear answer, never a crash | the 64 tests in `tests/test_hostile.py` | `python3 -m pytest tests/test_hostile.py` |
| The tests notice when the code is wrong | 19 of 19 planted bugs caught, each a change that gives wrong answers, such as `--verify` accepting whatever Python prints or `blame` following merged branches | `python3 scripts/planted_bugs.py` |
| The tests notice small changes that nobody picked | 1,626 of 1,714 automatic mutants caught (95%), and 73 more that can't change an answer: each `<`, `==`, `and`, `+`, `not`, condition, whole number, `True` and `break` in `src/` changed one at a time. The 15 missed are listed with their lines in [docs/mutants.txt](docs/mutants.txt) | `python3 scripts/mutants.py` (over an hour; `--sample 100` checks a few) |
| The examples in this README are real output | `scripts/check_readme.py` runs them and compares | `python3 scripts/check_readme.py` |

**Tested, not proven:** that the model misses no behaviour is checked with random conditions and random values (`test_candidates_cover_every_behaviour`, `test_no_value_is_missed_by_the_candidates`). The known exceptions are under "Not handled".

Every other guarantee with its tests, and the assumptions Flipline prints, are in [docs/TESTS.md](docs/TESTS.md).

## Try to break it

Each of the 64 tests in [`tests/test_hostile.py`](tests/test_hostile.py) goes through the command line and checks the exit code, the message, that no traceback appears, and that the answer comes within 5 seconds.

| Input | Examples | Answer | Test |
|---|---|---|---|
| Empty | `""`, only spaces and tabs | `error: empty condition` with its line and column, exit 64 | `test_not_a_condition` |
| Malformed | only a comment, `a and`, `a === b`, `((a`, a NUL byte, a lone surrogate | `error:` with what is wrong and its line and column, exit 64 | `test_not_a_condition` |
| Huge | a million brackets, 20,000 `or`s, a 100,000-digit number, 1 MB of text | `UNSUPPORTED: input too long`, exit 4, without printing the input back | `test_too_big_is_refused` |
| Deep | 2,000 `not`s, 2,000 `.a` steps | `UNSUPPORTED: too deeply nested`, exit 4 | `test_too_big_is_refused` |
| Too many cases | 35 names joined by `and`, against the reverse order | `UNKNOWN: over budget (34359738368 cases)` within a second, never `SAME` | `test_too_many_cases_is_unknown_at_once` |
| Look-alike names | `admin` against `аdmin` with a Cyrillic `а` | `DIFFERENT`: Python reads two names | `test_names_that_look_alike_are_different_names` |
| Calls that could do anything | `eval(x)`, `x.pop()` | `MAYBE` for a built-in such as `eval`; `x.pop()` against `not x.pop()` is `DIFFERENT` with a stand-in `pop` of Flipline's own. The real call is never run | `test_an_unknown_part_gives_maybe`, `test_a_method_gets_a_stand_in_and_never_runs`, `test_verify_never_runs_a_call_of_the_condition` |
| Broken repositories | a missing folder, no commits, `HEAD~999`, `a.py:0`, a binary file | `error:`, exit 66 for Git and 64 for a bad place; `diff` skips the binary file and still compares the others | `test_places_that_are_no_repository`, `test_bad_revisions_and_places`, `test_files_that_are_not_python_text` |

## On 4,000 real commits

Flipline ran `diff` on the last 500 commits of eight projects (Django, Celery, pytest, Flask, Black, httpx, Requests and Scrapy) and compared the 908 conditions that changed. What that shows:

![Answers for 908 changed conditions: MAYBE 430, DIFFERENT 415, UNSUPPORTED 54, SAME 9, UNKNOWN 0](docs/images/real-commits.svg)

- **A quarter can be decided completely.** 23.7% have no unknown part, so the answer is a definite `SAME` or `DIFFERENT`. None of them went over the budget.
- **Most others need a guess, and Flipline won't make it.** They contain calls such as `is_valid(x)` or comparisons such as `a < b`. Flipline first tries real values, with a stand-in of its own for each function that both versions call, which found 203 differences. Otherwise it answers `MAYBE` and prints what it assumed: 47% of all the answers, down from 54% before the stand-ins.
- **Every difference is real.** 415 answers were `DIFFERENT`, and plain Python confirmed all 415 with `--verify`.
- **Little is refused.** Only 5.9% were `UNSUPPORTED`, mostly generator expressions and `:=`.

So `check` and `blame` are the precise tools, and `diff` is a list of what to look at. The tables and the command are under [Numbers](#numbers).

Three of the confirmed changes, as Flipline reports them:

| Commit | Before | After | Input where they differ |
|---|---|---|---|
| Django `4996eaa7b5` | `batch_size is not None and batch_size < 0` | `batch_size is not None and batch_size <= 0` | `batch_size=False`, which counts as `0` |
| Celery `b32915afe` | `self.host and self.port` | `self.host and self.port and (self.port != 8091)` | `self=N(host=True, port=8091)` |
| pytest `32f60ccfe` | `len(data) != 24` | `len(data) != 16` | `data="aaaaaaaaaaaaaaaa"` (16 letters) |

A difference is not always a bug: these three, like many others, were intended. The counts for each project are in [docs/TESTS.md](docs/TESTS.md#numbers).

**On 501 real bugs.** In the fixes of [BugsInPy](https://github.com/soarsmu/BugsInPy), 22 changed conditions came out `DIFFERENT`. For all 22, `blame` showed the fix as the flip, and 13 walks reached where the old answer began. 8 named the same commit as plain `git blame`. Checked by hand, the other 5 were a formatting commit and an `if` turned into `elif`, which plain `git blame` named and Flipline rightly skipped, and three branches that Flipline names at their merge. A small sample, but in it Flipline never named a commit that left the answer unchanged ([details](docs/TESTS.md#blame-on-real-bugs-bugsinpy)).

## What the answers promise

`DIFFERENT` always comes with a real input that plain Python confirms. `SAME` means "the same for every value in Flipline's model": numbers on both sides of every literal, `NaN` and infinities, text, `None`, `True` and `False`, objects and dicts with and without each attribute or key, objects that count as false, and values of the wrong type. It is not a proof for every Python object. A note says so when ordering may differ for `complex`, `Decimal` or `Fraction`, and when an object with its own `==` or truth value would break it. An answer that relies on an assumption prints it, and the other limits are under [Not handled](#not-handled).

## The three commands

The examples use a POSIX shell. Every command also takes `--json`, and `flipline --version` prints the version. Every option, the inputs `blame` takes and the exit codes in full are in [docs/COMMANDS.md](docs/COMMANDS.md).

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

`only if age is NaN` says that every input where the two differ has a `NaN` age, so for ordinary numbers they agree. **You don't have to trust Flipline for this.** The `replay` command runs both conditions in plain Python, without Flipline. `--verify` does that for you, in a separate Python process that can't load Flipline or your project, and exits with 70 if the answers are not the ones shown. `--emit-test PATH` writes the same input as a pytest file.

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

See [the Celery story](#the-celery-story) above. `--case` gives the input, one `name=value` for each name, such as `user=N(age=18)` for an attribute or `is_valid(x)=True` for the answer of a call, which Flipline never runs; `--rev` gives the revision that the line number refers to. [Every form `--case` takes](docs/COMMANDS.md#blame-when-did-the-answer-change-for-this-input).

### Answers and exit codes

| Answer | Meaning | Exit code |
|---|---|---|
| `SAME` | every case agrees | 0 |
| `DIFFERENT` | a shown input gives different answers | 1 |
| `MAYBE` | they differ if a part that Flipline cannot evaluate gives the answers shown | 2 |
| `UNKNOWN` | Flipline cannot decide, and says why | 3 |
| `UNSUPPORTED` | the condition uses syntax Flipline does not handle, and it says which | 4 |

`diff` exits with the first of 1, 2, 3 and 4 that applies to any condition, and `blame` with 1 if the answer ever flipped. Errors use 64 (bad input), 66 (Git), 70 (a bug in Flipline) and 73 (a file can't be written). [When `diff` gives 3, and errors with `--json`](docs/COMMANDS.md#answers-and-exit-codes).

## How it works

What is new here: one value per piece of the number line, answers that say what they assume, real values tried before `MAYBE`, and inputs that plain Python confirms.

**One value per piece is enough.** In `age > 18`, every number above 18 gives the same answer. The literals in both conditions cut the number line into a few such pieces, so one value from each piece stands for all of them. Flipline does the same for text, lengths, `None`, missing attributes and keys, and values of the wrong type. It then evaluates both conditions on every combination of these values. If the number of combinations goes over a budget, Flipline still tries the 20,000 simplest ones, unless one name alone has more than 50,000 values, such as an object with 15 attributes: a difference found there is shown as usual, and otherwise the answer is `UNKNOWN`, never `SAME`.

**Real values before `MAYBE`.** If a pair has parts Flipline can't model, such as `a < b`, `x + y > 10`, `s < "b"` or `is_valid(x)`, it first runs both conditions for real on a fixed list of values, simplest first: small numbers, the literals and their neighbours, text, `None`, `NaN`, tuples, lists and dicts, at most 4,000 tries. A function that both conditions call gets a stand-in of Flipline's own that returns one of those values, written `(lambda *a, **k: 0)` in the replay; a built-in such as `isinstance` never does, and a call on one side only, as when a function is renamed, keeps the answer `MAYBE`. A name used alone and with an attribute, as in `x and x.a < y`, is tried as the object holding `x.a` too. If both answer and disagree, the answer is `DIFFERENT` with the note `found by trying values`; otherwise it stays `MAYBE`. The list is fixed, so every computer gives the same answer.

**First-parent history.** `blame` follows the main line, so it shows when an answer changed for the people using that branch, even if the commit was written earlier on another one.

**`UNKNOWN` instead of a guess.** If two old conditions could both be the one you asked about, Flipline stops and says so.

**Where the ideas come from.** Choosing values on and next to each boundary is domain testing (White and Cohen, *A Domain Strategy for Computer Program Testing*, IEEE TSE, 1980). Comparing two versions of a condition is a small case of what differential symbolic execution (Person, Dwyer, Elbaum and Păsăreanu, FSE 2008) and regression verification (Godlin and Strichman, DAC 2009) do for whole programs. `blame` asks the question of the SZZ method (Śliwerski, Zimmermann and Zeller, *When Do Changes Induce Fixes?*, MSR 2005), which commit introduced a behaviour, but it follows what a condition decides instead of which lines were touched.

Every further decision is in [docs/NOTES.md](docs/NOTES.md), the full rules are in [SPEC.md](SPEC.md), and the modules, and how literals are handled, are in [docs/HOW_IT_IS_BUILT.md](docs/HOW_IT_IS_BUILT.md).

## Compared with other tools

Flipline evaluates with Python's own operators, gives an input as a `python3 -c` command or a pytest file, and needs only Python 3.11+ and `git`. Other ways to catch a changed condition:

| | Python's own `NaN`, `None` and short-circuit behaviour | An input you can replay | What must be installed |
|---|---|---|---|
| An SMT solver such as z3 | only as far as you encode it (below) | a model in the solver's terms, to translate back into Python | the `z3-solver` package, and an encoding of each condition |
| Mutation testing | yes, it runs your real code, but only on the inputs your tests already use | no new input: it reports changes that no test noticed | the tool, and tests that reach the condition |
| Code review | as far as the reviewer remembers them | no | nothing |

With the usual encoding, z3 finds `not (age < 18 or banned)` equal to `age >= 18 and not banned`, with `age` as a real number, and `x is not None and x.flag` equal to its reverse, with the parts as booleans. Flipline gives `age=NaN` and an `AttributeError`. To be fair, z3 with 64-bit floats does find `NaN`, but only once someone writes Python's rules into the encoding. And a solver can prove that two conditions agree for every value of the types it models, also with arithmetic and comparisons between variables, where Flipline only tries values. [The trial with z3 5.5.0](docs/z3_comparison.md).

The nearest Python tool is [CrossHair](https://github.com/pschanely/CrossHair), which runs whole functions on symbolic values with z3 to check contracts and find inputs where two functions behave differently. It needs z3 and the code it analyses; Flipline needs neither and never runs the analysed code.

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
- Comparing two variables, arithmetic on variables, text ordering, substring `in` and similar parts in `check` and `diff`. A difference is found only if a tried value shows it (`a < b` against `a <= b` is `DIFFERENT` for `a=0, b=0`); otherwise they count as fixed yes/no answers, giving `SAME` with that assumption printed, or `MAYBE`. `blame` evaluates them for real. Tests: `test_case_17_mirrored_opaque_part`, `test_case_18_arithmetic_found_by_trying`, `test_case_28_text_ordering_found_by_trying`, `test_case_30_substring_found_by_trying`, `test_case_107_opaque_parts_are_evaluated`.
- Custom objects with their own `==` or truth value, and values outside the value model: `x != None` against `x is not None` is `SAME`, but a NumPy array with several elements raises `ValueError` for the first. When one of five stand-in objects of Flipline's own shows such a difference, the `SAME` carries the note `holds for built-in values, not for objects with their own == or truth value, such as NumPy arrays`; the verdict and exit code stay the same. Tests: `test_not_handled_custom_equality_can_make_same_wrong`, and the pairs in `tests/test_hostile_objects.py`.
- A value compared with a number or text that also has attributes or keys in the same pair (`x > 0 and x.real == 5`) is `UNSUPPORTED`, because no value in the model is both. Test: `test_case_115_number_or_text_with_steps`.
- Unknown calls that raise, have side effects, or return different answers on repeated calls. Test: `test_not_handled_unknown_calls_that_raise_or_change_their_answer`.
- A `DIFFERENT` found with a stand-in function assumes the real function can return the value shown, whatever the other names hold: `not is_uri and not self.is_in_memory_db()` differs from `not self.is_in_memory_db()` only if `is_in_memory_db()` can return a false value while `is_uri` is true. The note names each stand-in. Tests: `test_case_124_stand_in_method`, `test_a_called_function_gets_a_stand_in`.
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

- **Random pairs:** 120,000 random condition pairs compared with Python's `eval` (`python3 scripts/test.py --all`, in 20 parts): no wrong answer after the one fixed as row 121. CI runs one part, 7,500 pairs, on every push to `main`.
- **Real commits:** `diff` on 4,000 commits of eight projects compared 908 changed conditions without a failure, and plain Python confirmed all 415 `DIFFERENT` answers, 203 of them found by trying values (`python3 scripts/real_world.py --verify`).
- **Speed:** `diff` of a file with 10,000 `if`s takes 3 s, `blame` 4 s; the 2,724 tests take 2 to 3 minutes in CI, and 3 to 4 minutes with `python3 scripts/test.py` on a Windows laptop from a fresh clone.
- **Coverage:** 98% of the lines and branches in `src/`: `pip install -e ".[dev]"`, then `coverage run -m pytest && coverage report`. It takes under 3 minutes in CI and 12 on a Windows laptop. CI fails under 95%, and leaves out the three tests with a time limit, because tracing slows the code.
- **Planted bugs:** 19 of 19 caught by the tests (`python3 scripts/planted_bugs.py`).
- **Mutants:** 1,626 of 1,714 caught, 73 that can't change an answer, each with its reason, 15 missed (`python3 scripts/mutants.py --out docs/mutants.txt`, then `--retry --recheck`). Each mutant ran up to 40 of the tests that run its line, those that caught other mutants of its file first, without the random fuzz runs; one outside any function ran every test of its module, and one that the first 40 missed ran every test of its line. A Python that a test starts, such as `python -m flipline`, is mapped too, and a mutant that stops the tests from loading counts as caught. Of the 15 missed, 8 are in the newest code, the stand-in functions of the search, and have no test yet; 3 are in code that runs only off Windows, 2 are caught only by a test of how long matching takes, which counts only when it fails twice, 1 is the exit code 130 after Ctrl-C, and 1 is on a line no input reaches on Python 3.11. [docs/mutants.txt](docs/mutants.txt) has every mutant and what became of it.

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

The action installs nothing and runs Flipline with the runner's Python. `fail-on`, `verify` and `revisions` change what fails and what is checked, and its output `exit-code` is that of `flipline diff`: [the details](docs/COMMANDS.md#the-github-action). CI runs it on this repository (`uses: ./`).

## How AI tools were used

The idea for Flipline and the direction of the project are mine. Claude Code wrote most of the code and text, following my instructions. The commits show what changed, but not most of my part:

- **Starting point.** I brought the specification, the working rules and the build plan that the sessions started from.
- **Directing the work.** I decided what was built next, which sessions ran, and when to stop or change course, across several Claude Code sessions during the whole competition.
- **Outside criticism.** I collected many critical reviews of the project, had each point checked against the code, and chose what went in. Several real improvements started there, such as fewer `MAYBE` answers and the note about NumPy-like objects.
- **The specification.** Every change to `SPEC.md` during the build needed my approval. The commits tagged `[human]` record only those and similar decisions.
- **Quality and release.** I asked for strict reviews of finished versions, for the long random tests to be run and their findings fixed, and for no merge before the checks pass. I also chose the licence and what to publish.

The rules the sessions followed are in [docs/WORKING_RULES.md](docs/WORKING_RULES.md), and the plan in [docs/BUILD_STEPS.md](docs/BUILD_STEPS.md). Separate sessions had separate roles: builders wrote the code, a test writer wrote the matrix and command tests, an oracle session wrote the fuzz tests, and a reviewer read the result.

- The test writer and oracle sessions worked from `SPEC.md` in folders without `src/`. One exception: a two-line fix in `tests/oracle.py` was made by a session that had read the code.
- `--verify`, the playground and their tests, and the hostile-input and realistic tests, were written by one session that had read the code.
- Claude also coordinated the sessions, reviewed their changes and merged them, following the human's instructions.
- Of the commits tagged `[human]`, Claude drafted the wording of some of them. The other tags name the session role that made the change.

## Team

[manusingh090](https://github.com/manusingh090)

## Licence

Flipline is under the [MIT licence](LICENSE). The files in `tests/fixtures` come from Celery and Django and keep their own licences, which are next to them.
