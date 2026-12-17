"""verify: check an anonymized table on its own — status words and integers only.

A table that ``run`` wrote travels on its own: a file in a folder, an
attachment, a download.  ``verify`` answers one question about such a
table, before sending it and after receiving it: does it satisfy the
configured k and l, and did a direct-identifier or dropped column survive
the trip?  The answer is one of the two closed status words ``satisfied``
/ ``not_satisfied`` plus integers.  Like ``audit``, it observes only:
nothing is generalized, searched, compared with the original table or
written; the table is read once.

What is observed (integers, status words and column names, never a cell
value):

* records, equivalence classes on the QI tuple, the smallest class, the
  rows that are alone in their class, the rows and the classes below k;
* per sensitive column: the smallest number of distinct values in a class
  and the number of classes below l;
* the columns left in the table whose configured role is ``id`` or
  ``drop`` (column names only, sorted).

Alignment with the existing engine (no new rules):

* values are compared with the engine's own ``_norm`` (NFC + strip) and
  the classes are built exactly like ``measure``/``diagnose`` at level 0:
  every row takes part, the QI values are the raw values of the table (no
  generalization level is applied), an empty QI value acts as the empty
  value, and ``missing_value_policy`` is not applied (suppressing rows
  would be a transformation, not an observation) — the same grouping a
  ``run`` would see at level 0;
* an empty sensitive cell counts as one distinct value, the same counting
  ``measure``'s diversity uses (a class whose sensitive cells are all
  empty has one distinct value, not zero);
* ``satisfied`` means what ``run``'s own re-measurement of an output
  accepts: the smallest class reaches k, every sensitive column reaches l
  in every class, and no identifier column is present.  An empty table
  (a header without records) does not reach k, so it is ``not_satisfied``;
* the reason line names the failed items from the closed set ``k``, ``l``,
  ``identifier_columns_present``; the details are the integers above;
* column names are reported in sorted order, so neither the row order nor
  the column order of the input changes a byte.

No cell value ever leaves the table — column names and aggregates only
(the same sentinel rule as every other report).
"""
from __future__ import annotations

from collections import Counter
from typing import Sequence

from . import __version__
from .config import Config
from .engine import _norm
from .model import ConfigError, Role


def check_columns(header: Sequence[str], cfg: Config) -> None:
    """The column rule for a table that ``run`` wrote (relaxed, no new shapes).

    Every column of the table must be declared (the existing
    ``column(s) without a role`` error).  The configured ``qi`` and
    ``sensitive`` columns must be in the table — the existing
    ``configuration names column(s) not in the table`` error names them,
    in configuration order, exactly like the engine's own check.  The
    configured ``id``, ``drop`` and ``keep`` columns may be absent: ``run``
    removes the first two kinds and ``verify`` does not read ``keep``
    columns.  A present ``id``/``drop`` column is not an error — it is the
    ``identifier_columns_present`` observation.
    """
    if len(set(header)) != len(header):
        raise ConfigError("the table has duplicate column names")
    missing_role = [h for h in header if h not in cfg.columns]
    if missing_role:
        raise ConfigError(f"column(s) without a role: {', '.join(missing_role)}")
    needed = [c for c in cfg.columns
              if cfg.columns[c].role in (Role.QI, Role.SENSITIVE)
              and c not in header]
    if needed:
        raise ConfigError(f"configuration names column(s) not in the table: "
                          f"{', '.join(needed)}")


