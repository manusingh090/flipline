# Tests and measurements

The details behind the [README](../README.md): every guarantee with the tests that check it, the edge cases, what Flipline refuses to guess, the real output for each case under "Not handled", how to run the tests, and the numbers with the commands that measured them.

## Guarantees and the tests behind them

| Guarantee | Test |
|---|---|
| `DIFFERENT` comes with an input that gives different answers in real Python | `test_verdicts_hold_in_real_python`, `test_case_55_replay` |
| `--verify` accepts a correct input and refuses a wrong one, and never runs your code | `test_verify_confirms_every_kind_of_witness`, `test_verify_refuses_a_wrong_witness`, `test_verify_loads_nothing_from_the_current_folder`, `test_verify_never_runs_a_call_of_the_condition` |
| `SAME` holds in plain Python for every combination of tricky values: `NaN`, `-0.0`, infinities, `None`, `True`, `""`, `[]`, `{}`, `()`, objects that count as false | `test_same_holds_on_every_tricky_value`, which does not import Flipline's value model, and `test_the_values_find_known_differences` |
| The same on 14,000 random pairs written the way two judges wrote their own test: every `SAME` holds on a fixed list of values, every `DIFFERENT` input gives the answers shown | `test_judge_fuzz`, which imports only `check` |
| On 2,000 seeded random pairs (20,000 in the slow run), relations that need no expected verdict: swapping the two sides keeps the verdict, and a witness found by enumeration stays the same input with its two answers swapped; a condition against itself or itself in brackets is `SAME`; renaming every variable keeps the verdict; `a and True`, `True and a`, `a or False` and `not not a` in place of `a` keep it; a larger budget never turns `DIFFERENT` into anything else, nor `SAME` into `DIFFERENT` | `test_relation` and `test_relation_slow` in `tests/test_metamorphic.py` |
| A `SAME` that orders a name against a number says that `complex`, `Decimal` and `Fraction` are not checked | `test_check_note_for_a_name_ordered_against_a_number` |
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

Realistic conditions with several variables, such as an access guard that loses its brackets or a retry limit that is off by one, are in `tests/test_real_bugs.py`. Each row below names the tests that check it. Rows called `test_case_<n>` are row `n` of the edge-case matrix in [SPEC.md](../SPEC.md), section 10.

