"""Exportação das vagas para Excel (.xlsx formatado com openpyxl) e CSV."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

VERDE = "0A5C36"
BORDO = "9E1B22"
DOURADO = "C59B27"
CINZA_LINHA = "E2E8F0"

EXPORT_COLUMNS = {
    "titulo": ("Título", 46),
    "empresa": ("Empresa", 28),
    "distrito": ("Distrito / RA", 16),
    "concelho": ("Concelho", 20),
    "freguesia": ("Freguesia", 22),
    "regime": ("Regime", 13),
    "contratos": ("Tipo de Contrato", 26),
    "salario_min": ("Salário Mín. (€)", 14),
    "salario_max": ("Salário Máx. (€)", 14),
    "setor": ("Setor", 24),
    "data_publicacao": ("Publicação", 13),
    "portais": ("Portal(is)", 24),
    "url": ("Link do Anúncio", 18),
}


def to_export_frame(df: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c in EXPORT_COLUMNS if c in df.columns]
    out = df[cols].copy()
    if "data_publicacao" in out:
        out["data_publicacao"] = pd.to_datetime(out["data_publicacao"], errors="coerce").dt.date
    return out.rename(columns={k: v[0] for k, v in EXPORT_COLUMNS.items()})


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    # utf-8-sig + ';' => abre corretamente no Excel em PT-PT
    return to_export_frame(df).to_csv(index=False, sep=";", encoding="utf-8-sig").encode("utf-8-sig")


def to_excel_bytes(df: pd.DataFrame, filtros: dict[str, str] | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Vagas"
    data = to_export_frame(df)
    keys = [c for c in EXPORT_COLUMNS if c in df.columns]
    n_cols = len(keys)
    last_col = get_column_letter(max(n_cols, 1))

    # Cabeçalho institucional
    ws.merge_cells(f"A1:{last_col}1")
    ws["A1"] = "EmpregoRadar Portugal — Relatório de Vagas"
    ws["A1"].font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    ws["A1"].fill = PatternFill("solid", fgColor=VERDE)
    ws["A1"].alignment = Alignment(vertical="center", indent=1)
    ws.row_dimensions[1].height = 30
    ws.merge_cells(f"A2:{last_col}2")
    ws["A2"] = (f"Gerado em {datetime.now():%d/%m/%Y %H:%M} · {len(data)} vagas"
                + (" · " + " · ".join(f"{k}: {v}" for k, v in (filtros or {}).items() if v) if filtros else ""))
    ws["A2"].font = Font(size=9, italic=True, color="475569")
    ws["A2"].border = Border(bottom=Side(style="medium", color=DOURADO))

    header_row = 4
    thin = Side(style="thin", color=CINZA_LINHA)
    for ci, name in enumerate(data.columns, start=1):
        cell = ws.cell(row=header_row, column=ci, value=name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=VERDE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(bottom=Side(style="medium", color=BORDO))
        ws.column_dimensions[get_column_letter(ci)].width = EXPORT_COLUMNS[keys[ci - 1]][1]
    ws.row_dimensions[header_row].height = 28

    for ri, row in enumerate(data.itertuples(index=False), start=header_row + 1):
        for ci, (key, value) in enumerate(zip(keys, row), start=1):
            if pd.isna(value) if not isinstance(value, (list, dict)) else False:
                value = None
            cell = ws.cell(row=ri, column=ci, value=value)
            cell.border = Border(bottom=thin)
            cell.alignment = Alignment(vertical="top", wrap_text=key in ("titulo", "contratos"))
            if key in ("salario_min", "salario_max") and value is not None:
                cell.number_format = '#,##0 "€"'
            elif key == "data_publicacao" and value is not None:
                cell.number_format = "DD/MM/YYYY"
            elif key == "url" and value:
                cell.hyperlink = value
                cell.value = "Abrir anúncio ↗"
                cell.font = Font(color="0563C1", underline="single")
            elif key == "titulo":
                cell.font = Font(bold=True, color="0F172A")

    last_row = header_row + max(len(data), 1)
    if len(data):
        table = Table(displayName="Vagas", ref=f"A{header_row}:{last_col}{last_row}")
        table.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True)
        ws.add_table(table)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)

    # Folha de resumo por portal e distrito
    ws2 = wb.create_sheet("Resumo")
    ws2["A1"] = "Resumo"
    ws2["A1"].font = Font(size=14, bold=True, color=VERDE)
    r = 3
    for col, label in (("portais", "Vagas por portal"), ("distrito", "Vagas por distrito"), ("setor", "Vagas por setor")):
        if col not in df:
            continue
        ws2.cell(row=r, column=1, value=label).font = Font(bold=True, color=BORDO)
        r += 1
        serie = df[col].fillna("").replace("", "Não identificado")
        if col == "portais":
            serie = serie.str.split(", ").explode()
        for name, count in serie.value_counts().items():
            ws2.cell(row=r, column=1, value=name)
            ws2.cell(row=r, column=2, value=int(count))
            r += 1
        r += 1
    ws2.column_dimensions["A"].width = 36
    ws2.column_dimensions["B"].width = 10

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
