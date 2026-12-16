"""Load pre/post extracts and reconcile them field by field."""
from __future__ import annotations

import re
from pathlib import Path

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
    for p in sorted(Path(folder).iterdir()):
        m = CODE_RE.match(p.name)
        if m and p.suffix.lower() in {".csv", ".xlsx", ".xls"}:
            files[m.group(1)] = p
    return files


def to_technical(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Rename Fiori-label headers to SAP technical names (no-op if already technical)."""
    inverse = {v: k for k, v in cfg["fiori_labels"].items()}
    return df.rename(columns=inverse)


def load_side(folder: Path, cfg: dict) -> dict[str, pd.DataFrame]:
    return {code: normalize(to_technical(read_extract(p), cfg), cfg)
            for code, p in find_files(folder).items()}


def reconcile(pre: pd.DataFrame, post: pd.DataFrame, key: list[str]) -> tuple[pd.DataFrame, dict]:
    """Return a comparison frame (one row per key) and summary counts.

    Columns: key fields, then for each field PRE_<f>, POST_<f>, MATCH_<f>, and Status.
    """
    fields = [c for c in pre.columns if c not in key and c in post.columns]
    merged = pre.merge(post, on=key, how="outer", suffixes=("_pre", "_post"), indicator=True)
    status = merged["_merge"].map({"both": "Matched", "left_only": "Missing in Post",
                                   "right_only": "Extra in Post"})
    out = merged[key].copy()
    true_count = false_count = 0
    for f in fields:
        a, b = merged[f + "_pre"].fillna(""), merged[f + "_post"].fillna("")
        match = (a == b) & (status == "Matched")
        out[f"PRE_{f}"], out[f"POST_{f}"], out[f"MATCH_{f}"] = a, b, match
        true_count += int(match.sum())
        false_count += int(((~match) & (status == "Matched")).sum())
    out["Status"] = status.values
    mismatched_rows = int((~out[[f"MATCH_{f}" for f in fields]].all(axis=1) & (status == "Matched")).sum())
    summary = {
        "pre_rows": len(pre), "post_rows": len(post),
        "missing_in_post": int((status == "Missing in Post").sum()),
        "extra_in_post": int((status == "Extra in Post").sum()),
        "mismatched_rows": mismatched_rows,
        "true_count": true_count, "false_count": false_count,
    }
    summary["status"] = "PASS" if not (summary["missing_in_post"] or summary["extra_in_post"]
                                       or summary["false_count"]) else "FAIL"
    return out, summary


def recon_issues(code: str, obj: dict, comp: pd.DataFrame, key: list[str]) -> list[dict]:
    issues = []
    rec_key = comp[key].astype(str).agg("/".join, axis=1)
    for i, row in comp.iterrows():
        base = {"object": code, "module": obj["module"], "record_key": rec_key[i], "check": "Reconciliation"}
        if row["Status"] == "Missing in Post":
            issues.append({**base, "issue": "missing_in_post", "field": "", "severity": "High",
                           "detail": "Record exists in ECC extract but not in S/4."})
        elif row["Status"] == "Extra in Post":
            issues.append({**base, "issue": "extra_in_post", "field": "", "severity": "Medium",
                           "detail": "Record exists in S/4 but not in ECC extract."})
        else:
            for c in comp.columns:
                if c.startswith("MATCH_") and not row[c]:
                    f = c[6:]
                    issues.append({**base, "issue": "value_mismatch", "field": f, "severity": "High",
                                   "detail": f"ECC='{row['PRE_' + f]}' vs S/4='{row['POST_' + f]}'"})
    return issues
