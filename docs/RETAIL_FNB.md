# Dataset `retail_fnb`: article migration checks

A retail / food & beverage company migrating articles from ECC to S/4HANA. Its data lake holds one table per migration object in the S/4 *migration template* layout (business-style column names such as `product_number` and `plant`). **Pre-load (ECC) and post-load (S/4) rows sit in the same table**, split by `stage_load`.

The schema in `config/retail_fnb/objects.yaml` is generated from the company's data catalogue by `dqc.catalogue`. It covers 19 tables and 1,000+ columns; the catalogue itself is not in the repo. The data here is dummy data built from that schema.

The `stage_load` values `preload` / `postload` are assumed; change them in `config/retail_fnb/settings.yaml` if the real tables use other values.

Run it: `python -m dqc.run --dataset retail_fnb --generate` (then `streamlit run app/dashboard.py`).

## Objects
| Code | Table | SAP | Class | Key used to pair pre/post | Status |
|---|---|---|---|---|---|
| AR01 | article_mara | MARA | Master | product_number | round 1 |
| AR02 | article_marc | MARC | Master | product_number, plant | round 1 |
| AR03 | article_mard | MARD | Master | product_number, plant, storage_location | round 1 |
| AR04 | article_marm | MARM | Master | product_number, alt. UoM | round 1 |
| AR05 | article_mean | MEAN | Master | product_number, alt. UoM, gtin | round 1 |
| AR06 | article_mamt | MAMT | Master | product_number, UoM, language, text id, sequence | round 1 |
| AR07 | article_mlan | MLAN | Master | product_number, country | round 1 |
| AR08 | article_mvke | MVKE | Master | product_number, sales org, channel | round 1 |
| AR09 | article_wlk2 | WLK2 | Master (retail) | product_number, sales org, channel, plant | round 1 |
| AR10 | article_mpop | MPOP | Master | product_number, plant | round 1 |
| AR11 | article_mbew | MBEW | Master (Material Ledger) | product_number, valuation area, valuation type | round 1 |
| AR12 | article_fshseasonsmat | season assignment | Master | product_number, requirement segment, year, season | round 1 |
| AR13 | article_mver | MVER consumption | Transaction-like history (kept for forecasting) | aggregate | round 2 |
| BM01–02 | bom_mast, bom_stpo | MAST, STPO | Master | BOM key | round 2 |
| PR01–03 | pir_eina, pir_eine, pir_a017 | EINA, EINE, A017 | Master (condition records) | **legacy** info-record number | round 2 |
| GL01 | glib_bsis | BSIS | Transaction (GL open items) | aggregate by GL / profit center | round 2 |

## ECC → S/4 behaviour built into the checks
- **Expected differences are not mismatches:** these are normalized before comparing:
  - ISO UoM (ST → PCE, KAR → CT); language E = EN
  - leading zeros (18-character ECC numbers)
  - date and timestamp formats; `12.500` = `12.5`; BigQuery `NULL`
- **Retired article type** ZMER is converted to ZSFG and gets a new number. Pairing uses `old_product_number` (`key_map` in `settings.yaml`).
- **Cutover decision:** valuation prices are loaded as 0 and set later by the standard cost estimate and initial stock, so MBEW prices are excluded from reconciliation (`recon_ignore`).
- **Mandatory in S/4:** profit center (Universal Journal); Material Ledger needs price control S/V, a price unit and a valuation class.
- **F&B specifics:**
  - halal and SNI certificates must be valid at cutover
  - shelf-life articles must be batch managed
  - GTIN check digits, and no GTIN shared by two articles (POS)

## Checks (round 1)
- **Cleansing rules** (`config/retail_fnb/rules.yaml`): 41 rules across 12 objects using the types `not_null`, `in_set`, `compare`, `unique`, `gtin_check`, `date_vs_cutover`, `reference`, `sql` and more. Each rule states its business impact, fix and owner.
- **Reconciliation:** a full outer join in DuckDB per object finds missing, extra, mismatched and duplicate-key rows. Workbooks keep problem rows only.
- **ML / statistics** (`config/retail_fnb/ml.yaml`):

| Check | Method | Lesson learned building it |
|---|---|---|
| Duplicate articles | fuzzy match within product group + brand; size numbers must match | "350ML" vs "500ML" are variants, not duplicates |
| Valuation price typos | robust z-score of log price per product group | robust z (median/MAD) isn't distorted by the outliers it's hunting |
| UoM weight typos | robust z of gross weight per base unit ÷ net weight | grouping by product group failed: 1 L and 5 L milk form two clusters |
| Planning parameter outliers | IsolationForest on reorder point / max lot, safety stock / max lot | raw values gave recall 0.2; ratio features gave 1.0 |

## Results on dummy data (1,505 articles, 12 tables, ~78k rows)
188 planted defects: **188 caught**; 2 extra flags (both from IsolationForest, which always flags a fixed share of rows). The full table is in `output/retail_fnb/detection_scores.csv` and on the dashboard.

## Next round
BOM, PIR (pairing on the legacy info-record number; net price 0 blocks the load; EINA without EINE), MVER (no future periods; consumption-spike robust z) and BSIS:
- aggregate reconciliation by company code / GL / profit center / currency
- 10-digit GL accounts
- a Benford's-law test on amounts

Plus a BigQuery source, so the same checks run on the real tables.
