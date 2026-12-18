import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from query import catalog
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query_api import app


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    df = pd.DataFrame({"fonds": ["FUND_A", "FUND_A"], "poids": [2.0, None]})
    monkeypatch.setitem(catalog.SOURCES, "fake", Source(
        "fake", "Fake", "Svc", "", (Param("fonds", "str", True, "", values="fonds"),),
        (Column("fonds", "str"), Column("poids", "float")),
        lambda p, d: (df, Provenance("fake", "Svc (:1)", "http://x", d, "2026-10-31", "now", 2))))


def _wait(c, job_id):
    for _ in range(50):
        r = c.get(f"/api/jobs/{job_id}").json()
        if r["status"] in ("done", "partial", "error"):
            return r
        time.sleep(0.05)
    raise AssertionError("job trop long")


def test_catalog_et_grammaire():
    with TestClient(app) as c:
        d = c.get("/api/catalog").json()
    assert any(s["id"] == "fake" for s in d["sources"]) and "==" in d["ops"]


def test_validate_renvoie_colonnes_et_erreurs():
    body = {"steps": [{"type": "source", "source": "fake", "params": {"fonds": "FUND_A"}},
                      {"type": "sort", "by": [{"col": "zz"}]}]}
    with TestClient(app) as c:
        d = c.post("/api/validate", json=body).json()
    assert d["ok"] is False and d["errors"] == ["bloc 2 : colonne inconnue « zz »"]
    assert [c_["name"] for c_ in d["columns_after"][0]] == ["fonds", "poids"]


def test_validate_schema_invalide_400():
    with TestClient(app) as c:
        r = c.post("/api/validate", json={"steps": []})
    assert r.status_code == 400 and "steps" in r.json()["detail"]


def test_run_puis_job():
    body = {"name": "t", "as_of": "2026-10-31", "steps": [{"type": "source", "source": "fake", "params": {"fonds": "FUND_A"}}]}
    with TestClient(app) as c:
        r = c.post("/api/run", json=body)
        assert r.status_code == 202
        j = _wait(c, r.json()["job_id"])
    assert j["status"] == "done" and j["n_rows"] == 2
    assert j["columns"] == [{"name": "fonds", "dtype": "str"}, {"name": "poids", "dtype": "float"}]
    assert j["rows"] == [["FUND_A", 2.0], ["FUND_A", None]]
    assert j["provenance"][0]["service"] == "Svc (:1)"
    assert j["rows_after"] == [2] and j["branch_rows"] == {}


def test_run_requete_invalide_400():
    with TestClient(app) as c:
        r = c.post("/api/run", json={"steps": [{"type": "source", "source": "fake", "params": {}}]})
    assert r.status_code == 400 and "bloc 1" in r.json()["detail"]


def test_job_inconnu_404():
    with TestClient(app) as c:
        assert c.get("/api/jobs/nope").status_code == 404


def test_values_fonds(services):
    services.add("/api/funds", {"funds": {"FUND_A": {}, "FUND_C": {}}}, host="localhost:5002")
    services.add("/api/funds", [{"code": "FUND_A", "active": True}, {"code": "FUND_H", "active": False}], host="localhost:5009")
    with TestClient(app) as c:
        r = c.get("/api/values/fonds")
    assert r.json() == ["FUND_A", "FUND_C"]


def test_values_service_down_renvoie_503(services):
    with TestClient(app) as c:
        r = c.get("/api/values/fonds")
    assert r.status_code == 503 and "PortfolioService" in r.json()["detail"]


def test_saved_seedees_au_demarrage(tmp_path, monkeypatch):
    from config import settings
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    with TestClient(app) as c:
        names = [s["name"] for s in c.get("/api/saved").json()]
    assert len(names) == 17 and "Poids du top 10" in names and "Inventaire de tous les fonds" in names


def test_export_csv_rejoue_la_requete():
    body = {"name": "Export é", "as_of": "2026-10-31", "steps": [{"type": "source", "source": "fake", "params": {"fonds": "FUND_A"}}]}
    with TestClient(app) as c:
        r = c.post("/api/export?format=csv", json=body)
    assert r.status_code == 200 and r.headers["content-disposition"] == 'attachment; filename="Export_e.csv"'
    assert r.content.decode("utf-8-sig").splitlines()[0] == "fonds;poids"


