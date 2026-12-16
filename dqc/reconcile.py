"""Load pre/post extracts and reconcile them field by field (joins run in DuckDB)."""
from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pandas as pd

from dqc.normalize import normalize

CODE_RE = re.compile(r"^([A-Z]{2}\d{2,3})")


def read_extract(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in {".xlsx", ".xls"}:
        return pd.read_excel(path, dtype=str, keep_default_na=False)  # first sheet
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def find_files(folder: Path) -> dict[str, Path]:
    """Pair files by the object code at the start of the file name (e.g. VN01_...)."""
    files = {}
    for p in sorted(Path(folder).iterdir()) if Path(folder).exists() else []:
        m = CODE_RE.match(p.name)
        if m and p.suffix.lower() in {".csv", ".xlsx", ".xls"}:
            files[m.group(1)] = p
    return files


def to_technical(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Rename Fiori-label headers to SAP technical names (no-op if already technical)."""
    inverse = {v: k for k, v in cfg.get("fiori_labels", {}).items()}
    return df.rename(columns=inverse)


def load_side(folder: Path, cfg: dict) -> dict[str, pd.DataFrame]:
    return {code: normalize(to_technical(read_extract(p), cfg), cfg)
            for code, p in find_files(folder).items()}


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def reconcile(pre: pd.DataFrame, post: pd.DataFrame, key: list[str], ignore: list[str] | None = None,
              only_diffs: bool = False, con: duckdb.DuckDBPyConnection | None = None) -> tuple[pd.DataFrame, dict]:
    """Full outer join on the business key, then compare every shared non-key field.

    Returns (comparison, summary). Comparison columns: key fields, PRE_<f>, POST_<f>, MATCH_<f>, Status.
    only_diffs=True keeps only rows that are missing/extra/mismatched, and only fields with a mismatch.
    """
    con = con or duckdb.connect()
    ignore = set(ignore or [])
    fields = [c for c in pre.columns if c not in key and c in post.columns and c not in ignore]
    con.register("_pre", pre.assign(_p=1))
    con.register("_post", post.assign(_q=1))

    on = " AND ".join(f"a.{_q(k)} = b.{_q(k)}" for k in key)
    both = "(a._p IS NOT NULL AND b._q IS NOT NULL)"
    cols = [f"coalesce(a.{_q(k)}, b.{_q(k)}) AS {_q(k)}" for k in key]
    for f in fields:
        cols += [f"a.{_q(f)} AS {_q('PRE_' + f)}", f"b.{_q(f)} AS {_q('POST_' + f)}",
                 f"({both} AND coalesce(a.{_q(f)}, '') = coalesce(b.{_q(f)}, '')) AS {_q('MATCH_' + f)}"]
    cols.append(f"CASE WHEN a._p IS NULL THEN 'Extra in Post' WHEN b._q IS NULL THEN 'Missing in Post' "
                f"ELSE 'Matched' END AS Status")
    con.execute(f"CREATE OR REPLACE TEMP TABLE _cmp AS SELECT {', '.join(cols)} "
                f"FROM _pre a FULL OUTER JOIN _post b ON {on} ORDER BY {', '.join(_q(k) for k in key)}")

    all_match = " AND ".join(_q("MATCH_" + f) for f in fields) or "TRUE"
    true_sum = " + ".join(f"sum(CAST({_q('MATCH_' + f)} AS INT))" for f in fields) or "0"
    s = con.execute(f"""SELECT count(*) FILTER (WHERE Status = 'Missing in Post'),
                               count(*) FILTER (WHERE Status = 'Extra in Post'),
                               count(*) FILTER (WHERE Status = 'Matched'),
                               count(*) FILTER (WHERE Status = 'Matched' AND NOT ({all_match})),
                               coalesce({true_sum}, 0)
                        FROM _cmp""").fetchone()
    missing, extra, matched, mismatched, true_count = (int(x or 0) for x in s)
    summary = {
        "pre_rows": len(pre), "post_rows": len(post),
        "duplicate_keys_pre": int(pre.duplicated(key).sum()), "duplicate_keys_post": int(post.duplicated(key).sum()),
        "missing_in_post": missing, "extra_in_post": extra, "mismatched_rows": mismatched,
        "true_count": true_count, "false_count": matched * len(fields) - true_count,
    }
    summary["status"] = "PASS" if not (missing or extra or summary["false_count"] or summary["duplicate_keys_pre"]
                                       or summary["duplicate_keys_post"]) else "FAIL"

    where = f"WHERE Status <> 'Matched' OR NOT ({all_match})" if only_diffs else ""
    comp = con.execute(f"SELECT * FROM _cmp {where}").df()
    if only_diffs:  # drop fields that matched on every remaining matched row
        matched_rows = comp.Status == "Matched"
        drop = [f for f in fields if comp.loc[matched_rows, "MATCH_" + f].all()]
        comp = comp.drop(columns=[p + f for f in drop for p in ("PRE_", "POST_", "MATCH_")])
    for c in comp.columns:
        if c.startswith("MATCH_"):
            comp[c] = comp[c].astype(bool)
    con.unregister("_pre")
    con.unregister("_post")
    return comp, summary


def recon_issues(code: str, obj: dict, comp: pd.DataFrame, key: list[str]) -> list[dict]:
    issues = []
    rec_key = comp[key].astype(str).agg("/".join, axis=1) if len(comp) else pd.Series(dtype=str)
    match_cols = [c for c in comp.columns if c.startswith("MATCH_")]
    for i, row in comp.iterrows():
        base = {"object": code, "module": obj["module"], "record_key": rec_key[i], "check": "Reconciliation"}
        if row["Status"] == "Missing in Post":
            issues.append({**base, "issue": "missing_in_post", "field": "", "severity": "High",
                           "detail": "Record exists in ECC extract but not in S/4."})
        elif row["Status"] == "Extra in Post":
            issues.append({**base, "issue": "extra_in_post", "field": "", "severity": "Medium",
                           "detail": "Record exists in S/4 but not in ECC extract."})
        else:
            for c in match_cols:
                if not row[c]:
                    f = c[6:]
                    issues.append({**base, "issue": "value_mismatch", "field": f, "severity": "High",
                                   "detail": f"ECC='{row['PRE_' + f]}' vs S/4='{row['POST_' + f]}'"})
    return issues
