"""scan output pins and the share/boundary tests (T79/T80, v0.8.2).

T79 pins the SHA-256 of the four ``scan`` readings of ``examples/people.csv``
(no config / ``-c examples/config.json`` x ``--lang en`` / ``--lang ja``):

    SCAN_SHA_EN      scan examples/people.csv --lang en
    SCAN_SHA_JA      scan examples/people.csv --lang ja
    SCAN_CFG_SHA_EN  scan examples/people.csv -c examples/config.json --lang en
    SCAN_CFG_SHA_JA  scan examples/people.csv -c examples/config.json --lang ja

RE-PIN ON EVERY VERSION BUMP (the page carries "Sieve Crowd <version>") and
on every change of the builtin pack (the page carries the pack id, version
and sha256 in pack_info), of ``examples/people.csv``, of ``examples/config.json``
or of the scan wording itself.  The values are always re-measured from real
runs, never predicted.  The pinned bytes do not depend on the output path:
``-o`` names the destination only (verified at pin time), so the tests write
to a temporary file.

T79 also fixes the share boundaries as integers: ``_pct`` (the pure
permille -> one-decimal-percent helper) at 0/9/10/99/100/999/1000, and the
bar widths (integer percent, floored — ``rows * 100 // total``, the same
floor a permille takes through ``permille // 10``) at permille 0, 9, 10, 999
and 1000 via three constructed 1000-row tables.

T80 ships the two no-config readings as repository samples
(``docs/samples/people.scan.en.html`` / ``people.scan.ja.html``, the exact
bytes scan writes) and pins their byte-identity plus the README references.
Regenerate the samples on every version bump, next to the T79 re-pin.
"""
import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest

from sieve_crowd.cli import main
from sieve_crowd.scan import _pct

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PEOPLE = os.path.join(REPO, "examples", "people.csv")
CONFIG = os.path.join(REPO, "examples", "config.json")

# The four scan readings of examples/people.csv (re-measured at 0.11.0; the
# page carries "Sieve Crowd <version>") with
# builtin jp-basic 1.7.0.  Re-measure on every version/pack/wording change.
SCAN_SHA_EN = "9acd89b98318f81b93369568ca195a738c1752539fa8f400ed65271b5d591d44"
SCAN_SHA_JA = "b8d66d472aed415527c78d4a67836a5ec0529e846cc0716b79a2c22b3079b51e"
SCAN_CFG_SHA_EN = "d97cb17028f9ecff87a19ec8b4c6ede0eeb93715f48b1841546e06b0dbb57e70"
SCAN_CFG_SHA_JA = "2eee2d505b4569d7017c3370617884dbf2e6ac77f4aa3580c57498770286699d"


def _scan_bytes(*argv):
    """Run scan with -o into a temporary file; return the output bytes."""
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "page.html")
        err, stdout = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(stdout):
            rc = main(list(argv) + ["-o", out])
        assert rc == 0, (argv, rc, err.getvalue())
        with open(out, "rb") as fh:
            return fh.read()


def _csv1000(sizes):
    """One 'age' column (the jp-age candidate makes it provisional qi) with
    the given group sizes (rows total = sum(sizes))."""
    lines = ["age"]
    for i, size in enumerate(sizes):
        lines.extend([f"g{i}"] * size)
    return ("\n".join(lines) + "\n").encode()


class T79ScanPins(unittest.TestCase):
    """T79: the four pinned scan readings of examples/people.csv."""

    def test_scan_pins_en_ja(self):
        self.assertEqual(hashlib.sha256(
            _scan_bytes("scan", PEOPLE, "--lang", "en")).hexdigest(), SCAN_SHA_EN)
        self.assertEqual(hashlib.sha256(
            _scan_bytes("scan", PEOPLE, "--lang", "ja")).hexdigest(), SCAN_SHA_JA)

    def test_scan_pins_with_the_config(self):
        self.assertEqual(hashlib.sha256(
            _scan_bytes("scan", PEOPLE, "-c", CONFIG,
                        "--lang", "en")).hexdigest(), SCAN_CFG_SHA_EN)
        self.assertEqual(hashlib.sha256(
            _scan_bytes("scan", PEOPLE, "-c", CONFIG,
                        "--lang", "ja")).hexdigest(), SCAN_CFG_SHA_JA)


