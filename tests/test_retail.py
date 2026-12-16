import duckdb
import pandas as pd
import pytest

from dqc.normalize import norm_date, norm_number, normalize, strip_zeros
from dqc.reconcile import reconcile
from dqc.rules import gtin_valid, run_rules


# --- normalization ---------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [("12.500", "12.5"), ("12.5", "12.5"), ("1.000", "1"), ("0.000", "0"),
                                          ("abc", "abc"), ("", "")])
def test_norm_number(raw, expected):
    assert norm_number(raw) == expected


def test_timestamp_and_zero_padding():
    assert norm_date("2026-03-01 00:00:00 UTC") == norm_date("20260301") == "2026-03-01"
    assert strip_zeros("000000000010000001") == "10000001"
    assert strip_zeros("0A1") == "0A1"


def test_uom_synonyms_and_bigquery_nulls():
    cfg = {"uom_map": {"ST": "PCE"}}
    df = normalize(pd.DataFrame({"base_unit_of_measure_iso_format": ["ST", "PCE"], "note": ["NULL", "nan"]}), cfg)
    assert df.base_unit_of_measure_iso_format.tolist() == ["PCE", "PCE"]
    assert df.note.tolist() == ["", ""]


# --- rule types ------------------------------------------------------------
def _run(df, rule, extra=None):
    tables = {"T1": df, **(extra or {})}
    objects = {c: {"key": ["k"], "module": "MM"} for c in tables}
    return run_rules(tables, objects, [{"id": "X", "object": "T1", "severity": "High", "issue": "x", **rule}],
                     duckdb.connect(), {"cutover_date": "2027-02-01"})


def test_gtin():
    assert gtin_valid("4006381333931") and not gtin_valid("4006381333932")


@pytest.mark.parametrize("rule,bad", [
    ({"type": "in_set", "field": "v", "values": ["S", "V"], "required": True}, {"3", "4"}),
    ({"type": "compare", "field": "a", "op": "<=", "other": "b"}, {"2"}),
    ({"type": "unique", "fields": ["v"]}, {"3", "4"}),
    ({"type": "date_vs_cutover", "field": "d", "op": ">="}, {"1"}),
    ({"type": "max_len", "field": "v", "value": 1}, set()),
    ({"type": "not_null", "field": "v", "when": {"field": "a", "op": ">", "value": 1}}, {"4"}),
])
def test_rule_types(rule, bad):
    df = pd.DataFrame({"k": ["1", "2", "3", "4"], "v": ["S", "V", "X", ""], "a": ["1", "5", "1", "2"],
                       "b": ["2", "3", "1", "2"], "d": ["2026-01-01", "2028-01-01", "", "2027-02-01"]})
    if rule["type"] == "unique":
        df["v"] = ["S", "V", "X", "X"]
    assert {i["record_key"] for i in _run(df, rule)} == bad


def test_reference_with_different_field_names():
    child = pd.DataFrame({"k": ["1", "2"], "delivery_plant": ["P1", "P9"]})
    parent = pd.DataFrame({"k": ["P1"], "plant": ["P1"]})
    rule = {"type": "reference", "fields": ["delivery_plant"], "ref_fields": ["plant"], "ref_object": "T2"}
    assert [i["record_key"] for i in _run(child, rule, {"T2": parent})] == ["2"]


# --- reconciliation --------------------------------------------------------
def test_reconcile_ignore_and_only_diffs():
    pre = pd.DataFrame({"K": ["1", "2"], "A": ["x", "y"], "P": ["10", "20"], "B": ["s", "s"]})
    post = pd.DataFrame({"K": ["1", "2"], "A": ["x", "Y"], "P": ["0", "0"], "B": ["s", "s"]})
    comp, s = reconcile(pre, post, ["K"], ignore=["P"], only_diffs=True)
    assert s["false_count"] == 1 and len(comp) == 1
    assert "MATCH_A" in comp and "MATCH_B" not in comp and "MATCH_P" not in comp


# --- end to end on generated data -----------------------------------------
@pytest.fixture(scope="module")
def retail_run(tmp_path_factory):
    from dqc.generate_retail import main as generate
    from dqc.run import run
    data, out = tmp_path_factory.mktemp("data"), tmp_path_factory.mktemp("out")
    generate(str(data), n_articles=300)
    return run("retail_fnb", str(data), str(out), "TEST"), out


def test_every_planted_defect_is_caught(retail_run):
    result, _ = retail_run
    scores = result["scores"].set_index("issue")
    exact = scores.drop(index="planning_parameter_outlier")  # IsolationForest flags a fixed share
    assert (exact.recall == 1).all(), exact[exact.recall < 1]
    assert (exact.precision == 1).all(), exact[exact.precision < 1]
    # contamination = fixed share of rows (0.5%): ~1-2 flags on this small sample, 5/5 at full size
    assert scores.loc["planning_parameter_outlier", "caught"] >= 1


def test_reports(retail_run):
    result, out = retail_run
    assert len(result["master"]) == 12
    from openpyxl import load_workbook
    wb = load_workbook(out / "Validation_AR01_article_mara.xlsx", read_only=True)
    assert wb.sheetnames[0] == "Summary"
