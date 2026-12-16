"""YAML-driven cleansing rules. Reference checks run as SQL in DuckDB."""
from __future__ import annotations

import re

import duckdb
import pandas as pd


def _key(df: pd.DataFrame, key: list[str]) -> pd.Series:
    return df[key].astype(str).agg("/".join, axis=1)


def run_rules(tables: dict[str, pd.DataFrame], objects: dict, rules: list[dict],
              con: duckdb.DuckDBPyConnection) -> list[dict]:
    issues = []
    for name, df in tables.items():
        con.register(name, df)

    for rule in rules:
        code = rule["object"]
        if code not in tables:
            continue
        df, obj = tables[code], objects[code]
        t = rule["type"]

        if t == "not_null":
            bad = df[df[rule["field"]] == ""]
        elif t == "regex":
            pat = re.compile(rule["pattern"])
            bad = df[~df[rule["field"]].map(lambda v: bool(pat.match(v)))]
        elif t == "min":
            vals = pd.to_numeric(df[rule["field"]], errors="coerce")
            bad = df[vals.isna() | (vals < rule["value"])]
        elif t == "reference":
            ref = rule["ref_object"]
            if ref not in tables:
                continue
            on = " AND ".join(f"a.{f} = b.{f}" for f in rule["fields"])
            bad = con.execute(
                f"SELECT a.* FROM {code} a WHERE NOT EXISTS (SELECT 1 FROM {ref} b WHERE {on})"
            ).df()
        else:
            raise ValueError(f"Unknown rule type: {t}")

        field = rule.get("field") or ",".join(rule.get("fields", []))
        for k, (_, row) in zip(_key(bad, obj["key"]), bad.iterrows()):
            detail = f"{field}='{row[rule['field']]}'" if "field" in rule else \
                f"{field}={'/'.join(row[f] for f in rule['fields'])} not found in {rule['ref_object']}"
            issues.append({"object": code, "module": obj["module"], "record_key": k,
                           "check": f"Rule {rule['id']}", "issue": rule["issue"], "field": field,
                           "severity": rule["severity"], "detail": detail})
    return issues
