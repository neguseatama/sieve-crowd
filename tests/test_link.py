"""link tests (v0.11.0): observe the reach of an external table.

The design values run on small tables built inline: a published table with
`age_band` / `area` / `diagnosis` and an external table with `age` / `area`
/ `name`, matched with `--on age_band=age --on area`.  Every number the
contract fixes was counted by hand on the same tables and is asserted here —
the 0 / 1 / 2+ buckets, the integer permille, and the leave-one-out counts
(dropping `area` lowers the single-match rows from 3 to 2).  Beyond the
design values: generalized containment through the existing generalizers
(widths, bins, hierarchy, prefix, `*`, the empty value), the error classes
and their exit code 2, the sentinel rule (no cell value in stdout, stderr
or the findings JSON), the four input formats, byte determinism in both
languages, and the import structure with the module pin.

The link module is imported by the link handler only; run, plan, inspect,
audit, scan and verify never pull it in (probe below).  link.py is frozen
at 0.11.0 and its sha256 is pinned here.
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
LINK_PY_SHA = "e6b7970e034ef19b269563e6a3e326ecc08312f61998ac95706cba996623d35c"

PUBLIC_CSV = ("age_band,area,diagnosis\n"
              "20-39,tokyo,flu\n"
              "40-59,osaka,cold\n"
              "60-79,tokyo,flu\n")
EXTERNAL_CSV = ("age,area,name\n"
                "34,tokyo,Alice\n"
                "45,osaka,Bob\n"
                "67,tokyo,Carol\n"
                "28,kyoto,Dave\n")
PUBLIC_CONFIG = {"k": 2, "columns": {
    "age_band": {"role": "qi", "type": "numeric", "widths": [20]},
    "area": {"role": "qi", "type": "exact"},
    "diagnosis": {"role": "sensitive"}}}

# the design values, counted by hand on the two tables above: every
# external person lands on exactly one public row (34 -> 20-39/tokyo,
# 45 -> 40-59/osaka, 67 -> 60-79/tokyo, 28 -> no row with area kyoto), so
# all three public rows match exactly one external row
DESIGN_FINDINGS = {
    "public_records": 3,
    "external_records": 4,
    "on": [{"table": "age_band", "external": "age"},
           {"table": "area", "external": "area"}],
    "matches": {"zero": 0, "one": 3, "two_or_more": 0},
    "one_match_permille": 1000,
    "leave_one_out": [{"without": "age_band", "single_match": 1},
                      {"without": "area", "single_match": 2}],
    "version": "0.11.0",
}

DESIGN_TEXT = [
    "Sieve Crowd 0.11.0",
    "Public table: 3 rows, external table: 4 rows",
    "On columns: age_band=age, area",
    "Rows matching 0 external rows: 0",
    "Rows matching exactly 1 external row: 3",
    "Rows matching 2 or more external rows: 0",
    "Single-match share (per mille): 1000",
    "Single-match rows without one column:",
    "  age_band: 1",
    "  area: 2",
]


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


def design_files(d):
    """The design tables and their configuration, written into d."""
    table = write(d, "public.csv", PUBLIC_CSV)
    ext = write(d, "external.csv", EXTERNAL_CSV)
    cfg = write(d, "config.json", json.dumps(PUBLIC_CONFIG))
    return table, ext, cfg


def link(d, table, ext, *extra):
    """link with --findings-json; returns (code, out, err, obj, raw)."""
    fj = os.path.join(d, "findings.json")
    code, out, err = call("link", "--table", table, "--external", ext,
                          "--on", "age_band=age", "--on", "area",
                          "-c", os.path.join(d, "config.json"),
                          "--findings-json", fj, *extra)
    obj, raw = None, ""
    if os.path.exists(fj):
        with open(fj, encoding="utf-8") as fh:
            raw = fh.read()
        obj = json.loads(raw)
    return code, out, err, obj, raw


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


class LinkDesignValues(unittest.TestCase):
    """The design values, counted by hand, hold on the small tables."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.table, self.ext, _ = design_files(self.d)

    def test_hand_counted_numbers(self):
        code, out, err, obj, raw = link(self.d, self.table, self.ext)
        self.assertEqual(code, 0, err)
        self.assertEqual(obj, DESIGN_FINDINGS)
        self.assertEqual(raw, json.dumps(obj, ensure_ascii=False,
                                         indent=2, sort_keys=True) + "\n")
        self.assertEqual(out.splitlines(), DESIGN_TEXT)
        self.assertEqual(err, "")                # errors only, none here

    def test_dropping_area_lowers_the_single_match_rows(self):
        # the design value: without `area` the single-match rows drop from
        # 3 to 2 (the tokyo rows each see the two tokyo persons)
        _, _, _, obj, _ = link(self.d, self.table, self.ext)
        self.assertEqual([e["single_match"] for e in obj["leave_one_out"]],
                         [1, 2])
        self.assertEqual([e["without"] for e in obj["leave_one_out"]],
                         ["age_band", "area"])

    def test_empty_external_table_is_all_zero(self):
        ext = write(self.d, "empty.csv", "age,area,name\n")
        code, out, _, obj, _ = link(self.d, self.table, ext)
        self.assertEqual(code, 0)
        self.assertEqual(obj["external_records"], 0)
        self.assertEqual(obj["matches"], {"zero": 3, "one": 0,
                                          "two_or_more": 0})
        self.assertEqual(obj["one_match_permille"], 0)
        self.assertEqual(obj["leave_one_out"],
                         [{"without": "age_band", "single_match": 0},
                          {"without": "area", "single_match": 0}])

    def test_empty_public_table_is_all_zero(self):
        table = write(self.d, "nopublic.csv", "age_band,area,diagnosis\n")
        code, _, _, obj, _ = link(self.d, table, self.ext)
        self.assertEqual(code, 0)
        self.assertEqual(obj["public_records"], 0)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 0,
                                          "two_or_more": 0})
        self.assertEqual(obj["one_match_permille"], 0)

    def test_duplicate_external_rows_count_separately(self):
        table = write(self.d, "one.csv", "age_band,area\n20-39,tokyo\n")
        ext = write(self.d, "twins.csv",
                    "age,area\n34,tokyo\n34,tokyo\n")
        code, _, _, obj, _ = link(self.d, table, ext)
        self.assertEqual(code, 0)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 0,
                                          "two_or_more": 1})
        self.assertEqual(obj["one_match_permille"], 0)

    def test_a_band_can_hold_two_external_rows(self):
        table = write(self.d, "band.csv", "age_band,area\n20-39,tokyo\n")
        ext = write(self.d, "crowd.csv",
                    "age,area\n22,tokyo\n35,tokyo\n40,tokyo\n")
        code, _, _, obj, _ = link(self.d, table, ext)
        self.assertEqual(code, 0)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 0,
                                          "two_or_more": 1})
        # without age_band the tokyo row still sees all three tokyo rows
        self.assertEqual(obj["leave_one_out"],
                         [{"without": "age_band", "single_match": 0},
                          {"without": "area", "single_match": 0}])


