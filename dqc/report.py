"""Excel output following the project's validation-report conventions.

- Headers use Fiori-style labels, never SAP technical names
- File name: Validation_[ObjectCode]_[ObjectName].xlsx
- Summary sheet first
- PRE blue, POST green, MATCH? navy; TRUE green, FALSE red, missing rows yellow
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

FILL = {k: PatternFill("solid", fgColor=c) for k, c in {
    "pre": "BDD7EE", "post": "C6EFCE", "match": "1F3864", "true": "C6EFCE",
    "false": "FFC7CE", "missing": "FFEB9C", "head": "D9D9D9"}.items()}
WHITE_BOLD, BOLD = Font(color="FFFFFF", bold=True), Font(bold=True)
EXCEL_MAX_ROWS = 1_000_000


def label(field: str, labels: dict) -> str:
    """Fiori label from the mapping; business-style snake_case names become Title Case."""
    if field in labels:
        return labels[field]
    return field.replace("_", " ").title() if field.islower() else field


def _cell(v):
    if hasattr(v, "item"):  # numpy scalar -> python (so TRUE/FALSE colouring works)
        v = v.item()
    if v is None or (isinstance(v, float) and v != v):
        return None
    return v


def _write_table(ws, df: pd.DataFrame, header_fills: list | None = None) -> None:
    ws.append(list(df.columns))
    for i, cell in enumerate(ws[ws.max_row]):
        fill = header_fills[i] if header_fills else FILL["head"]
        cell.fill, cell.font = fill, WHITE_BOLD if fill is FILL["match"] else BOLD
    for row in df.head(EXCEL_MAX_ROWS).itertuples(index=False):
        ws.append([_cell(v) for v in row])
    for col in ws.iter_cols(min_row=1, max_row=1):
        ws.column_dimensions[col[0].column_letter].width = min(40, max(10, len(str(col[0].value)) + 2))
    ws.freeze_panes = "A2"


def object_report(out: Path, code: str, obj: dict, comp: pd.DataFrame, summary: dict,
                  labels: dict, mock: str, only_diffs: bool = False) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    info = {"Object": code, "Object Name": obj["name"], "Module": obj["module"]}
    if "class" in obj:
        info |= {"Class": obj["class"], "Recon Mode": obj.get("recon", "row")}
    info["Mock Run"] = mock
    for k, v in {**info, **summary}.items():
        ws.append([k.replace("_", " ").title() if k.islower() else k, v])
        ws.cell(ws.max_row, 1).font = BOLD
    if only_diffs:
        ws.append(["Comparison Sheet", "Mismatched, missing and extra rows only; matching fields hidden"])
    if len(comp) > EXCEL_MAX_ROWS:
        ws.append(["Note", f"Comparison truncated to {EXCEL_MAX_ROWS:,} rows; full result in dq.duckdb"])
    ws.column_dimensions["A"].width = 24

    cols, fills = {}, []
    for c in comp.columns:
        if c.startswith("PRE_"):
            cols[c], f = f"PRE {label(c[4:], labels)}", FILL["pre"]
        elif c.startswith("POST_"):
            cols[c], f = f"POST {label(c[5:], labels)}", FILL["post"]
        elif c.startswith("MATCH_"):
            cols[c], f = f"MATCH? {label(c[6:], labels)}", FILL["match"]
        else:
            cols[c], f = label(c, labels), FILL["head"]
        fills.append(f)
    ws2 = wb.create_sheet("Comparison")
    _write_table(ws2, comp.rename(columns=cols), fills)

    status_col = list(comp.columns).index("Status")
    for row in ws2.iter_rows(min_row=2):
        missing = row[status_col].value != "Matched"
        for cell in row:
            if missing:
                cell.fill = FILL["missing"]
            elif cell.value is True:
                cell.fill = FILL["true"]
            elif cell.value is False:
                cell.fill = FILL["false"]

    path = out / f"Validation_{code}_{obj['name']}.xlsx"
    wb.save(path)
    return path


def simple_workbook(path: Path, sheets: dict[str, pd.DataFrame]) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    for name, df in sheets.items():
        _write_table(wb.create_sheet(name[:31]), df)
    wb.save(path)
    return path
