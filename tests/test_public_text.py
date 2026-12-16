"""Sieve Crowd 0.10.0 — tests for the public text check.

What is fixed here:
  - The copyright notice is in README.md and LICENSE.
  - The version agrees across pyproject.toml, the module, CHANGELOG.md and
    the README titles.
  - The public text of the current tree passes tools/check_public_text.py.
  - Every kind of finding turns the check red (one input per kind), and plain
    text stays green.
  - The per-file baseline for comments and docstrings can only go down: more
    findings than the baseline are red, and a baseline larger than the real
    count is red.
  - The extra patterns (a file named by an environment variable) are applied
    and never echo the matched text.
  - No rules document is stored in the repository.
"""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import sieve_crowd  # noqa: E402

CHECKER = REPO / "tools" / "check_public_text.py"
COPYRIGHT_LINE = "Copyright (c) 2026 Kai IWASAKI"
README_TITLE = f"# Sieve Crowd v{sieve_crowd.__version__}"


def load_checker():
    spec = importlib.util.spec_from_file_location("check_public_text",
                                                  CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_checker(args=None):
    cmd = [sys.executable, str(CHECKER)] + [str(a) for a in (args or [])]
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8")


def write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class CopyrightNotice(unittest.TestCase):
    def test_readme_md_carries_copyright(self):
        text = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn(COPYRIGHT_LINE, text)

    def test_license_carries_copyright(self):
        text = (REPO / "LICENSE").read_text(encoding="utf-8")
        self.assertIn(COPYRIGHT_LINE, text)

    def test_authors_in_pyproject(self):
        text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('authors = [{ name = "Kai IWASAKI" }]', text)


class VersionPins(unittest.TestCase):
    def test_version_sources_agree(self):
        pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version = "([^"]+)"', pyproject, re.M)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), sieve_crowd.__version__)

        changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.M)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), sieve_crowd.__version__)

        for name in ("README.md", "README.ja.md"):
            text = (REPO / name).read_text(encoding="utf-8")
            self.assertIn(README_TITLE, text)
            self.assertEqual(text.count(README_TITLE), 1, name)


class CurrentTreePasses(unittest.TestCase):
    def test_checker_exits_zero_on_repo(self):
        proc = run_checker()
        self.assertEqual(proc.returncode, 0,
                         f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn("violations 0", proc.stdout)

    def test_default_scan_covers_the_public_files(self):
        mod = load_checker()
        findings, scanned = mod.scan_repo(REPO)
        self.assertEqual(findings, [])
        names = {p.relative_to(REPO).as_posix() for p in scanned}
        for expected in ("README.md", "README.ja.md", "LICENSE",
                         "pyproject.toml", "AGENTS.md", "CHANGELOG.md",
                         "docs/SPEC.md", "docs/SPEC.ja.md",
                         "sieve_crowd/cli.py", "sieve_crowd/verify.py",
                         "tests/test_verify.py", "tools/check_wheel.py"):
            self.assertIn(expected, names)
        self.assertIn("tools/check_public_text.py", names)
        self.assertIn("tests/test_public_text.py", names)

    def test_baseline_is_a_plain_mapping_of_counts(self):
        data = json.loads((REPO / "tests" /
                           "public_text_baseline.json").read_text("utf-8"))
        self.assertIsInstance(data, dict)
        for key, value in data.items():
            self.assertIsInstance(key, str)
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)


class EachKindTurnsRed(unittest.TestCase):
    """One input per kind of finding; each must turn the check red."""

    RED_INPUTS = [
        ("dev_environment", "Measured on a sandbox."),
        ("dev_environment", "Saved to /Users/someone/work."),
        ("dev_environment", "Saved to /home/someone/work."),
        ("dev_environment", "Saved to C:\\Users\\someone\\work."),
        ("section_ref", "See §3.1 for details."),
        ("dated_decision", "Changed by the 2026-11-23 decision."),
        ("dated_decision", "2026-11-23 の決定により変更。"),
        ("vendor_suffix", "ExampleApp-style notes"),
        ("vendor_suffix", "ExampleApp-like notes"),
        ("vendor_suffix", "ExampleApp風のノート"),
        ("vendor_suffix", "ExampleApp 風のノート"),
        ("placeholder", "TODO: fill in."),
        ("test_number", "Added CR-T13 for this."),
    ]

    def test_each_input_is_flagged_through_text_option(self):
        for token, text in self.RED_INPUTS:
            with tempfile.TemporaryDirectory() as td:
                probe = write(td, "probe.txt", text + "\n")
                proc = run_checker(["--text", probe])
                self.assertEqual(proc.returncode, 1, (token, text,
                                                      proc.stdout))
                self.assertIn(token, proc.stdout, text)
                self.assertIn("probe.txt", proc.stdout)

    def test_plain_text_stays_green(self):
        samples = [
            "Added: a verify subcommand. Changed: the install section.",
            "北風が吹く。 style guide. likely and unlikely words.",
            "この表を読むと、群れの大きさが観測できます。",
            "Release 0.10.0 of 2026-12-16 is the current one.",
        ]
        for text in samples:
            with tempfile.TemporaryDirectory() as td:
                probe = write(td, "ok.txt", text + "\n")
                proc = run_checker(["--text", probe])
                self.assertEqual(proc.returncode, 0, (text, proc.stdout))

    def test_commit_message_text_is_checked_like_any_text(self):
        with tempfile.TemporaryDirectory() as td:
            clean = write(td, "clean.txt",
                          "feat: add the verify subcommand\n\nAn anonymized "
                          "table can now be checked on its own.\n")
            self.assertEqual(run_checker(["--text", clean]).returncode, 0)
            dirty = write(td, "dirty.txt",
                          "feat: add verify\n\n- measured 2026-11-23 on "
                          "/home/someone\n")
            self.assertEqual(run_checker(["--text", dirty]).returncode, 1)

    def test_invalid_utf8_is_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            probe = Path(td) / "bad.txt"
            probe.write_bytes(b"\xff\xfe\x00bad\n")
            proc = run_checker(["--text", probe])
            self.assertEqual(proc.returncode, 1)
            self.assertIn("invalid_utf8", proc.stdout)

    def test_usage_errors_exit_two(self):
        self.assertEqual(run_checker(["--nonsense"]).returncode, 2)
        self.assertEqual(run_checker(["--text"]).returncode, 2)
        self.assertEqual(
            run_checker(["--text", "no-such-file.txt"]).returncode, 2)


