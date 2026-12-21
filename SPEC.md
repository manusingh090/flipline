# Flipline — Specification

This file is the contract. Code and tests are both written from it. If code and a test disagree, this file decides. If this file is unclear, stop and ask the human; do not guess.

## 1. Purpose

`git blame` shows who last changed a line. Flipline shows which commit changed what an `if` decides.

Flipline reads Python boolean conditions and answers three questions:

| Command | Question |
|---|---|
| `check` | Do these two conditions always agree? If not, give an input where they differ. |
| `diff` | What behaviour did this commit change in its conditions? |
| `blame` | For this exact case, at which commits did the answer flip? |

Flipline never imports or runs the user's project. It parses conditions with `ast` and evaluates them with its own evaluator.

**Promise:** `SAME` means every case in the value model (section 4) was checked. `DIFFERENT` always comes with an input that, run through real Python, shows the difference.

Competition: Code Olympics Winter Championship 2026, **Precision** lane.

## 2. Platform

- Python 3.11 or newer. Runtime: standard library only.
- Dev dependencies: `pytest`, `hypothesis`, `ruff`, `mypy`.
- Needs `git` on the PATH for `diff` and `blame`.
- Install: `pip install -e ".[dev]"`. All tests: `python -m pytest`. Slow fuzz run: `python -m pytest -m slow`.
- `eval`, `exec` and `compile` are forbidden in `src/`. Tests may use real `eval` as an oracle.

## 3. Supported syntax

A condition is one Python expression. Allowed nodes:

- `and`, `or`, `not`, brackets
- Comparisons `<`, `<=`, `>`, `>=`, `==`, `!=`, including chains of these operators only (`0 < x < 1`). In a chain, a step between two literals is decided at once. Ordering operators (`<`, `<=`, `>`, `>=`) need an `int` or `float` literal on the other side, not `True`, `False`, `None` or text. One side must be a reference (below), the other a literal. Exception: `x == x` / `x != x` (the same reference on both sides).
- `in` / `not in` with a reference on the left and a list, tuple or set of literals on the right (max 1,000 elements). `x in {}` and `x in set()` follow the rule for set literals, with no elements.
- `is` / `is not` with `None`, `True` or `False` on the right
- Literals: `int`, `float`, `str`, `True`, `False`, `None`, and unary minus on a number. `float("inf")`, `float("-inf")`, `float("nan")` and arithmetic on number literals stand for their value. The names `float` and `set` must not be used as variables in the pair.
- References: a name (`age`), followed by any mix of attribute steps and literal-key subscript steps (`self.user.age`, `data["event"]`, `items[0]`, `self.user["x"]`, `data["a"].b`), or `len(<reference>)`
- Any other call (`is_valid(x)`, `obj.check()`) as an **unknown call** (section 4.8)
- A bare reference or bare unknown call used for truthiness (`if x`, `if is_valid(x)`)
- A bare `True` or `False` as a whole condition or operand
- `bool(<operand>)` in a yes/no position stands for the operand, unless `bool` is used as a variable in the pair. A comparison with a literal operand that always raises is evaluated, and gives that error.
- `b if a else c` in a yes/no position is a condition on `a`, `b` and `c`, each in a yes/no position. Only the chosen branch is evaluated.
- A chain that has a step outside these rules stands for its steps joined with `and`, if every middle operand is a reference, a literal or `len()` of a reference. Otherwise it is one opaque part.

### 3.1 Opaque parts

Any other comparison or boolean operand that `check` cannot model, but that contains only names, attributes, subscripts, calls, literals, collections, arithmetic, f-strings and `if`-expressions, is an **opaque part**. Examples: `a < b`, `x + y > 10`, `s < "b"`, `x in "abc"`, `"." in name`, `x is SENTINEL`, `x < None`, `sys.version_info >= (3, 8)`. An opaque part is treated exactly like an unknown call (4.8): a yes/no answer keyed by its normalised text, with the same assumptions, so it can give `SAME` (assumption printed), `MAYBE`, or `DIFFERENT` when a tried input shows a difference (5.4).

A boolean operand without names and calls, made only of constants, unary minus, `not`, tuples, lists, sets, dicts and comparisons of these, is not opaque. Its value is the one Python gives, including an error (`1 < "a"` is `ERROR(TypeError)`). Arithmetic is included only where section 3 gives it a value: on number literals, unless it raises or is too large to compute.

Before keying, a single comparison between two operands that are not both literals is normalised: operands ordered by their `ast.unparse` text, operator mirrored to match (`b > a` becomes `a < b`). So `a < b` and `b > a` are the same opaque part. This rests on an assumption, because a class can define `__lt__` and `__gt__` that disagree. When the pair writes one such part both ways (`a < b` somewhere and `b > a` somewhere else), any verdict that depends on it also prints `assumes b > a gives the same answer as a < b`, with the spelling that was mirrored first. A part written only one way adds nothing.

Measured with `scripts/real_world.py` on the last 500 non-merge commits touching `.py` files in each of 8 popular Python repositories (Django, Celery, pytest, Flask, Black, httpx, Requests, Scrapy), 908 changed conditions: 23.7% have no unknown parts (so the answer is definite or over budget), 31.4% contain only unknown calls, 39.0% contain other parts treated as a fixed yes/no, and 5.9% are `UNSUPPORTED`. The README repeats this.

### 3.2 Unsupported

Only these are `UNSUPPORTED`, naming the node kind, source text, line and column. The text shown is its first 61 characters with each run of white space made one space, cut to 60 characters and followed by `...` when the text is longer than 60:

- `:=`, `lambda`, `await`, `yield`, comprehensions and generator expressions, starred expressions
- one root reached both by attribute and by key (`x.a` and `x["a"]` in the same pair)
- one reference used both with `len()` and with subscripts in the same pair
- one reference used both with `len()` and with attribute steps in the same pair (`len(x) > 0 and x.a > 1`): no candidate value has both a length and an attribute, so `SAME` could be wrong
- one reference used both in `in`/`not in` with a set literal and with attribute or key steps in the same pair (`x[0] == "#" and x in {"b"}`): the stand-in objects and dicts cannot be hashed, but real values often can, so `SAME` could be wrong
- one reference compared with an `int`, `float` or `str` literal (by `<`, `<=`, `>`, `>=`, `==` or `!=`, or by `in`/`not in` with a collection containing one) and also used with attribute or key steps in the same pair (`x > 0 and x.real == 5`, `x == "ab" and x[0] == "a"`): numbers and text have attributes and keys that no stand-in object or dict shares, so `SAME` could be wrong. Comparisons with `None`, `True` or `False` do not count.
- nesting deeper than 200 levels (checked before any recursion)
- a condition longer than 10,000 characters
- a number with more than 4,300 digits: `number too long (over 4,300 digits)`

Syntax errors, empty input and null bytes are input errors (exit 64), not `UNSUPPORTED`.

## 4. Value model

For each reference, `values_for(ref, uses) -> list[Value]` builds a finite list of candidate values, where `uses` is every way the reference appears in **both** conditions. `check` evaluates both conditions on every combination of candidates for every reference in either condition.

Each `Value` carries the Python value and its replay text (section 6.3).