def verify_table(header: Sequence[str], rows: Sequence[Sequence[str]],
                 cfg: Config) -> tuple[dict, list[str]]:
    """Observe the table and judge it; returns (findings, reasons).

    Pure observation: the table is only read, nothing is generalized,
    nothing is suppressed, nothing is compared with another table.  The
    findings carry the fixed key set of the findings JSON (aggregates,
    status words, column names, the version); reasons are the names of the
    failed items, in the fixed order k, l, identifier_columns_present —
    empty when the table is ``satisfied``.
    """
    header = list(header)
    check_columns(header, cfg)
    n = len(rows)
    k = cfg.k
    pos = {name: i for i, name in enumerate(header)}
    qi_idx = [pos[c] for c in header if cfg.columns[c].role is Role.QI]
    keys = [tuple(_norm(r[i]) for i in qi_idx) for r in rows]
    sizes: Counter = Counter(keys)
    class_sizes = list(sizes.values())

    sensitive = []
    for c in sorted(h for h in header
                    if cfg.columns[h].role is Role.SENSITIVE):
        j = pos[c]
        distinct: dict[tuple, set] = {}
        for key, r in zip(keys, rows):
            distinct.setdefault(key, set()).add(_norm(r[j]))
        counts = [len(v) for v in distinct.values()]
        sensitive.append({
            "column": c,
            "min_distinct": min(counts) if counts else 0,
            "classes_below_l": sum(1 for v in counts if v < cfg.l),
        })

    identifiers = sorted(h for h in header
                         if cfg.columns[h].role in (Role.ID, Role.DROP))

    findings = {
        "records": n,
        "k": k,
        "l": cfg.l,
        "classes": len(sizes),
        "smallest_class": min(class_sizes) if class_sizes else 0,
        "unique_rows": sum(1 for s in class_sizes if s == 1),
        "rows_below_k": sum(s for s in class_sizes if s < k),
        "classes_below_k": sum(1 for s in class_sizes if s < k),
        "sensitive": sensitive,
        "identifier_columns_present": identifiers,
        "version": __version__,
    }
    reasons = []
    if findings["smallest_class"] < k:
        reasons.append("k")
    if any(e["classes_below_l"] for e in sensitive):
        reasons.append("l")
    if identifiers:
        reasons.append("identifier_columns_present")
    findings["status"] = "not_satisfied" if reasons else "satisfied"
    return findings, reasons


_WORDS = {
    "en": {
        "records": "Records: {n}, k = {k}, l = {l}",
        "classes": ("Equivalence classes on the QI tuple: count {count}, "
                    "smallest {smallest}, unique rows {unique}, "
                    "rows below k {rows}, classes below k {classes}"),
        "sensitive": ("Diversity of \"{col}\": min distinct {md}, "
                      "classes below l {bl}"),
        "identifiers": "Identifier columns present: {cols}",
        "identifiers_none": "Identifier columns present: none",
        "reasons": "Reasons: {items}",
        "reasons_none": "Reasons: none",
        "over_limit": ("note: {n} record(s) exceed the limit {max_rows}; "
                       "the observation reads all of them"),
    },
    "ja": {
        "records": "レコード: {n} 件、k = {k}、l = {l}",
        "classes": ("同値類（準識別子の組）: {count} 個、最小 {smallest}、"
                    "一独りの行 {unique} 件、k 未満の行 {rows} 件、"
                    "k 未満の同値類 {classes} 個"),
        "sensitive": "「{col}」の多様性: 異なる値の最小 {md}、l 未満の同値類 {bl} 個",
        "identifiers": "表に残っている識別子の列: {cols}",
        "identifiers_none": "表に残っている識別子の列: なし",
        "reasons": "理由: {items}",
        "reasons_none": "理由: なし",
        "over_limit": ("注意: {n} 件は上限 {max_rows} 件を超えています。"
                       "観測はすべての行を読みます"),
    },
}


def report_text(findings: dict, reasons: Sequence[str], lang: str,
                max_rows: int = 0) -> str:
    """The stderr report (audit carries its text to stderr too).  Integers,
    status words and column names only."""
    m = _WORDS[lang]
    ja = lang == "ja"
    joiner = "、" if ja else ", "
    lines = [f"Sieve Crowd {__version__}",
             ("Status: " if not ja else "状態: ") + findings["status"],
             m["records"].format(n=findings["records"], k=findings["k"],
                                 l=findings["l"]),
             m["classes"].format(count=findings["classes"],
                                 smallest=findings["smallest_class"],
                                 unique=findings["unique_rows"],
                                 rows=findings["rows_below_k"],
                                 classes=findings["classes_below_k"])]
    for e in findings["sensitive"]:
        lines.append(m["sensitive"].format(col=e["column"],
                                           md=e["min_distinct"],
                                           bl=e["classes_below_l"]))
    cols = findings["identifier_columns_present"]
    lines.append(m["identifiers_none"] if not cols
                 else m["identifiers"].format(cols=joiner.join(cols)))
    lines.append(m["reasons_none"] if not reasons
                 else m["reasons"].format(items=joiner.join(reasons)))
    if max_rows and findings["records"] > max_rows:
        lines.append(m["over_limit"].format(n=findings["records"],
                                            max_rows=max_rows))
    return "\n".join(lines)
