#!/usr/bin/env python3
"""check_public_text.py — check the public text of this repository.

Public text is everything a reader of the repository, the package page or a
release can see: README files, docs, the newest CHANGELOG section, package
metadata, comments and docstrings in code and tests, workflow files, release
bodies and commit messages. It must contain facts for users and developers
only: no working history, no dated decisions, no development-environment
details, no absolute paths.

Usage:
    python tools/check_public_text.py              scan the repository
    python tools/check_public_text.py --text FILE  scan one text file, such as
                                                   a release body or commit
                                                   messages (repeatable)

Extra patterns:
    When the environment variable PUBLIC_TEXT_EXTRA_PATTERNS names a file,
    its patterns are applied in addition to the built-in ones. One pattern
    per line as `token=regular expression`; blank lines and lines that
    start with `#` are ignored. A finding from an extra pattern shows the
    token only, never the matched text.

Scan of the repository:
  - README.md, README.ja.md, LICENSE, pyproject.toml, AGENTS.md, docs/,
    examples/ and packs/ (Markdown), and the newest section of CHANGELOG.md
    must have zero findings.
  - Comments and docstrings in Python files and workflow files may not exceed
    the per-file counts in tests/public_text_baseline.json (an empty object
    means zero everywhere). A baseline value larger than the real count is
    reported too, so that the baseline only goes down.
  - This file and tests/test_public_text.py are exempt from the built-in
    patterns, because they hold those patterns and the inputs that must turn
    the check red. The extra patterns still apply to them.

Exit codes: 0 = pass / 1 = findings / 2 = usage error
"""

import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASELINE_PATH = Path("tests") / "public_text_baseline.json"

# (token, pattern, also_applies_to_code)
# The test-number pattern applies only to documents and release text, because
# test numbers are allowed inside test code.
RULES = [
    ("dev_environment",
     re.compile(r"(?i:sandbox|offscreen)|/Users/|/home/|[A-Za-z]:\\Users\\"),
     True),
    ("section_ref", re.compile(r"§\s*\d"), True),
    ("dated_decision",
     re.compile(r"20\d\d-\d\d-\d\d[^\n]{0,15}(?:決定|decision|measured)"
                r"|(?:決定|decision|measured)[^\n]{0,15}20\d\d-\d\d-\d\d"),
     True),
    ("vendor_suffix",
     re.compile(r"[A-Za-z0-9][A-Za-z0-9._]*(?i:-style|-like)(?![A-Za-z])"
                r"|[A-Za-z0-9][A-Za-z0-9._]* ?風"),
     True),
    ("placeholder", re.compile("TODO|FIXME|XXX|【|】"), True),
    ("test_number", re.compile(r"\b[A-Z]{1,4}[0-9]?-T[0-9]{2}\b"), False),
]

EXTRA_ENV = "PUBLIC_TEXT_EXTRA_PATTERNS"


class ExtraPatternError(Exception):
    """The file named by PUBLIC_TEXT_EXTRA_PATTERNS cannot be used."""


def load_extra_rules(env=None):
    """Load the extra patterns named by PUBLIC_TEXT_EXTRA_PATTERNS.

    Returns [(token, pattern, True, True)]; the last flag marks a rule whose
    matched text must not be shown.
    """
    path = (os.environ if env is None else env).get(EXTRA_ENV)
    if not path:
        return []
    rules = []
    try:
        text = Path(path).read_text(encoding="utf-8")
        for line in text.split("\n"):
            line = line.rstrip("\r")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            token, _, regex = line.partition("=")
            if not regex:
                raise ValueError("extra pattern line needs token=regex")
            rules.append((token.strip(), re.compile(regex), True, True))
    except (OSError, ValueError, re.error) as exc:
        raise ExtraPatternError(str(exc)) from exc
    return rules


EXEMPT = {
    "tools/check_public_text.py",
    "tests/test_public_text.py",
}

# shipped files whose bytes are intentionally not UTF-8; they are counted
# as scanned but their content is not scanned (sieve-crowd has none so far)
NON_UTF8 = set()


def scan_text(text, include_test_numbers=True, extra=(), builtin=True):
    """Return [(line number, token, matched text)] for one text."""
    rules = ([(tok, pat, code, False) for tok, pat, code in RULES]
             if builtin else [])
    rules.extend(extra)
    findings = []
    for lineno, line in enumerate(text.split("\n"), 1):
        for token, pattern, also_code, hidden in rules:
            if not include_test_numbers and not also_code:
                continue
            match = pattern.search(line)
            if match:
                shown = "<extra>" if hidden else match.group(0)
                if len(shown) > 40:
                    shown = shown[:40] + "…"
                findings.append((lineno, token, shown))
    return findings


def _read(path):
    try:
        return Path(path).read_bytes().decode("utf-8"), None
    except OSError as exc:
        return None, ("unreadable_input", str(exc))
    except UnicodeDecodeError as exc:
        return None, ("invalid_utf8", f"byte {exc.start}")