The candidate lists from **every** rule in 4.1–4.9 that applies to any use of the reference, in either condition, are combined. For example, `x` used with both `len(x)` and `x in {1, 2}` gets the text lengths, `None`, `1` **and** the unhashable `[]` (row 105).

The final list has no duplicates: two candidates are the same when they have the same type and the same `repr` (all NaNs count as one). `0`, `0.0` and `False` are different candidates, because `is` and `type` tell them apart. The budget (5.3) counts the list after this step.

### 4.1 Numbers

Collect every number literal the reference is compared with. A unary minus is part of the literal: `x < -5` collects `-5`. Sorted, they split the number line into points (the literals) and open gaps (between them, below the smallest, above the largest). Every value in the same piece gives the same answer to every comparison with those literals. So the candidates are:

- each literal `c`, as given (int stays int, float stays float)
- the nearest values on each side of `c`: `c-1` and `c+1` for an int literal; `math.nextafter(c, -inf)` and `math.nextafter(c, inf)` for a float literal
- for every gap between neighbouring literals `a < b`: one int inside it if one exists, and one float strictly inside it if one exists (e.g. `0.5` between `0` and `1`; none between `1.0` and `1.0000000000000002`). The int is the one just above `a`, or just below `b` in the gap below the smallest literal, or `0` when there are no literals. The float is the first of `a + 0.5`, `b - 0.5`, the middle, the first float above `a` and the one after that which lies inside the gap and is not a whole number; if each of them inside is a whole number, the first of those
- `-inf`, `inf`, `0`, `NaN`

Ints are exact Python ints at any size. There is no 2^53 limit.

### 4.2 Text

For a reference compared with text literals via `==`, `!=`, `in`: each literal, `""`, and one text equal to none of them.

### 4.3 Truthiness and identity

When a reference is used alone (`if x`, `not x`) or with `==`, `!=`, `is`, add `None`, `True`, `False`, `0`, `""`.

If `==` or `!=` is used on it, also add `NaN`.

**Truth-only shortcut:** if in both conditions a reference is only ever used alone or under `not`, its candidates are just `True` and `False`.

### 4.4 Wrong-type probes

One wrong-type value per context, so a crash on only one side is found:

- numeric ordering (`<`, `<=`, `>`, `>=` against a number): add truthy text `"a"`
- `is True` / `is False`: add `1`
- membership in a **set** literal: add unhashable `[]`
- membership in `{}` and also in a set literal or `set()`: add `set()`, a set of each length that 4.9 adds a list for, and `{0}` if the reference is also used for truthiness. A set can't be hashed for `{}`, but a set looks a set up as a frozenset, so `set() in {}` raises `TypeError` where `set() in set()` is `False`.

### 4.5 `len(x)`

`x` is modelled as text. For each length literal `k`: text of length `k-1`, `k`, `k+1` (negative lengths dropped) and `""`. Plus, always, `None` and the truthy non-sized value `1`, both of which make `len()` raise `TypeError` but differ in truthiness (row 93). A length literal over 10,000 → `UNKNOWN: length too large`. Lists, tuples and dicts give the same `len()` and truthiness as text, so they add nothing beyond 4.9; the README says so.

### 4.6 Attribute and subscript paths

All paths that start at one root name form one tree. Every node of the tree that is followed by an attribute step is an object, replayed as `N(...)` where `N` is `types.SimpleNamespace`; every node followed by a key step is a dict. Paths may mix both (`self=N(user={"x": 1.5})`). Leaves take their own candidate lists from 4.1–4.5.

The same rules apply at **every** node of the tree, not only the root. Candidates for a node: `None` (always), the object or dict with all its children present, and versions with children missing:

- up to 4 children on a node: every present/missing pattern
- more than 4: all present, plus each one missing in turn; the verdict lists this as an assumption

### 4.7 Subscript keys

Keys are text or int literals, an int with or without a minus sign. Any other subscript, such as `d[1.5]` or `d[None]`, is an opaque part. A dict node additionally gets `{}` as a candidate. A reference used both with `len()` and with subscripts in the same pair (`len(items) > 0 and items[0] > 1`) is `UNSUPPORTED` in v1, because the text model for `len()` and the dict model for keys would conflict. A witness built as a dict is still a real Python input that shows the difference; with a real list, the same pair would raise `IndexError` where the dict raises `KeyError`, on both sides alike. `items[0]` means key `0`: lists and tuples, and therefore `IndexError`, are not modelled (section 13).

### 4.8 Unknown calls

Each distinct call text (normalised with `ast.unparse`) is an independent unknown with candidates `True` and `False`. Opaque parts (3.1) follow every rule in this section too. Same text means same answer. Same function with different arguments means independent answers. Unknown calls and opaque parts never raise and have no side effects, and are assumed independent of every other part of the condition. These assumptions are printed with any verdict that depends on them, naming each one (`assumes a < b gives a fixed yes/no without error`).

An unknown call used inside a comparison (`obj.count() > 3`) gets the candidates of 4.1–4.4 and 4.9 as if it were a reference, instead of `True`/`False`. It still counts as an unknown call for the `MAYBE` rule. When the verdict is `MAYBE` and an unknown call is compared only with int literals, Flipline also checks the pair once more with whole-number candidates only for that call, and adds the result as a note: `SAME if obj.count() returns whole numbers` or `DIFFERENT if ...` with that witness (row 81).

### 4.9 Extra candidates

Sections 4.3 to 4.7 alone can miss a real input and give a wrong `SAME`, or a wrong `only if` note. So these candidates are added, each only where the named uses of one reference occur in the pair:

- `in` / `not in` with a collection that is empty or contains `None`, `True` or `False`: the values of 4.3
- `==`, `!=`, `in` or `not in` with `True`: `2`
- membership in a set literal together with truthiness: `[0]`
- membership in a set literal together with `len()`: a list of every needed length, and an object with no attributes (`N()`)
- `len()` together with numeric ordering: `object()`
- the text literal `""` together with truthiness or `len()`: `()`
- `len()`: always a non-empty text, whatever it is compared with. A fraction or boolean compared with `len()` counts as a length literal, rounded down
- a dict used alone as well as by key: a non-empty dict with none of the keys
- `len()` together with truthiness: an object with no attributes that counts as false, replayed as `F()` (6.3)
- an object node of a tree (4.6), at the root or deeper, that is also used alone (`x.a and x`, `not x.user`): each of its object candidates once more as an object that counts as false, replayed as `F(...)` (6.3)

A text made for a length (4.5) never equals a text literal of the pair, unless it is `""`. A value chosen to stand for a gap (4.1) is never `0.0`, because `0.0` is false and the rest of its gap is true.

## 5. Evaluation and verdicts

### 5.1 Evaluator

`evaluate.py` walks allowed AST nodes only and uses Python's own operators (`operator` module). It has two modes: **model mode** for `check` (section 3 nodes; opaque parts and unknown calls take their candidate answer) and **concrete mode** for `blame` (section 8, wider set of nodes, real values). It must match Python exactly: left-to-right evaluation, short-circuit `and`/`or`, chained comparisons evaluated pairwise with short-circuit, truthiness via `bool()`.

It returns an `Outcome`: `Ok(True)`, `Ok(False)`, or `Err("<ExceptionTypeName>")`. A non-boolean result is converted with `bool()`.

### 5.2 What "agree" means

