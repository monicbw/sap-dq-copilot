# SAP Migration Data Quality Copilot

Automated data-quality validation for **SAP ECC → S/4HANA** migrations, combining data engineering, machine learning and an LLM.

Built from real experience validating mock-migration loads across FICO, MM, PP, SD, PM, WM and PS. This repo uses **synthetic data only**.

![Dashboard](docs/img/dashboard.png)

## Problem
During each mock migration, teams export ECC and S/4 tables (SE16), compare them in Excel, and manually write up issues for business owners. This is slow, error-prone and hard to audit.

## What it does
| Layer | Technique | Example finding |
|---|---|---|
| Reconciliation | pandas outer-join per business key, value normalization | Supplier missing in S/4; name truncated during load |
| Cleansing rules | YAML rules, cross-table checks in **DuckDB SQL** | Open PO whose supplier isn't extended to the company code |
| ML: anomalies | **IsolationForest** on price vs. material median | Net price 100x the usual (typo) |
| ML: duplicates | **Fuzzy matching** (rapidfuzz) + tax number | Duplicate suppliers that would become duplicate Business Partners after CVI |
| Explanations | Templates, or **Claude API** with structured output | "Supplier can't be posted to in company code 1000; BP/CVI load will fail. Fix: maintain AKONT. PIC: FICO" |

```mermaid
flowchart LR
    A[ECC extracts<br/>technical names] --> N[Normalize<br/>dates, language, bank keys]
    B[S/4 extracts<br/>Fiori labels] --> N
    N --> R[Reconcile<br/>pre vs post]
    N --> Q[Rules<br/>DuckDB SQL]
    N --> M[ML<br/>anomalies + duplicates]
    R & Q & M --> E[Explain<br/>templates / Claude]
    E --> X[Excel reports]
    E --> D[Streamlit dashboard]
```

## Outputs
- `Validation_[Code]_[Name].xlsx`: Summary first, PRE (blue) / POST (green) / MATCH? (navy), TRUE green, FALSE red, missing rows yellow, Fiori labels
- `Master_Summary_[Mock].xlsx`: PASS/FAIL per object
- `DQ_Issues_[Mock].xlsx`: worklist with impact, suggested fix and owner (PIC)
- `dq.duckdb`: all results, queryable with SQL

## Quick start (Windows)
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m dqc.run --generate      # synthetic data + full run
.venv\Scripts\python -m pytest -q               # tests
.venv\Scripts\streamlit run app/dashboard.py    # dashboard
```
Optional AI explanations: set `ANTHROPIC_API_KEY`, then add `--ai`. Without a key, the tool falls back to templates.

## Project structure
```
config/objects.yaml   objects, keys, SAP -> Fiori label mapping
config/rules.yaml     cleansing rules (no code change needed to add one)
dqc/                  generate, normalize, reconcile, rules, ml, explain, report, run
app/dashboard.py      Streamlit UI
tests/                pytest suite
```

## Skills demonstrated
Python · pandas · SQL (DuckDB) · scikit-learn · fuzzy matching · LLM integration (Claude API, structured outputs) · Streamlit · pytest · SAP S/4HANA data migration (BP/CVI, Migration Cockpit, LTMOM, open PO, supplier master)
