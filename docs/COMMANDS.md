# Flipline's commands in detail

The [README](../README.md#the-three-commands) has one example of each command; this page has every option, the inputs `blame` takes, and what each exit code means. `scripts/check_readme.py` runs the examples here too and compares their output.

The examples use a POSIX shell. Every command also takes `--json`, and `flipline --version` prints the version.

## `check`: do two conditions always agree?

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

## `diff`: what did a commit change?

The last commit of the small Celery repository from the [README](../README.md#the-celery-story). It also adds and removes other conditions, which `diff` lists too; this is the one from the story:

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

## `blame`: when did the answer change for this input?

See [the Celery story](../README.md#the-celery-story) in the README. `--case` gives the input, and `--rev` the revision that the line number refers to.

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

## Answers and exit codes

| Answer | Meaning | Exit code |
|---|---|---|
| `SAME` | every case agrees | 0 |
| `DIFFERENT` | a shown input gives different answers | 1 |
| `MAYBE` | they differ if a part that Flipline cannot evaluate gives the answers shown | 2 |
| `UNKNOWN` | Flipline cannot decide, and says why | 3 |
| `UNSUPPORTED` | the condition uses syntax Flipline does not handle, and it says which | 4 |

`diff` exits with the first of 1, 2, 3 and 4 that applies to any condition. It also exits with 3 for a skipped file (one that does not parse or is over 5 MB) and for conditions it cannot pair with certainty (`UNKNOWN: ambiguous condition match`, `possibly rewritten, not compared` or `duplicate conditions`). `blame` exits with 1 if the answer ever flipped. Errors use 64 (bad input), 66 (Git), 70 (a bug in Flipline) and 73 (a file such as the one for `--emit-test` can't be written). With `--json`, an error also prints `{"verdict": "ERROR", "error": ..., "exit_code": ...}` on stdout.

## The GitHub action

The workflow is in the [README](../README.md#using-it-in-ci). The action runs Flipline from its own files with the runner's Python (3.11 or later; add `actions/setup-python` for another), and installs nothing. Its inputs: `fail-on: maybe` also fails when Flipline can't tell, `fail-on: never` only reports, `verify: "true"` also runs each input in plain Python, and `revisions` names other commits. Its output `exit-code` is that of `flipline diff`: 1 for a changed answer, 2 to 4 for "cannot tell", 64 and above for an error, which always fails the step. CI runs it on this repository (`uses: ./`).

Since Flipline tries real values for parts such as `a < b` before it says `MAYBE`, the action fails on more pull requests than a check of the model alone would. Each failure comes with an input that shows the difference.

## Installing by hand

`scripts/test.py` does this for you. By hand:

```
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[test]"
python3 -m pytest
```

`.[test]` installs only `pytest` and `hypothesis`; `.[dev]` adds the linters and `coverage` that CI uses. `python3 scripts/check_all.py` runs the tests and every other check (linters, README examples, the playground bundle, planted bugs) and prints one line for each.

## On Windows

Use `python` instead of `python3`, and `.venv\Scripts\activate` to activate. The examples in this README and `scripts/acceptance.sh` are written for a POSIX shell, so run them in Git Bash or WSL. The printed `replay` command is quoted for a POSIX shell too; on Windows, `--verify` runs the same check without copying anything. In PowerShell all of it works as shown, except that Windows PowerShell 5.1 drops double quotes inside an argument: write the texts in `--case` with single quotes, as in `--case "exchange='', routing_key='xyz', exchange_type='fanout'"`.
