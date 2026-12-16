import duckdb
import pandas as pd
import pytest

from dqc import ml
from dqc.config import load_objects, load_rules
from dqc.generate import build_pre
from dqc.normalize import norm_bank_key, norm_date, norm_language, normalize
from dqc.reconcile import reconcile
from dqc.rules import run_rules


@pytest.fixture(scope="module")
def cfg():
    return load_objects()


@pytest.fixture(scope="module")
def pre(cfg):
    by_table = {o["table"]: c for c, o in cfg["objects"].items()}
    return {by_table[t]: normalize(df, cfg) for t, df in build_pre().items()}


# --- normalization ---------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    ("20240315", "2024-03-15"), ("15.03.2024", "2024-03-15"),
    ("2024-03-15", "2024-03-15"), ("00000000", ""), ("", "")])
def test_norm_date(raw, expected):
    assert norm_date(raw) == expected


def test_language_e_equals_en():
    assert norm_language("E") == norm_language("EN") == "EN"


def test_bank_key_padding():
    assert norm_bank_key("1234") == "0001234"
    assert norm_bank_key("DBSSSGSG") == "DBSSSGSG"


# --- reconciliation --------------------------------------------------------
def test_reconcile_detects_missing_extra_and_mismatch():
    pre = pd.DataFrame({"K": ["1", "2", "3"], "V": ["a", "b", "c"]})
    post = pd.DataFrame({"K": ["1", "2", "4"], "V": ["a", "X", "d"]})
    comp, s = reconcile(pre, post, ["K"])
    assert (s["missing_in_post"], s["extra_in_post"], s["false_count"]) == (1, 1, 1)
    assert s["status"] == "FAIL"


def test_reconcile_pass_when_identical():
    df = pd.DataFrame({"K": ["1"], "V": ["a"]})
    assert reconcile(df, df.copy(), ["K"])[1]["status"] == "PASS"


# --- rules -----------------------------------------------------------------
def test_rules_find_planted_defects(pre, cfg):
    issues = pd.DataFrame(run_rules(pre, cfg["objects"], load_rules(), duckdb.connect()))
    counts = issues.issue.value_counts()
    assert counts["missing_recon_account"] == 12
    assert counts["po_vendor_not_extended"] == 6
    assert counts["orphan_po_item"] == 3
    assert counts["zero_or_negative_price"] == 4


# --- ML --------------------------------------------------------------------
def test_price_anomalies_catch_x100_typos(pre):
    anoms = ml.price_anomalies(pre["PO02"])
    caught = (anoms.price_ratio > 50).sum()
    assert caught >= 8, f"only {caught} of 10 planted x100 typos flagged"


def test_duplicates_found_without_flood(pre):
    dups = ml.duplicate_suppliers(pre["VN01"])
    assert 8 <= len(dups) <= 20, len(dups)