Two conditions agree on a combination when their outcomes are equal: the same boolean, or `Err` with the same exception type name. Error messages, side effects and timing are not compared. Flipline does not claim full Python equivalence.

### 5.3 Budget

The number of combinations is computed **before** enumerating: the product, over every reference and every distinct unknown call in either condition, of the length of its candidate list. A root with attributes or keys is one reference whose candidates are its whole object patterns (4.6, 4.7). If it exceeds the budget (default 200,000, `--budget N`), only the first 20,000 combinations in the order of 6.1 are tried. If one disagrees, it is reported as usual, without `only if` notes. Otherwise the verdict is `UNKNOWN: over budget (<count> cases)`. `SAME` is never given. Over the budget, a pair whose two conditions are the same is `SAME`, and prints `same condition on both sides` instead of the number of cases. Nothing is tried if one reference alone has more than 50,000 candidates. With a smaller `--budget`, the smaller number counts. Enumeration runs in simplicity order (6.1), so the first mismatches found are the simplest. It stops early as soon as both hold: (a) the requested number of witnesses is found, and (b) the `only if` notes of 5.5 are decided, which happens as soon as one disagreeing combination contains neither `NaN` nor a non-integer float (both notes are then false). Otherwise it goes through every combination, so a note is only ever printed after all combinations were checked. `SAME` always requires every combination. `check()` itself returns `UNSUPPORTED` and `UNKNOWN` verdicts; it does not raise for unsupported syntax.

### 5.4 Verdicts and exit codes

| Verdict / class | Meaning | Exit |
|---|---|---|
| `SAME` | All combinations agree. Always prints `checked <n> cases` (`checked 1 case` for one) and any assumptions (unknown calls, nodes with more than 4 children, one line for each node in the order of their paths). | 0 |
| `DIFFERENT` | A combination disagrees. Shows witness, both outcomes, kind label, replay command. | 1 |
| `MAYBE` | A disagreement exists, but the conditions contain unknown calls (4.8). Shows the combination and the assumed call answers. | 2 |
| `UNKNOWN` | Over budget, length too large, history lost, ambiguous match. Gives the reason. | 3 |
| `UNSUPPORTED` | Contains syntax outside section 3. Names the node, text, line, column. | 4 |
| input error | Bad command, syntax error, empty input, null byte, bad `--case`, `blame` line with no condition or more than one. | 64 |
| Git / file error | Not a Git repo, unknown commit, file missing. | 66 |
| internal error | A bug in Flipline. Prints `internal error, please report`; traceback only with `--debug`. | 70 |
| output error | A file or the output can't be written. | 73 |
| interrupted | Ctrl-C. Prints nothing. | 130 |

All error-to-exit mapping lives in `errors.py`. No command ever prints a raw traceback without `--debug`.

Error format: `error: <what> at line <l>, column <c>` (line/column omitted when not applicable).

A `SAME` verdict for a pair that orders a name against a number carries the note `holds for int, float and bool, not checked for complex, Decimal or Fraction`.

A `SAME` verdict carries the note `holds for built-in values, not for objects with their own == or truth value, such as NumPy arrays` if replacing one reference by one of five stand-in objects gives different answers in concrete mode. The stand-ins are Flipline's own. The note changes neither the verdict nor the exit code.

`MAYBE` rule: if no combination disagrees, the verdict is `SAME` (listing the unknown-call assumptions if any calls appear). If a combination disagrees and either condition contains an unknown call or opaque part, the verdict is `MAYBE`, unless the values tried below show a difference, because no runnable replay exists without the real function. Otherwise `DIFFERENT`.

Before `MAYBE` is given, `check` tries a fixed list of real values for the names, attributes and constant keys of the pair, evaluating both conditions for real, opaque parts included. If both give `True` or `False` and the answers differ, the verdict is `DIFFERENT` with that input. The list and its order are fixed, so the answer doesn't depend on the computer. If nothing is found, the verdict stays `MAYBE`.

**Stand-in functions.** When both conditions make the same calls (other than `len()` of a reference), compared by their normalised text, the function of each call gets a value of its own, if it is a name or a path of attribute and constant-key steps whose first name is not a Python built-in (`is_valid`, `self.is_in_memory_db`, `os.path.exists`): a stand-in function that takes any arguments and returns one value of the list, replayed as `(lambda *a, **k: <value>)`. The function and its arguments are evaluated before the call, as in Python, and only the stand-in ever runs. One function called with different arguments returns the same value. So `is_valid(x)` against `is_valid(y)` stays `MAYBE`, and so does `is_valid(x)` against `is_ok(x)`, where each call is on one side only: a renamed function would often answer alike. A DIFFERENT found with stand-ins also has the note `stand-in functions for <names>, each returning the value shown`, naming each function, sorted. No values are tried for a pair with any other call: a built-in (`isinstance(x, A)`, `hasattr(x, "a")`), a function that is not a name or path (`" ".join(a)`, `f(x)(y)`), a call with `**` arguments, or a function that is also used as a value or has steps of its own (`f and f()`).

**Holders.** A name or path used both on its own and with attribute or key steps (`x and x.a < y`, `d and d["k"]`) is tried first as the object or dict holding its steps, then, for an object, as the same object counting as false (`F(...)`, 4.9), then as each value of the list. When it is a plain value, the steps below it are left out of the input, as Python can't reach them.

No values are tried, and the verdict stays `MAYBE`, when either condition uses `is` or `is not` without `None`, `True` or `False` on one side (as in row 82), or uses a name or path with both attributes and keys.

The values, in this order: 0, 1, -1 and 2; each literal of the two conditions that is small (a text of at most 100 characters, a whole number of at most 64 bits, a tuple or list of at most 20 items that are each small), followed for a number by the numbers one lower and one higher, for a tuple or list by the same with its last number one lower and one higher, and then by a list holding the literal; then `""`, `"a"`, `None`, `False`, `True`, `1.5`, NaN, `"b"`, `"ab"`, `()`, `(0,)`, `("a",)`, `[]`, `[0]`, `["a"]`, `{}`, `{"a": 1}` and `{0: 1}`, each once. Each name, path and function has its own list: the values above, the stand-ins returning them, or the holders followed by them. Combinations go by the sum of their places, at most 4,000, fewer for a long pair or a smaller `--budget`; a DIFFERENT found this way has the note `found by trying values` and no assumptions.

### 5.5 Labels

Every witness carries one kind label explaining why it was chosen, picked from that witness's own values by the first rule that matches:

1. `crash` — exactly one side is `Err`
2. `missing key/attribute` — the witness contains a missing key or attribute
3. `NaN` — the witness contains `NaN`
4. `fraction` — the witness contains a non-integer float
5. `membership` — the differing comparison is `in`/`not in`
6. `truthiness` — every value in the witness is one of `None`, `0`, `""`, `False`, and each of those references is used alone in at least one of the two conditions
7. `boundary` — otherwise

When every disagreeing combination contains `NaN`, the verdict line adds `only if <var> is NaN`; when every one contains a non-integer float, `only for fractions`.

### 5.6 Several witnesses

`check --witnesses N` (1 to 20, default 1) keeps enumerating after the first mismatch, within the same budget, and shows up to N witnesses: first the simplest witness of each different label, then further witnesses by simplicity. No two shown witnesses are identical. 