class OutputEncoding(unittest.TestCase):
    """The output is UTF-8 whatever the locale of the process is.

    A runner whose pipes default to a legacy code page (for example, cp1252
    on Windows) must neither garble the output nor crash on Japanese text.
    """

    def _run_with_legacy_locale(self, text):
        import os
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "cp1252"
        with tempfile.TemporaryDirectory() as td:
            probe = write(td, "probe.txt", text)
            return subprocess.run(
                [sys.executable, str(CHECKER), "--text", str(probe)],
                capture_output=True, env=env)

    def test_output_is_utf8_even_with_a_legacy_locale(self):
        proc = self._run_with_legacy_locale("See \u00a73.1 for details.\n")
        self.assertEqual(proc.returncode, 1)
        text = proc.stdout.decode("utf-8")  # must not raise
        self.assertIn("section_ref", text)
        self.assertIn("\u00a73", text)

    def test_japanese_findings_do_not_crash_with_a_legacy_locale(self):
        proc = self._run_with_legacy_locale(
            "2026-11-23 \u306e\u6c7a\u5b9a\u306b\u3088\u308a\u5909\u66f4\u3002\n")
        self.assertEqual(proc.returncode, 1, proc.stderr.decode("utf-8",
                                                               "replace"))
        text = proc.stdout.decode("utf-8")
        self.assertIn("dated_decision", text)
        self.assertEqual(proc.stderr, b"")


class BaselineAndScopes(unittest.TestCase):
    """The scan of a repository tree: scopes and the baseline."""

    def setUp(self):
        self.mod = load_checker()

    def _repo(self, td, *, code="x = 1\n", readme="# Title\n",
              changelog="## [0.2.0] - 2026-12-01\n\n- Added a feature.\n"):
        write(td, "README.md", readme)
        write(td, "CHANGELOG.md", changelog)
        write(td, "sieve_crowd/core.py", code)

    def test_document_findings_are_zero_tolerance(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, readme="# Title\n\nSee §2 for details.\n")
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([f[2] for f in findings], ["section_ref"])

    def test_test_numbers_are_flagged_in_documents_only(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, readme="# Title\n\nCovered by CR-T01.\n")
            write(td, "tests/test_x.py",
                  '"""CR-T01: a test description."""\n')
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([(f[0], f[2]) for f in findings],
                             [("README.md", "test_number")])

    def test_only_the_newest_changelog_section_is_checked(self):
        old = ("## [0.2.0] - 2026-12-01\n\n- Added a feature.\n\n"
               "## [0.1.0] - 2026-11-29\n\n- Fixed as in §2.\n")
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, changelog=old)
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual(findings, [])
        newest = ("## [0.2.0] - 2026-12-01\n\n- Fixed as in §2.\n")
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, changelog=newest)
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([f[2] for f in findings], ["section_ref"])
            self.assertEqual(findings[0][1], 3)

    def test_code_findings_above_the_baseline_are_red(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, code="# see §4 of the document\nx = 1\n")
            findings, _ = self.mod.scan_repo(td)
            tokens = [f[2] for f in findings]
            self.assertIn("section_ref", tokens)
            self.assertIn("over_baseline", tokens)

    def test_code_findings_within_the_baseline_pass(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td, code="# see §4 of the document\nx = 1\n")
            write(td, "tests/public_text_baseline.json",
                  '{"sieve_crowd/core.py": 1}\n')
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual(findings, [])

    def test_a_baseline_above_the_real_count_is_red(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td)
            write(td, "tests/public_text_baseline.json",
                  '{"sieve_crowd/core.py": 2}\n')
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual([f[2] for f in findings], ["stale_baseline"])

    def test_exempt_files_are_not_scanned(self):
        with tempfile.TemporaryDirectory() as td:
            self._repo(td)
            write(td, "tests/test_public_text.py", "# see §1\n")
            write(td, "tools/check_public_text.py", "# see §1\n")
            findings, _ = self.mod.scan_repo(td)
            self.assertEqual(findings, [])


