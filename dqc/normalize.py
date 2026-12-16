"""Value normalization so format-only differences don't count as mismatches."""
from __future__ import annotations

import pandas as pd

DATE_FORMATS = ["%Y-%m-%d", "%Y%m%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y"]
LANGUAGE_MAP = {"E": "EN", "D": "DE", "1": "ZH"}


def norm_date(v: str) -> str:
    v = (v or "").strip()
    if not v or set(v) <= {"0"}:
        return ""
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


def normalize(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Normalize a frame that uses SAP technical field names."""
    df = df.fillna("").astype(str).apply(lambda s: s.str.strip())
    for col in df.columns:
        if col in cfg.get("date_fields", []):
            df[col] = df[col].map(norm_date)
        elif col in cfg.get("language_fields", []):
            df[col] = df[col].map(norm_language)
        elif col in cfg.get("bank_key_fields", []):
            df[col] = df[col].map(norm_bank_key)
    return df
