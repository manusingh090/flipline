from importlib import metadata


def test_runtime_has_no_dependencies() -> None:
    requirements = metadata.requires("flipline") or []
    runtime = [line for line in requirements if "extra ==" not in line]
    assert runtime == []


def test_requires_python_3_11() -> None:
    assert metadata.metadata("flipline")["Requires-Python"] == ">=3.11"
