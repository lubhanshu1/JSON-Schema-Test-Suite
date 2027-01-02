"""Run from the fork's verification branch with jsonschema installed.

before.py is the unmodified checker blob from commit 8f7e745.
All input files used for regression checks live in a temporary directory.
"""

from importlib.metadata import version
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import platform
import runpy
import shutil
import subprocess
import sys


HERE = Path(__file__).resolve().parent
SUITE = HERE.parent / "validation"
BEFORE = HERE / "before.py"
AFTER = SUITE / "check_validation_suite.py"


def run(checker, *args, expected=0, no_site=False):
    options = ["-S"] if no_site else []
    result = subprocess.run(
        [sys.executable, *options, str(checker), *args],
        capture_output=True,
        encoding="utf-8",
        env=dict(os.environ, PYTHON_COLORS="0", PYTHONUTF8="1"),
        timeout=120,
    )
    report = result.stderr + result.stdout
    if result.returncode != expected or "Ran 11 tests" not in report:
        raise AssertionError(report)
    return result.stdout, result.stderr


def case(name, compatibility, schema):
    return {
        "description": name,
        "compatibility": compatibility,
        "schema": schema,
        "tests": [{"description": "example", "data": "x", "valid": True}],
    }


def fixture(directory, name, *cases):
    data = {"description": "compatibility regression", "tests": cases}
    (directory / name).write_text(json.dumps(data), encoding="utf-8")


def check_cli(root):
    tests = root / "tests"
    tests.mkdir()
    shutil.copy(SUITE / "validation-test-schema.json", root)
    old, new = shutil.copy(BEFORE, root), shutil.copy(AFTER, root)
    bad = case("reversed bounds", "7,<=4", {})
    typo = case("misspelled keyword", "=2020", {"minLenght": 1})
    invalid = case("invalid schema", "=2020", {"type": 42})
    fixture(tests, "mixed.json", bad, typo)

    summary, errors = run(old, "mixed.json", expected=1)
    assert "Compatibility constraints are out of order" in errors, errors
    assert "minLenght" not in errors and "Total cases checked" not in summary, errors
    assert "FAILED (failures=1, errors=4)" in errors, errors
    print("Before: 1 failure and 4 errors. Later typo and summary missing.")

    summary, errors = run(new, "mixed.json", expected=1)
    assert "FAILED (failures=2)" in errors and "ERROR:" not in errors, errors
    assert "Compatibility constraints are out of order: 7,<=4" in errors, errors
    assert "mixed.json" in errors and "reversed bounds" in errors, errors
    assert "minLenght (release 2020)" in errors, errors
    assert "Total cases checked: 2" in summary, summary
    assert "{'3': 0, '4': 0, '6': 0, '7': 0, '2019': 0, '2020': 1}" in summary, summary
    print("After: both failures reported, no errors, exit 1, summary counts both cases.")
    print("\n".join(line for line in errors.splitlines() if line.startswith(("FAIL:", "AssertionError:"))))
    print(summary.strip())

    fixture(tests, "mixed.json", bad, typo, invalid)
    summary, errors = run(new, "mixed.json", expected=1)
    assert "FAILED (failures=3)" in errors, errors
    assert "Schema is invalid under release 2020" in errors, errors
    assert "mixed.json" in errors and "minLenght" in errors, errors
    assert "Total cases checked: 3" in summary, summary

    fixture(tests, "a.json", bad)
    fixture(tests, "later.json", invalid)
    fixture(tests, "mixed.json", typo)
    summary, errors = run(new, expected=1)
    assert "FAILED (failures=3)" in errors, errors
    assert "later.json" in errors and "minLenght" in errors, errors
    assert "Schema is invalid under release 2020" in errors, errors
    assert "Total cases checked: 3" in summary, summary
    print("Later files still report invalid schemas and unknown keywords.")

    fixture(tests, "future.json", case("future", "9999", {"type": 42}))
    summary, errors = run(new, "future.json")
    assert "OK" in errors and "Total cases checked: 1" in summary, errors
    fixture(tests, "empty.json", bad, case("no matches", "=9999", {}))
    summary, errors = run(new, "empty.json", expected=1)
    assert "matches no dialect" in errors and "FAILED (failures=2)" in errors, errors
    assert "out of order" in errors and "Total cases checked: 2" in summary, errors
    print("The future marker remains exempt. A valid empty selection still fails.")

    for value in ("4,4", "4,<=4", "=3,7,7", "<=201", "202", "xyz", 7, ["3"]):
        fixture(tests, "bad.json", case("invalid constraint", value, {}), typo)
        summary, errors = run(new, "bad.json", expected=1)
        assert "ERROR:" not in errors and "minLenght" in errors, errors
        assert "FAIL: test_compatibility_syntax_is_valid" in errors, errors
        assert "Total cases checked: 2" in summary, summary
    summary, errors = run(new, "a.json", expected=1, no_site=True)
    assert "ERROR:" not in errors and "out of order" in errors, errors
    assert "skipped=3" in errors and "Total cases checked: 1" in summary, errors
    print("Malformed values and the no-dependencies path passed.")


def check_dialects():
    old, new = runpy.run_path(str(BEFORE)), runpy.run_path(str(AFTER))
    dialects = old["DIALECT_ORDER"]
    assert dialects == new["DIALECT_ORDER"]
    count = 0
    for ops in product((None, "", "=", "<="), repeat=len(dialects) + 1):
        value = ",".join(
            op + d for op, d in zip(ops, [*dialects, "9999"]) if op is not None
        ) or None
        expected = [d for d in dialects if old["dialect_applies"](value, int(d))]
        actual = [d for d in dialects if new["dialect_applies"](value, int(d))]
        assert expected == actual, (value, expected, actual)
        assert new["applicable_dialects"](value) == (None if value == "9999" else expected)
        count += 1
    for value in ("7,<=4", "4,4", "5", "xyz", 7, ["3"]):
        assert new["applicable_dialects"](value) is None
        try:
            new["dialect_applies"](value, 2020)
        except ValueError:
            continue
        raise AssertionError(value)
    print(f"Compared {count} selections across {len(dialects)} dialects. Strict API preserved.")


def check_suite(root):
    old = shutil.copy(BEFORE, root)
    shutil.copy(SUITE / "validation-test-schema.json", root)
    shutil.copytree(SUITE / "tests", root / "tests")
    before, old_log = run(old)
    after, new_log = run(AFTER)
    for log in (old_log, new_log):
        assert "OK" in log and "skipped" not in log, log
    assert "Total cases checked: 755" in after and "Checking 86 file(s)" in after, after
    assert before.replace(str(root), str(SUITE)) == after
    print("Full suite passed before and after. Identical coverage for 755 cases in 86 files.")


if __name__ == "__main__":
    print("Python", platform.python_version(), "jsonschema", version("jsonschema"))
    with TemporaryDirectory() as directory:
        check_cli(Path(directory))
    check_dialects()
    with TemporaryDirectory() as directory:
        check_suite(Path(directory))
