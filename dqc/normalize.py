"""Value normalization so format-only differences don't count as mismatches."""
from __future__ import annotations

import re

import pandas as pd

DATE_FORMATS = ["%Y%m%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y"]
LANGUAGE_MAP = {"E": "EN", "D": "DE", "1": "ZH"}
EMPTY = {"nan", "none", "null", "nat", "<na>"}
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def norm_date(v: str) -> str:
    v = (v or "").strip()
    if not v or set(v) <= {"0"}:
        return ""
    if ISO_DATE.match(v):          # 2025-01-31, 2025-01-31 00:00:00 UTC, ISO timestamps
        return v[:10]
    for fmt in DATE_FORMATS:
        try:
            return pd.to_datetime(v, format=fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return v  # leave unparseable values visible instead of hiding them


def norm_language(v: str) -> str:
    v = (v or "").strip().upper()
    return LANGUAGE_MAP.get(v, v)


def norm_bank_key(v: str) -> str:
    v = (v or "").strip()
    return v.zfill(7) if v.isdigit() else v


def norm_number(v: str) -> str:
    """'12.500' and '12.5' -> '12.5'; '1.0' -> '1'; non-numbers unchanged."""
    v = (v or "").strip()
    try:
        x = round(float(v), 6)
    except ValueError:
        return v
    if x != x:  # NaN
        return ""
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return "0" if s in {"-0", ""} else s


def strip_zeros(v: str) -> str:
    v = (v or "").strip()
    return (v.lstrip("0") or "0") if v.isdigit() else v


def _apply(s: pd.Series, fn) -> pd.Series:
    """Map through unique values only (much faster on wide, repetitive tables)."""
    u = s.unique()
    return s.map(dict(zip(u, map(fn, u))))


def is_uom_field(col: str) -> bool:
    c = col.lower()
    return ("unit" in c or "uom" in c or c.startswith("uo_m")) and "iso" in c


def normalize(df: pd.DataFrame, cfg: dict, columns: dict | None = None) -> pd.DataFrame:
    """Normalize one extract.

    cfg     dataset config (date/language/bank-key field lists, uom_map, strip_zeros_fields)
    columns optional {column: data type} schema; TIMESTAMP/DATE and FLOAT types are normalized
    """
    columns = columns or {}
    df = df.fillna("").astype(str).apply(lambda s: s.str.strip())
    df = df.apply(lambda s: s.mask(s.str.lower().isin(EMPTY), ""))
    uom_map = cfg.get("uom_map", {})
    for col in df.columns:
        dtype = columns.get(col, "").upper()
        if col in cfg.get("date_fields", []) or dtype.startswith(("TIMESTAMP", "DATE")):
            df[col] = _apply(df[col], norm_date)
        elif dtype.startswith(("FLOAT", "NUMERIC", "INT", "BIGNUMERIC")):
            df[col] = _apply(df[col], norm_number)
        elif col in cfg.get("language_fields", []) or col in {"language", "language_key"}:
            df[col] = _apply(df[col], norm_language)
        elif col in cfg.get("bank_key_fields", []):
            df[col] = _apply(df[col], norm_bank_key)
        elif col in cfg.get("strip_zeros_fields", []):
            df[col] = _apply(df[col], strip_zeros)
        elif uom_map and is_uom_field(col):
            df[col] = df[col].replace(uom_map)
    return df
