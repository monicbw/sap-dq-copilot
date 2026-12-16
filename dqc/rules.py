"""YAML-driven cleansing rules. Reference and SQL checks run in DuckDB.

Rule fields: id, object, type, severity, issue, [stage: pre|post], [when: {...}], [impact, fix, pic]
Types:
  not_null      field
  regex         field, pattern                       (allow_empty: true to skip blanks)
  min / max     field, value                         numeric; blank or non-numeric fails min
  range         field, min, max                      numeric, blanks skipped
  in_set        field, values                        blanks skipped unless required: true
  not_in_set    field, values
  max_len       field, value
  compare       field, op, other | value             numeric (as: date for dates); blanks skipped
  unique        fields                               every row of a duplicated group is reported
  gtin_check    field                                EAN-8/12/13/14 mod-10 check digit
  date_vs_cutover field, op                          e.g. op '>=' : date must be on/after cutover
  numeric_string field                               non-blank value must parse as a number
  reference     fields, ref_object, [ref_fields]     row must exist in the referenced object
  sql           query                                SELECT returning offending rows; {self} = this table
when: {field, op, value} | {field, in: [...]} | {field, not_empty: true}  filters rows before the check
"""
from __future__ import annotations

import operator
import re

import duckdb
import pandas as pd

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}


def gtin_valid(v: str) -> bool:
    if not v.isdigit() or len(v) not in (8, 12, 13, 14):
        return False
    digits = [int(d) for d in v]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def _when(df: pd.DataFrame, w: dict | None) -> pd.Series:
    if not w:
        return pd.Series(True, index=df.index)
    col = df[w["field"]]
    if "in" in w:
        return col.isin([str(x) for x in w["in"]])
    if w.get("not_empty"):
        return col != ""
    if w.get("empty"):
        return col == ""
    num, val = _num(col), w["value"]
    return OPS[w["op"]](num, float(val)) if isinstance(val, (int, float)) else OPS[w["op"]](col, str(val))


def _key(df: pd.DataFrame, key: list[str]) -> pd.Series:
    return df[key].astype(str).agg("/".join, axis=1) if len(df) else pd.Series(dtype=str)


def _violations(df: pd.DataFrame, rule: dict, name: str, cfg: dict, con) -> pd.DataFrame:
    t, f = rule["type"], rule.get("field")
    if t == "not_null":
        return df[df[f] == ""]
    if t == "regex":
        pat = re.compile(rule["pattern"])
        bad = ~df[f].map(lambda v: bool(pat.match(v)))
        return df[bad & ((df[f] != "") | (not rule.get("allow_empty")))]
    if t == "min":
        v = _num(df[f])
        return df[v.isna() | (v < rule["value"])]
    if t == "max":
        v = _num(df[f])
        return df[v.notna() & (v > rule["value"])]
    if t == "range":
        v = _num(df[f])
        return df[v.notna() & ((v < rule["min"]) | (v > rule["max"]))]
    if t in ("in_set", "not_in_set"):
        allowed = df[f].isin([str(x) for x in rule["values"]])
        bad = ~allowed if t == "in_set" else allowed
        return df[bad & ((df[f] != "") | bool(rule.get("required")))]
    if t == "max_len":
        return df[df[f].str.len() > rule["value"]]
    if t == "compare":
        conv = (lambda s: pd.to_datetime(s, errors="coerce")) if rule.get("as") == "date" else _num
        left = conv(df[f])
        right = conv(df[rule["other"]]) if "other" in rule else pd.Series(rule["value"], index=df.index)
        ok = left.notna() & right.notna()
        return df[ok & ~OPS[rule["op"]](left, right)]
    if t == "unique":
        fields = rule["fields"]
        filled = (df[fields] != "").all(axis=1)
        return df[filled & df.duplicated(fields, keep=False)]
    if t == "gtin_check":
        return df[(df[f] != "") & ~df[f].map(gtin_valid)]
    if t == "date_vs_cutover":
        d = pd.to_datetime(df[f], errors="coerce")
        cut = pd.Timestamp(rule.get("cutover", cfg.get("cutover_date")))
        return df[d.notna() & ~OPS[rule["op"]](d, cut)]
    if t == "numeric_string":
        return df[(df[f] != "") & _num(df[f]).isna()]
    if t == "reference":
        ref = rule["ref_object"] + ("__post" if rule.get("stage") == "post" else "")
        ref_fields = rule.get("ref_fields", rule["fields"])
        on = " AND ".join(f'a."{a}" = b."{b}"' for a, b in zip(rule["fields"], ref_fields))
        return con.execute(f'SELECT a.* FROM "{name}" a WHERE NOT EXISTS '
                           f'(SELECT 1 FROM "{ref}" b WHERE {on})').df()
    if t == "sql":
        return con.execute(rule["query"].replace("{self}", f'"{name}"')).df()
    raise ValueError(f"Unknown rule type: {t}")


def _detail(row: pd.Series, rule: dict) -> str:
    t = rule["type"]
    if t == "reference":
        vals = "/".join(str(row[f]) for f in rule["fields"])
        return f"{','.join(rule['fields'])}={vals} not found in {rule['ref_object']}"
    if t == "compare":
        right = row[rule["other"]] if "other" in rule else rule["value"]
        return f"{rule['field']}='{row[rule['field']]}' {rule['op']} {rule.get('other', '')}='{right}' is false"
    if t == "unique":
        return f"{','.join(rule['fields'])}=" + "/".join(str(row[f]) for f in rule["fields"]) + " is not unique"
    if t == "sql":
        return rule.get("detail", "Failed SQL check")
    f = rule.get("field")
    return f"{f}='{row[f]}'" if f in row else rule["issue"]


def run_rules(pre: dict[str, pd.DataFrame], objects: dict, rules: list[dict],
              con: duckdb.DuckDBPyConnection, cfg: dict | None = None,
              post: dict[str, pd.DataFrame] | None = None) -> list[dict]:
    cfg, post = cfg or {}, post or {}
    for code, df in pre.items():
        con.register(code, df)
    for code, df in post.items():
        con.register(code + "__post", df)

    issues = []
    for rule in rules:
        code, stage = rule["object"], rule.get("stage", "pre")
        tables = post if stage == "post" else pre
        if code not in tables or code not in objects:
            continue
        ref = rule.get("ref_object")
        if rule["type"] == "reference" and ref not in tables:
            continue
        name = code + ("__post" if stage == "post" else "")
        df = tables[code]
        mask = _when(df, rule.get("when"))
        if not mask.all():  # register the filtered view so SQL/reference checks see the same rows
            df = df[mask]
            name = f"_{rule['id']}"
            con.register(name, df)
        bad = _violations(df, rule, name, cfg, con)

        field = rule.get("field") or ",".join(rule.get("fields", []))
        for k, (_, row) in zip(_key(bad, objects[code]["key"]), bad.iterrows()):
            issues.append({"object": code, "module": objects[code]["module"], "record_key": k,
                           "check": f"Rule {rule['id']}", "issue": rule["issue"], "field": field,
                           "severity": rule["severity"], "detail": _detail(row, rule), "stage": stage,
                           "impact": rule.get("impact", ""), "suggested_fix": rule.get("fix", ""),
                           "pic": rule.get("pic", "")})
    return issues