### 5.7 Emitting a regression test

`check --emit-test PATH` writes a pytest file with one test per shown witness. Each test builds the witness values exactly as the replay does and asserts the outcome of the old and the new condition as found (`Err` as `pytest.raises` of that exception type). The file must pass under `python -m pytest PATH` with no import of Flipline. If PATH already exists: exit 64, file untouched. If the verdict is not `DIFFERENT`: no file is written, a one-line message says why, and the exit code follows the verdict.

### 5.8 Checking a witness (`--verify`)

`check --verify` and `diff --verify` run the replay program (6.3) of every shown `DIFFERENT` witness in a separate Python process, the one Flipline runs on, in isolated mode (`-I`), so that nothing of Flipline, the current folder or the analysed project can load. Each printed outcome must equal the reported one, and the two must differ.

- Text: one line per witness, after its replay: `  verified: OK, Python gives <old> and <new>`, or `  verified: FAILED, <what went wrong>`. A verdict without a replay gets `  verified: nothing to run, <verdict> has no replay`.
- JSON: two further keys, last in each witness and last of the keys of 6.4: `verified` (`true`, `false`, or `null` when there is no replay) and `verify_detail` (text or `null`). Without `--verify` neither key is present.
- A failed check means a bug in Flipline: exit 70, and `--emit-test` writes no file. Otherwise the exit code is the one without `--verify`.

A `DIFFERENT` pair contains no calls other than to Flipline's own stand-in functions (5.4), so this runs comparisons, attribute and key access, `len()` and those stand-ins on Flipline's own stand-in values, never code of the analysed project or a built-in function it calls.

## 6. Output

### 6.1 Witness choice

Among disagreeing combinations, show the simplest: rank each value `bool` < `int` < `str` < `None` < object/dict/list < non-integer float < `inf` < `NaN`, then smaller absolute value, then shorter text. Among objects and dicts, those without an object that counts as false (4.9) anywhere in them come first, then those with fewer missing children (at any depth), then those with the smaller sum of their children's ranks. Compare combinations by the sum of ranks. Ties are broken by comparing, variable by variable in sorted name order, the replay texts as plain strings. Enumeration order follows this exact ordering, so the first mismatch found is the simplest and the order is fully deterministic.

### 6.2 `check`

```
$ flipline check "not (age < 18 or banned)" "age > 18 and not banned"
DIFFERENT (boundary)
  age=18, banned=False
  old: True
  new: False
  replay: python3 -c '<replay program>'
```

With more than 12 names, the text output shows the names whose value isn't the most common one, and the others together (`and 299 more names are False`), at most 12 in all. The replay, the emitted test and `--json` always hold every name.

### 6.3 Replay

The replay is one `python3 -c` command, always spelled `python3` so the output is the same on every machine. Its program:

1. defines `N = types.SimpleNamespace`, a helper `r(f)` that returns `f()` or `ERROR(<TypeName>)` on exception, and, only when a witness value contains an object that counts as false, `F = type("F", (N,), {"__bool__": lambda s: False})`
2. assigns each witness variable using its replay text (`float("nan")`, `float("inf")`, `N(age=18)`, `F(a=True)`, `{"event": ""}`)
3. prints `r(lambda: <old>)` and `r(lambda: <new>)` on two lines

A test runs every printed replay with `subprocess` and checks the two printed lines differ and match the reported outcomes.

### 6.4 `--json`

Every command accepts `--json`, indented by two spaces. Keys, always present (null when not applicable): `verdict`, `label`, `witness` (variable → replay text), `old`, `new`, `assumptions` (list), `reason`, `replay`, `cases_checked` (int, or `null` when nothing was enumerated), `notes` (list of text), `witnesses` (list of objects with keys `label`, `witness`, `old`, `new`, `replay`, in the order shown). The top-level `label`, `witness`, `old`, `new` and `replay` are always identical to `witnesses[0]`'s, or `null` when the list is empty. `diff` and `blame` wrap these per item, plus `file`, `line`, `commit`, `date`. Key order is fixed. List keys (`assumptions`, `witnesses`) are always lists, `[]` when empty, never `null`; every other key is `null` when it does not apply (for example `witness`, `old`, `new`, `label` and `replay` on `SAME`, `UNKNOWN` and `UNSUPPORTED`).

With `--json`, an error prints an object with the keys `verdict` (`ERROR`), `error` and `exit_code` to standard output. The message on standard error and the exit code don't change.

### 6.5 Determinism

Same input, same output, byte for byte, every run.

## 7. `diff`

`flipline diff <commit> [--repo PATH] [--json] [--verify]`
`flipline diff <rev1>..<rev2> [--repo PATH] [--json] [--verify]`

The first form compares `<commit>` with its first parent. The second compares any two revisions (commits, branches, tags): only the two end states matter, so a condition changed and later changed back is not reported. Changed files come from `git diff --name-status -M <rev1> <rev2>`; a renamed file is compared old path against new path. An unknown revision → exit 66. Any other form (`a..b..c`, `a...b`, empty side) → exit 64.

`--format github` prints one GitHub workflow command for each reported condition: `warning` for `DIFFERENT`, `notice` for the others, with the file and line. It can't be combined with `--json`.

In both forms, for each changed `.py` file (max 5 MB), read both versions with `git show`, parse with `ast` (a file that does not parse is reported and skipped), collect every `if`, `elif` and `while` test with its enclosing function's qualified name (`Class.method`, nested functions included; module level is `<module>`).

**Pairing, per function:**

1. Pair conditions whose normalised text (`ast.unparse`) is identical. If one text occurs several times, pair by order only when old and new have the same count; otherwise `UNKNOWN: duplicate conditions`.
2. Pair conditions that have the same parts in another order: the operands of every `and` and `or`, flattened and sorted by text, are equal. Only if that form occurs once among the unpaired conditions on each side.
3. Pair conditions that are equal apart from comparison operators and literals, if that shape occurs once among the unpaired conditions on each side.
4. Pair the rest by `difflib.SequenceMatcher(None, a, b).ratio()` on normalised text: a pair is accepted only if its ratio is ≥ 0.6 and beats every other candidate for either side by ≥ 0.1. The similarity rule is skipped if the unpaired conditions of one function would need more than 250,000 comparisons.
5. If one unpaired condition is left on each side of the function and both contain the same comparison or operand, pair them.
6. Unpaired conditions are listed as `removed` / `added`. If both sides of a function have unpaired conditions, add `UNKNOWN: ambiguous condition match`. If exactly one condition is unpaired on each side, the line is `UNKNOWN: possibly rewritten, not compared` instead of `UNKNOWN: ambiguous condition match`. The lines `possibly rewritten, not compared` and `ambiguous condition match` carry the line number of the first added condition.

Each pair with different text is run through `check` and reported with file, new line number, old text, new text and the verdict. An `UNSUPPORTED` or `UNKNOWN` pair is reported the same way, with its reason line in place of a witness. Identical pairs are not reported. A file over 5 MB is reported as `skipped: file too large`; a file that does not parse as `skipped: does not parse at line <l>`; other files are still processed.

**Exit code:** 1 if any pair is `DIFFERENT`; else 2 if any `MAYBE`; else 3 if any `UNKNOWN`, ambiguous match or skipped file; else 4 if any `UNSUPPORTED`; else 0 (including a commit with no condition changes). Errors use 64/66/70 as in 5.4.