| Group | Example | Tests |
|---|---|---|
| NaN and negation | `x < 5` against `not x >= 5` differ only for `NaN`; `x == x` is false for `NaN` | `test_case_2_only_nan`, `test_case_5_negated_comparison`, `test_case_6_self_equality`, `test_case_71_every_witness_is_nan`, `test_case_104_nan_note_with_one_witness`, `test_only_nan_separates_a_negated_comparison` |
| Literals | `0` against `False` and `x and 0` against `False` are `SAME` with no assumption; `1 < "a"` and `[] in {1}` raise `TypeError` | `test_case_116_constant`, `test_case_117_constant_operand`, `test_case_118_comparison_of_constants`, `test_case_119_constant_comparison_raises`, `test_literal_operands_are_pythons_own` |
| `bool()` and literals that raise | `bool(x)` against `not not x` is `SAME`; `x in {[]}` and `x == 1/0` against `False` are `DIFFERENT (crash)`, with `TypeError` and `ZeroDivisionError`; in `x.a == 1/0` the left side fails first. `bool(x) == True`, `x == 9**9**9` and `x + 1 == 1/0` stay unknown parts | `test_bool_stands_for_its_operand`, `test_bool_compared_with_a_literal_stays_an_unknown_call`, `test_comparison_with_a_raising_literal_gives_its_error`, `test_verify_confirms_each_raising_comparison`, `test_left_operand_is_evaluated_first`, `test_parts_that_stay_unknown`, `test_blame_needs_the_operand_of_bool` |
| `if`-expressions and chains | `x if x else y` against `x or y`, and `0 <= i < len(a)` and `a < b < c` against their steps joined with `and`, are `SAME`; `x if y else z` against `y and x or z` differs for `x=False, y=True, z=True`; `x < 1 < "a"` raises `TypeError` for `x=0`; with a call in the middle (`a < f(x) < c`) a chain stays one unknown part; 60 nested `if`-expressions answer at once | `test_same_pairs`, `test_if_expressions_that_differ`, `test_chain_with_a_raising_literal_step`, `test_call_in_the_middle_keeps_the_chain_whole`, `test_sixty_nested_if_expressions_are_quick`, `test_case_95_mixed_chain`, `test_blame_gives_what_python_gives`, `test_a_rewritten_chain_gives_what_python_gives` |
| Neighbouring floats | no `int` or `float` lies between `1.0` and `1.0000000000000002`, so `x > 1.0` and `x >= 1.0000000000000002` are `SAME` | `test_case_44_neighbouring_floats`, `test_nothing_lies_between_neighbouring_floats`, `test_case_34_huge_float`, `test_case_35_infinity` |
| Ints past 2^53 | `x > 9007199254740993` against `x >= 9007199254740994` is `SAME`; an int above every float is still exact | `test_case_45_ints_past_2_to_53`, `test_big_ints_are_exact`, `test_case_113_int_past_every_float` |
| Short-circuit crashes: `AttributeError` | a `None` guard moved after `x.flag`, or a `None` inside a path | `test_case_11_guard_after_use`, `test_case_96_none_inside_path` |
| Short-circuit crashes: `KeyError` | `data["a"] and data["b"]` against the reverse order | `test_case_40_missing_key` |
| Short-circuit crashes: `TypeError` | `0 < x < 1` with text, `x < 5 or x is None` with `None`, `len(x)` of `False` or `True` | `test_case_4_text_before_fraction`, `test_case_87_none_check_after_use`, `test_case_78_length_of_bool`, `test_case_93_truthy_without_length` |
| Unhashable values in sets | `x in {1, 2}` raises `TypeError` for `[]`, `x in (1, 2)` does not | `test_case_41_unhashable_in_set`, `test_case_52_not_in_set`, `test_case_105_length_and_set`, `test_case_111_set_and_key` |
| Objects that count as false | `x.a and x` against `x.a` differs for an object with `a=True` that is false; `len(s)` raises for a false object without a length | `test_case_114_object_that_counts_as_false`, `test_case_121_false_object_without_length`, `test_an_object_used_alone_also_counts_as_false`, `test_replay_defines_the_false_class_when_used` |
| Numbers and text with attributes | `x > 0 and x.real == 5` is `UNSUPPORTED`, since no stand-in object is also a number | `test_case_115_number_or_text_with_steps`, `test_numbers_compared_with_keyed_values_are_unsupported` |
| Nested paths | `self.user.age`, `self.user["x"]`, objects and dicts with each child missing in turn | `test_case_32_attribute_path`, `test_case_92_attribute_then_key`, `test_case_36_two_attributes`, `test_case_83_int_key`, `test_case_98_attribute_and_key`, `test_five_children_give_all_present_and_each_one_missing` |
| Custom objects | 13 `SAME` pairs on nine classes with their own `==`, `!=`, ordering, truth value or length: 8 pairs give the same outcome on both sides for all nine (`not (x or y)` against `not x and not y`, `1 < x < 3` against `x > 1 and x < 3`); 5 don't (`x != None` against `x is not None` when `==` is always true, raises or gives an array; `x and x` against `x` when the truth value changes) | `test_same_holds_for_these_hostile_objects`, `test_same_fails_for_some_hostile_objects`, `test_not_handled_custom_equality_can_make_same_wrong` |
| Hostile input | a million characters, `not` 5,000 times, null bytes, random text, too many cases, a length of 10^10 | `test_case_50_huge_condition`, `test_case_22_deep_nesting`, `test_case_23_bad_input`, `test_case_20_over_budget`, `test_case_33_length_too_large`, `test_hostile_condition_never_crashes`, `test_random_text_never_crashes` |
| Shallow clones | `blame` says the history is cut short; `diff` asks for `git fetch --unshallow` | `test_case_47_shallow_clone`, `test_case_85_diff_in_shallow_clone`, `test_shallow_clone` |
| Merge commits | a flip made on a merged branch shows at the merge, on the first-parent line | `test_case_64_merge_commit`, `test_a_flip_on_a_merged_branch_shows_at_the_merge`, `test_file_history_follows_renames_and_first_parents` |
| Renamed files | `blame` goes on before the rename; `diff` compares the old path with the new one | `test_case_66_file_rename`, `test_case_76_renamed_file`, `test_a_multi_line_condition_and_a_renamed_file` |
| Odd file names and encodings | names with escape codes, newlines, `*` or `[1]`; Latin-1 with a coding cookie; invalid UTF-8 | `test_file_names_that_are_not_plain_text`, `test_a_path_is_never_a_pattern`, `test_case_86_source_encodings`, `test_encodings` |
| `diff --format github` on a file name and a condition holding `::error::` and line breaks | one escaped `::notice` line; neither can end the command and start its own | `test_format_github_cannot_be_written_into_by_the_analysed_code`, `test_format_github_writes_a_command_for_each_condition_to_look_at` |
| A `git` program planted in the project | a `git` program in the analysed folder is never started; a slow `git` is stopped after the timeout | `test_a_git_program_in_the_analysed_folder_never_runs`, `test_case_67_git_timeout`, `test_the_analysed_project_is_never_run` |

