#!/usr/bin/env python3
"""check_wheel.py — smoke-test the built wheel in a fresh install.

The distribution must carry everything the package needs: this script runs
the verify flow (anonymize examples/people.csv, then verify the output)
through the *installed* package and refuses anything else.  CI and the
release workflow build the wheel, install it into a fresh location with
pip --target / a fresh venv, and run:

    PYTHONPATH=<installed-dir> python tools/check_wheel.py <installed-dir>

The script asserts that the imported package really comes from the
installed location, that the run output equals the RUN_TABLE_SHA golden,
and that verify answers `satisfied` with the exact expected findings.
Standard library only, deterministic.
"""
import hashlib
import json
import os
import sys
import tempfile

RUN_TABLE_SHA = "b58249febc35c4feb6f6bfe1632aab92ca802c611759d31138d8ae040061500e"

EXPECTED_FINDINGS = {
    "records": 573,
    "k": 5,
    "l": 2,
    "classes": 71,
    "smallest_class": 5,
    "unique_rows": 0,
    "rows_below_k": 0,
    "classes_below_k": 0,
    "sensitive": [{"column": "diagnosis", "min_distinct": 2,
                   "classes_below_l": 0}],
    "identifier_columns_present": [],
    "status": "satisfied",
}


def fail(message):
    print(f"check_wheel: {message}")
    return 1


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    installed = os.path.abspath(argv[1])
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    people = os.path.join(repo, "examples", "people.csv")
    config = os.path.join(repo, "examples", "config.json")

    import sieve_crowd
    package_file = os.path.abspath(sieve_crowd.__file__)
    if not package_file.startswith(installed + os.sep):
        return fail(f"the imported package is not the installed one "
                    f"({package_file})")
    print(f"check_wheel: sieve-crowd {sieve_crowd.__version__} "
          f"from {package_file}")

    from sieve_crowd.cli import main as cli_main

    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "out.csv")
        code = cli_main(["run", people, "-c", config, "-o", out, "--quiet"])
        if code != 0:
            return fail(f"run exited {code}")
        with open(out, "rb") as fh:
            data = fh.read()
        digest = hashlib.sha256(data).hexdigest()
        if digest != RUN_TABLE_SHA:
            return fail(f"run output sha {digest} != the golden {RUN_TABLE_SHA}")
        print("check_wheel: run output matches the golden")

        findings = os.path.join(d, "findings.json")
        code = cli_main(["verify", out, "-c", config,
                         "--findings-json", findings])
        if code != 0:
            return fail(f"verify exited {code} (expected the satisfied 0)")
        with open(findings, encoding="utf-8") as fh:
            obj = json.load(fh)
        for key, value in EXPECTED_FINDINGS.items():
            if obj.get(key) != value:
                return fail(f"findings[{key!r}] = {obj.get(key)!r}, "
                            f"expected {value!r}")
        if obj.get("version") != sieve_crowd.__version__:
            return fail("the findings version does not match the package")
        print("check_wheel: verify answers satisfied with the expected "
              "findings")

        code = cli_main(["verify", out, "-c", config, "--k", "6"])
        if code != 1:
            return fail(f"verify --k 6 exited {code} (expected 1)")
        print("check_wheel: verify --k 6 answers not_satisfied (exit 1)")

    print("check_wheel: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
