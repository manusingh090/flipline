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
- Step 1: Ctrl-C exits with 130 and prints nothing (decided by the human, then added to `SPEC.md` section 5.4).
- Step 3: a condition may have spaces or tabs around it, as in Python's own `eval`; positions still count them.
- Step 3: lines and columns start at 1, and columns count characters, not bytes.
- Step 3: nesting counts expressions inside expressions. Brackets leave no trace in the syntax tree, so they only count through Python's own limit, which is also 200.
- Step 3: an opaque part is keyed by its normalised text (`10 < x + y`), and its text as written (`x + y > 10`) is kept for printing.
- Step 3: operand order is normalised for `is`, `is not`, `==` and `!=` too, but not for `in`, which has no mirrored operator.
- Step 3: "arithmetic" in an opaque part covers every binary and unary operator, so `flags & MASK` is an opaque part.
- Step 3: anything that is neither modelled nor listed in `SPEC.md` section 3.2 is an opaque part, such as bytes, `...`, a slice, or a membership list of over 1,000 elements. Syntax newer than Python 3.13 (t-strings) is `UNSUPPORTED`.
- Step 3: `f(x) == f(x)` is modelled like `x == x`, since the same call text always has the same answer.
- Step 3: `len(...)` of anything but a name with attribute and key steps is an unknown call, including `len(len(x))`.
- Step 3: the conflicts between attributes, keys and `len()` are checked on every step of a path, and only between references: `x["a"]` inside an unknown call or opaque part conflicts with nothing.
- Step 3: an identity check models `None`, `True` or `False` only on the right, as `SPEC.md` says, so `None is x` is an opaque part.
- Step 4: paths through `__class__` or `__dict__` are opaque parts. `SimpleNamespace` always answers these two itself, so `x.__class__.__name__ == "A"` would be false for every candidate and could give a wrong `SAME`.
- Step 4: `values_for` takes the uses of every reference in the pair, not only its own, because objects and dicts are built from the candidates of longer paths. `count_values` gives the length of the list without building it, for the budget.
- Step 4: `values/` has two modules more than `SPEC.md` section 9 lists: `ranking.py` (rank and replay text) and `uses.py` (combines the rules for one reference).
- Step 4: candidates added to those in `SPEC.md` section 4, each because a real input was not covered and could give a wrong `SAME` or a false note. Tests in `test_values_uses.py` and `test_values_objects.py` check that none of these cases is open:
  - `x in {...}` with truthiness: also `[0]`; with `len(x)`: also a list of every needed length.
  - `len(x)` with an ordering: also `object()`, which has no length and no order; with a set: also `N()`, which has no length and no hash.
  - `x == ""` with truthiness or `len(x)`: also `()`, because `not x` and `not len(x)` differ from `x == ""` on every other empty value, such as `[]`.
  - `len(x)` always gets a non-empty text, and lengths around `True`, `False` and fractions count as length literals.
  - a comparison with `True`: also `2`; otherwise NaN would be the only true value not equal to `True`.
  - `x in (...)` with `None`, `True` or `False`, or with nothing in it: also the values of section 4.3.
  - a dict used alone (`x and x["a"]`): also a true dict without any of the keys.
- Step 4: a fraction inside a gap is never `0.0`, the only false number, because it stands for true ones.
- Step 4: a rank is the kind of value in the order of section 6.1, then its place by size among the candidates. Objects with fewer missing children come first, then the sum of the children's ranks decides, so that row 36 gives `N(age=18, active=True)`.
- Step 4: replay text uses double quotes, as in section 6.3, and is shortened for long text (`"a" * 5000`).
- Step 4: in concrete mode, a missing name or call answer raises `MissingValue` instead of counting as an outcome. A power, shift or repetition with a huge result raises `Undecided`, because Python would hang on it.