## When Flipline refuses to guess

| Input | Answer | Test |
|---|---|---|
| Not a condition: empty, `a and`, `if x:`, `a = 1`, null bytes | error with line and column, exit code 64 | `test_not_a_condition` |
| `:=`, `await`, `yield`, `lambda`, comprehensions | `UNSUPPORTED`, names the part and its place | `test_unsupported_syntax_is_named` |
| 500 nested brackets, 20,000 `or`s, a number of 100,000 digits | `UNSUPPORTED`, at once | `test_too_big_is_refused` |
| A whole number of 4,301 digits, in `check` or in a file given to `diff` (Python itself refuses it) | `UNSUPPORTED: number too long (over 4,300 digits)`; 4,300 digits still work | `test_check_number_of_many_digits`, `test_a_number_python_refuses_makes_its_condition_unsupported` |
| A condition of 200,000 characters, or a `match` statement, in a file given to `diff` | `UNSUPPORTED: input too long` for that condition; the `if`s inside `match` cases are compared | `test_huge_condition_in_a_file`, `test_match_statement_in_a_file` |
| A changed file that does not parse, or is over 5 MB | listed as skipped, exit code 3 | `test_diff_skipped_file_alone_exits_3` |
| 35 independent variables (34 billion cases) | `UNKNOWN: over budget`, in under a second | `test_too_many_cases_is_unknown_at_once` |
| `v0 or v1 or ... or v19` against `v0` (a million cases) | `DIFFERENT`, found among the 20,000 simplest cases | `test_case_120_short_search_over_budget`, `test_over_budget_the_simplest_cases_are_still_tried` |
| `len(x) > 10000000000` | `UNKNOWN`, such a value can't be built | `test_a_length_no_computer_can_build` |
| `f(x)` against `g(x)`, or `eval(x)` against `x` | `MAYBE`, the call is never run: a call on one side only, or a built-in, gets no stand-in | `test_an_unknown_part_gives_maybe`, `test_case_125_no_stand_in` |
| `x.pop()` against `not x.pop()` | `DIFFERENT` for `x=N(pop=(lambda *a, **k: 0))`: a stand-in of Flipline's own, never the real `pop` | `test_a_method_gets_a_stand_in_and_never_runs`, `test_case_124_stand_in_method` |
| `is_valid(x) and y` against `y and is_valid(x)` | `SAME`, and prints that it assumes a fixed answer of `is_valid(x)` | `test_same_with_a_call_always_prints_its_assumption` |
| Two old conditions that could both be the changed one | `UNKNOWN: ambiguous condition match` | `test_diff_unmatched_conditions_exit_code` |
| 10,000 conditions `x > <i>` in one function, all changed to `>=` | the same `UNKNOWN`, in about 3 s: above 250,000 comparisons the similarity rule is skipped | `test_thousands_of_edited_conditions_on_one_name_are_listed_at_once`, `test_similarity_pairs_up_to_250000_comparisons` |
| One condition removed and one added, too unlike to pair and with no part in common | `diff`: `UNKNOWN: possibly rewritten, not compared`; `blame`: `possibly rewritten from: <condition>` | `test_the_only_conditions_left_without_a_shared_part_stay_apart`, `test_a_rewritten_condition_names_what_it_may_come_from` |
| A file that is not Python, next to one that is | the first is listed as skipped, the second is compared | `test_files_that_are_not_python_text` |
| A missing folder, no repository, no commits, an unknown revision | one error line, exit code 66 | `test_places_that_are_no_repository`, `test_a_repository_without_commits`, `test_bad_revisions_and_places` |
| Any error, with `--json` | the same error line and exit code, and `{"verdict": "ERROR", "error": ..., "exit_code": ...}` on stdout | `test_errors_with_json`, `test_internal_error_with_json` |