When nothing changed, `diff` prints `no if, elif or while condition changed`.

```
$ flipline diff 767e6b994 --repo ./celery
celery/app/amqp.py:524  AMQP._create_task_sender.send_task_message
  old: not exchange or not routing_key and exchange_type == 'direct'
  new: (not exchange or not routing_key) and exchange_type == 'direct'
  DIFFERENT (boundary)
    exchange=False, routing_key=False, exchange_type=False
    old: True
    new: False
```

## 8. `blame`

`flipline blame <file>:<line> --case "<assignments>" [--repo PATH] [--rev REV] [--json]`

The line refers to the file at `--rev` (default `HEAD`). The line must be the line of an `if`, `elif` or `while` keyword; otherwise (a plain statement, a line in the middle of a multi-line condition, a line past the end of the file) exit 64 naming the line. Python allows at most one such keyword per line. Multi-line conditions are found by the line of their keyword.

**Case syntax:** comma-separated `name=value`, parsed with Flipline's own parser (no `eval`). Allowed values, and answers for unknown calls written as `<call text>=True|False`: literals, `float("nan")`, `float("inf")`, `float("-inf")`, `N(attr=value, ...)`, dict and list literals. A name that no visited version of the condition uses, a name the condition at `--rev` needs that is missing, or any other value form → exit 64 naming it.

**Walk:**

1. If the repo is shallow (`git rev-parse --is-shallow-repository`), return `UNKNOWN: history truncated, run git fetch --unshallow`.
2. List commits that touched the file, newest first, following first parents and renames (`git log --first-parent --follow --format=%H %cs -- <file>`), max 2,000.
3. At each commit, find the same condition: same enclosing function qualified name, then the same pairing rules as `diff` (section 7: identical text, the same parts, the same shape, ratio ≥ 0.6 with a 0.1 margin, the only one left) against the condition tracked from the newer commit.
4. Evaluate the case on it. An outcome different from the next newer commit's is a flip.
5. A condition at some commit that contains an unknown call is evaluated with the answer given in `--case` by exact call text (`'is_valid(x)=True'`). If the case gives no answer for it, the walk stops there with `UNKNOWN: needs an answer for is_valid(x) at <commit>`, naming every missing call, so the user can rerun with it. If a condition at an older commit needs a name that the case does not give, the walk stops there with `UNKNOWN: needs a value for limit at <commit>` (row 112). A condition that is `UNSUPPORTED` at a commit stops the walk there with reason `unsupported at <commit>: <what>`.
6. Stop with a reason when: the condition was introduced (found in no older commit — `introduced`), the function is gone (`UNKNOWN: condition moved`), the file is missing (`file not present`), the match is ambiguous (`UNKNOWN: ambiguous condition match`), or the limit is reached. If the older version of the function has an unpaired condition, the reason is `possibly rewritten` instead of `introduced`, followed by `from: <condition>` if there is exactly one.

Each file version is identified by its blob id (`git rev-parse <commit>:<path>`) and parsed at most once per blob id, so a walk over many commits does not re-parse unchanged files. If `git` is not on the PATH: exit 66, `git not found`.

**Concrete evaluation:** `blame` evaluates one known case, so it does not need the value model and uses the evaluator's concrete mode, which also handles comparisons between any operands, arithmetic (`+ - * / // % **`, unary minus), `in` with any container value, `is` with any value, and `if`-expressions, all with real Python semantics. Opaque parts are therefore evaluated for real in `blame`. Only unknown calls need answers from `--case`; walrus, lambda and the rest of 3.2 still stop the walk as unsupported.

Every Git call has a timeout: 30 seconds, or the number of seconds in the environment variable `FLIPLINE_GIT_TIMEOUT`. A timeout is a Git error: exit 66, `git timed out after <n> s`.

**Exit code:** 1 if at least one flip was found; else 4 if the walk stopped at an `UNSUPPORTED` condition; else 3 if it stopped with an `UNKNOWN` reason; else 0. Errors use 64/66/70.

```
$ flipline blame celery/app/amqp.py:587 --repo ./celery \
    --case 'exchange="", routing_key="xyz", exchange_type="fanout"'
2017-07-18  767e6b994  False   <- answer flipped
2016-09-07  791a39d87  True    <- answer flipped
2015-12-14  6946fb74b  False
2015-11-27  37afd26c3  False   introduced
```

## 9. Module layout and core types

```
pyproject.toml
README.md
SPEC.md
docs/NOTES.md               decision log
docs/WORKING_RULES.md       how the project is worked on
docs/BUILD_STEPS.md         the plan it was built from
docs/index.html, ...        browser playground, runs the packed copy of src/
scripts/acceptance.sh       fresh-clone end-to-end run, prints total time
scripts/build_playground.py packs src/ for the playground
scripts/fetch_fixtures.sh   one-time copy of the real Celery/Django files
src/flipline/
  verdicts.py   frozen interfaces, written first
  errors.py     error classes and exit-code mapping
  limits.py     allowed syntax, depth/length limits, input errors
  literals.py   parts with a known value: arithmetic on number literals, float("inf"), float("nan"), set()
  parse.py      references, literals, uses
  values/       __init__.py (values_for), numbers.py, text.py, objects.py, probes.py
  evaluate.py   tree-walk evaluator returning Outcome
  enumerate.py  budget, combination order, mismatch search
  witness.py    witness choice, labels, replay text
  emit.py       regression test file for --emit-test
  verify.py     runs a witness's replay in a separate Python for --verify
  compare.py    check(old, new) -> Verdict, orchestrating the above
  history.py    git subprocess calls, shallow check, commit walk
  match.py      condition collection and pairing
  cli.py        argument parsing, output, --json
tests/
  fixtures/     real Celery and Django files with their licence notices
  oracle.py     independent checker using real eval on independent values
  ...
```

Core types (`verdicts.py`), as frozen dataclasses:

```python
@dataclass(frozen=True)
class Value:
    py: object
    replay: str
    rank: int

@dataclass(frozen=True)
class Ok:
    value: bool

@dataclass(frozen=True)
class Err:
    type_name: str

Outcome = Ok | Err

@dataclass(frozen=True)
class Witness:
    values: dict[str, Value]
    old: Outcome
    new: Outcome
    label: Literal["crash", "missing key/attribute", "NaN", "fraction", "membership", "truthiness", "boundary"]

@dataclass(frozen=True)
class Verdict:
    kind: Literal["SAME", "DIFFERENT", "MAYBE", "UNKNOWN", "UNSUPPORTED"]
    witness: Witness | None
    assumptions: tuple[str, ...]
    reason: str | None
    witnesses: tuple[Witness, ...] = ()
    cases_checked: int | None = None
    notes: tuple[str, ...] = ()
```

Public entry points, which tests may call directly: `flipline.cli.main(argv: list[str]) -> int` and `flipline.compare.check(old: str, new: str, budget: int = 200_000, max_witnesses: int = 1) -> Verdict`. `witnesses` holds every shown witness in order (5.6); `witness` is the first, or `None`. `cli.main` catches every unexpected exception and turns it into exit 70.

