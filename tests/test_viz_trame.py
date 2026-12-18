"""Graphiques pour Trame (Q2, 10/12/2026) : requêtes en ligne (définition figée), surcharges de date et de fonds,
sortie prête à convertir (unités, valeurs brutes, classes d'histogramme) et route GET /api/jobs/{id}/chart."""
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from query import catalog, engine, saved
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query.viz import data, run as viz_run, sortie
from query.viz.schema import parse_viz
from query_api import app

APPELS: list = []


@pytest.fixture(autouse=True)
def sources(monkeypatch):
    APPELS.clear()
    lignes = pd.DataFrame({"fonds": ["FUND_A", "FUND_A", "FUND_B", "FUND_B", "FUND_A"], "pays": ["FR", "DE", "FR", "IT", "ES"],
                           "date": ["2026-10-30", "2026-11-30", "2026-10-30", "2026-11-30", "2026-11-30"],
                           "poids": [10.0, 5.0, 8.0, 4.0, 1.0], "montant_eur": [100.0, 50.0, 80.0, 40.0, 10.0],
                           "score": [1.0, 2.0, 3.0, 4.0, 5.0]})

    def fetch(params, as_of):
        APPELS.append((dict(params), as_of))
        df = lignes.copy()
        f = params.get("fonds")
        if f and f != "tous":
            df = df[df["fonds"].isin(f if isinstance(f, list) else [f])]
        return df, Provenance("lignes", "Svc (:1)", "http://x", as_of, "2026-11-30", "now", len(df))
    monkeypatch.setitem(catalog.SOURCES, "lignes", Source(
        "lignes", "Lignes", "Svc", "", (Param("fonds", "str", False, "", dimension="fonds", all_native=True),),
        (Column("fonds", "str"), Column("pays", "str"), Column("date", "date"), Column("poids", "float", "poids en % de l'actif net"),
         Column("montant_eur", "float"), Column("score", "float")), fetch))
    data.DATA_CACHE.clear()
    engine.SOURCE_CACHE.clear()


def _q(name="Lignes", limite=None):
    steps = [{"type": "source", "source": "lignes", "params": {}}]
    if limite:
        steps.append({"type": "limit", "n": limite})
    return {"name": name, "as_of": "latest", "steps": steps}


def _viz(qid, chart):
    return parse_viz({"name": "G", "data": {"query": {"id": qid, "name": "Lignes"}}, "chart": chart})


def _wait(c, job_id):
    for _ in range(100):
        r = c.get(f"/api/jobs/{job_id}").json()
        if r["status"] not in ("queued", "running"):
            return r
        time.sleep(0.05)
    raise AssertionError("job trop long")


def test_requete_en_ligne_remplace_la_sauvegardee_et_surcharges():
    q = saved.create_saved("Lignes", "", [], _q())
    viz = _viz(q["id"], {"type": "bar", "x": "pays", "y": [{"col": "poids", "fn": "sum"}]})
    saved.update_saved(q["id"], query=_q(limite=1))                  # Query a changé depuis l'import
    assert len(viz_run.run(viz)["chart"]["categories"]) == 1
    figee = viz_run.run(viz, inline={q["id"]: _q()})                 # la copie figée, elle, n'a pas de limite
    assert sorted(figee["export"]["categories"]) == ["DE", "ES", "FR", "IT"]
    par_nom = viz_run.run(parse_viz({"name": "G", "data": {"query": {"name": "Lignes"}}, "chart": viz.chart.model_dump()}),
                          inline={"Lignes": _q()})
    assert len(par_nom["export"]["categories"]) == 4
    APPELS.clear()
    r = viz_run.run(viz, inline={q["id"]: _q()}, overrides={"as_of": "2026-11-30", "fonds": ["FUND_A"]})
    assert APPELS == [({"fonds": "FUND_A"}, "2026-11-30")]            # date et fonds remplacés dans chaque requête
    assert r["export"]["categories"] == ["FR", "DE", "ES"] and r["export"]["series"][0]["values"] == [10.0, 5.0, 1.0]
    APPELS.clear()
    viz_run.run(viz, inline={q["id"]: _q()}, overrides={"as_of": "2026-11-30", "fonds": ["FUND_B"]})
    assert APPELS and APPELS[0][0] == {"fonds": "FUND_B"}            # autre surcharge : pas le tableau mémorisé du FUND_A