## Not handled: the real output of each

The list itself is in the [README](../README.md#not-handled). Here is what Flipline prints for each, cut with `...`:

```
$ flipline check 'len(d) > 0 and d["a"]' 'd["a"]'
UNSUPPORTED: d used both with len() and with a key: d["a"] at line 1, column 16
$ flipline check 'x in {"a": 1}' 'x == "a"'
MAYBE (membership)
...
  assumes x in {'a': 1} gives a fixed yes/no without error
$ flipline check 'x in ""' 'x == ""'
MAYBE (membership)
...
  assumes x in '' gives a fixed yes/no without error
$ flipline check 'x in [[]]' 'x == []'
MAYBE (membership)
...
  assumes x in [[]] gives a fixed yes/no without error
  assumes x == [] gives a fixed yes/no without error
```

The last two pairs agree whenever both sides answer, yet Flipline can only say `MAYBE`. When one of the values it tries shows a difference, the answer is `DIFFERENT` as usual:

```
$ flipline check 'x in ""' 'False'
DIFFERENT (membership)
  x=""
  old: True
  new: False
...
  note: found by trying values
```

`x in {}`, `x in set()`, `float("nan")`, `float("inf")`, arithmetic on number literals and a step between two literals in a chain are no longer on this list: they stand for their value. Nor is a comparison with a literal that always raises (`x == 1/0`, `x in {[]}`), which gives that error, nor `b if a else c` in a yes/no position, which is a condition on its three parts, nor a chain that is its steps joined with `and` (`x < 1 < "a"`, `0 <= i < len(a)`). That doesn't make them simply `False`. A list can't be hashed, text can't be compared with a number, and in a chain `x` is compared first:

```
$ flipline check 'x in set()' 'False'
DIFFERENT (crash)
  x=[]
  old: ERROR(TypeError)
  new: False
...
$ flipline check 'x > float("nan")' 'False'
DIFFERENT (crash)
  x="a"
  old: ERROR(TypeError)
  new: False
...
$ flipline check 'x < 1 < 0' 'False'
DIFFERENT (crash)
  x="a"
  old: ERROR(TypeError)
  new: False
...
$ flipline check 'a if c else b' 'a'
DIFFERENT (boundary)
  c=False, a=False, b=True
  old: True
  new: False
...
$ flipline check 'x < 1 < "a"' 'False'
DIFFERENT (crash)
  x=0
  old: ERROR(TypeError)
  new: False
...
$ flipline check 'x == float("nan")' 'False'
SAME
  checked 8 cases
  note: holds for built-in values, not for objects with their own == or truth value, such as NumPy arrays
$ flipline check 'x > 2**64' 'x >= 2**64 + 1'
SAME
  checked 9 cases
  note: holds for int, float and bool, not checked for complex, Decimal or Fraction
```

## Testing it yourself

| Command | What it does | Time |
|---|---|---|
| `python3 scripts/test.py` | makes `.venv` if it is missing and installs `.[test]` into it; then runs each test file in a pytest of its own, as many at a time as the computer has processors, at most 16 (`tests/unit` as one, and the one long test of `test_fuzz.py` apart from the rest of the file). The slowest files are each spread over 2 to 6 pytests, each running every Nth test, and the files with a test of about a minute start first. Then the 17 tests that check how long something takes, and `test_hostile.py`, whose fixture does, run alone at the end. One line per file, the full output of a file that fails, and a total that must equal what `pytest --collect-only` finds, or the run fails. `--quick` runs seven files (600 tests); `--all` adds the 26 slow parts, each in a pytest of its own; other arguments go to one pytest. CI's fresh-clone job runs it | On the laptop from a fresh clone on 21 December: 170 s, against 192 s for eight files at a time just before; about 25 s of each is making `.venv` and installing. Later that day the same run took 236 s, 83 s of it for the tests that check time, against 41 s in the first run: the laptop's speed varies by that much. `--quick`: 22 to 34 s over three runs (25 s earlier that day; 17 s on 20 December). Before the files ran side by side: 528 s |
| `python3 -m pytest` | the same 2,689 tests in one process, all but the slow fuzz run | 2 to 3 minutes in CI, on Python 3.11, 3.12, 3.13 and 3.14; 5 to 9 minutes on a Windows laptop: 503 s for 2,322 tests from a fresh clone on the afternoon of 20 December, 320 s for 2,127 tests that morning, 533 s for about as many the night before, when the laptop was short of memory (626 s for 1,919 tests before most of them ran the command in the test process) |
| `python3 -m pytest tests/test_hostile.py -v` | 64 tests with hostile input and broken repositories | 4.4 s in CI, together with the 43 `--verify` and realistic tests |
| `coverage run -m pytest && coverage report` | after `pip install -e ".[dev]"`: the same tests, counting the lines and branches of `src/` they reach; 98% on 19 December | 158 s in CI, where it fails under 95% and leaves out the tests with a time limit: a second for `test_too_many_cases_is_unknown_at_once`, 5 s for `test_huge_condition_in_a_file`, which tracing once pushed to 5.05 s in CI; 12 minutes on a Windows laptop |
| `python3 -m pytest -m slow` | compares 120,000 random condition pairs with Python's `eval`, including the label, order and notes of the inputs shown | 21 minutes on the laptop with its 20 parts split over 3 processes, on 20 December. One pair part (7,500 pairs), `python3 -m pytest -m slow "tests/test_fuzz.py::test_verdicts_hold_in_real_python_at_length[0]"`, takes 164 s on the laptop alone and 198 s beside two others. In CI, that part and one soundness part run on every push to `main`, in about 2 minutes, and all 20 parts can be started by hand |
| `python3 scripts/planted_bugs.py` | plants 19 bugs in a copy of the source, one at a time, and checks that the tests notice | 57 s in CI, in a job of its own; 70 s on the laptop |
| `python3 scripts/mutants.py` | changes `src/` in every place where a small change fits, 1,656 changes, one at a time, and runs the tests that run the changed line; writes each result with `--out`. Needs `pip install -e ".[dev]"` for coverage | over an hour on the laptop with 16 workers, over several sittings: results are kept in `.mutants/` and a run that is stopped goes on where it was |
| `python3 scripts/check_all.py` | ruff, `ruff format --check`, `mypy --strict src`, the README examples and the playground bundle check at the same time, then the tests, then the planted bugs; one line for each with `OK` or `FAILED` and the seconds, the full output of a failed one, and exit code 1 if any failed. Without `pip install -e ".[dev]"` it says `skipped` for the tools it lacks. | 6 and a half minutes on the laptop on 20 December: 9 s for the quick checks, 321 s for the tests, 54 s for the planted bugs; 10 minutes on 19 December |
| `python3 scripts/check_readme.py` | runs every `$ flipline` example in the README and in this file, and compares the output with the one shown | 13 s on the laptop |
| `python3 -m pytest tests/unit/test_action.py` | runs the step of `action.yml` with bash, as GitHub does, on a small repository: the exit codes, each `fail-on`, refused inputs, and a `flipline` package planted in the checked repository, which must not be imported. CI's `action` job also runs it with `uses: ./` on a commit of this repository | 20 s on the laptop |
| `bash scripts/acceptance.sh --quick` | fresh clone and environment, the hostile-input, `--verify` and realistic tests, the README examples, then each command for real | 14 s in CI |
| `bash scripts/acceptance.sh` | the same with all tests | |

## Numbers

Measured on 19 December 2026 with Python 3.11 on one Windows laptop.

- **Random pairs:** the slow fuzz run found one wrong answer: a `SAME` that missed an object which counts as false and has no length. It is fixed and is row 121 of the matrix. After the fix, all 20 parts passed: 120,000 pairs with no wrong answer.
- **Performance:** a file of 20,000 lines with 10,000 `if`s takes 3 s for `diff` of a commit that changes one of them, and 4 s for `blame` on that line (`test_ten_thousand_conditions_in_one_file`).
- **Coverage:** 98% of the lines and branches in `src/`, measured in CI, which fails under 95%.
- **Planted bugs:** 19 of 19 caught. They include `>=` evaluated as `>`, `NaN` never tried, every object counted as true, a literal treated as unknown, and a missing assumption.
- **Real commits:** `python3 scripts/real_world.py --commits 500 --jobs 5 --verify django celery pytest flask black httpx requests scrapy` ran `flipline diff` on the last 500 commits touching `.py` files of each project, 4,000 in all, without a failure. With `--verify`, plain Python confirmed all 415 `DIFFERENT` answers, 203 of them found by trying values with stand-in functions (SPEC.md 5.4), measured on 21 December with `--jobs 6`; the slowest commit took 21.4 s. Before the stand-in functions, the same commits gave 351 `DIFFERENT` answers, 139 found by trying values, and 494 `MAYBE`; that run took 13 minutes on the laptop on 20 December. It needs a clone of each project in the current folder, made with `git clone --no-checkout`. A smaller sample runs with the normal tests and needs no network: `test_diff_of_every_real_commit` runs `diff` on every bundled version of the Celery and Django files, and `test_every_real_condition_agrees_with_itself` checks each of their conditions against itself.

Three real changes, as Flipline reports them:

| Commit | Before | After | Input where they differ |
|---|---|---|---|
| Django `4996eaa7b5` | `batch_size is not None and batch_size < 0` | `batch_size is not None and batch_size <= 0` | `batch_size=False`, which counts as `0` |
| Celery `b32915afe` | `self.host and self.port` | `self.host and self.port and (self.port != 8091)` | `self=N(host=True, port=8091)` |
| pytest `32f60ccfe` | `len(data) != 24` | `len(data) != 16` | `data="aaaaaaaaaaaaaaaa"` (16 letters) |

A difference is not always a bug: these three were intended. Flipline shows what changed, and you decide.

| Changed conditions | `SAME` | `DIFFERENT` | `MAYBE` | `UNKNOWN` | `UNSUPPORTED` |
|---|---|---|---|---|---|
| Django | 0 | 51 | 46 | 0 | 12 |
| Celery | 0 | 23 | 13 | 0 | 1 |
| pytest | 3 | 51 | 45 | 0 | 10 |
| Flask | 0 | 41 | 36 | 0 | 3 |
| Black | 5 | 89 | 135 | 0 | 19 |
| httpx | 0 | 44 | 47 | 0 | 0 |
| Requests | 0 | 63 | 41 | 0 | 1 |
| Scrapy | 1 | 53 | 67 | 0 | 8 |
| **Total** | 9 | 415 | 430 | 0 | 54 |

47% of these answers are `MAYBE` (54% before the stand-in functions), because real conditions are full of calls that Flipline does not run, many of them made on one side only or to built-ins such as `isinstance`. 203 of the 415 `DIFFERENT` answers contain calls or parts such as `a < b` and were found by trying real values, with a stand-in for each function that both versions call. By what they contain, the 908 changed conditions split like this:

| Part | Count | Share |
|---|---|---|
| no unknown parts, so the answer is definite or over budget | 215 | 23.7% |
| only unknown calls | 285 | 31.4% |
| other parts treated as a fixed yes/no (`a < b`, `x in "abc"`) | 354 | 39.0% |
| unsupported, mostly generator expressions and `:=` | 54 | 5.9% |

Conditions that were rewritten too much to pair up are not compared: `diff` listed 6,677 as added and 3,999 as removed, in 156 functions as `possibly rewritten`, in 218 as `ambiguous condition match`, and 92 as duplicate conditions. Before the rules for the same parts, the same shape and the only one left, the same commits gave 832 compared conditions instead of 908.

### `blame` on real bugs (BugsInPy)

[BugsInPy](https://github.com/soarsmu/BugsInPy) lists 501 real bugs of 17 Python projects, each with the commit that fixed it. `python3 scripts/bugsinpy.py BugsInPy clones --jobs 6` ran `diff` on every fix, and for every changed condition that came out `DIFFERENT`, `blame` from the fix back, with the witness as the case. It compares where the old answer began with what plain `git blame` names for that line before the fix, which is the commit the SZZ method (Śliwerski, Zimmermann and Zeller, MSR 2005) takes as the one that brought the bug in. Measured on 21 December 2026; 5 minutes on the laptop. Only BugsInPy's `bug.info` files are read, and nothing in the projects is run.

- **Most fixes add a check instead of changing one.** In the 501 fixes, `diff` found 477 added conditions, 165 removed, and 98 changed ones it compared: 22 `DIFFERENT`, 75 `MAYBE`, 1 `UNSUPPORTED`. The 22 are in 18 bugs.
- **The fix is always a flip.** For all 22, `blame` showed the fix as the commit where the witness's answer changed.
- **13 walks reached where the old answer began**, 12 where the condition was written and 1 at an earlier flip. 9 stopped before: 8 because the condition came from another function or file (`condition moved`), 1 because an older version used a name the witness does not give.
- **8 of the 13 name the same commit as plain `git blame`.** The other 5, checked by hand:

| Bug | Plain `git blame` names | Flipline names | Which is right |
|---|---|---|---|
| pandas-111 | `bb6135880e`, black formatting (quotes only) | `5f7e290b70`, which wrote the condition | Flipline: the formatting changed no answer |
| pandas-106 | `045880c29e`, which turned `if` into `elif` | `49c0023cd1`, where the code was moved into this file | Neither is the true start, but Flipline skips a change that kept the answer |
| luigi-14 | `3670b4fc9c`, "Fix pep8 issues" on a branch | `1a8460645d`, the merge of that branch | The same change; Flipline names where it reached the main line |
| luigi-9 | `6802a80896`, `len(x)` to `x` on a branch | `c88dc560da`, the merge of that branch | The same change, as above |
| tornado-4 | `1f45fc827a`, on a branch | `8516e6bbc7`, the merge of that branch | The same change, as above |

So on these bugs Flipline never named a commit that left the answer as it was, and plain `git blame` did so twice. The sample is small: 13 conditions.
