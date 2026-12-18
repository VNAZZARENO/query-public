"""API /api/viz : colonnes, exécution en job, graphiques sauvegardés, export."""
import io
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from query import catalog, engine, saved
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query.viz import data
from query_api import app

VIZ = {"name": "Perf", "data": {"query": {"name": "perf"}}, "chart": {"type": "bar", "x": "fonds", "y": [{"col": "perf", "fn": "sum"}]}}


@pytest.fixture(autouse=True)
def requete(monkeypatch):
    df = pd.DataFrame({"fonds": ["FUND_A", "FUND_B"], "perf": [5.0, 18.0]})
    monkeypatch.setitem(catalog.SOURCES, "perf", Source(
        "perf", "Perf", "Svc", "", (Param("fonds", "str", False, ""),), (Column("fonds", "str"), Column("perf", "float")),
        lambda p, d: (df.copy(), Provenance("perf", "Svc (:1)", "http://x", d, "2026-10-31", "now", 2))))
    data.DATA_CACHE.clear()
    engine.SOURCE_CACHE.clear()          # les sources factices portent le même nom d'un fichier de test à l'autre


def _wait(c, job_id):
    for _ in range(100):
        r = c.get(f"/api/jobs/{job_id}").json()
        if r["status"] in ("done", "partial", "error"):
            return r
        time.sleep(0.05)
    raise AssertionError("job trop long")


def test_colonnes_execution_sauvegarde_export():
    with TestClient(app) as c:
        saved.create_saved("perf", "", [], {"steps": [{"type": "source", "source": "perf", "params": {}}]})
        d = c.post("/api/viz/columns", json=VIZ["data"]).json()
        assert d["ok"] and [x["name"] for x in d["columns"]] == ["fonds", "perf"] and d["joins"] == []
        r = c.post("/api/viz/run", json=VIZ)
        assert r.status_code == 202
        j = _wait(c, r.json()["job_id"])
        assert j["status"] == "done" and j["kind"] == "viz" and j["chart"]["categories"] == ["FUND_B", "FUND_A"]
        assert j["provenance"][0]["query"] == "perf" and j["queries"][0]["n_rows"] == 2 and j["name"] == "Perf"
        s = c.post("/api/viz/saved", json={"name": "Perf", "groupe": "Gestion", "description": "", "viz": VIZ})
        assert s.status_code == 201
        id_ = s.json()["id"]
        assert "Perf" in [x["name"] for x in c.get("/api/viz/saved").json()]      # avec les graphiques de référence réappliqués au démarrage
        assert c.put(f"/api/viz/saved/{id_}", json={"name": "Perf 2"}).json()["name"] == "Perf 2"
        assert c.get(f"/api/viz/saved?query={s.json()['viz']['data']['query']['id']}").json()[0]["id"] == id_
        x = c.post("/api/viz/export?format=xlsx", json=VIZ)
        assert x.status_code == 200 and "Perf.xlsx" in x.headers["content-disposition"]
        assert pd.ExcelFile(io.BytesIO(x.content)).sheet_names == ["Graphique", "Données", "Provenance"]
        assert c.post("/api/viz/export?format=csv", json=VIZ).text.splitlines()[1] == "FUND_B;18,0"
        assert c.delete(f"/api/viz/saved/{id_}").status_code == 204 and c.get(f"/api/viz/saved/{id_}").status_code == 404


def test_erreurs_lisibles():
    with TestClient(app) as c:
        assert c.post("/api/viz/run", json={"data": {"query": {}}}).status_code == 400
        j = _wait(c, c.post("/api/viz/run", json={**VIZ, "data": {"query": {"name": "disparue"}}}).json()["job_id"])
        assert j["status"] == "error" and j["error"] == "la requête « disparue » n'existe plus"
        d = c.post("/api/viz/columns", json={"query": {"name": "disparue"}}).json()
        assert d["ok"] is False and d["columns"] == []
        assert c.get("/api/viz/grammar").json()["chart_types"] == ["bar", "line", "pie", "scatter", "histogram"]