def test_export_format_inconnu_400():
    body = {"steps": [{"type": "source", "source": "fake", "params": {"fonds": "FUND_A"}}]}
    with TestClient(app) as c:
        assert c.post("/api/export?format=pdf", json=body).status_code == 400


def test_distinct_valeurs_avant_le_bloc(monkeypatch):
    df = pd.DataFrame({"pays": ["FR", "UK", "FR", None, "", "NL", "FR", "UK"], "poids": [1.0] * 8})
    monkeypatch.setitem(catalog.SOURCES, "fake_pays", Source(
        "fake_pays", "Fake pays", "Svc", "", (), (Column("pays", "str"), Column("poids", "float")),
        lambda p, d: (df, Provenance("fake_pays", "Svc (:1)", "http://x", d, "2026-10-31", "now", len(df)))))
    body = {"steps": [{"type": "source", "source": "fake_pays", "params": {}},
                      {"type": "filter", "where": [{"col": "pays", "op": "==", "value": "France"}]}]}
    with TestClient(app) as c:
        d = c.post("/api/distinct?step=1&col=pays", json=body).json()
        trunc = c.post("/api/distinct?step=1&col=pays&limit=2", json=body).json()
        inconnue = c.post("/api/distinct?step=1&col=zz", json=body)
        hors = c.post("/api/distinct?step=5&col=pays", json=body)
    # le filtre lui-même (pays == France, 0 ligne) n'est pas appliqué : on voit ce qui arrive au bloc
    assert d["values"] == [{"value": "FR", "n": 3}, {"value": "UK", "n": 2}, {"value": "NL", "n": 1}]
    assert d["n_rows"] == 8 and d["n_distinct"] == 3 and d["truncated"] is False
    assert trunc["truncated"] is True and len(trunc["values"]) == 2
    assert inconnue.status_code == 400 and hors.status_code == 400


def test_distinct_apres_un_filtre_precedent(monkeypatch):
    df = pd.DataFrame({"pays": ["FR", "UK", "NL"], "secteur": ["A", "B", "A"]})
    monkeypatch.setitem(catalog.SOURCES, "fake_secteur", Source(
        "fake_secteur", "Fake pays", "Svc", "", (), (Column("pays", "str"), Column("secteur", "str")),
        lambda p, d: (df, Provenance("fake_secteur", "Svc (:1)", "http://x", d, "2026-10-31", "now", len(df)))))
    body = {"steps": [{"type": "source", "source": "fake_secteur", "params": {}},
                      {"type": "filter", "where": [{"col": "secteur", "op": "==", "value": "A"}]},
                      {"type": "filter", "where": [{"col": "pays", "op": "==", "value": ""}]}]}
    with TestClient(app) as c:
        d = c.post("/api/distinct?step=2&col=pays", json=body).json()
    assert [v["value"] for v in d["values"]] == ["FR", "NL"]


def test_validate_rend_les_dates_relatives_resolues():
    body = {"as_of": "2026-06-30", "steps": [{"type": "source", "source": "vl", "params": {"start": "fin_annee_precedente"}}]}
    with TestClient(app) as c:
        d = c.post("/api/validate", json=body).json()
    assert d["ok"] is True and d["dates"] == {"fin_annee_precedente": "2025-12-31"}


def test_run_sur_un_perimetre_de_fonds(monkeypatch):
    def fetch(p, d):
        df = pd.DataFrame({"fonds": [p["fonds"]], "poids": [1.0]})
        return df, Provenance("multi", "Svc (:1)", "http://x", None, "2026-10-31", "now", 1)
    monkeypatch.setitem(catalog.SOURCES, "multi", Source(
        "multi", "Multi", "Svc", "", (Param("fonds", "str", True, "", dimension="fonds", all_values=lambda: ["FUND_A", "FUND_B", "FUND_C"]),),
        (Column("fonds", "str"), Column("poids", "float")), fetch))
    body = {"name": "t", "fonds": "tous", "steps": [{"type": "source", "source": "multi", "params": {}}]}
    with TestClient(app) as c:
        cat = c.get("/api/catalog").json()
        j = _wait(c, c.post("/api/run", json=body).json()["job_id"])
    assert next(s for s in cat["sources"] if s["id"] == "multi")["params"][0]["dimension"] == "fonds"
    assert j["status"] == "done" and [r[0] for r in j["rows"]] == ["FUND_A", "FUND_B", "FUND_C"]
    assert [p["scope"] for p in j["provenance"]] == ["FUND_A", "FUND_B", "FUND_C"]
