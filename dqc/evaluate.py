"""Score the checks against the planted-defect manifest written by the dummy-data generator.

Recall    = planted defects found / planted defects
Precision = planted defects found / all findings of that issue type
Only meaningful on generated data, where the truth is known.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


def _norm_key(k: str) -> str:
    return "|".join(sorted(k.split("|"))) if "|" in k else k


def _keys(df: pd.DataFrame) -> set[tuple]:
    field = df["field"].where(df["issue"] == "value_mismatch", "")
    return set(zip(df["issue"], df["object"], df["record_key"].map(_norm_key), field))


def score(issues: pd.DataFrame, manifest_path: Path) -> pd.DataFrame | None:
    if not manifest_path.exists():
        return None
    planted = pd.DataFrame(json.loads(manifest_path.read_text(encoding="utf-8")))
    planted["field"] = planted["field"].fillna("") if "field" in planted else ""
    want, got = _keys(planted), _keys(issues[issues["issue"].isin(planted["issue"])])
    rows = []
    for issue in sorted(planted["issue"].unique()):
        w = {k for k in want if k[0] == issue}
        g = {k for k in got if k[0] == issue}
        hit = len(w & g)
        rows.append({"issue": issue, "planted": len(w), "found": len(g), "caught": hit,
                     "recall": round(hit / len(w), 3) if w else None,
                     "precision": round(hit / len(g), 3) if g else None,
                     "missed_examples": "; ".join(sorted(f"{k[1]}:{k[2]}" for k in w - g)[:3])})
    return pd.DataFrame(rows)
