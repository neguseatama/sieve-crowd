"""Version-carrying pins (added at v0.10.0): the existing outputs stay
byte-identical to 0.9.0.

The contract keeps `run` / `plan` / `audit` / `scan` / `inspect` byte-identical
to 0.9.0, with the version notation excepted.  The run output and the
inspect stdout carry no version (their pins did not move and stay in
test_pins_v090.py and test_input_encoding_v090.py).  The plan / audit
stderr and the scan HTML carry "Sieve Crowd <version>", so the guard here
normalizes that line back to 0.9.0 and compares against the 0.9.0 goldens,
measured on the untouched v0.9.0 tree (test_input_encoding_v090.py carried
them at 0.9.0; the values below are those same measurements).  The only
permitted difference is the version line itself; the guard maps the version
of the current tree (0.11.0 as of this edit), so the file rides along with
every release without re-measuring.
"""
import contextlib
import hashlib
import io
import os
import re
import tempfile
import unittest

from sieve_crowd.cli import main

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PEOPLE = os.path.join(REPO, "examples", "people.csv")
CONFIG = os.path.join(REPO, "examples", "config.json")

# the 0.9.0 measurements (the values test_input_encoding_v090.py and
# test_scan_pins_v082.py carried before the 0.10.0 re-pin)
PLAN_090 = "3deb5a9331af3ac99814c576f5ac10ab53a1ad2193273170ca3832f8b38ac426"
AUDIT_090 = "6cdc6afd90f68d2c41488c47729107761f6742c3668bc3144a62e0478482dc2f"
SCAN_EN_090 = "81e0d25211201056e8573f819a50476046a8ddf41a6636cfc1531460db951d9a"
SCAN_CFG_JA_090 = "73b5ef1ee90fbbe6350bb6668ec7ee65bb43871d9e8096a6678b57c7c547411e"


def call(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue().encode("utf-8"), err.getvalue().encode("utf-8")


def normalize(data):
    """The version notation is the one permitted difference."""
    return re.sub(rb"Sieve Crowd \d+\.\d+\.\d+", b"Sieve Crowd 0.9.0", data)


class ByteIdentityAsideFromTheVersion(unittest.TestCase):
    def test_plan_and_audit_stderr(self):
        code, _, err = call("plan", PEOPLE, "-c", CONFIG)
        self.assertEqual(code, 0)
        self.assertEqual(hashlib.sha256(normalize(err)).hexdigest(), PLAN_090)
        code, _, err = call("audit", PEOPLE, "-c", CONFIG)
        self.assertEqual(code, 0)
        self.assertEqual(hashlib.sha256(normalize(err)).hexdigest(), AUDIT_090)

    def test_scan_html(self):
        with tempfile.TemporaryDirectory() as d:
            html = os.path.join(d, "s.html")
            code, _, err = call("scan", PEOPLE, "--lang", "en", "-o", html)
            self.assertEqual(code, 0, err)
            with open(html, "rb") as fh:
                data = fh.read()
            self.assertEqual(hashlib.sha256(normalize(data)).hexdigest(),
                             SCAN_EN_090)

    def test_scan_html_with_the_config_in_japanese(self):
        with tempfile.TemporaryDirectory() as d:
            html = os.path.join(d, "s.html")
            code, _, err = call("scan", PEOPLE, "-c", CONFIG, "--lang", "ja",
                                "-o", html)
            self.assertEqual(code, 0, err)
            with open(html, "rb") as fh:
                data = fh.read()
            self.assertEqual(hashlib.sha256(normalize(data)).hexdigest(),
                             SCAN_CFG_JA_090)


if __name__ == "__main__":
    unittest.main()
