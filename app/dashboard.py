"""Streamlit dashboard: streamlit run app/dashboard.py"""
from pathlib import Path

import pandas as pd
import streamlit as st

OUT = Path(__file__).resolve().parent.parent / "output"
st.set_page_config(page_title="SAP DQ Copilot", layout="wide")


@st.cache_data
def load(name: str) -> pd.DataFrame:
    p = OUT / f"{name}.csv"
    return pd.read_csv(p, dtype=str).fillna("") if p.exists() else pd.DataFrame()


master, issues = load("master_summary"), load("issues")
anoms, dups = load("anomalies"), load("duplicates")
if master.empty:
    st.error("No output yet. Run: python -m dqc.run --generate")
    st.stop()

st.title("SAP Migration Data Quality Copilot")
st.caption("ECC to S/4HANA | reconciliation, cleansing rules, ML checks, explanations")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Objects", len(master))
c2.metric("Objects PASS", int((master.Status == "PASS").sum()))
c3.metric("Issues", len(issues))
c4.metric("High severity", int((issues.severity == "High").sum()))

st.subheader("Reconciliation by object")
st.dataframe(master, hide_index=True, width="stretch")

left, right = st.columns(2)
with left:
    st.subheader("Issues by check type")
    st.bar_chart(issues.groupby("check").size().rename("issues"), horizontal=True)
with right:
    st.subheader("Issues by owner (PIC)")
    st.bar_chart(issues.groupby("pic").size().rename("issues"), horizontal=True)

st.subheader("Issue worklist")
f1, f2, f3 = st.columns(3)
obj = f1.multiselect("Object", sorted(issues.object.unique()))
sev = f2.multiselect("Severity", sorted(issues.severity.unique()))
pic = f3.multiselect("PIC", sorted(issues.pic.unique()))
view = issues
for col, sel in (("object", obj), ("severity", sev), ("pic", pic)):
    if sel:
        view = view[view[col].isin(sel)]
st.dataframe(view, hide_index=True, width="stretch",
             column_order=["severity", "object", "record_key", "issue", "field", "detail",
                           "impact", "suggested_fix", "pic", "explained_by"])

left, right = st.columns(2)
with left:
    st.subheader("ML: price anomalies")
    if not anoms.empty:
        a = anoms.assign(price_ratio=anoms.price_ratio.astype(float),
                         anomaly_score=anoms.anomaly_score.astype(float))
        st.scatter_chart(a, x="price_ratio", y="anomaly_score")
        st.dataframe(a, hide_index=True, width="stretch")
with right:
    st.subheader("ML: possible duplicate suppliers")
    st.dataframe(dups, hide_index=True, width="stretch")