class T79ShareBoundaries(unittest.TestCase):
    """T79: shares are floored per-mille with one decimal; bars are integer
    percents floored — permille 0/9/10 -> width 0%/0%/1%, 999 -> 99%,
    1000 -> 100%."""

    def test_pct_permille_boundaries(self):
        self.assertEqual(_pct(0), "0.0")
        self.assertEqual(_pct(9), "0.9")
        self.assertEqual(_pct(10), "1.0")
        self.assertEqual(_pct(99), "9.9")
        self.assertEqual(_pct(100), "10.0")
        self.assertEqual(_pct(999), "99.9")
        self.assertEqual(_pct(1000), "100.0")

    def _page(self, tmp_csv_name, data):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, tmp_csv_name)
            with open(src, "wb") as fh:
                fh.write(data)
            out = os.path.join(d, "page.html")
            err, stdout = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(stdout):
                rc = main(["scan", src, "-o", out])
            self.assertEqual(rc, 0, err.getvalue())
            with open(out, encoding="utf-8") as fh:
                return fh.read()

    def test_bar_width_floors_the_permille(self):
        # 999 rows in one group + 1 alone: permille 999 -> 99%, 1 -> 0%,
        # the empty buckets stay 0%
        html = self._page("big.csv", _csv1000([999, 1]))
        self.assertIn('style="width:99%"', html)
        self.assertIn('style="width:0%"', html)
        self.assertNotIn("width:99.9", html)
        # the one-decimal shares render from the same integers: 0.1% alone
        self.assertIn("0.1%", html)
        # everything in one group: permille 1000 -> 100%, below-k 0 -> 0.0%
        html = self._page("big.csv", _csv1000([1000]))
        self.assertIn('style="width:100%"', html)
        self.assertIn("0.0%", html)
        # permille 9 (9 rows in the 5-9 bucket) -> 0%, permille 10 (10
        # singleton rows) -> 1%
        html = self._page("big.csv", _csv1000([1] * 10 + [9] + [109] * 9))
        self.assertIn('style="width:1%"', html)
        self.assertIn('style="width:0%"', html)
        self.assertIn('style="width:98%"', html)   # the 50+ bucket, 981 rows
        self.assertIn("1.0%", html)


class T80Samples(unittest.TestCase):
    """T80: docs/samples carries the two no-config readings byte-exactly,
    and the READMEs point at them.  Regenerate on every version bump."""

    def test_samples_match_the_generated_bytes(self):
        for name, lang in (("people.scan.en.html", "en"),
                           ("people.scan.ja.html", "ja")):
            path = os.path.join(REPO, "docs", "samples", name)
            with open(path, "rb") as fh:
                shipped = fh.read()
            self.assertTrue(shipped.startswith(b"<!DOCTYPE html>"))
            self.assertTrue(shipped.endswith(b"\n"))
            self.assertEqual(hashlib.sha256(shipped).hexdigest(),
                             hashlib.sha256(
                                 _scan_bytes("scan", PEOPLE,
                                             "--lang", lang)).hexdigest(),
                             name)

    def test_readmes_reference_the_samples(self):
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as fh:
            readme_en = fh.read()
        with open(os.path.join(REPO, "README.ja.md"), encoding="utf-8") as fh:
            readme_ja = fh.read()
        for name in ("docs/samples/people.scan.en.html",
                     "docs/samples/people.scan.ja.html"):
            self.assertIn(name, readme_en, name)
            self.assertIn(name, readme_ja, name)


if __name__ == "__main__":
    unittest.main()
