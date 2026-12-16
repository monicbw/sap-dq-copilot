"""ML / statistical checks, configured in config/<dataset>/ml.yaml.

methods:
  fuzzy_duplicates   text, [block_by], [threshold], [numbers_must_match], [exact: field]
  robust_z           value | {num, den}, [log], [group_by], [threshold]     median/MAD z-score
  isolation_forest   features, [log], [ratio_to_group_median: {field, group_by}], [contamination]
Every check may add `join: {object, by, fields}` to borrow columns (e.g. product_group from MARA).
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process
from sklearn.ensemble import IsolationForest

LEGAL_FORMS = r"\b(PT|CV|TBK|PTE|LTD|SDN|BHD|INDONESIA)\b"
NUM_UNIT = re.compile(r"(\d+(?:[.,]\d+)?)\s+(ML|L|G|KG|OZ|PCS)\b")


def _numeric(df: pd.DataFrame, col: str) -> pd.Series:
    """Column as numbers; 'a/b' gives the ratio of two columns (NaN when b is 0)."""
    if "/" in col:
        a, b = col.split("/", 1)
        return _numeric(df, a) / _numeric(df, b).replace(0, np.nan)
    return pd.to_numeric(df[col], errors="coerce")


def _value(df: pd.DataFrame, value) -> pd.Series:
    """value: column, or {num: col, den: col | [cols]} (denominators multiplied)."""
    if isinstance(value, dict):
        den = value["den"] if isinstance(value["den"], list) else [value["den"]]
        d = np.prod([_numeric(df, c) for c in den], axis=0)
        return _numeric(df, value["num"]) / pd.Series(d, index=df.index).replace(0, np.nan)
    return _numeric(df, value)


def _join(df: pd.DataFrame, tables: dict, join: dict | None) -> pd.DataFrame:
    if not join or join["object"] not in tables:
        return df
    right = tables[join["object"]][join["by"] + join["fields"]].drop_duplicates(join["by"])
    return df.merge(right, on=join["by"], how="left", suffixes=("", "_ref"))


def _key(df: pd.DataFrame, key: list[str]) -> pd.Series:
    return df[key].astype(str).agg("/".join, axis=1)


def clean_text(name: str, legal_forms: bool = False) -> str:
    name = re.sub(r"[^\w\s.,]", " ", name.upper())
    name = NUM_UNIT.sub(r"\1\2", name)              # "350 ML" -> "350ML"
    if legal_forms:
        name = re.sub(LEGAL_FORMS, " ", name)
    return " ".join(name.replace(",", " ").replace(".", " ").split()) if legal_forms else " ".join(name.split())


def fuzzy_duplicates(df: pd.DataFrame, key: list[str], text: str, block_by: list[str] | None = None,
                     threshold: float = 90, numbers_must_match: bool = False, exact: str | None = None,
                     legal_forms: bool = False) -> pd.DataFrame:
    """Pairs of records with near-identical text in the same block, or the same `exact` value."""
    d = df.reset_index(drop=True).copy()
    d["_k"] = _key(d, key)
    d["_clean"] = d[text].map(lambda v: clean_text(v, legal_forms))
    d["_nums"] = d["_clean"].map(lambda v: tuple(re.findall(r"\d+", v)))
    pairs = {}
    groups = d.groupby(block_by) if block_by else [(None, d)]
    for _, g in groups:
        idx = g.index.to_list()
        if len(idx) < 2:
            continue
        scores = process.cdist(g["_clean"].to_list(), g["_clean"].to_list(), scorer=fuzz.token_sort_ratio)
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                ia, ib = idx[a], idx[b]
                if scores[a, b] >= threshold and (not numbers_must_match or d._nums[ia] == d._nums[ib]):
                    pairs[(ia, ib)] = (float(scores[a, b]), "Similar text")
    if exact:
        for _, g in d[d[exact] != ""].groupby(exact):
            idx = g.index.to_list()
            for a in range(len(idx)):
                for b in range(a + 1, len(idx)):
                    pairs[(idx[a], idx[b])] = (float(fuzz.token_sort_ratio(d._clean[idx[a]], d._clean[idx[b]])),
                                               f"Same {exact}")
    rows = [{"key_1": d._k[a], "text_1": d[text][a], "key_2": d._k[b], "text_2": d[text][b],
             "similarity": s, "reason": why} for (a, b), (s, why) in pairs.items()]
    return pd.DataFrame(rows, columns=["key_1", "text_1", "key_2", "text_2", "similarity", "reason"])


def robust_z(df: pd.DataFrame, key: list[str], value, group_by: list[str] | None = None,
             log: bool = True, threshold: float = 3.5) -> pd.DataFrame:
    """Median/MAD z-score within each group; robust to the outliers it is hunting."""
    d = df.copy()
    d["value"] = _value(d, value)
    d = d[d["value"] > 0] if log else d[d["value"].notna()]
    d["_x"] = np.log(d["value"]) if log else d["value"]
    if group_by:
        med = d.groupby(group_by)["_x"].transform("median")
        mad = d.assign(_dev=(d["_x"] - med).abs()).groupby(group_by)["_dev"].transform("median")
    else:
        med = d["_x"].median()
        mad = (d["_x"] - med).abs().median()
    d["group_median"] = np.exp(med) if log else med
    d["score"] = 0.6745 * (d["_x"] - med) / pd.Series(mad, index=d.index).replace(0, np.nan)
    out = d[d["score"].abs() >= threshold].copy()
    out["record_key"] = _key(out, key)
    return out.sort_values("score", key=abs, ascending=False)


def isolation_forest(df: pd.DataFrame, key: list[str], features: list[str], log: bool = True,
                     ratio_to_group_median: dict | None = None, contamination: float = 0.01) -> pd.DataFrame:
    """Flag rows whose combination of features is unusual."""
    d = df.copy()
    cols = []
    for f in features:
        d[f + "_n"] = _numeric(d, f)
        cols.append(f + "_n")
    d = d.dropna(subset=cols)
    if ratio_to_group_median:
        f, g = ratio_to_group_median["field"] + "_n", ratio_to_group_median["group_by"]
        d = d[d[f] > 0]
        d["ratio"] = d[f] / d.groupby(g)[f].transform("median")
        cols = ["ratio"] + cols
    if len(d) < 10:
        return d.iloc[0:0].assign(score=[], record_key=[])
    X = d[cols].clip(lower=0).to_numpy(dtype=float)
    if log:
        X = np.log1p(X)
    model = IsolationForest(contamination=contamination, random_state=42).fit(X)
    d["score"] = -model.score_samples(X)
    out = d[model.predict(X) == -1].copy()
    out["record_key"] = _key(out, key)
    return out.sort_values("score", ascending=False)


def run_ml(tables: dict[str, pd.DataFrame], objects: dict, checks: list[dict]) -> tuple[list[dict], pd.DataFrame]:
    """Run configured checks; return (issues, findings table for the dashboard)."""
    issues, findings = [], []
    for c in checks:
        code = c["object"]
        if code not in tables or code not in objects:
            continue
        obj, df = objects[code], _join(tables[code], tables, c.get("join"))
        if c.get("filter"):
            from dqc.rules import _when
            df = df[_when(df, c["filter"])]
        key, p = obj["key"], c.get("params", {})
        base = {"object": code, "module": obj["module"], "check": f"ML {c['id']}", "issue": c["issue"],
                "severity": c.get("severity", "Medium"), "impact": c.get("impact", ""),
                "suggested_fix": c.get("fix", ""), "pic": c.get("pic", ""), "stage": "pre"}
        if c["method"] == "fuzzy_duplicates":
            res = fuzzy_duplicates(df, key, **p)
            for _, r in res.iterrows():
                rk = "|".join(sorted([r.key_1, r.key_2]))
                issues.append({**base, "record_key": rk, "field": p["text"],
                               "detail": f"{r.reason} ({r.similarity:.0f}%): '{r.text_1}' vs '{r.text_2}'"})
                findings.append({"check": c["id"], "object": code, "record_key": rk, "value": r.similarity,
                                 "score": r.similarity})
        elif c["method"] == "robust_z":
            res = robust_z(df, key, **p)
            label = p["value"] if isinstance(p["value"], str) else f"{p['value']['num']}/{p['value']['den']}"
            for _, r in res.iterrows():
                issues.append({**base, "record_key": r.record_key, "field": label,
                               "detail": f"{label}={r.value:,.4g} vs group median {r.group_median:,.4g} "
                                         f"(robust z={r.score:.1f})"})
                findings.append({"check": c["id"], "object": code, "record_key": r.record_key,
                                 "value": r.value, "score": abs(r.score)})
        elif c["method"] == "isolation_forest":
            res = isolation_forest(df, key, **p)
            for _, r in res.iterrows():
                vals = ", ".join(f"{f}={r[f + '_n']:.4g}" for f in p["features"])
                extra = f", {r.ratio:.1f}x group median" if "ratio" in res else ""
                issues.append({**base, "record_key": r.record_key, "field": ",".join(p["features"]),
                               "detail": f"Unusual combination: {vals}{extra} (score {r.score:.2f})"})
                findings.append({"check": c["id"], "object": code, "record_key": r.record_key,
                                 "value": r.get("ratio", np.nan), "score": r.score})
        else:
            raise ValueError(f"Unknown ML method: {c['method']}")
    return issues, pd.DataFrame(findings, columns=["check", "object", "record_key", "value", "score"])


# --- demo-dataset helpers (kept for the tutorial tests) ---------------------------------------
def price_anomalies(ekpo: pd.DataFrame, contamination: float = 0.015) -> pd.DataFrame:
    res = isolation_forest(ekpo, ["EBELN", "EBELP"], ["NETPR", "MENGE"],
                           ratio_to_group_median={"field": "NETPR", "group_by": "MATNR"},
                           contamination=contamination)
    return res.rename(columns={"ratio": "price_ratio", "score": "anomaly_score"})


def duplicate_suppliers(lfa1: pd.DataFrame, threshold: int = 90) -> pd.DataFrame:
    return fuzzy_duplicates(lfa1, ["LIFNR"], "NAME1", block_by=["LAND1"], threshold=threshold,
                            exact="STCD1", legal_forms=True)
