# How Flipline is built

The source is in [`src/flipline`](../src/flipline). `check` goes through `parse → values → enumerate → evaluate → witness → compare → report`:

- `limits.py` reads a condition with `ast` and refuses what it does not support, and `literals.py` replaces parts with a known value, such as `2**64` or `float("nan")`, by that value. `parse.py` then collects each reference, how it is used, and the parts it cannot model.
- `values/` gives each reference its candidate values: numbers around every literal, text, `None`, objects and dicts with and without each child, values of the wrong type.
- `enumerate.py` walks every combination of candidates, simplest first.
- `evaluate.py` runs a condition on one combination with Python's own operators, and turns an exception into `ERROR(<type>)`.
- `witness.py` chooses the inputs to show, labels them and writes the replay.
- `compare.py` puts these together into a verdict with its assumptions and notes, and `report.py` prints it as text or JSON.

`diff` and `blame` add `history → match → diff / blame`: `history.py` reads commits and files through `git` alone, with a time limit; `match.py` finds the conditions in each version of a file and pairs them, first by text and then by similarity; `diff.py` runs `check` on each changed pair, and `blame.py` walks back along the first-parent line and evaluates the condition for the `--case` given.
