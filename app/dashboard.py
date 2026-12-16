"""Streamlit dashboard: streamlit run app/dashboard.py"""
from pathlib import Path

import pandas as pd
import streamlit as st

OUT = Path(__file__).resolve().parent.parent / "output"
st.set_page_config(page_title="SAP DQ Copilot", layout="wide")

datasets = sorted(p.name for p in OUT.iterdir() if (p / "master_summary.csv").exists()) if OUT.exists() else []
if not datasets:
    st.error("No output yet. Run: python -m dqc.run --dataset retail_fnb --generate")
    st.stop()
default = datasets.index("retail_fnb") if "retail_fnb" in datasets else 0
dataset = st.sidebar.selectbox("Dataset", datasets, index=default)


@st.cache_data
def load(ds: str, name: str) -> pd.DataFrame:
    p = OUT / ds / f"{name}.csv"
    return pd.read_csv(p, dtype=str).fillna("") if p.exists() else pd.DataFrame()


master, issues = load(dataset, "master_summary"), load(dataset, "issues")
findings, scores = load(dataset, "ml_findings"), load(dataset, "detection_scores")

st.title("SAP Migration Data Quality Copilot")
st.caption(f"ECC to S/4HANA | dataset: {dataset} | reconciliation, cleansing rules, ML checks, explanations")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Objects", len(master))
c2.metric("Objects PASS", int((master.Status == "PASS").sum()))
c3.metric("Issues", len(issues))
c4.metric("High severity", int((issues.severity == "High").sum()))

st.subheader("Reconciliation by object (pre-load vs post-load)")
if "Class" in master:
    tabs = st.tabs(sorted(master.Class.unique()))
    for tab, cls in zip(tabs, sorted(master.Class.unique())):
        tab.dataframe(master[master.Class == cls], hide_index=True, width="stretch")
else:
    st.dataframe(master, hide_index=True, width="stretch")

left, right = st.columns(2)
with left:
    st.subheader("Issues by type")
    st.bar_chart(issues.groupby("issue").size().rename("issues").sort_values(), horizontal=True)
with right:
    st.subheader("Issues by owner (PIC)")
    st.bar_chart(issues.groupby("pic").size().rename("issues").sort_values(), horizontal=True)

st.subheader("Issue worklist")
f1, f2, f3, f4 = st.columns(4)
filters = {"object": f1.multiselect("Object", sorted(issues.object.unique())),
           "severity": f2.multiselect("Severity", sorted(issues.severity.unique())),
           "pic": f3.multiselect("PIC", sorted(issues.pic.unique())),
           "stage": f4.multiselect("Stage", sorted(issues.stage.unique()) if "stage" in issues else [])}
view = issues
for col, sel in filters.items():
    if sel:
        view = view[view[col].isin(sel)]
st.dataframe(view, hide_index=True, width="stretch",
             column_order=["severity", "object", "record_key", "issue", "field", "detail", "stage",
                           "impact", "suggested_fix", "pic", "explained_by"])

if not findings.empty:
    st.subheader("ML / statistical findings")
    f = findings.assign(score=pd.to_numeric(findings.score, errors="coerce"))
    st.bar_chart(f.groupby("check").size().rename("findings"), horizontal=True)
    st.dataframe(f, hide_index=True, width="stretch")

if not scores.empty:
    st.subheader("Detection scores against planted defects (dummy data only)")
    st.caption("Recall = planted defects found / planted. Precision = planted found / everything flagged.")
    st.dataframe(scores, hide_index=True, width="stretch")
