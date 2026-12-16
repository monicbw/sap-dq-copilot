# SAP DQ Copilot (portfolio project)

Python tool: ECC vs S/4 reconciliation + cleansing rules + ML checks + optional Claude explanations.

## Run
- Venv: `.venv\Scripts\python`
- Full run: `python -m dqc.run --generate` (add `--ai` for Claude explanations)
- Tests: `python -m pytest -q`
- Dashboard: `streamlit run app/dashboard.py`

## Layout
- `config/objects.yaml`: objects, keys, SAP → Fiori labels, normalization fields
- `config/rules.yaml`: cleansing rules (not_null, regex, min, reference)
- `dqc/`: generate, normalize, reconcile, rules (DuckDB), ml, explain, report, run

## Rules
- Synthetic data only; never commit real company extracts.
- Output follows the parent CLAUDE.md validation rules (Fiori labels, file naming, colors, Summary first).
- New rule types go in `dqc/rules.py` plus a test in `tests/`.
- The owner is learning: explain *why* when changing ML or SQL logic.