**Speed target:** a `check` at the full default budget (200,000 combinations, no mismatch) finishes in under 20 seconds on a CI runner; any `check` with an early mismatch of the ordinary kind finishes in under 1 second (row 108).

CI (GitHub Actions) runs `ruff check`, `ruff format --check`, `mypy --strict src`, `python -m pytest`.

## 10. Edge-case matrix

Each row is one named test (`test_case_<n>_<short_name>`). Tests assert the verdict and label; they assert an exact witness only where one is given after "witness". For every `DIFFERENT`, they also run the replay and check it.

| # | Old | New | Expected |
|---|---|---|---|
| 1 | `x > 18` | `x >= 18` | DIFFERENT boundary, witness x=18 |
| 2 | `not (age < 18 or banned)` | `age >= 18 and not banned` | DIFFERENT NaN (only if age is NaN) |
| 3 | `not (a and b)` | `not a or not b` | SAME |
| 4 | `0 < x < 1` | `False` | DIFFERENT crash, witness x="a" |
| 5 | `x < 5` | `not x >= 5` | DIFFERENT NaN |
| 6 | `x == x` | `True` | DIFFERENT NaN |
| 7 | `not x` | `x is None` | DIFFERENT truthiness |
| 8 | `x` | `x > 0` | DIFFERENT |
| 9 | `x == 1` | `x is True` | DIFFERENT, witness x=1 |
| 10 | `x in (1, 2)` | `x == 1 or x == 2` | SAME |
| 11 | `x is not None and x.flag` | `x.flag and x is not None` | DIFFERENT crash, witness x=None (False vs AttributeError) |
| 12 | `a and b or c` | `a and (b or c)` | DIFFERENT, witness a=False, b=False, c=True |
| 13 | `not exchange or not routing_key and exchange_type == 'direct'` | `(not exchange or not routing_key) and exchange_type == 'direct'` | DIFFERENT |
| 14 | `batch_size is not None and batch_size < 0` | `batch_size is not None and batch_size <= 0` | DIFFERENT boundary, witness batch_size=False |
| 15 | `is_valid(x) and y` | `y and is_valid(x)` | SAME, assumptions list the unknown-call rule |
| 16 | `is_valid(x)` | `is_ok(x)` | MAYBE |
| 17 | `a < b` | `b > a` | SAME, two assumptions printed: `a < b gives a fixed yes/no without error` and `b > a gives the same answer as a < b` |
| 18 | `x + y > 10` | `x > 10` | DIFFERENT, found by trying values (5.4) |
| 19 | `(n := 5) > 3` | `True` | UNSUPPORTED, names `:=` |
| 20 | `a0 and a1 and ... and a24` | same names, reversed order | UNKNOWN over budget, in under 5 s |
| 21 | identical text | identical text | SAME |
| 22 | `not ` × 5,000 then `x` | `x` | UNSUPPORTED too deeply nested, no crash |
| 23 | empty text; `x <`; text containing a null byte | `x` | exit 64 with position |
| 24 | `x < 5` | `x <= 4` | DIFFERENT fraction, witness x=4.5 |
| 25 | `x == "a"` | `x in ("a",)` | SAME |
| 26 | `1 < x` | `x > 1` | SAME |
| 27 | `x == 1` | `x == 1.0` | SAME |
| 28 | `s < "b"` | `s <= "a"` | DIFFERENT, found by trying values (5.4) |
| 29 | `len(x) > 3` | `len(x) >= 4` | SAME (never reports length 3.5) |
| 30 | `x in "abc"` | `x == "a"` | DIFFERENT, found by trying values (5.4) |
| 31 | `data["event"] == "push"` | `data["event"] != "pull"` | DIFFERENT |
| 32 | `self.user.age > 18` | `self.user.age >= 18` | DIFFERENT boundary, replay builds `self=N(user=N(age=18))` |
| 33 | `len(x) > 10000000000` | `len(x) >= 10000000001` | UNKNOWN length too large, instantly |
| 34 | `x > 1e308` | `False` | DIFFERENT |
| 35 | `x > 100` | `x > 100 and x < 1e400` | DIFFERENT, witness x=inf |
| 36 | `user.age > 18 and user.active` | `user.active and user.age >= 18` | DIFFERENT, witness user=N(age=18, active=True) |
| 37 | diff: one `if` deleted, an unrelated `if` added in the same function | — | removed + added, `UNKNOWN: possibly rewritten, not compared` (section 7, rule 6) |
| 38 | `x < 5` | `x or x < 5` | DIFFERENT boundary, witness x=5 |
| 39 | `x is True` | `x == True` | DIFFERENT, witness x=1 |
| 40 | `data["a"] and data["b"]` | `data["b"] and data["a"]` | DIFFERENT crash (False vs KeyError) |
| 41 | `x in {1, 2}` | `x == 1 or x == 2` | DIFFERENT crash, witness x=[] |
| 42 | `is_valid(x)` | `is_valid(y)` | MAYBE |
| 43 | blame `--case 'x=float("nan")'`; blame `--case 'zz=1'` | — | NaN case runs; unknown name → exit 64 naming `zz` |
| 44 | `x > 1.0` | `x >= 1.0000000000000002` | SAME |
| 45 | `x > 9007199254740993` | `x >= 9007199254740994` | SAME |
| 46 | diff: two identical `if` lines in one function, one changed | — | paired by order if counts match, else UNKNOWN duplicate conditions |
| 47 | blame in a shallow clone | — | UNKNOWN history truncated |
| 48 | diff outside a Git repo; diff with an unknown commit | — | exit 66, plain message |
| 49 | blame across a commit that moves the condition to another function | — | UNKNOWN condition moved |
| 50 | condition of 1,000,000 characters | `x` | UNSUPPORTED input too long, instantly |
| 51 | `x not in (1, 2)` | `x != 1 and x != 2` | SAME |
| 52 | `x not in {1, 2}` | `not (x in {1, 2})` | SAME (both raise TypeError on `[]`) |
| 53 | `check --json`, run twice | — | exactly the keys of 6.4, in that order; byte-identical output both runs |
| 54 | `diff --json` and `blame --json`, each run twice | — | per-item keys of 6.4 plus `file`, `line`, `commit`, `date` in fixed order; byte-identical |
| 55 | replay of witnesses containing `NaN`, `inf`, `N(...)`, a dict, a missing attribute, a missing key | — | each replay runs with `python -I -c`, prints two lines that differ and match old/new |
| 56 | `flipline.compare.check` monkeypatched to raise `RuntimeError`, called via `cli.main` | — | exit 70, prints `internal error, please report`, no `Traceback`; with `--debug`, traceback shown |
| 57 | `flipline frobnicate`; `flipline check x` (one argument); `--budget 0`; `--budget -5`; `--budget abc` | — | exit 64 with a usage message |
| 58 | diff where one changed file is over 5 MB | — | that file `skipped: file too large`; other files still reported; exit 3 if nothing higher |
| 59 | diff where one changed file does not parse | — | that file `skipped: does not parse at line <l>`; other files still reported |
| 60 | blame on `x = 1`; on a middle line of a multi-line condition; on a line past the end of the file | — | exit 64 naming the line |
| 61 | blame `--rev` with an unknown commit | — | exit 66 |
| 62 | blame on `if user.age > 18 and data["event"] == "push" and tags:` with `--case 'user=N(age=19, active=True), data={"event": "push"}, tags=[1]'` | — | evaluates True at every commit; no flips; exit 0 |
| 63 | blame `--case` values `open("f")`, `1+1`, an empty value, and a missing name the condition needs | — | exit 64 naming the bad part |
| 64 | blame through a merge commit | — | first parent followed; a flip made on the merged branch appears at the merge commit |
| 65 | blame on a multi-line condition, given the line of its `if` | — | tracked and evaluated like a one-line condition |
| 66 | blame across a file rename | — | history continues before the rename |
| 67 | a fake `git` placed first on PATH that sleeps 10 s, with `FLIPLINE_GIT_TIMEOUT=1` | — | exit 66, `git timed out after 1 s`, finishes in under 5 s |
| 68 | diff and blame exit codes | — | one test repo each producing exit 0, 1 and 3 as defined in sections 7 and 8 |
| 69 | `x < 5` with `--witnesses 5` | `x <= 4 or x != x` | DIFFERENT, exactly 2 witnesses: one labelled fraction (e.g. x=4.5), one labelled NaN |
| 70 | `--witnesses 0`; `--witnesses 21`; `--witnesses abc` | — | exit 64 |
| 71 | `x > 18` with `--witnesses 5` | `not x <= 18` | DIFFERENT NaN only; every witness shown is labelled NaN and contains NaN, and none is repeated |
| 72 | `x > 18` with `--witnesses 3 --json`, run twice | `x >= 18 or x == 0` | `witnesses` list in simplicity order, first equal to the top-level witness; byte-identical both runs |
| 73 | `diff A..B` where a condition changes in a commit after A and is changed back before B; a second condition changes once | — | only the second condition is reported |
| 74 | `diff main..feature` and `diff v1..v2` (branch and tag names); `diff A..nosuchrev`; `diff a..b..c`; `diff ..B` | — | names work; unknown revision → exit 66; malformed ranges → exit 64 |
| 75 | row 1 with `--emit-test out.py`; again with out.py existing; row 3 with `--emit-test out2.py` | — | out.py written, `python -m pytest out.py` passes without Flipline installed; second run exit 64, file unchanged; SAME writes no file, exit 0 |
| 76 | `diff A..B` across a file rename with a changed condition | — | reported under the new path, compared with the old path's condition |
| 77 | `0 < x < 1` | `x > 0 and x < 1` | SAME (both raise TypeError on `"a"`) |
| 78 | `len(x) > 0` | `x` | DIFFERENT crash, witness x=False |
| 79 | `len(x) > 3` | `len(x) > 3 and x` | SAME |
| 80 | `True` | `x or not x` | SAME |
| 81 | `obj.count() > 3` | `obj.count() >= 4` | MAYBE, with the note `SAME if obj.count() returns whole numbers` |
| 82 | `x is 5` | `x == 5` | MAYBE, opaque part `x is 5` |
| 83 | `items[0] > 1` | `items[0] >= 2` | DIFFERENT fraction, replay builds `items={0: 1.5}` |
| 84 | `diff` with `git` not on the PATH | — | exit 66, `git not found` |
| 85 | `diff <commit>` in a shallow clone where the parent is missing | — | exit 66, says to run `git fetch --unshallow` |
| 86 | `diff` where one changed file is Latin-1 with a coding cookie and another has invalid UTF-8 and no cookie | — | first parsed and reported normally; second `skipped: does not parse` |
| 87 | `x is None or x < 5` | `x < 5 or x is None` | DIFFERENT crash, witness x=None |
| 88 | `len(x) > 0` | `x` | DIFFERENT crash (also covered by row 78); the soundness test confirms `x=5` adds no new behaviour beyond `None` |
| 89 | blame where an older version contains `is_valid(x)`: once with `--case 'x=1, is_valid(x)=True'`, once without the call answer | — | with the answer: evaluated normally; without: walk stops `UNKNOWN: needs an answer for is_valid(x) at <commit>`, exit 3 if no flip |
| 90 | blame where an older version of the condition uses `:=` | — | walk stops `unsupported at <commit>`, exit 4 if no flip before it |
| 91 | `x < -5` | `x <= -6` | DIFFERENT fraction, witness x=-5.5 |
| 92 | `self.user["x"] > 1` | `self.user["x"] >= 2` | DIFFERENT fraction, replay builds `self=N(user={"x": 1.5})` |
| 93 | `not x or len(x) > 0` | `True` | DIFFERENT crash, witness x=True |
| 94 | `x < None`; `x < True` | `x == 1` | `x < None`: MAYBE, opaque part (it raises for every value); `x < True`: DIFFERENT, found by trying values (5.4) |
| 95 | `0 < x in (1, 2)` | `x == 1` | DIFFERENT (membership), witness `x=2` |
| 96 | `user.profile.age > 18` | `user.profile is not None and user.profile.age > 18` | DIFFERENT crash, witness user=N(profile=None) |
| 97 | `x == 0` | `x == 0 and x is not False` | DIFFERENT, witness x=False (0, 0.0 and False are separate candidates) |
| 98 | `x.a > 1` | `x["a"] > 1` | UNSUPPORTED, `x` reached by attribute and by key |
| 99 | diff where a changed pair is UNSUPPORTED | — | pair reported with verdict and reason; exit 4 if nothing higher |
| 100 | `check --json` on an UNSUPPORTED pair and on a SAME pair | — | `witnesses: []`, `assumptions: []` or the list; `witness`, `old`, `new`, `label`, `replay` are `null` |
| 101 | `len(items) > 0 and items[0] > 1` | `items[0] > 1` | UNSUPPORTED, `items` used with both `len()` and a key |
| 102 | `not (a and b)` | `not a or not b` | SAME, prints `checked 4 cases`; `--json` gives `cases_checked: 4` |
| 103 | `x > 18 or x != x` with `--witnesses 1` | `x >= 19` | DIFFERENT with note `only for fractions` absent and NaN note absent (mismatches at 18.5 and NaN both exist; notes use all of them even when one witness is shown) |
| 104 | `x < 5` with `--witnesses 1` | `not x >= 5` | DIFFERENT, note `only if x is NaN` present although only one witness is shown |
| 105 | `len(x) >= 0 and x in {1, 2}` | `len(x) >= 0 and x in (1, 2)` | DIFFERENT crash, witness x=[] |
| 106 | `a < b and x` | `x and b > a` | SAME, both assumptions of row 17 printed |
| 107 | blame on `if count < limit:` with `--case 'count=5, limit=10'`; and on `if total + tax > 100:` with `--case 'total=90, tax=20'` | — | evaluated for real (True, True); not unsupported |
| 108 | a pair needing the full 200,000 combinations with no mismatch; and row 1 | — | first under 20 s; row 1 under 1 s, stopping early |
| 109 | `x > 18` | `x >= 18` with `--witnesses 1` | stops early after the first ordinary mismatch: `cases_checked` is less than the total combination count |
| 110 | `len(x) > 0 and x.a > 1` | `len(x) > 0 and x.a > 2` | UNSUPPORTED, `x` used with both `len()` and an attribute |
| 111 | `x[0] == "#" and x in {"b"}` | `x[0] == "#" and x not in {"b"}` | UNSUPPORTED, `x` used with both a set and a key |
| 112 | blame where only an older version uses `limit`: without it, then with `limit=1` in `--case` | — | without: stops, naming `limit`; with: evaluated normally |
| 113 | `x < N`, where `N` is 1 followed by 400 zeros | `x <= N` | DIFFERENT boundary, witness x=`N` |
| 114 | `x.a and x`; `x is not None and not x and x.a and (x.b or True)` | `x.a`; `x is not None and not x and x.a` | DIFFERENT boundary, witness x=F(a=True); DIFFERENT crash, witness x=F(a=True) (`b` missing). The replay defines `F` |
| 115 | `x > 0 and x.real == 5`; `x == "ab" and x[0] == "a"` | `x > 0 and False`; `x == "ab" and False` | UNSUPPORTED, `x` compared with a number or text and used with an attribute or key |
| 116 | `0` | `False` | SAME, no assumption printed |
| 117 | `x and 0` | `False` | SAME, no assumption printed |
| 118 | `1 < 2` | `True` | SAME, no assumption printed |
| 119 | `1 < "a"` | `False` | DIFFERENT crash, old `ERROR(TypeError)`, new `False` |
| 120 | `v0 or v1 or ... or v19` (20 names) | `v0` | DIFFERENT, not `UNKNOWN`, with no `only if` note |
| 121 | `s not in (0, None) and not s and len(s) == 0` | `s not in (0, None) and not s` | DIFFERENT crash, witness s=F() |
| 122 | diff: a commit changes `x is not None and x.flag` to `x.flag and x is not None` | — | paired by the same parts: DIFFERENT crash, witness x=None, exit 1 |
| 123 | blame across that commit with `--case 'x=None'` | — | `answer flipped` at that commit, exit 1 |
| 124 | `not self.is_in_memory_db()` | `not is_uri and not self.is_in_memory_db()` | DIFFERENT, witness `self=N(is_in_memory_db=(lambda *a, **k: 0)), is_uri=1`, note names the stand-in |
| 125 | `isinstance(x, A)`; `callback and callback()`; `width(x) > n` | `isinstance(x, B)`; `callback()`; `str_width(x) > n` | MAYBE: a built-in is never replaced, a function used as a value gets no stand-in, and no function does when a call is on one side only |
| 126 | `x and x.a < y`; `x is not None and not x and x.a < y` | `x and x.a <= y`; `x is not None and not x and x.a <= y` | DIFFERENT, witness `x=N(a=0), y=0`; DIFFERENT, witness `x=F(a=0), y=0` |