class ExtraPatterns(unittest.TestCase):
    """Patterns kept outside the repository, passed through a file."""

    def _extra_file(self, td, text):
        return write(td, "extra.txt", text)

    def _run(self, probe, extra):
        import os
        env = dict(os.environ)
        env["PUBLIC_TEXT_EXTRA_PATTERNS"] = str(extra)
        return subprocess.run(
            [sys.executable, str(CHECKER), "--text", str(probe)],
            capture_output=True, text=True, encoding="utf-8", env=env)

    def test_extra_pattern_turns_a_clean_text_red(self):
        with tempfile.TemporaryDirectory() as td:
            extra = self._extra_file(
                td, "# comment\n\nsecret_demo=ExampleSecretWord|OtherWord\n")
            probe = write(td, "p.txt", "A line with ExampleSecretWord inside.\n")
            proc = self._run(probe, extra)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("secret_demo", proc.stdout)

    def test_extra_pattern_never_echoes_the_matched_text(self):
        with tempfile.TemporaryDirectory() as td:
            extra = self._extra_file(td, "secret_demo=ExampleSecretWord\n")
            probe = write(td, "p.txt", "A line with ExampleSecretWord inside.\n")
            proc = self._run(probe, extra)
            self.assertNotIn("ExampleSecretWord", proc.stdout + proc.stderr)

    def test_extra_patterns_stay_green_on_other_text(self):
        with tempfile.TemporaryDirectory() as td:
            extra = self._extra_file(td, "secret_demo=ExampleSecretWord\n")
            probe = write(td, "p.txt", "An ordinary line.\n")
            self.assertEqual(self._run(probe, extra).returncode, 0)

    def test_extra_patterns_apply_to_the_repository_scan(self):
        mod = load_checker()
        with tempfile.TemporaryDirectory() as td:
            write(td, "README.md", "# Title\n\nExampleSecretWord here.\n")
            write(td, "CHANGELOG.md", "## [0.1.0] - 2026-12-01\n\n- Added.\n")
            extra = self._extra_file(td, "secret_demo=ExampleSecretWord\n")
            import os
            old = os.environ.get("PUBLIC_TEXT_EXTRA_PATTERNS")
            os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"] = str(extra)
            try:
                findings, _ = mod.scan_repo(td)
            finally:
                if old is None:
                    del os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"]
                else:
                    os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"] = old
            self.assertEqual([(f[0], f[2]) for f in findings],
                             [("README.md", "secret_demo")])

    def test_a_missing_or_malformed_extra_file_stops_the_check(self):
        with tempfile.TemporaryDirectory() as td:
            probe = write(td, "p.txt", "An ordinary line.\n")
            missing = Path(td) / "no-such-file.txt"
            self.assertEqual(self._run(probe, missing).returncode, 2)
            bad = self._extra_file(td, "a line without an equals sign\n")
            self.assertEqual(self._run(probe, bad).returncode, 2)


class ExemptFilesAndExtras(unittest.TestCase):
    def test_exempt_files_still_get_the_extra_patterns(self):
        import os
        mod = load_checker()
        with tempfile.TemporaryDirectory() as td:
            write(td, "README.md", "# Title\n")
            write(td, "CHANGELOG.md", "## [0.1.0] - 2026-12-01\n\n- Added.\n")
            write(td, "tools/check_public_text.py",
                  "# a line with ExampleSecretWord\n# see §1\n")
            extra = write(td, "extra.txt", "secret_demo=ExampleSecretWord\n")
            old = os.environ.get("PUBLIC_TEXT_EXTRA_PATTERNS")
            os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"] = str(extra)
            try:
                findings, _ = mod.scan_repo(td)
            finally:
                if old is None:
                    del os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"]
                else:
                    os.environ["PUBLIC_TEXT_EXTRA_PATTERNS"] = old
            self.assertEqual([(f[0], f[2]) for f in findings],
                             [("tools/check_public_text.py", "secret_demo")])


class Scaffold(unittest.TestCase):
    def test_no_rules_document_is_stored(self):
        for path in REPO.glob("**/*"):
            if ".git" in path.parts:
                continue
            self.assertNotIn("public-text-rules", path.name, str(path))

    def test_checker_lives_in_tools_only(self):
        self.assertTrue(CHECKER.exists())
        self.assertFalse((REPO / "check_public_text.py").exists())
        self.assertTrue((REPO / "tests" /
                         "public_text_baseline.json").exists())

    def test_workflows_pass_the_extra_patterns_from_a_secret(self):
        if not (REPO / ".github" / "workflows").is_dir():
            self.skipTest("workflow files are not part of the sdist")
        for name in ("test.yml", "publish.yml"):
            text = (REPO / ".github" / "workflows" /
                    name).read_text(encoding="utf-8")
            self.assertIn("PUBLIC_TEXT_EXTRA_PATTERNS", text, name)


if __name__ == "__main__":
    unittest.main()
