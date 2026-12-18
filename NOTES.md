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
- Step 3: the attribute/key and `len()`/key conflicts are checked on every step of a path, and only between references: `x["a"]` inside an unknown call or opaque part conflicts with nothing.
- Step 3: an identity check models `None`, `True` or `False` only on the right, as `SPEC.md` says, so `None is x` is an opaque part.
- Step 4: paths through `__class__` or `__dict__` are opaque parts. `SimpleNamespace` always answers these two itself, so `x.__class__.__name__ == "A"` would be false for every candidate and could give a wrong `SAME`.
- Step 4: `len(x)` together with `x.a` is accepted, as `SPEC.md` section 3.2 says, but no candidate has both a length and the attribute. Such a pair can give a `SAME` that a custom object with both would break.