class LinkGeneralizedValues(unittest.TestCase):
    """Containment through the existing generalizers, no new rules."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def run_case(self, table_csv, ext_csv, columns, on=("age_band=age", "area")):
        write(self.d, "public.csv", table_csv)
        write(self.d, "external.csv", ext_csv)
        cfg = write(self.d, "config.json",
                    json.dumps({"k": 2, "columns": columns}))
        argv = ["link", "--table", os.path.join(self.d, "public.csv"),
                "--external", os.path.join(self.d, "external.csv")]
        for pair in on:
            argv += ["--on", pair]
        argv += ["-c", cfg, "--findings-json", os.path.join(self.d, "f.json")]
        code, _, err = call(*argv)
        with open(os.path.join(self.d, "f.json"), encoding="utf-8") as fh:
            return code, err, json.load(fh)

    def test_open_ended_bins(self):
        # the bins definition 0-19 / 20-39 / 40-64 / 65+ (edges 0, 20, 40, 65)
        code, err, obj = self.run_case(
            "age_band,area\n65+,tokyo\n20-39,osaka\n",
            "age,area\n70,tokyo\n30,osaka\n5,osaka\n",
            {"age_band": {"role": "qi", "type": "numeric",
                          "bins": [0, 20, 40, 65]},
             "area": {"role": "qi", "type": "exact"}})
        self.assertEqual(code, 0, err)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 2,
                                          "two_or_more": 0})
        self.assertEqual(obj["leave_one_out"],
                         [{"without": "age_band", "single_match": 1},
                          {"without": "area", "single_match": 2}])

    def test_category_hierarchy_parent_label(self):
        # the published area is the hierarchy parent, the external value is
        # the child: kanto contains tokyo
        code, err, obj = self.run_case(
            "age_band,area\n20-39,kanto\n40-59,kansai\n",
            "age,area\n34,tokyo\n45,osaka\n67,kyoto\n",
            {"age_band": {"role": "qi", "type": "numeric", "widths": [20]},
             "area": {"role": "qi", "type": "category",
                      "hierarchy": {"tokyo": ["kanto"], "osaka": ["kansai"]}}})
        self.assertEqual(code, 0, err)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 2,
                                          "two_or_more": 0})

    def test_prefix_mask_bands_same_length_values(self):
        # the published zip is masked with the existing prefix definition;
        # an external zip of the same length shares the band, shorter and
        # different values do not
        code, err, obj = self.run_case(
            "zip,area\n15100**,tokyo\n",
            "zip,area\n1510099,tokyo\n1520001,tokyo\n151,tokyo\n",
            {"zip": {"role": "qi", "type": "prefix", "length": 4},
             "area": {"role": "qi", "type": "exact"}},
            on=("zip", "area"))
        self.assertEqual(code, 0, err)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 1,
                                          "two_or_more": 0})
        self.assertEqual(obj["one_match_permille"], 1000)

    def test_star_excludes_nothing_and_empty_matches_empty(self):
        code, err, obj = self.run_case(
            "age_band,area\n*,tokyo\n20-39,\n,tokyo\n",
            "age,area\n44,tokyo\n34,osaka\n,\n",
            {"age_band": {"role": "qi", "type": "numeric", "widths": [20]},
             "area": {"role": "qi", "type": "exact"}})
        self.assertEqual(code, 0, err)
        # the tokyo star row sees the one tokyo person; the empty cells
        # match only the empty cell, so two rows stay at zero
        self.assertEqual(obj["matches"], {"zero": 2, "one": 1,
                                          "two_or_more": 0})
        self.assertEqual(obj["one_match_permille"], 333)   # 1000 * 1 // 3

    def test_exact_public_column_compares_exactly(self):
        # a public column without a generalizer (role other than qi) is an
        # equality match on the normalized values: its literal "*" is a
        # value like any other, not the top label of a hierarchy
        code, err, obj = self.run_case(
            "age_band,area\n20-39,*\n",
            "age,area\n34,tokyo\n",
            {"age_band": {"role": "qi", "type": "numeric", "widths": [20]},
             "area": {"role": "keep"}})
        self.assertEqual(code, 0, err)
        self.assertEqual(obj["matches"], {"zero": 1, "one": 0,
                                          "two_or_more": 0})
        # the same tables with the column declared qi and exact: "*" is the
        # top label there and excludes nothing
        code, err, obj = self.run_case(
            "age_band,area\n20-39,*\n",
            "age,area\n34,tokyo\n",
            {"age_band": {"role": "qi", "type": "numeric", "widths": [20]},
             "area": {"role": "qi", "type": "exact"}})
        self.assertEqual(code, 0, err)
        self.assertEqual(obj["matches"], {"zero": 0, "one": 1,
                                          "two_or_more": 0})


class LinkErrors(unittest.TestCase):
    """Wrong columns, wrong names, unreadable inputs: one line, exit 2."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.table, self.ext, self.cfg = design_files(self.d)

    def link_raw(self, *on, table=None, ext=None, cfg=None):
        args = ["link", "--table", table or self.table,
                "--external", ext or self.ext]
        for pair in on:
            args += ["--on", pair]
        args += ["-c", cfg or self.cfg]
        return call(*args)

    def test_column_not_in_the_public_table(self):
        code, _, err = self.link_raw("zip=age", "area")
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1],
                         "error: column(s) not in the table: zip")

    def test_column_not_in_the_configuration(self):
        table = write(self.d, "memo.csv",
                      "memo,age_band,area\nx,20-39,tokyo\n")
        code, _, err = self.link_raw("memo=age", "area", table=table)
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1],
                         "error: column(s) not in the configuration: memo")

    def test_column_not_in_the_external_table(self):
        code, _, err = self.link_raw("age_band=years", "area")
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1],
                         "error: column(s) not in the external table: years")

    def test_column_named_more_than_once(self):
        code, _, err = self.link_raw("area", "area")
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1],
                         "error: --on names column(s) more than once: area")
        code, _, err = self.link_raw("age_band=age", "area=age")
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1],
                         "error: --on names column(s) more than once: age")

    def test_malformed_on_text(self):
        for text in ("=age", "age=", "="):
            code, _, err = self.link_raw(text)
            self.assertEqual(code, 2, text)
            self.assertEqual(err.splitlines()[-1],
                             "error: --on needs COLUMN or PUBLIC=EXTERNAL",
                             text)

    def test_duplicate_column_names_are_named_per_table(self):
        dup_pub = write(self.d, "dup_pub.csv",
                        "age_band,age_band,area\n20-39,20-39,tokyo\n")
        code, _, err = self.link_raw("age_band=age", "area",
                                     table=dup_pub)
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1],
                         "error: the public table has duplicate column names")
        dup_ext = write(self.d, "dup_ext.csv", "age,age\n34,34\n")
        code, _, err = self.link_raw("age_band=age", ext=dup_ext)
        self.assertEqual(code, 2)
        self.assertEqual(
            err.splitlines()[-1],
            "error: the external table has duplicate column names")

    def test_unreadable_and_unknown_formats(self):
        code, _, err = self.link_raw("age_band=age", "area",
                                     ext=write(self.d, "roster.tar", b"junk\n"))
        self.assertEqual(code, 2)
        self.assertIn("error: unknown table format '.tar'", err)
        ragged = write(self.d, "ragged.csv", "age,area\n34\n")
        code, _, err = self.link_raw("age_band=age", "area", ext=ragged)
        self.assertEqual(code, 2)
        self.assertIn("error: row 2 has 1 fields, the header has 2", err)

    def test_refused_encoding_shares_exit_2(self):
        bad = write(self.d, "u16.csv",
                    b"\xff\xfe" + "age,area\n34,tokyo\n".encode("utf-16-le"))
        code, _, err = self.link_raw("age_band=age", "area", ext=bad)
        self.assertEqual(code, 2)
        self.assertEqual(err.splitlines()[-1], "error: unsupported_encoding")

    def test_missing_files_and_broken_config(self):
        code, _, err = self.link_raw("age_band=age", "area",
                                     ext=os.path.join(self.d, "nope.csv"))
        self.assertEqual(code, 2)
        self.assertIn("error: cannot read the external table", err)
        code, _, err = self.link_raw("age_band=age", "area",
                                     cfg=os.path.join(self.d, "nocfg.json"))
        self.assertEqual(code, 2)
        self.assertIn("error: cannot read the configuration or key", err)
        badcfg = write(self.d, "badcfg.json", b"{not json")
        code, _, err = self.link_raw("age_band=age", "area", cfg=badcfg)
        self.assertEqual(code, 2)
        self.assertIn("error: the configuration is not valid JSON", err)

    def test_usage_errors(self):
        # --on is required
        code, _, _ = call("link", "--table", self.table,
                          "--external", self.ext, "-c", self.cfg)
        self.assertEqual(code, 2)
        # so are --table and --external
        code, _, _ = call("link", "--on", "area", "-c", self.cfg)
        self.assertEqual(code, 2)

    def test_nothing_is_written_on_error(self):
        fj = os.path.join(self.d, "f.json")
        code, _, _ = call("link", "--table", self.table, "--external",
                          os.path.join(self.d, "nope.csv"), "--on", "area",
                          "-c", self.cfg, "--findings-json", fj)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(fj))