Any bug found later (by fuzzing or review) becomes a new numbered row and test.

## 11. Git test scenarios

Built inside tests with `git init` in a temporary folder (set `user.name`/`user.email` locally; no network):

- **Celery:** the 4 real versions of `celery/app/amqp.py` at `37afd26c3`, `6946fb74b`, `791a39d87`, `767e6b994`, committed in order with their real dates. `blame` with the case in section 8 must print exactly that timeline.
- **Django:** `django/db/models/query.py` before and after `4996eaa7b5`; `blame` on the `batch_size` condition with `batch_size=0` must show one flip.
- **Synthetic:** two flips; a deleted condition; a duplicated condition; a renamed file; a condition moved to another function; a multi-line condition; a merge commit (first parent followed).

## 12. Fuzzing

- `tests/oracle.py` compares two conditions by real `eval` on values it generates itself (random ints including huge ones, random floats including `nextafter` neighbours, `inf`, `NaN`, random text, `None`, booleans, random dicts, `SimpleNamespace` objects, and objects of a `SimpleNamespace` subclass that count as false). It must not import anything from `flipline.values`.
- Hypothesis generates random condition pairs from the section 3 grammar, including mutations of one condition (flip an operator, change a literal by one, swap `and`/`or`, add `not`) so pairs are often near-equal.
- Properties: (a) `SAME` → oracle finds no disagreement; (b) `DIFFERENT` → the witness disagrees under real `eval`; (c) the evaluator agrees with real `eval` on every generated condition and value; (d) the parser never raises on random text or bytes.
- Normal run: fixed seed (`derandomize=True`), a few hundred examples, under 2 minutes for the whole suite. Slow run (`-m slow`): 100,000+ pairs; prints counts per construct (chained comparison, NaN, dict, attribute chain, unknown call, membership, `len`).
- (e) **Soundness of the value model**, checked without enumerating pairs: for a random condition and each of its references, draw random values the candidate list does not contain: random ints of any size, random floats, `nextafter` neighbours, random text, and also values of every other type (`None`, booleans, lists and tuples of random length, dicts with random keys, `SimpleNamespace` objects with random attributes, some of them counting as false, and objects with no `__len__`). Because wrong-type values are drawn too, this also checks that the wrong-type probes of 4.4 and the text-only `len()` model of 4.5 lose nothing. Each must give, on every comparison and truthiness use of that reference, the same outcomes (including error type) as at least one candidate. This tests the section 4.1 argument directly, independently of `check`.
- Every failure becomes a permanent test with the failing input.

