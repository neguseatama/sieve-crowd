"""verify tests (v0.10.0): check an anonymized table on its own.

The contract runs on real `run` outputs: examples/people.csv goes through
`run` first, and every number the contract fixes is asserted on the result —
plus an independent recomputation of every number (no reuse of the search's
or verify's data structures), the sentinel rule (no cell value ever reaches
stdout, stderr or the findings JSON), the closed exit codes (0 satisfied /
1 not_satisfied / 2 errors), the relaxed column rule for a table that run
wrote, the .xlsx round trip, and byte determinism.

The verify module is imported by the verify handler only; run, plan,
inspect, audit and scan never pull it in (probe below).  verify.py is
frozen at 0.10.0 and its sha256 is pinned here.
"""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

from sieve_crowd.cli import main

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PEOPLE = os.path.join(REPO, "examples", "people.csv")
CONFIG = os.path.join(REPO, "examples", "config.json")
RUN_TABLE_SHA = "b58249febc35c4feb6f6bfe1632aab92ca802c611759d31138d8ae040061500e"
VERIFY_PY_SHA = "70524638a0442761b2baf50d2fc8d4850b953755c0b81504a1710f6cc4e8994d"

# the expected findings of out.csv (examples/config.json, k=5, l=2), the
# same numbers the independent recomputation must confirm
OUT_FINDINGS = {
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
    "version": "0.10.0",
    "status": "satisfied",
}