class LinkSentinels(unittest.TestCase):
    """No cell value ever reaches stdout, stderr or the findings JSON."""

    def test_values_stay_in_the_tables(self):
        with tempfile.TemporaryDirectory() as d:
            table, ext, cfg = design_files(d)
            # the external names and the public diagnoses are distinctive
            # cell values; the band label is a public cell value too
            code, out, err = call("link", "--table", table, "--external",
                                  ext, "--on", "age_band=age", "--on", "area",
                                  "-c", cfg)
            self.assertEqual(code, 0)
            for text in (out, err):
                for value in ("Alice", "Bob", "Carol", "Dave", "flu", "cold",
                              "20-39", "40-59", "60-79", "34", "45"):
                    self.assertNotIn(value, text)
            fj = os.path.join(d, "f.json")
            code, _, _ = call("link", "--table", table, "--external", ext,
                              "--on", "age_band=age", "--on", "area",
                              "-c", cfg, "--findings-json", fj)
            with open(fj, encoding="utf-8") as fh:
                raw = fh.read()
            for value in ("Alice", "Bob", "Carol", "Dave", "flu", "cold",
                          "20-39", "tokyo", "osaka", "kyoto"):
                self.assertNotIn(value, raw)
            # column names are allowed, values are not
            self.assertIn("age_band", raw)
            self.assertIn('"external": "age"', raw)

    def test_column_names_may_appear(self):
        with tempfile.TemporaryDirectory() as d:
            table, ext, cfg = design_files(d)
            code, out, _, _, _ = link(d, table, ext)
            self.assertEqual(code, 0)
            self.assertIn("age_band=age", out)
            self.assertIn("area", out)


