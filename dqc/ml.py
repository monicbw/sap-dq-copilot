"""ML checks: price anomaly detection and fuzzy duplicate suppliers."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process
from sklearn.ensemble import IsolationForest

LEGAL_FORMS = r"\b(PT|CV|TBK|PTE|LTD|SDN|BHD|INDONESIA)\b"


def price_anomalies(ekpo: pd.DataFrame, contamination: float = 0.015) -> pd.DataFrame:
    """Flag PO items whose price/quantity pattern is unusual (IsolationForest).

    Main feature: price vs. the material's median price, so a x100 typo stands out
    even if the absolute price looks normal for another material.
    """
    df = ekpo.copy()
    df["netpr"] = pd.to_numeric(df["NETPR"], errors="coerce")
    df["menge"] = pd.to_numeric(df["MENGE"], errors="coerce")
    df = df[(df.netpr > 0) & (df.menge > 0)].copy()          # zero prices are caught by rule R005
    df["price_ratio"] = df.netpr / df.groupby("MATNR").netpr.transform("median")
    X = np.column_stack([np.log(df.price_ratio), np.log1p(df.netpr), np.log1p(df.menge)])

    model = IsolationForest(contamination=contamination, random_state=42).fit(X)
    df["anomaly_score"] = -model.score_samples(X)             # higher = more unusual
    df["is_anomaly"] = model.predict(X) == -1
    return df[df.is_anomaly].sort_values("anomaly_score", ascending=False)[
        ["EBELN", "EBELP", "MATNR", "MENGE", "NETPR", "price_ratio", "anomaly_score"]]


def _clean_name(name: str) -> str:
    name = re.sub(r"[^\w\s]", " ", name.upper())
    return " ".join(re.sub(LEGAL_FORMS, " ", name).split())


def duplicate_suppliers(lfa1: pd.DataFrame, threshold: int = 90) -> pd.DataFrame:
    """Find likely duplicate suppliers: same tax number, or very similar names in the same country."""
    df = lfa1.reset_index(drop=True).copy()
    df["clean"] = df.NAME1.map(_clean_name)
    pairs = {}
    for _, grp in df.groupby("LAND1"):
        idx = grp.index.to_list()
        scores = process.cdist(grp.clean.to_list(), grp.clean.to_list(), scorer=fuzz.token_sort_ratio)
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                if scores[a, b] >= threshold:
                    pairs[(idx[a], idx[b])] = (float(scores[a, b]), "Similar name")
    for _, grp in df[df.STCD1 != ""].groupby("STCD1"):
        idx = grp.index.to_list()
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                score = float(fuzz.token_sort_ratio(df.clean[idx[a]], df.clean[idx[b]]))
                pairs[(idx[a], idx[b])] = (score, "Same tax number")
    rows = [{"supplier_1": df.LIFNR[a], "name_1": df.NAME1[a], "supplier_2": df.LIFNR[b],
             "name_2": df.NAME1[b], "similarity": s, "reason": why}
            for (a, b), (s, why) in pairs.items()]
    return pd.DataFrame(rows, columns=["supplier_1", "name_1", "supplier_2", "name_2", "similarity", "reason"])


def ml_issues(anoms: pd.DataFrame, dups: pd.DataFrame) -> list[dict]:
    issues = []
    for _, r in anoms.iterrows():
        issues.append({"object": "PO02", "module": "MM", "record_key": f"{r.EBELN}/{r.EBELP}",
                       "check": "ML anomaly", "issue": "price_anomaly", "field": "NETPR", "severity": "Medium",
                       "detail": f"Net price {r.NETPR} is {r.price_ratio:.1f}x the median for {r.MATNR}"})
    for _, r in dups.iterrows():
        issues.append({"object": "VN01", "module": "MM", "record_key": f"{r.supplier_1}/{r.supplier_2}",
                       "check": "ML duplicate", "issue": "duplicate_supplier", "field": "NAME1/STCD1",
                       "severity": "High",
                       "detail": f"{r.reason} ({r.similarity:.0f}%): '{r.name_1}' vs '{r.name_2}'"})
    return issues
