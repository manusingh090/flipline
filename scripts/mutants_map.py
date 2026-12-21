"""A pytest plugin for scripts/mutants.py: which test runs which line of Flipline.

Loaded with `-p mutants_map`. It records each test's lines under coverage, with the
test's node id as the coverage context, into the file named by MUTANTS_DATA, and each
test's time into the same name with `.times` added.
"""

import json
import os

import coverage
import pytest

_coverage: coverage.Coverage | None = None
_times: dict[str, float] = {}


def pytest_configure(config: pytest.Config) -> None:
    global _coverage
    _coverage = coverage.Coverage(
        data_file=os.environ["MUTANTS_DATA"], source=["flipline"], config_file=False
    )
    _coverage.start()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    assert _coverage is not None
    _coverage.switch_context(item.nodeid)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    _times[report.nodeid] = _times.get(report.nodeid, 0.0) + report.duration


def pytest_unconfigure(config: pytest.Config) -> None:
    if _coverage is None:
        return
    _coverage.stop()
    _coverage.save()
    with open(os.environ["MUTANTS_DATA"] + ".times", "w", encoding="utf-8") as file:
        json.dump(_times, file)
