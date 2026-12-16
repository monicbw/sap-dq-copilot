# SAP Migration Data Quality Copilot

Automated data-quality validation for **SAP ECC → S/4HANA** migrations, combining data engineering, machine learning and an LLM.

Built from real experience validating mock-migration loads across FICO, MM, PP, SD, PM, WM and PS. This repo uses **synthetic data only**.

![Dashboard](docs/img/dashboard.png)

## Problem
During each mock migration, teams export ECC and S/4 tables (SE16), compare them in Excel, and manually write up issues for business owners. This is slow, error-prone and hard to audit.

## Datasets
| Dataset | What | Scale |
|---|---|---|
| `retail_fnb` | Retail / F&B **article** migration: 12 S/4 migration-template tables (MARA, MARC, MARD, MARM, MEAN, MAMT, MLAN, MVKE, WLK2, MPOP, MBEW, seasons), schema generated from a real data catalogue, pre- and post-load in one table. Details: [docs/RETAIL_FNB.md](docs/RETAIL_FNB.md) | 1,505 articles, ~78k rows, 1,000+ columns |
| `demo` | Supplier + open PO tutorial (LFA1, LFB1, LFBK, EKKO, EKPO) | 5 objects |

## What it does
| Layer | Technique | Example finding |
|---|---|---|
| Reconciliation | full outer join per business key in **DuckDB**, normalization of expected ECC → S/4 differences (ISO UoM, ZMER → ZSFG renumbering, leading zeros, dates) | Article plant extension missing in S/4; profit center changed during load |
| Cleansing rules | 41 YAML rules: `in_set`, `compare`, `unique`, `gtin_check`, `date_vs_cutover`, `reference`, `sql`, ... | Halal certificate expired at cutover; duplicate GTIN; MBEW without MARC |
| ML / statistics | **robust z-score**, **IsolationForest** with ratio features, **fuzzy duplicate** matching | Valuation price 100x the product-group norm; same article created twice |
| Evaluation | planted-defect manifest → **precision / recall per check** | 188 / 188 planted defects caught, 2 false alarms |
| Explanations | impact / fix / owner from rule config, or **Claude API** with structured output | "Profit center is mandatory in S/4; stock postings fail. PIC: FICO" |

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

## Outputs (`output/<dataset>/`)
- `Validation_[Code]_[Name].xlsx`: Summary first (incl. Master/Transaction class), PRE (blue) / POST (green) / MATCH? (navy), TRUE green, FALSE red, missing rows yellow. Large objects keep **problem rows only**.
- `Master_Summary_[Mock].xlsx`: PASS/FAIL per object, row counts, duplicate keys
- `DQ_Issues_[Mock].xlsx`: worklist with impact, suggested fix and owner (PIC); ML findings; detection scores
- `dq.duckdb`: all results, queryable with SQL

## Quick start (Windows)
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m dqc.run --dataset retail_fnb --generate   # dummy data + full run (~40 s)
.venv\Scripts\python -m dqc.run --dataset demo --generate         # tutorial dataset
.venv\Scripts\python -m pytest -q                                 # 31 tests
.venv\Scripts\streamlit run app/dashboard.py                      # dashboard (dataset picker in sidebar)
```
Optional AI explanations: set `ANTHROPIC_API_KEY`, then add `--ai`. Without a key, the tool falls back to templates.

New dataset from a data catalogue: `python -m dqc.catalogue <catalogue.xlsx> --prefix <table_prefix> --dataset <name>` writes the schema; then add `settings.yaml`, `rules.yaml` and `ml.yaml` beside it.

## Project structure
```
config/<dataset>/     objects.yaml (schema), settings.yaml (keys, class, ECC->S/4 mappings), rules.yaml, ml.yaml
dqc/                  catalogue, sources, normalize, reconcile, rules, ml, explain, evaluate, report, run,
                      generate (demo), generate_retail (dummy data + planted-defect manifest)
app/dashboard.py      Streamlit UI
tests/                pytest suite
```

## Skills demonstrated
Python · pandas · SQL (DuckDB) · scikit-learn · fuzzy matching · LLM integration (Claude API, structured outputs) · Streamlit · pytest · SAP S/4HANA data migration (article master / IS-Retail, Material Ledger, Universal Journal, BP/CVI, Migration Cockpit, LTMOM, open PO, supplier master)
