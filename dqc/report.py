"""Excel output following the project's validation-report conventions.

- Headers use Fiori labels, never SAP technical names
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


def _write_table(ws, df: pd.DataFrame, header_fills: list | None = None) -> None:
    ws.append(list(df.columns))
    for i, cell in enumerate(ws[ws.max_row]):
        fill = header_fills[i] if header_fills else FILL["head"]
        cell.fill, cell.font = fill, WHITE_BOLD if fill is FILL["match"] else BOLD
    for row in df.itertuples(index=False):
        ws.append(list(row))
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(40, max(10, len(str(col[0].value)) + 2))
    ws.freeze_panes = "A2"


def object_report(out: Path, code: str, obj: dict, comp: pd.DataFrame, summary: dict,
                  labels: dict, mock: str) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    for k, v in {"Object": code, "Object Name": obj["name"], "Module": obj["module"],
                 "Mock Run": mock, **summary}.items():
        ws.append([k.replace("_", " ").title() if k.islower() else k, v])
        ws.cell(ws.max_row, 1).font = BOLD
    ws.column_dimensions["A"].width = 22

    lab = lambda f: labels.get(f, f)
    cols, fills = {}, []
    for c in comp.columns:
        if c.startswith("PRE_"):
            cols[c], f = f"PRE {lab(c[4:])}", FILL["pre"]
        elif c.startswith("POST_"):
            cols[c], f = f"POST {lab(c[5:])}", FILL["post"]
        elif c.startswith("MATCH_"):
            cols[c], f = f"MATCH? {lab(c[6:])}", FILL["match"]
        else:
            cols[c], f = lab(c), FILL["head"]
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
