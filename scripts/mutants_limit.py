"""A pytest plugin for scripts/mutants.py: end the run when one test takes too long.

Loaded with `-p mutants_limit`. A mutant can make a loop never end; without this its
run would wait for the time limit of all its tests together. A test that takes over
MUTANTS_TEST_LIMIT seconds (60 by default; the slowest test takes about 20) ends
pytest with exit code 124.
"""

import os
import threading
from collections.abc import Iterator

import pytest

LIMIT = float(os.environ.get("MUTANTS_TEST_LIMIT", "60"))
TOO_LONG = 124


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    timer = threading.Timer(LIMIT, os._exit, (TOO_LONG,))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