def test_sortie_barres_courbes_camembert():
    q = saved.create_saved("Lignes", "", [], _q())
    e = viz_run.run(_viz(q["id"], {"type": "bar", "x": "date", "y": [{"col": "poids", "fn": "sum"}], "series": "fonds",
                                   "stack": "percent", "bucket": "month"}))["export"]
    assert e["format"] == 1 and e["type"] == "bar" and e["options"]["stack"] == "percent" and e["x"]["kind"] == "date"
    assert e["categories"] == ["2026-10-01", "2026-11-01"]
    FUND_A = next(s for s in e["series"] if s["name"] == "FUND_A")
    assert FUND_A["unit"] == "percent" and FUND_A["raw_unit"] == "percent-points" and FUND_A["raw"] == [10.0, 6.0]
    assert round(FUND_A["values"][0], 4) == round(10 / 18 * 100, 4)
    e = viz_run.run(_viz(q["id"], {"type": "line", "x": "date", "y": [{"col": "montant_eur", "fn": "sum"}], "base100": True,
                                   "trend": {"kind": "moving_average", "window": 2}}))["export"]
    m, t = e["series"]
    assert m["unit"] == "index" and m["raw_unit"] == "eur" and m["raw"] == [180.0, 100.0] and m["values"] == [100.0, 100 / 180 * 100]
    assert t["role"] == "trend" and t["of"] == m["name"] and e["options"]["base100"] is True
    e = viz_run.run(_viz(q["id"], {"type": "bar", "x": "pays", "y": [{"fn": "count"}, {"col": "poids", "fn": "sum"}]}))["export"]
    assert [s["unit"] for s in e["series"]] == ["count", "percent-points"]
    e = viz_run.run(_viz(q["id"], {"type": "pie", "x": "pays", "y": {"col": "poids", "fn": "sum"}, "top": 2}))["export"]
    assert e["categories"] == ["FR", "DE", "Autres"] and e["unit"] == "percent-points" and e["options"]["donut"] is True
    assert e["series"][0]["values"] == [18.0, 5.0, 5.0] and e["series"][0]["shares_unit"] == "percent"


def test_sortie_nuage_et_histogramme():
    q = saved.create_saved("Lignes", "", [], _q())
    e = viz_run.run(_viz(q["id"], {"type": "scatter", "x": "score", "y": "poids", "label": "pays", "log_x": True,
                                   "trend": {"kind": "linear"}}))["export"]
    assert e["options"]["log_x"] is True and e["options"]["size"] is None and e["x"]["unit"] == "number" and e["unit"] == "percent-points"
    assert e["series"][0]["points"][0] == {"x": 1.0, "y": 10.0, "label": "FR"} and e["series"][1]["role"] == "trend"
    e = viz_run.run(_viz(q["id"], {"type": "histogram", "x": "poids", "bins": 3, "percent": True}))["export"]
    assert e["x"]["kind"] == "bins" and e["categories"] == ["[1,0 ; 4,0[", "[4,0 ; 7,0[", "[7,0 ; 10,0]"]
    assert e["unit"] == "percent" and e["series"][0]["raw"] == [1.0, 2.0, 2.0] and e["series"][0]["raw_unit"] == "count"
    assert sortie.bin_labels([-1.5, 0.0, 1.5])[0]["label"] == "[−1,5 ; 0,0["


def test_routes_run_et_chart():
    with TestClient(app) as c:
        q = saved.create_saved("Lignes", "", [], _q())
        viz = {"name": "G", "data": {"query": {"id": q["id"], "name": "Lignes"}}, "chart": {"type": "bar", "x": "pays", "y": [{"col": "poids", "fn": "sum"}]}}
        r = c.post("/api/viz/run", json={**viz, "inline": {q["id"]: _q()}, "overrides": {"as_of": "2026-11-30", "fonds": ["FUND_B"]}})
        assert r.status_code == 202
        j = _wait(c, r.json()["job_id"])
        assert j["status"] == "done" and j["as_of"] == "2026-11-30"
        d = c.get(f"/api/jobs/{j['job_id']}/chart").json()
        assert d["chart"]["categories"] == ["FR", "IT"] and d["provenance"][0]["items"][0]["served_date"] == "2026-11-30"
        assert d["chart"]["y"] == {"label": "somme de poids", "unit": "percent-points"}
        job = _wait(c, c.post("/api/run", json=q["query"]).json()["job_id"])
        assert c.get(f"/api/jobs/{job['job_id']}/chart").status_code == 404          # une requête n'est pas un graphique
        assert c.get("/api/jobs/zzz/chart").status_code == 404
        assert c.post("/api/viz/run", json={**viz, "overrides": {"periode": "x"}}).status_code == 400
        assert c.post("/api/viz/run", json={**viz, "overrides": {"as_of": "n'importe quoi"}}).status_code == 400
        assert c.post("/api/viz/run", json={**viz, "inline": {q["id"]: {"steps": []}}}).status_code == 400
        assert c.post("/api/viz/run", json={**viz, "inline": []}).status_code == 400