class LinkFormats(unittest.TestCase):
    """Every input format observes the same table to the same numbers."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.table, self.ext, self.cfg = design_files(self.d)

    def test_json_and_xml_tables(self):
        _, _, _, _, raw_csv = link(self.d, self.table, self.ext)
        pub_rows = [["age_band", "area", "diagnosis"],
                    ["20-39", "tokyo", "flu"],
                    ["40-59", "osaka", "cold"],
                    ["60-79", "tokyo", "flu"]]
        ext_rows = [["age", "area", "name"],
                    ["34", "tokyo", "Alice"], ["45", "osaka", "Bob"],
                    ["67", "tokyo", "Carol"], ["28", "kyoto", "Dave"]]
        pub_json = write(self.d, "public.json", json.dumps(
            [dict(zip(pub_rows[0], r)) for r in pub_rows[1:]]))
        ext_json = write(self.d, "external.json", json.dumps(
            [dict(zip(ext_rows[0], r)) for r in ext_rows[1:]]))
        _, _, _, _, raw_json = link(self.d, pub_json, ext_json)
        self.assertEqual(raw_json, raw_csv)
        pub_xml = write(self.d, "public.xml",
                        "<?xml version='1.0' encoding='UTF-8'?>\n<table>\n"
                        + "".join(
                            "  <row>\n" + "".join(
                                f'    <f name="{n}">{v}</f>\n'
                                for n, v in zip(pub_rows[0], r))
                            + "  </row>\n" for r in pub_rows[1:])
                        + "</table>\n")
        ext_xml = write(self.d, "external.xml",
                        "<?xml version='1.0' encoding='UTF-8'?>\n<table>\n"
                        + "".join(
                            "  <row>\n" + "".join(
                                f'    <f name="{n}">{v}</f>\n'
                                for n, v in zip(ext_rows[0], r))
                            + "  </row>\n" for r in ext_rows[1:])
                        + "</table>\n")
        _, _, _, _, raw_xml = link(self.d, pub_xml, ext_xml)
        self.assertEqual(raw_xml, raw_csv)

    def test_xlsx_round_trip(self):
        _, _, _, _, raw_csv = link(self.d, self.table, self.ext)
        import csv as _csv
        with open(self.table, encoding="utf-8", newline="") as fh:
            pub = list(_csv.reader(fh))
        with open(self.ext, encoding="utf-8", newline="") as fh:
            ext = list(_csv.reader(fh))
        pub_xlsx = write(self.d, "public.xlsx",
                         tiny_xlsx(pub[0], pub[1:]))
        ext_xlsx = write(self.d, "external.xlsx",
                         tiny_xlsx(ext[0], ext[1:]))
        code, _, err, _, raw_xlsx = link(self.d, pub_xlsx, ext_xlsx)
        self.assertEqual(code, 0, err)
        self.assertEqual(raw_xlsx, raw_csv)


class LinkDeterminism(unittest.TestCase):
    """Repeated runs are byte-identical, in both languages."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.table, self.ext, self.cfg = design_files(self.d)

    def test_repeated_runs_are_byte_identical(self):
        first = link(self.d, self.table, self.ext)
        second = link(self.d, self.table, self.ext)
        self.assertEqual(first, second)
        # and in Japanese
        ja_first = link(self.d, self.table, self.ext, "--lang", "ja")
        ja_second = link(self.d, self.table, self.ext, "--lang", "ja")
        self.assertEqual(ja_first, ja_second)
        self.assertEqual(ja_first[0], 0)
        self.assertIn("公開する表: 3 行、外部の表: 4 行", ja_first[1])
        self.assertIn("1 件一致の割合（千分率）: 1000", ja_first[1])
        self.assertIn("列を 1 つ除いたときの 1 件一致の行:", ja_first[1])

    def test_over_limit_note_names_the_table(self):
        code, out, err, obj, _ = link(self.d, self.table, self.ext,
                                      "--max-rows", "2")
        self.assertEqual(code, 0)
        self.assertIn("note: the public table has 3 record(s), beyond the "
                      "limit 2; the observation reads all of them", out)
        self.assertIn("note: the external table has 4 record(s), beyond the "
                      "limit 2; the observation reads all of them", out)
        self.assertEqual(obj["matches"], DESIGN_FINDINGS["matches"])
        code, out, _ = call("link", "--table", self.table, "--external",
                            self.ext, "--on", "age_band=age", "--on", "area",
                            "-c", self.cfg, "--max-rows", "2", "--lang", "ja")
        self.assertIn("注意: 公開する表は 3 件で、上限 2 件を超えています。"
                      "観測はすべての行を読みます", out)

    def test_single_name_pairs_and_many_pairs(self):
        # a column present on both sides can be named once; the text shows
        # it once, the JSON keeps both keys
        code, out, err = call(
            "link", "--table", self.table, "--external", self.ext,
            "--on", "age_band=age", "--on", "area", "-c", self.cfg)
        self.assertEqual(code, 0, err)
        self.assertIn("On columns: age_band=age, area", out)
        fj = os.path.join(self.d, "f.json")
        code, _, err = call(
            "link", "--table", self.table, "--external", self.ext,
            "--on", "age_band=age", "--on", "area", "-c", self.cfg,
            "--findings-json", fj)
        self.assertEqual(code, 0, err)
        with open(fj, encoding="utf-8") as fh:
            obj = json.load(fh)
        self.assertEqual(obj["on"],
                         [{"table": "age_band", "external": "age"},
                          {"table": "area", "external": "area"}])


