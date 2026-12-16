"""Run the full data-quality check.

python -m dqc.run --pre data/pre --post data/post --out output --mock MOCK1 [--ai] [--generate]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import pandas as pd

from dqc import explain, ml, report
from dqc.config import load_objects, load_rules
from dqc.reconcile import load_side, recon_issues, reconcile
from dqc.rules import run_rules

ISSUE_COLS = ["object", "module", "record_key", "check", "issue", "field", "severity", "detail"]
SEV_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def run(pre_dir: str, post_dir: str, out_dir: str, mock: str, use_ai: bool = False) -> dict:
    cfg, rules = load_objects(), load_rules()
    objects, labels = cfg["objects"], cfg["fiori_labels"]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    pre, post = load_side(Path(pre_dir), cfg), load_side(Path(post_dir), cfg)
    issues, master, warnings = [], [], []

    # 1. Reconciliation: pre vs post per object
    for code, obj in objects.items():
        if code not in pre or code not in post:
            side = "pre" if code not in pre else "post"
            warnings.append({"object": code, "warning": f"No {side}-load file found; object skipped."})
            continue
        comp, summary = reconcile(pre[code], post[code], obj["key"])
        report.object_report(out, code, obj, comp, summary, labels, mock)
        issues += recon_issues(code, obj, comp, obj["key"])
        master.append({"Object": code, "Object Name": obj["name"], "Module": obj["module"], **{
            k.replace("_", " ").title(): v for k, v in summary.items()}})

    # 2. Cleansing rules on ECC data (DuckDB for cross-table checks)
    con = duckdb.connect(str(out / "dq.duckdb"))
    issues += run_rules(pre, objects, rules, con)

    # 3. ML checks on ECC data
    anoms = ml.price_anomalies(pre["PO02"]) if "PO02" in pre else pd.DataFrame()
    dups = ml.duplicate_suppliers(pre["VN01"]) if "VN01" in pre else pd.DataFrame()
    issues += ml.ml_issues(anoms, dups)

    # 4. Explanations
    df = pd.DataFrame(issues, columns=ISSUE_COLS)
    df = df.sort_values(["severity", "object"], key=lambda s: s.map(SEV_ORDER) if s.name == "severity" else s)
    df = explain.apply_templates(df.reset_index(drop=True))
    if use_ai:
        try:
            df = explain.apply_ai(df)
        except Exception as e:  # no key / network: templates still work
            print(f"AI step skipped ({type(e).__name__}: {e}). Templates kept.")

    # 5. Outputs
    master_df = pd.DataFrame(master)
    df_out = df.assign(field=df.field.map(lambda f: ", ".join(labels.get(x, x) for x in f.replace("/", ",").split(",") if x)))
    report.simple_workbook(out / f"Master_Summary_{mock}.xlsx",
                           {"Summary": master_df, "Warnings": pd.DataFrame(warnings, columns=["object", "warning"])})
    report.simple_workbook(out / f"DQ_Issues_{mock}.xlsx", {"Issues": df_out, "Price Anomalies": anoms,
                                                            "Duplicate Suppliers": dups})
    for name, frame in {"issues": df_out, "master_summary": master_df, "anomalies": anoms, "duplicates": dups}.items():
        frame.to_csv(out / f"{name}.csv", index=False)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM frame")
    con.close()

    print(f"{len(master_df)} objects reconciled, {len(df)} issues "
          f"({(df.severity == 'High').sum()} High). Output: {out.resolve()}")
    return {"master": master_df, "issues": df, "anomalies": anoms, "duplicates": dups}


def main() -> None:
    p = argparse.ArgumentParser(description="SAP Migration Data Quality Copilot")
    p.add_argument("--pre", default="data/pre")
    p.add_argument("--post", default="data/post")
    p.add_argument("--out", default="output")
    p.add_argument("--mock", default="MOCK1")
    p.add_argument("--ai", action="store_true", help="Use Claude for explanations (needs API key)")
    p.add_argument("--generate", action="store_true", help="Generate synthetic data first")
    a = p.parse_args()
    if a.generate:
        from dqc.generate import main as gen
        gen(str(Path(a.pre).parent))
    run(a.pre, a.post, a.out, a.mock, a.ai)


if __name__ == "__main__":
    main()
