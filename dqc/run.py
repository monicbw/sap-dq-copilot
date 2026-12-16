"""Run the full data-quality check for one dataset.

python -m dqc.run [--dataset demo|retail_fnb] [--data DIR] [--out DIR] [--mock MOCK1] [--ai] [--generate]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
import pandas as pd

from dqc import evaluate, explain, ml, report, sources
from dqc.config import ROOT, load_ml, load_objects, load_rules
from dqc.reconcile import recon_issues, reconcile
from dqc.rules import run_rules

ISSUE_COLS = ["object", "module", "record_key", "check", "issue", "field", "severity", "detail",
              "stage", "impact", "suggested_fix", "pic"]
SEV_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def run(dataset: str, data_dir: str, out_dir: str, mock: str, use_ai: bool = False) -> dict:
    cfg, rules, checks = load_objects(dataset), load_rules(dataset), load_ml(dataset)
    objects, labels = cfg["objects"], cfg.get("fiori_labels", {})
    diffs_only = cfg.get("diffs_only", False)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(out / "dq.duckdb"))

    pre, post, warnings = sources.load(cfg, Path(data_dir))
    issues, master = [], []

    # 1. Reconciliation: pre vs post per object
    for code, obj in objects.items():
        if code not in pre or code not in post:
            if not any(w["object"] == code for w in warnings):
                side = "pre" if code not in pre else "post"
                warnings.append({"object": code, "warning": f"No {side}-load file found; object skipped."})
            continue
        comp, summary = reconcile(pre[code], post[code], obj["key"], obj.get("recon_ignore"),
                                  only_diffs=diffs_only, con=con)
        report.object_report(out, code, obj, comp, summary, labels, mock, diffs_only)
        issues += recon_issues(code, obj, comp, obj["key"])
        for side in ("pre", "post"):
            if summary[f"duplicate_keys_{side}"]:
                issues.append({"object": code, "module": obj["module"], "record_key": "",
                               "check": "Reconciliation", "issue": "duplicate_key", "field": ",".join(obj["key"]),
                               "severity": "High", "stage": side,
                               "detail": f"{summary[f'duplicate_keys_{side}']} duplicate keys in {side}-load"})
        row = {"Object": code, "Object Name": obj["name"], "Module": obj["module"]}
        if "class" in obj:
            row |= {"Class": obj["class"], "Recon Mode": obj.get("recon", "row")}
        master.append(row | {k.replace("_", " ").title(): v for k, v in summary.items()})

    # 2. Cleansing rules (pre-load by default, stage: post for post-load checks)
    issues += run_rules(pre, objects, rules, con, cfg, post)

    # 3. ML / statistical checks on pre-load data
    ml_issues, findings = ml.run_ml(pre, objects, checks)
    issues += ml_issues

    # 4. Explanations
    df = pd.DataFrame(issues).reindex(columns=ISSUE_COLS).fillna("")
    df = df.sort_values(["severity", "object"], key=lambda s: s.map(SEV_ORDER) if s.name == "severity" else s)
    df = explain.apply_templates(df.reset_index(drop=True))
    if use_ai:
        try:
            df = explain.apply_ai(df)
        except Exception as e:  # no key / network: templates still work
            print(f"AI step skipped ({type(e).__name__}: {e}). Templates kept.")

    # 5. Outputs
    master_df = pd.DataFrame(master)
    to_label = lambda f: ", ".join(report.label(x, labels) for x in f.replace("/", ",").split(",") if x)
    df_out = df.assign(field=df.field.map(to_label))
    scores = evaluate.score(df, Path(data_dir) / "_defects.json")
    report.simple_workbook(out / f"Master_Summary_{mock}.xlsx",
                           {"Summary": master_df, "Warnings": pd.DataFrame(warnings, columns=["object", "warning"])})
    sheets = {"Issues": df_out, "ML Findings": findings}
    if scores is not None:
        sheets["Detection Scores"] = scores
    report.simple_workbook(out / f"DQ_Issues_{mock}.xlsx", sheets)
    frames = {"issues": df_out, "master_summary": master_df, "ml_findings": findings}
    if scores is not None:
        frames["detection_scores"] = scores
    for name, frame in frames.items():
        frame.to_csv(out / f"{name}.csv", index=False)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM frame")
    con.close()

    print(f"[{dataset}] {len(master_df)} objects reconciled, {len(df)} issues "
          f"({(df.severity == 'High').sum()} High). Output: {out.resolve()}")
    return {"master": master_df, "issues": df, "findings": findings, "scores": scores, "warnings": warnings}


def main() -> None:
    p = argparse.ArgumentParser(description="SAP Migration Data Quality Copilot")
    p.add_argument("--dataset", default="demo", help="Config folder under config/ (demo, retail_fnb)")
    p.add_argument("--data", help="Input folder (default data/<dataset>)")
    p.add_argument("--out", help="Output folder (default output/<dataset>)")
    p.add_argument("--mock", default="MOCK1")
    p.add_argument("--ai", action="store_true", help="Use Claude for explanations (needs API key)")
    p.add_argument("--generate", action="store_true", help="Generate synthetic data first")
    p.add_argument("--articles", type=int, default=1500, help="Article count for retail_fnb --generate")
    a = p.parse_args()
    data = a.data or str(ROOT / "data" / a.dataset)
    out = a.out or str(ROOT / "output" / a.dataset)
    if a.generate:
        if a.dataset == "demo":
            from dqc.generate import main as gen
            gen(data)
        else:
            from dqc.generate_retail import main as gen
            gen(data, a.articles)
    run(a.dataset, data, out, a.mock, a.ai)


if __name__ == "__main__":
    main()
