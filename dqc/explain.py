"""Turn issues into business explanations.

Default: rule-based templates (free, offline).
Optional: --ai sends the top issues to Claude for a tailored explanation.
"""
from __future__ import annotations

import json

import pandas as pd
from pydantic import BaseModel

# issue -> (impact, fix, PIC team)
TEMPLATES = {
    "missing_in_post": ("Record will be missing in S/4; dependent objects (POs, open items) can fail to load.",
                        "Check the load log / Migration Cockpit error for this key and reload.", "Data Migration"),
    "extra_in_post": ("Unexpected record in S/4 may be a test leftover or wrong mapping.",
                      "Confirm source; delete or block in S/4 if not valid.", "Data Migration"),
    "value_mismatch": ("Field value changed during load; master data in S/4 differs from ECC.",
                       "Check field mapping / conversion rule in LTMOM and correct the value.", "Data Migration"),
    "missing_recon_account": ("Supplier can't be posted to in this company code; BP/CVI load will fail.",
                              "Maintain reconciliation account (AKONT) in ECC before the next mock.", "FICO"),
    "missing_tax_number": ("Tax reporting and e-Faktur/GST checks may fail for this supplier.",
                           "Business to provide tax number; update in ECC.", "FICO / Tax"),
    "invalid_country": ("Invalid country blocks BP creation and address validation.",
                        "Correct LAND1 to a valid ISO 2-letter code.", "MM Master Data"),
    "po_vendor_not_extended": ("Open PO can't migrate because supplier isn't extended to the PO's company code.",
                               "Extend supplier to the company code, or close the PO.", "MM / Procurement"),
    "zero_or_negative_price": ("Open PO item with zero price will distort GR/IR and commitment values.",
                               "Confirm price with buyer; correct or close item.", "MM / Procurement"),
    "orphan_po_item": ("PO item has no header; it can't be loaded.",
                       "Investigate extract; exclude or fix header.", "Data Migration"),
    "price_anomaly": ("Price is far from the usual for this material (possible typo); wrong commitments in S/4.",
                      "Buyer to confirm price before load.", "MM / Procurement"),
    "duplicate_supplier": ("Duplicates become duplicate Business Partners after CVI; risk of double payment.",
                           "Decide surviving supplier; block the duplicate and exclude from load.", "MM Master Data"),
}


def apply_templates(issues: pd.DataFrame) -> pd.DataFrame:
    """Fill impact / fix / PIC. Text supplied by the rule or ML config wins over the built-in templates."""
    for col in ("impact", "suggested_fix", "pic"):
        if col not in issues:
            issues[col] = ""
        issues[col] = issues[col].fillna("")
    configured = issues["impact"] != ""
    t = issues["issue"].map(TEMPLATES)
    for i, col in enumerate(("impact", "suggested_fix", "pic")):
        fill = t.map(lambda x: x[i] if isinstance(x, tuple) else "")
        issues[col] = issues[col].where(issues[col] != "", fill)
    issues["explained_by"] = configured.map({True: "rule config", False: "template"})
    return issues


class Explanation(BaseModel):
    issue_id: int
    impact: str
    suggested_fix: str
    pic: str


class Explanations(BaseModel):
    items: list[Explanation]


SYSTEM = ("You are an SAP S/4HANA data migration consultant (ECC to S/4, BP/CVI, Migration Cockpit). "
          "For each data-quality issue, explain the business impact for the cutover in one sentence, "
          "give one concrete fix, and name the responsible team (FICO, MM Master Data, MM / Procurement, "
          "Data Migration, FICO / Tax). Be specific to the record details given.")


def apply_ai(issues: pd.DataFrame, top_n: int = 15) -> pd.DataFrame:
    """Replace template text with Claude explanations for the top-N high-severity issues."""
    import anthropic

    sel = issues[issues.severity == "High"].head(top_n)
    if sel.empty:
        return issues
    payload = [{"issue_id": int(i), **r[["object", "record_key", "issue", "field", "detail"]].to_dict()}
               for i, r in sel.iterrows()]

    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model="claude-opus-5-5",
        max_tokens=16000,
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM,
        messages=[{"role": "user", "content": json.dumps(payload, indent=1)}],
        output_format=Explanations,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        print("AI explanation unavailable; keeping templates.")
        return issues
    for e in response.parsed_output.items:
        if e.issue_id in issues.index:
            issues.loc[e.issue_id, ["impact", "suggested_fix", "pic", "explained_by"]] = \
                [e.impact, e.suggested_fix, e.pic, "claude"]
    return issues