def newest_changelog_section(text):
    """Return (first line number, text) of the newest CHANGELOG section."""
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.startswith("## [")),
                 None)
    if start is None:
        return 1, text
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("## [")), len(lines))
    return start + 1, "\n".join(lines[start:end])


def strict_targets(root):
    names = ["README.md", "README.ja.md", "LICENSE", "pyproject.toml",
             "AGENTS.md"]
    targets = [root / n for n in names]
    for folder in ("docs", "examples", "packs"):
        targets.extend(sorted((root / folder).glob("**/*.md")))
    return [t for t in targets if t.exists()]


def code_targets(root):
    targets = sorted((root / "sieve_crowd").glob("*.py"))
    for folder, pattern in (("tools", "*.py"), ("tests", "*.py"),
                            (".github/workflows", "*.yml")):
        targets.extend(sorted((root / folder).glob(pattern)))
    return [t for t in targets if t.exists()]


def load_baseline(root):
    path = root / BASELINE_PATH
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def scan_repo(root=REPO):
    """Scan a repository tree.

    Returns (findings, scanned) where findings is a list of
    (path, line, token, shown) and scanned is the list of files checked.
    """
    root = Path(root)
    extra = load_extra_rules()
    findings = []
    scanned = []

    for path in strict_targets(root):
        scanned.append(path)
        rel = path.relative_to(root).as_posix()
        if rel in NON_UTF8:
            continue
        text, error = _read(path)
        if error:
            findings.append((rel, 0, error[0], error[1]))
            continue
        for lineno, token, shown in scan_text(text, extra=extra):
            findings.append((rel, lineno, token, shown))

    changelog = root / "CHANGELOG.md"
    if changelog.exists():
        scanned.append(changelog)
        text, error = _read(changelog)
        if error:
            findings.append(("CHANGELOG.md", 0, error[0], error[1]))
        else:
            first, section = newest_changelog_section(text)
            for lineno, token, shown in scan_text(section, extra=extra):
                findings.append(("CHANGELOG.md", lineno + first - 1, token,
                                 shown))

    baseline = load_baseline(root)
    for path in code_targets(root):
        scanned.append(path)
        rel = path.relative_to(root).as_posix()
        if rel in NON_UTF8:
            continue
        text, error = _read(path)
        if error:
            findings.append((rel, 0, error[0], error[1]))
            continue
        if rel in EXEMPT:
            # holds the built-in patterns and the red inputs; only the extra
            # patterns apply, with zero tolerance
            for lineno, token, shown in scan_text(text, extra=extra,
                                                  builtin=False):
                findings.append((rel, lineno, token, shown))
            continue
        hits = scan_text(text, include_test_numbers=False, extra=extra)
        allowed = int(baseline.get(rel, 0))
        if len(hits) > allowed:
            for lineno, token, shown in hits:
                findings.append((rel, lineno, token, shown))
            findings.append((rel, 0, "over_baseline",
                             f"{len(hits)} > {allowed}"))
        elif len(hits) < allowed:
            findings.append((rel, 0, "stale_baseline",
                             f"{len(hits)} < {allowed}"))
    return findings, scanned


def scan_files(paths):
    extra = load_extra_rules()
    findings = []
    for path in paths:
        text, error = _read(path)
        if error:
            findings.append((str(path), 0, error[0], error[1]))
            continue
        for lineno, token, shown in scan_text(text, extra=extra):
            findings.append((str(path), lineno, token, shown))
    return findings


def _report(findings, scanned_count):
    if findings:
        for path, lineno, token, shown in findings:
            print(f"{path}:{lineno}: {token}: {shown}")
        print(f"scanned {scanned_count} files, violations {len(findings)}")
        return 1
    print(f"clean: scanned {scanned_count} files, violations 0")
    return 0


def _use_utf8_output():
    """Write UTF-8 whatever the locale is (a Windows pipe defaults to a legacy
    code page, which garbles or rejects non-ASCII text in the findings)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv=None):
    _use_utf8_output()
    try:
        return _main(argv)
    except ExtraPatternError as exc:
        sys.stderr.write(f"check_public_text: cannot use the extra patterns "
                         f"({EXTRA_ENV}): {exc}\n")
        return 2


def _main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 0
    if not argv:
        findings, scanned = scan_repo(REPO)
        return _report(findings, len(scanned))
    texts = []
    i = 0
    while i < len(argv):
        if argv[i] == "--text" and i + 1 < len(argv):
            texts.append(Path(argv[i + 1]))
            i += 2
        else:
            sys.stderr.write("usage: check_public_text.py [--text FILE ...]\n")
            return 2
    for path in texts:
        if not path.exists():
            sys.stderr.write(f"check_public_text: file not found: {path}\n")
            return 2
    return _report(scan_files(texts), len(texts))


if __name__ == "__main__":
    sys.exit(main())
