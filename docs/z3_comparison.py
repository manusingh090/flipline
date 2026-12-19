"""The README's comparison with an SMT solver, as a script you can run.

Not part of Flipline or its tests, and z3 is not a dependency. To run it:

    python3 -m venv z3env
    z3env/bin/pip install z3-solver        (on Windows: z3env\\Scripts\\pip)
    z3env/bin/python docs/z3_comparison.py

Each pair is encoded the usual way and z3 is asked for an input where the two
conditions differ. "unsat" means z3 found none, so it calls them equal.
Measured with z3-solver 5.5.0.
"""

from z3 import (
    FP,
    And,
    BoolRef,
    Bools,
    Float64,
    FPVal,
    Not,
    Or,
    Real,
    Solver,
    fpGEQ,
    fpLT,
    get_version_string,
    sat,
)


def differ(name: str, old: BoolRef, new: BoolRef) -> None:
    solver = Solver()
    solver.add(old != new)
    found = solver.check()
    print(f"{name}: {found}", solver.model() if found == sat else "")


print("z3", get_version_string())
(banned,) = Bools("banned")

# not (age < 18 or banned)  against  age >= 18 and not banned
age = Real("age")
differ("age as a real number", Not(Or(age < 18, banned)), And(age >= 18, Not(banned)))
# A real number has no NaN. A 64-bit float encoding, written by hand, has one.
eighteen = FPVal(18, Float64())
age_float = FP("age", Float64())
differ(
    "age as a 64-bit float",
    Not(Or(fpLT(age_float, eighteen), banned)),
    And(fpGEQ(age_float, eighteen), Not(banned)),
)

# x is not None and x.flag  against  x.flag and x is not None
# As two booleans the order of `and` doesn't matter, so the AttributeError that
# Python raises for x=None is not in the encoding.
not_none, flag = Bools("x_is_not_none x_flag")
differ("guard order as booleans", And(not_none, flag), And(flag, not_none))
