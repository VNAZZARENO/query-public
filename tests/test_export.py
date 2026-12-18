import io

import openpyxl
import pandas as pd
import pyarrow.parquet as pq

from query import export
from query.engine import Result
from query.provenance import Provenance


def _result():
    df = pd.DataFrame({"fonds": ["FUND_A"], "poids": [12.5], "date": ["2026-10-31"]})
    return Result(df, [Provenance("positions", "PortfolioService (:5002)", "http://x", "2026-10-31", "2026-10-31",
                                  "2026-11-05T10:00:00", 1, warnings=["w"])], ["positions : w"])


def test_csv_point_virgule_et_bom():
    b = export.to_csv(_result())
    assert b.startswith(b"\xef\xbb\xbf")
    assert b.decode("utf-8-sig").splitlines()[0] == "fonds;poids;date"


def test_xlsx_deux_feuilles():
    wb = openpyxl.load_workbook(io.BytesIO(export.to_xlsx(_result(), {"name": "t", "steps": []})))
    assert wb.sheetnames == ["Résultat", "Provenance"]
    prov = wb["Provenance"]
    cells = [c.value for row in prov.iter_rows() for c in row if c.value]
    assert "PortfolioService (:5002)" in cells and any("steps" in str(c) for c in cells)


def test_xlsx_dates_en_vraies_dates():
    df = pd.DataFrame({"date": pd.array(["2026-10-30", None, "2026-10-31"], dtype="string"),
                       "code": ["2026-10-30", "pas une date", "x"], "vl": [1.0, 2.0, 3.0],
                       "faux": ["2026-02-30", "2026-03-01", None]})
    ws = openpyxl.load_workbook(io.BytesIO(export.to_xlsx(Result(df, [], []), {"name": "t", "steps": []})))["Résultat"]
    a2, a4 = ws["A2"], ws["A4"]
    assert a2.is_date and a2.value.date().isoformat() == "2026-10-30" and a2.number_format == "DD/MM/YYYY"
    assert ws["A3"].value is None and a4.is_date
    assert ws["B2"].value == "2026-10-30" and not ws["B2"].is_date      # colonne mixte : laissée en texte
    assert ws["D2"].value == "2026-02-30"                                 # date invalide : colonne laissée en texte


def test_parquet():
    t = pq.read_table(io.BytesIO(export.to_parquet(_result())))
    assert t.column_names == ["fonds", "poids", "date"]


def test_xlsx_provenance_porte_le_perimetre():
    df = pd.DataFrame({"fonds": ["FUND_A", "FUND_B"], "poids": [1.0, 2.0]})
    provs = [Provenance("positions", "Svc", f"http://x/{f}", None, "2026-10-31", "now", 1, scope=f) for f in ("FUND_A", "FUND_B")]
    wb = openpyxl.load_workbook(io.BytesIO(export.to_xlsx(Result(df, provs, []), {"name": "t", "fonds": ["FUND_A", "FUND_B"], "steps": []})))
    rows = [[c.value for c in r] for r in wb["Provenance"].iter_rows()]
    assert rows[0][:2] == ["Source", "Périmètre"]
    assert [r[1] for r in rows[1:]] == ["FUND_A", "FUND_B", "FUND_A, FUND_B"]
