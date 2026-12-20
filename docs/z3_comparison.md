# Flipline and z3 on two pairs

Tried with `z3-solver` 5.5.0, using [z3_comparison.py](z3_comparison.py), which says how to install z3 (it is not a dependency of Flipline or its tests):

| Pair | z3, the usual encoding | Flipline |
|---|---|---|
| `not (age < 18 or banned)` against `age >= 18 and not banned` | `age` as a real number: equal | `DIFFERENT`, `age=NaN` |
| `x is not None and x.flag` against `x.flag and x is not None` | the parts as booleans: equal | `DIFFERENT`, `AttributeError` for `x=None` |

To be fair: with a 64-bit float encoding (`Float64`), z3 does find `age = NaN`. The point is that someone must first write Python's rules into the encoding. The installed `z3` package takes 22 MB; Flipline's source is 170 KB with no dependencies.

A solver can do what Flipline cannot: it can prove that two conditions agree for every value of the types it models, also with arithmetic on variables and comparisons between two variables. Flipline finds a difference there only if one of the values it tries shows it, and its `SAME` still rests on the assumption it prints.