class LinkStructure(unittest.TestCase):
    """Import structure and the module pin."""

    BANNED_EVERYWHERE = {"sieve_crowd.link"}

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

    def test_no_subcommand_pulls_link_in(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.csv")
            self.probe(["run", PEOPLE, "-c", CONFIG, "-o", out, "--quiet"],
                       self.BANNED_EVERYWHERE)
            self.probe(["plan", PEOPLE, "-c", CONFIG], self.BANNED_EVERYWHERE)
            self.probe(["inspect", PEOPLE], self.BANNED_EVERYWHERE)
            self.probe(["audit", PEOPLE, "-c", CONFIG], self.BANNED_EVERYWHERE)
            self.probe(["scan", PEOPLE, "-o", os.path.join(d, "s.html")],
                       self.BANNED_EVERYWHERE)
            self.probe(["verify", PEOPLE, "-c", CONFIG],
                       self.BANNED_EVERYWHERE)

    def test_link_handler_pulls_link_in(self):
        code = ("import sys; from sieve_crowd.cli import main; "
                "main(%r); print('PRESENT' if 'sieve_crowd.link' "
                "in sys.modules else 'MISSING')")
        with tempfile.TemporaryDirectory() as d:
            table, ext, cfg = design_files(d)
            p = subprocess.run(
                [sys.executable, "-c",
                 code % (["link", "--table", table, "--external", ext,
                          "--on", "age_band=age", "--on", "area", "-c", cfg],)],
                cwd=REPO, capture_output=True, text=True)
            self.assertIn("PRESENT", p.stdout, p.stdout + p.stderr)

    def test_link_module_is_frozen_at_0110(self):
        with open(os.path.join(REPO, "sieve_crowd", "link.py"), "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(),
                             LINK_PY_SHA)


if __name__ == "__main__":
    unittest.main()
