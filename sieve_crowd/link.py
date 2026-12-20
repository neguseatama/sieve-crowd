"""link: observe how far an external table reaches into a published table.

A published (anonymized) table travels on its own, and an outsider holds
other tables: a name list, a customer file, a register.  ``link`` takes the
published table and one such external table and observes, on the columns
named with ``--on``, how many rows of the external table match each row of
the publication, and answers in the three buckets 0 / 1 / 2 or more.  Like
``audit`` and ``verify`` it observes only: nothing is generalized, nothing
is written, and no judgment word is offered - the counts stand on their
own.  ``verify`` checks the table on its own (the inside); ``link``
observes the risk that comes from outside it.  The two answer different
questions about the same published table and complement each other.

What is observed (integers and column names, never a cell value):

* records of both tables and the matched column pairs;
* public rows matching 0 / exactly 1 / 2 or more external rows, and the
  single-match share as an integer permille (``1000 * one // total``, ``0``
  for an empty public table - audit's floored per-mille convention);
* per matched column: the single-match rows counted again with that column
  dropped from the match (which column carries the isolation).

Alignment with the existing engine (no new rules):

* values are normalized with the engine's own ``_norm`` (NFC + strip) and
  compared for equality;
* a public column configured as ``qi`` shares the run generalization: the
  external value matches when one of the labels the existing generalizer
  computes for it (any level 0..L) equals the public value - the same
  definition ``run`` used to write the label, so a band ``20-39`` matches
  an age of 34 without re-parsing the label; ``*`` is the top label of
  every hierarchy and excludes nothing, and the empty value matches only
  the empty value (level 0);
* a public column without generalizer settings (a role other than ``qi``)
  compares exactly;
* the numeric int/decimal mode is decided by ``prepare`` from the external
  column's own distinct values, the same call ``run`` makes before
  labelling;
* every external row counts: duplicate rows are separate rows (the
  observation speaks about rows, like audit);
* the matched columns are reported in the ``--on`` order given on the
  command line, so the same invocation yields byte-identical output.

No cell value ever leaves the tables - column names and aggregates only
(the same sentinel rule as every other report).
"""
from __future__ import annotations

from typing import Optional, Sequence

from . import __version__
from .config import Config
from .engine import _norm
from .generalize import Generalizer, make_generalizer
from .model import ConfigError, Role


def parse_pairs(on_texts: Sequence[str]) -> list[tuple[str, str]]:
    """Split every ``--on`` text into (public column, external column).

    ``COLUMN`` names a column present on both sides; ``PUBLIC=EXTERNAL``
    maps different names.  The split is at the first ``=``; an empty name
    on either side is a configuration error.
    """
    pairs: list[tuple[str, str]] = []
    for text in on_texts:
        pub, sep, ext = text.partition("=")
        if not sep:
            ext = pub
        if not pub or not ext:
            raise ConfigError("--on needs COLUMN or PUBLIC=EXTERNAL")
        pairs.append((pub, ext))
    return pairs


def _once(names: Sequence[str]) -> list[str]:
    """The names that appear more than once, in first-duplicate order."""
    seen: set[str] = set()
    dups: list[str] = []
    for n in names:
        if n in seen and n not in dups:
            dups.append(n)
        seen.add(n)
    return dups


def check_columns(header: Sequence[str], ext_header: Sequence[str],
                  cfg: Config, pairs: Sequence[tuple[str, str]]) -> None:
    """The columns the observation reads must exist, once each.

    Every ``--on`` column must be in its table; the public column must also
    be declared in the configuration, because the configuration carries the
    generalization the match shares.  Other configuration rules stay with
    the commands that search (the observation reads the named columns
    only).
    """
    if len(set(header)) != len(header):
        raise ConfigError("the public table has duplicate column names")
    if len(set(ext_header)) != len(ext_header):
        raise ConfigError("the external table has duplicate column names")
    missing_table = [p for p, _ in pairs if p not in header]
    if missing_table:
        raise ConfigError(f"column(s) not in the table: {', '.join(missing_table)}")
    missing_config = [p for p, _ in pairs if p not in cfg.columns]
    if missing_config:
        raise ConfigError(f"column(s) not in the configuration: {', '.join(missing_config)}")
    missing_ext = [e for _, e in pairs if e not in ext_header]
    if missing_ext:
        raise ConfigError(f"column(s) not in the external table: {', '.join(missing_ext)}")
    dups = _once([p for p, _ in pairs])
    for name in _once([e for _, e in pairs]):
        if name not in dups:
            dups.append(name)
    if dups:
        raise ConfigError(f"--on names column(s) more than once: {', '.join(dups)}")


