"""Exports du résultat complet : CSV Excel-friendly, XLSX avec feuille Provenance, parquet."""
from __future__ import annotations

import io
import json

import pandas as pd

from .engine import Result

_ISO_DATE = r"\d{4}-\d{2}-\d{2}"


def _excel_dates(df: pd.DataFrame) -> pd.DataFrame:
    """Colonnes de dates AAAA-MM-JJ (texte dans le moteur) converties en vraies dates, pour qu'Excel les trie, les filtre
    et calcule dessus. Une colonne n'est convertie que si toutes ses valeurs non vides sont des dates valides."""
    out = df.copy()
    for col in out.columns:
        s = out[col]
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        vals = s.dropna()
        if vals.empty or not vals.astype(str).str.fullmatch(_ISO_DATE).all():
            continue
        conv = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
        if conv.notna().sum() == len(vals):
            out[col] = conv
    return out


def write_sheet(xw: pd.ExcelWriter, name: str, df: pd.DataFrame) -> None:
    """Une feuille de données : dates AAAA-MM-JJ écrites en vraies dates Excel, affichées JJ/MM/AAAA."""
    df = _excel_dates(df)
    df.to_excel(xw, sheet_name=name, index=False)
    ws = xw.sheets[name]
    for i, col in enumerate(df.columns, start=1):
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 12
            for (cell,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                cell.number_format = "DD/MM/YYYY"


def to_csv(result: Result) -> bytes:
    return result.df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")


def to_xlsx(result: Result, query: dict) -> bytes:
    buf = io.BytesIO()
    prov_rows = [{"Source": p.source, "Périmètre": p.scope, "Arrêté": p.arrete, "Service": p.service, "URL": p.url, "Date demandée": p.requested_date,
                  "Date servie": p.served_date, "Heure d'appel": p.fetched_at, "Lignes": p.rows,
                  "Cache": "oui" if p.from_cache else "non", "Avertissements": " ; ".join(p.warnings)}
                 for p in result.provenance]
    perimetre = query.get("fonds") or ""
    prov_rows.append({"Source": "requête", "Périmètre": ", ".join(perimetre) if isinstance(perimetre, list) else perimetre, "Arrêté": "",
                      "Service": "", "URL": json.dumps(query, ensure_ascii=False),
                      "Date demandée": query.get("as_of"), "Date servie": "", "Heure d'appel": "", "Lignes": len(result.df),
                      "Cache": "", "Avertissements": " ; ".join(result.warnings)})
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        write_sheet(xw, "Résultat", result.df)
        pd.DataFrame(prov_rows).to_excel(xw, sheet_name="Provenance", index=False)
    return buf.getvalue()


def to_parquet(result: Result) -> bytes:
    buf = io.BytesIO()
    result.df.to_parquet(buf, index=False)
    return buf.getvalue()