def call(*argv):
    """In-process main(); returns (code, stdout, stderr) as text."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as exc:              # argparse usage error
            code = exc.code if isinstance(exc.code, int) else 2
    return code, out.getvalue(), err.getvalue()


def write(d, name, data):
    path = os.path.join(d, name)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode) as fh:
        fh.write(data)
    return path


def make_out_csv(d):
    """The preparation: run examples/people.csv through run and keep out.csv."""
    out = os.path.join(d, "out.csv")
    code, _, err = call("run", PEOPLE, "-c", CONFIG, "-o", out, "--quiet")
    assert code == 0, err
    with open(out, "rb") as fh:
        data = fh.read()
    assert hashlib.sha256(data).hexdigest() == RUN_TABLE_SHA  # the golden run
    return out


def verify_findings(d, table, *extra):
    """Run verify with --findings-json; returns (code, out, err, obj, raw)."""
    fj = os.path.join(d, "findings.json")
    code, out, err = call("verify", table, "-c", CONFIG, "--findings-json",
                          fj, *extra)
    obj, raw = None, ""
    if os.path.exists(fj):
        with open(fj, encoding="utf-8") as fh:
            raw = fh.read()
        obj = json.loads(raw)
    return code, out, err, obj, raw


def recompute(path, qi, sensitive, k, l):
    """Independent recomputation: a fresh csv read, own counters, the same
    definitions (NFC + strip, empty QI value acts as the empty value, an
    empty sensitive cell counts as one distinct value)."""
    import csv as _csv
    import unicodedata
    from collections import Counter

    def norm(v):
        return unicodedata.normalize("NFC", v).strip()

    with open(path, encoding="utf-8", newline="") as fh:
        table = list(_csv.reader(fh))
    header, body = table[0], table[1:]
    pos = {name: i for i, name in enumerate(header)}
    qi_idx = [pos[c] for c in qi]
    keys = [tuple(norm(r[i]) for i in qi_idx) for r in body]
    sizes = Counter(keys)
    class_sizes = sorted(sizes.values())
    per_column = []
    for c in sorted(sensitive):
        j = pos[c]
        distinct = {}
        for key, r in zip(keys, body):
            distinct.setdefault(key, set()).add(norm(r[j]))
        counts = [len(v) for v in distinct.values()]
        per_column.append({"column": c, "min_distinct": min(counts) if counts else 0,
                           "classes_below_l": sum(1 for v in counts if v < l)})
    return {
        "records": len(body),
        "classes": len(sizes),
        "smallest_class": class_sizes[0] if class_sizes else 0,
        "unique_rows": sum(1 for s in class_sizes if s == 1),
        "rows_below_k": sum(s for s in class_sizes if s < k),
        "classes_below_k": sum(1 for s in class_sizes if s < k),
        "sensitive": per_column,
    }


def tiny_xlsx(header, rows):
    """A single-sheet workbook built inline (inline strings only)."""
    main_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg_ns = "http://schemas.openxmlformats.org/package/2006/relationships"

    def escape(text):
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def colname(i):
        name = ""
        i += 1
        while i:
            i, rest = divmod(i - 1, 26)
            name = chr(65 + rest) + name
        return name

    sheet_rows = []
    for ri, row in enumerate([header] + rows, 1):
        cells = "".join(
            f'<c r="{colname(ci)}{ri}" t="inlineStr">'
            f"<is><t>{escape(v)}</t></is></c>"
            for ci, v in enumerate(row))
        sheet_rows.append(f'<row r="{ri}">{cells}</row>')
    parts = {
        "[Content_Types].xml":
            '<Types xmlns="http://schemas.openxmlformats.org/package'
            '/2006/content-types"><Default Extension="xml" '
            'ContentType="application/xml"/><Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships'
            '+xml"/></Types>',
        "_rels/.rels":
            f'<Relationships xmlns="{pkg_ns}"><Relationship Id="rId1" '
            f'Type="{rel_ns}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        "xl/workbook.xml":
            f'<workbook xmlns="{main_ns}" xmlns:r="{rel_ns}"><sheets>'
            '<sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        "xl/_rels/workbook.xml.rels":
            f'<Relationships xmlns="{pkg_ns}"><Relationship Id="rId1" '
            f'Type="{rel_ns}/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        "xl/worksheets/sheet1.xml":
            f'<worksheet xmlns="{main_ns}"><sheetData>'
            + "".join(sheet_rows) + "</sheetData></worksheet>",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in parts.items():
            zf.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), blob)
    return buf.getvalue()


class VerifySatisfied(unittest.TestCase):
    """The satisfied path on a real run output."""

    def test_satisfied_verdict_and_full_json(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            code, out_text, err, obj, raw = verify_findings(d, out)
            self.assertEqual(code, 0)
            self.assertEqual(out_text, "")               # stdout stays empty
            self.assertIn("Status: satisfied", err)
            self.assertIn("Reasons: none", err)
            self.assertEqual(obj, OUT_FINDINGS)
            # the fixed key set, keys in ascending order, 2-space indent
            self.assertEqual(
                sorted(obj), sorted(["status", "records", "k", "l", "classes",
                                     "smallest_class", "unique_rows",
                                     "rows_below_k", "classes_below_k",
                                     "sensitive", "identifier_columns_present",
                                     "version"]))
            self.assertEqual(raw, json.dumps(obj, ensure_ascii=False,
                                             indent=2, sort_keys=True) + "\n")
            self.assertNotIn("\r", raw)
            self.assertTrue(raw.endswith("}\n"))

    def test_k_override_is_not_satisfied(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            code, _, err, obj, _ = verify_findings(d, out, "--k", "6")
            self.assertEqual(code, 1)
            self.assertIn("Status: not_satisfied", err)
            self.assertIn("Reasons: k", err)
            self.assertEqual(obj["status"], "not_satisfied")
            self.assertEqual(obj["k"], 6)
            self.assertEqual(obj["rows_below_k"], 65)
            self.assertEqual(obj["classes_below_k"], 13)
            self.assertEqual(obj["classes"], 71)         # unchanged numbers
            self.assertEqual(obj["smallest_class"], 5)

    def test_l_override_is_not_satisfied(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            code, _, err, obj, _ = verify_findings(d, out, "--l", "3")
            self.assertEqual(code, 1)
            self.assertIn("Reasons: l", err)
            self.assertEqual(obj["status"], "not_satisfied")
            self.assertEqual(obj["l"], 3)
            self.assertEqual(obj["sensitive"],
                             [{"column": "diagnosis", "min_distinct": 2,
                               "classes_below_l": 3}])
            self.assertEqual(obj["rows_below_k"], 0)     # k unchanged

    def test_identifier_column_added(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            with open(out, encoding="utf-8") as fh:
                lines = fh.read().splitlines(True)
            withname = write(d, "withname.csv",
                             "name," + lines[0]
                             + "".join(f"p{i},{l}" for i, l in
                                       enumerate(lines[1:])))
            code, _, err, obj, _ = verify_findings(d, withname)
            self.assertEqual(code, 1)
            self.assertIn("Reasons: identifier_columns_present", err)
            self.assertEqual(obj["identifier_columns_present"], ["name"])
            self.assertEqual(obj["classes"], 71)         # k/l numbers unchanged
            self.assertEqual(obj["smallest_class"], 5)
            self.assertEqual(obj["rows_below_k"], 0)
            self.assertEqual(obj["sensitive"],
                             OUT_FINDINGS["sensitive"])


class VerifyErrors(unittest.TestCase):
    """Usage and configuration errors keep the existing message shapes."""

    def test_missing_qi_column_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            with open(out, encoding="utf-8") as fh:
                lines = fh.read().splitlines(True)
            noage = write(d, "noage.csv",
                          "zip,sex,diagnosis\n"
                          + "".join(l.split(",", 1)[1] for l in lines[1:]))
            fj = os.path.join(d, "f.json")
            code, _, err = call("verify", noage, "-c", CONFIG,
                                "--findings-json", fj)
            self.assertEqual(code, 2)
            self.assertEqual(err.splitlines()[-1],
                             "error: configuration names column(s) not in "
                             "the table: age")
            self.assertFalse(os.path.exists(fj))         # nothing written

    def test_column_without_a_role(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            with open(out, encoding="utf-8") as fh:
                lines = fh.read().splitlines(True)
            extra = write(d, "extra.csv",
                          "memo," + lines[0]
                          + "".join(f"x,{l}" for l in lines[1:]))
            code, _, err = call("verify", extra, "-c", CONFIG)
            self.assertEqual(code, 2)
            self.assertIn("error: column(s) without a role: memo", err)

    def test_duplicate_column_names(self):
        with tempfile.TemporaryDirectory() as d:
            data = write(d, "dup.csv",
                         b"age,age,sex,diagnosis\n30,30,F,cold\n")
            code, _, err = call("verify", data, "-c", CONFIG)
            self.assertEqual(code, 2)
            self.assertIn("error: the table has duplicate column names", err)

    def test_raw_input_table_is_not_satisfied(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, err, obj, _ = verify_findings(d, PEOPLE)
            self.assertEqual(code, 1)
            self.assertIn("Reasons: k, l, identifier_columns_present", err)
            self.assertEqual(obj["records"], 600)
            self.assertEqual(obj["classes"], 587)
            self.assertEqual(obj["smallest_class"], 1)
            self.assertEqual(obj["unique_rows"], 574)
            self.assertEqual(obj["rows_below_k"], 600)
            self.assertEqual(obj["classes_below_k"], 587)
            self.assertEqual(obj["sensitive"],
                             [{"column": "diagnosis", "min_distinct": 1,
                               "classes_below_l": 576}])
            self.assertEqual(obj["identifier_columns_present"],
                             ["birth_date", "name"])   # column-name order

    def test_empty_table_does_not_reach_k(self):
        with tempfile.TemporaryDirectory() as d:
            data = write(d, "empty.csv", b"age,zip,sex,diagnosis\n")
            code, _, err, obj, _ = verify_findings(d, data)
            self.assertEqual(code, 1)
            self.assertIn("Reasons: k", err)
            self.assertEqual(obj["records"], 0)
            self.assertEqual(obj["classes"], 0)
            self.assertEqual(obj["smallest_class"], 0)
            self.assertEqual(obj["status"], "not_satisfied")

    def test_exit_codes_of_the_error_classes(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            # argparse usage (missing -c) exits 2
            code, _, _ = call("verify", out)
            self.assertEqual(code, 2)
            # an invalid k override is a configuration error (exit 2)
            code, _, err = call("verify", out, "-c", CONFIG, "--k", "1")
            self.assertEqual(code, 2)
            self.assertIn("error: k must be an integer >= 2", err)
            # an unreadable input shares 2 (1 is the verdict here)
            code, _, err = call("verify", os.path.join(d, "nope.csv"),
                                "-c", CONFIG)
            self.assertEqual(code, 2)
            self.assertIn("error: cannot read the input", err)
            # a refused encoding shares 2, message is the code only
            bad = write(d, "u16.csv",
                        b"\xff\xfe" + "age,zip,sex,diagnosis\n".encode("utf-16-le"))
            code, _, err = call("verify", bad, "-c", CONFIG)
            self.assertEqual(code, 2)
            self.assertEqual(err.splitlines()[-1],
                             "error: unsupported_encoding")
            # an unknown format is a usage error
            other = write(d, "t.tar", b"junk\n")
            code, _, err = call("verify", other, "-c", CONFIG)
            self.assertEqual(code, 2)
            self.assertIn("error: unknown table format '.tar'", err)
            # input-layer guards keep their shapes (--encoding on a
            # non-csv table)
            code, _, err = call("verify", out, "-c", CONFIG,
                                "--in-format", "json", "--encoding", "cp932")
            self.assertEqual(code, 2)
            self.assertIn("error: --encoding applies to csv only", err)
            # an unknown encoding name is argparse usage (exit 2)
            code, _, _ = call("verify", out, "-c", CONFIG,
                              "--encoding", "latin9")
            self.assertEqual(code, 2)


class VerifySentinels(unittest.TestCase):
    """No cell value ever reaches stdout, stderr or the findings JSON."""

    SENTINELS = [f"ZQ-{n:03d}" for n in range(1, 13)]

    def test_sentinels_stay_in_the_table(self):
        with tempfile.TemporaryDirectory() as d:
            rows = ["age,zip,sex,diagnosis"]
            for i, value in enumerate(self.SENTINELS):
                rows.append(f"{30 + i % 3},{1000 + i},MF,{value}")
            table = write(d, "sent.csv", "\n".join(rows) + "\n")
            fj = os.path.join(d, "f.json")
            code, out, err = call("verify", table, "-c", CONFIG,
                                  "--findings-json", fj)
            self.assertEqual(code, 1)
            with open(fj, encoding="utf-8") as fh:
                raw = fh.read()
            for text in (out, err, raw):
                for value in self.SENTINELS:
                    self.assertNotIn(value, text)
            # the same holds for a satisfied run output: class labels such as
            # the generalized ages never appear either
            out = make_out_csv(d)
            code, out2, err2 = call("verify", out, "-c", CONFIG)
            self.assertEqual(code, 0)
            for text in (out2, err2):
                self.assertNotIn("20-24", text)
                self.assertNotIn("15100**", text)

    def test_column_names_may_appear(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            with open(out, encoding="utf-8") as fh:
                lines = fh.read().splitlines(True)
            withname = write(d, "withname.csv",
                             "name," + lines[0]
                             + "".join(f"p{i},{l}" for i, l in
                                       enumerate(lines[1:])))
            code, _, err, obj, _ = verify_findings(d, withname)
            self.assertEqual(code, 1)
            self.assertIn("name", err)              # the column name shows
            self.assertEqual(obj["identifier_columns_present"], ["name"])


class VerifyFormats(unittest.TestCase):
    """Every input format checks the same table to the same numbers."""

    def test_json_and_xml_outputs_of_the_same_run(self):
        with tempfile.TemporaryDirectory() as d:
            out_csv = make_out_csv(d)
            out_json = os.path.join(d, "out.json")
            out_xml = os.path.join(d, "out.xml")
            code, _, err = call("run", PEOPLE, "-c", CONFIG, "-o", out_json,
                                "--quiet")
            self.assertEqual(code, 0, err)
            code, _, err = call("run", PEOPLE, "-c", CONFIG, "-o", out_xml,
                                "--quiet")
            self.assertEqual(code, 0, err)
            base = verify_findings(d, out_csv)[3]
            for path in (out_json, out_xml):
                got = verify_findings(d, path)[3]
                self.assertEqual(got, OUT_FINDINGS)
                self.assertEqual(got, base)

    def test_xlsx_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            out_csv = make_out_csv(d)
            with open(out_csv, encoding="utf-8", newline="") as fh:
                table = list(__import__("csv").reader(fh))
            book = write(d, "out.xlsx", tiny_xlsx(table[0], table[1:]))
            code, _, err, obj, raw_xlsx = verify_findings(d, book)
            self.assertEqual(code, 0, err)
            self.assertEqual(obj, OUT_FINDINGS)
            _, _, _, _, raw_csv = verify_findings(d, out_csv)
            self.assertEqual(raw_xlsx, raw_csv)      # byte-identical findings


class VerifyDeterminism(unittest.TestCase):
    """Repeated runs are byte-identical, in both languages."""

    def test_repeated_runs_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            first = call("verify", out, "-c", CONFIG, "--findings-json",
                         os.path.join(d, "a.json"))
            second = call("verify", out, "-c", CONFIG, "--findings-json",
                          os.path.join(d, "b.json"))
            self.assertEqual(first, second)
            with open(os.path.join(d, "a.json"), "rb") as fh:
                a = fh.read()
            with open(os.path.join(d, "b.json"), "rb") as fh:
                b = fh.read()
            self.assertEqual(a, b)

    def test_japanese_report_and_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            code, out_text, err = call("verify", out, "-c", CONFIG,
                                       "--lang", "ja")
            self.assertEqual(code, 0)
            self.assertIn("状態: satisfied", err)
            self.assertIn("理由: なし", err)
            first = call("verify", out, "-c", CONFIG, "--lang", "ja")
            self.assertEqual(first, (code, out_text, err))
            # --quiet skips the report; stdout stays empty either way
            code, out_text, err = call("verify", out, "-c", CONFIG, "--quiet")
            self.assertEqual((code, out_text, err), (0, "", ""))

    def test_rows_over_limit_note_is_integers_only(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            code, _, err = call("verify", out, "-c", CONFIG, "--max-rows", "10")
            self.assertEqual(code, 0)
            self.assertIn("note: 573 record(s) exceed the limit 10", err)
            self.assertIn("the observation reads all of them", err)


class VerifyAlignment(unittest.TestCase):
    """verify's numbers are the engine's own level-0 numbers."""

    def test_independent_recomputation_agrees(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            _, _, _, obj, _ = verify_findings(d, out)
            got = recompute(out, ["age", "zip", "sex"], ["diagnosis"], 5, 2)
            for key, value in got.items():
                self.assertEqual(obj[key], value, key)
            # the raw input table, k=5, l=2: raw QI values are counted
            _, _, _, obj, _ = verify_findings(d, PEOPLE)
            got = recompute(PEOPLE, ["age", "zip", "sex"], ["diagnosis"], 5, 2)
            for key, value in got.items():
                self.assertEqual(obj[key], value, key)

    def test_verify_matches_runs_own_remeasurement(self):
        # the receipt of a run measures the output with measure(); verify's
        # numbers must agree with what the receipt reported (records, k,
        # crowds, diversity) on the same table
        with tempfile.TemporaryDirectory() as d:
            receipt = os.path.join(d, "r.json")
            out = os.path.join(d, "out.csv")
            code, _, err = call("run", PEOPLE, "-c", CONFIG, "-o", out,
                                "--report-json", receipt)
            self.assertEqual(code, 0, err)
            with open(receipt, encoding="utf-8") as fh:
                rep = json.load(fh)
            _, _, _, obj, _ = verify_findings(d, out)
            self.assertEqual(obj["records"], rep["result"]["records_out"])
            self.assertEqual(obj["smallest_class"],
                             rep["privacy"]["k_achieved"])
            self.assertEqual(obj["classes"], rep["privacy"]["crowds"])
            for column, distinct in rep["privacy"]["diversity"].items():
                entry = next(e for e in obj["sensitive"]
                             if e["column"] == column)
                self.assertEqual(entry["min_distinct"], distinct)


class VerifyStructure(unittest.TestCase):
    """Import structure and the module pin."""

    BANNED_EVERYWHERE = {"sieve_crowd.verify"}

    def probe(self, argv, banned):
        code = (
            "import sys; from sieve_crowd.cli import main; "
            "main(%r); hit = %r & set(sys.modules); "
            "print('OK' if not hit else 'IMPORTED:' + ','.join(sorted(hit)))"
        ) % (argv, banned)
        p = subprocess.run([sys.executable, "-c", code], cwd=REPO,
                           capture_output=True, text=True)
        self.assertIn("OK", p.stdout, p.stdout + p.stderr)
        self.assertNotIn("IMPORTED:", p.stdout)

    def test_no_subcommand_pulls_verify_in(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.csv")
            self.probe(["run", PEOPLE, "-c", CONFIG, "-o", out, "--quiet"],
                       self.BANNED_EVERYWHERE)
            self.probe(["plan", PEOPLE, "-c", CONFIG], self.BANNED_EVERYWHERE)
            self.probe(["inspect", PEOPLE], self.BANNED_EVERYWHERE)
            self.probe(["audit", PEOPLE, "-c", CONFIG], self.BANNED_EVERYWHERE)
            self.probe(["scan", PEOPLE, "-o", os.path.join(d, "s.html")],
                       self.BANNED_EVERYWHERE)

    def test_verify_handler_pulls_verify_in(self):
        code = ("import sys; from sieve_crowd.cli import main; "
                "main(%r); print('PRESENT' if 'sieve_crowd.verify' "
                "in sys.modules else 'MISSING')")
        with tempfile.TemporaryDirectory() as d:
            out = make_out_csv(d)
            p = subprocess.run(
                [sys.executable, "-c", code % (["verify", out, "-c", CONFIG,
                                                 "--quiet"],)],
                cwd=REPO, capture_output=True, text=True)
            self.assertIn("PRESENT", p.stdout, p.stdout + p.stderr)

    def test_verify_module_is_frozen_at_0100(self):
        with open(os.path.join(REPO, "sieve_crowd", "verify.py"), "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(),
                             VERIFY_PY_SHA)


if __name__ == "__main__":
    unittest.main()