def link_table(header: Sequence[str], rows: Sequence[Sequence[str]],
               ext_header: Sequence[str], ext_rows: Sequence[Sequence[str]],
               cfg: Config, on_texts: Sequence[str]) -> dict:
    """Observe the match; returns the findings of the fixed JSON key set.

    Pure observation: both tables are only read.  For every public row the
    matching external rows are the intersection of the per-column hits, so
    a pair constrains the next one exactly like a join condition; the
    counts land in the 0 / 1 / 2+ buckets and never name a row.
    """
    header = list(header)
    ext_header = list(ext_header)
    pairs = parse_pairs(on_texts)
    check_columns(header, ext_header, cfg, pairs)
    pos = {name: i for i, name in enumerate(header)}
    epos = {name: i for i, name in enumerate(ext_header)}
    built: list[tuple[int, int, Optional[Generalizer]]] = []
    for pub, ext in pairs:
        gen: Optional[Generalizer] = None
        if cfg.columns[pub].role is Role.QI:
            gen = make_generalizer(cfg.columns[pub].gen or {})
            col = [_norm(r[epos[ext]]) for r in ext_rows]
            gen.prepare(list(dict.fromkeys(col)))
        built.append((pos[pub], epos[ext], gen))
    # per pair: label -> external row indices; a row joins under every
    # label the existing generalizer computes for its value, so the public
    # band and the raw external value meet on the same label
    indexes: list[dict[str, list[int]]] = []
    for _, eidx, gen in built:
        index: dict[str, list[int]] = {}
        for ri, r in enumerate(ext_rows):
            v = _norm(r[eidx])
            labels = ({gen.label(v, lvl) for lvl in range(gen.levels + 1)}
                      if gen else {v})
            for lab in labels:
                index.setdefault(lab, []).append(ri)
        indexes.append(index)
    n_ext = len(ext_rows)

    def single_matches(active: Sequence[int]) -> int:
        """Public rows matching exactly 1 external row, on the active pairs."""
        if not active:
            return len(rows) if n_ext == 1 else 0
        one = 0
        for r in rows:
            acc: Optional[set] = None
            for pi in active:
                hit = indexes[pi].get(_norm(r[built[pi][0]]))
                if hit is None:
                    acc = set()
                    break
                acc = set(hit) if acc is None else acc.intersection(hit)
                if not acc:
                    break
            if acc is not None and len(acc) == 1:
                one += 1
        return one

    zero = one = two = 0
    for r in rows:
        acc: Optional[set] = None
        for pi in range(len(built)):
            hit = indexes[pi].get(_norm(r[built[pi][0]]))
            if hit is None:
                acc = set()
                break
            acc = set(hit) if acc is None else acc.intersection(hit)
            if not acc:
                break
        n = len(acc) if acc is not None else n_ext
        if n == 0:
            zero += 1
        elif n == 1:
            one += 1
        else:
            two += 1
    total = len(rows)
    every = range(len(built))
    return {
        "public_records": total,
        "external_records": n_ext,
        "on": [{"table": p, "external": e} for p, e in pairs],
        "matches": {"zero": zero, "one": one, "two_or_more": two},
        "one_match_permille": (1000 * one // total) if total else 0,
        "leave_one_out": [{"without": p,
                           "single_match": single_matches([i for i in every if i != j])}
                          for j, (p, _) in enumerate(pairs)],
        "version": __version__,
    }


_WORDS = {
    "en": {
        "tables": "Public table: {p} rows, external table: {e} rows",
        "on": "On columns: {cols}",
        "zero": "Rows matching 0 external rows: {n}",
        "one": "Rows matching exactly 1 external row: {n}",
        "two": "Rows matching 2 or more external rows: {n}",
        "share": "Single-match share (per mille): {n}",
        "loo_head": "Single-match rows without one column:",
        "loo": "  {c}: {n}",
        "over_limit": ("note: the {side} table has {n} record(s), beyond the limit "
                       "{max_rows}; the observation reads all of them"),
    },
    "ja": {
        "tables": "公開する表: {p} 行、外部の表: {e} 行",
        "on": "突き合わせの列: {cols}",
        "zero": "外部の 0 行に一致する行: {n} 行",
        "one": "外部の 1 行にだけ一致する行: {n} 行",
        "two": "外部の 2 行以上に一致する行: {n} 行",
        "share": "1 件一致の割合（千分率）: {n}",
        "loo_head": "列を 1 つ除いたときの 1 件一致の行:",
        "loo": "  {c}: {n} 行",
        "over_limit": ("注意: {side}表は {n} 件で、上限 {max_rows} 件を超えています。"
                       "観測はすべての行を読みます"),
    },
}


def _pair_text(p: dict) -> str:
    if p["table"] == p["external"]:
        return p["table"]
    return f"{p['table']}={p['external']}"


def report_text(findings: dict, lang: str, max_rows: int = 0) -> str:
    """The stdout report. Integers, column names and pair names only."""
    m = _WORDS[lang]
    ja = lang == "ja"
    joiner = "、" if ja else ", "
    lines = [f"Sieve Crowd {__version__}",
             m["tables"].format(p=findings["public_records"],
                                e=findings["external_records"]),
             m["on"].format(cols=joiner.join(_pair_text(p) for p in findings["on"])),
             m["zero"].format(n=findings["matches"]["zero"]),
             m["one"].format(n=findings["matches"]["one"]),
             m["two"].format(n=findings["matches"]["two_or_more"]),
             m["share"].format(n=findings["one_match_permille"])]
    if findings["leave_one_out"]:
        lines.append(m["loo_head"])
        for entry in findings["leave_one_out"]:
            lines.append(m["loo"].format(c=entry["without"], n=entry["single_match"]))
    sides = (("public", "公開する", "public_records"),
             ("external", "外部の", "external_records"))
    for en, ja_side, key in sides:
        if max_rows and findings[key] > max_rows:
            lines.append(m["over_limit"].format(side=ja_side if ja else en,
                                                n=findings[key], max_rows=max_rows))
    return "\n".join(lines)