## 13. Not handled (README must list these)

- Whether code ever reaches a condition (earlier `elif`s, reassigned variables)
- Comparing two variables, arithmetic, text ordering, substring `in` and other opaque parts in `check`/`diff`: a difference is reported if a tried input shows it; otherwise they are treated as fixed yes/no answers, so the result is `SAME` with that assumption printed, or `MAYBE` (section 3.1). `blame` evaluates them for real
- Custom objects with their own `==`, and values outside the value model
- Unknown calls that raise, have side effects, or return different answers on repeated calls
- A `DIFFERENT` found with stand-in functions (5.4) assumes the real function can return the value shown, whatever the other names hold
- Conditions moved between functions or files beyond what `git log --follow` tracks
- List and tuple indexing (`IndexError`); integer subscripts are modelled as dict keys
- Unknown calls in `blame` need their answer given in `--case`; without it the walk stops with `UNKNOWN` (section 8)
- Unknown calls compared with numbers are given every numeric candidate, including fractions, so they usually give `MAYBE`
- `len()` together with a key or attribute of the same reference: `len(d) > 0 and d["a"]` is `UNSUPPORTED` (3.2)
- `x in {"a": 1}`, `x in ""`, `x == []`, `x in [[]]`: treated as fixed yes/no answers, unless a tried input shows a difference (5.4)
- Complex numbers, `Decimal` and `Fraction`: they are not in the value model, so `SAME` can be wrong for them. `x == 1 or x > 1` against `x >= 1` differs for `1+0j`, and `x == x and x >= 1` against `x >= 1` for `Decimal("NaN")`
- Conditions outside `if`, `elif` and `while`: `assert`, `b if a else c` as a statement's value, comprehension filters and `match` guards (`case ... if`). `diff` does not look at them
- Arithmetic on literals that raises (`1 / 0`) or is too large to compute (`9**9**9`): treated as a fixed yes/no without error
- Over the budget, nothing is tried if one name alone has more than 50,000 values (an object with about 15 attributes): `UNKNOWN`
- The similarity rule is skipped if the unpaired conditions of one function would need more than 250,000 comparisons.
- Conditions rewritten so much that their texts are less than 0.6 alike, unless they have the same parts in another order or are the only ones left and share a part: `diff` lists them as removed and added, and `blame` says `possibly rewritten`
