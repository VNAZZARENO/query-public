"""Liens avec Trame : révisions stables (le seed ne les change pas), révisions groupées, résultat complet d'un job."""
import json
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from config import settings
from query import catalog, engine, saved
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query.viz import data, store
from query_api import app


def _src(id_, df, cols):
    return Source(id_, id_, "Svc", "", (Param("fonds", "str", False, ""),), cols,
                  lambda p, d: (df.copy(), Provenance(id_, "Svc (:1)", "http://x", d, "2026-11-30", "now", len(df))))


@pytest.fixture(autouse=True)
def base(monkeypatch):                     # base temporaire : fixture donnees_temporaires de conftest
    lignes = pd.DataFrame({"fonds": ["FUND_A"] * 12, "isin": [f"I{i:02d}" for i in range(12)], "poids": [float(i) for i in range(12)]})
    monkeypatch.setitem(catalog.SOURCES, "lignes", _src("lignes", lignes, (Column("fonds", "str"), Column("isin", "str"), Column("poids", "float"))))
    data.DATA_CACHE.clear()
    engine.SOURCE_CACHE.clear()
    yield


def _q(name, limite=None):
    steps = [{"type": "source", "source": "lignes", "params": {}}]
    if limite:
        steps.append({"type": "limit", "n": limite})
    return {"name": name, "as_of": "latest", "steps": steps}


def test_revision_ignore_le_nom_et_le_seed(tmp_path):
    s = saved.create_saved("Top", "", [], _q("Top"))
    r0 = s["revision"]
    assert len(r0) == 64 and saved.list_saved()[0]["revision"] == r0
    time.sleep(1.1)                       # updated_at à la seconde : le seed le change, pas la révision
    p = tmp_path / "seed.json"
    p.write_text(json.dumps([{"name": "Top", "description": "autre", "query": _q("Top")}]))
    saved.seed(p)
    apres = saved.get_saved(s["id"])
    assert apres["updated_at"] != s["updated_at"] and apres["revision"] == r0
    assert saved.update_saved(s["id"], name="Top renommé")["revision"] == r0           # renommer ne change pas le calcul
    assert saved.update_saved(s["id"], query=_q("Top", 5))["revision"] != r0          # changer un bloc, si


def test_revision_d_un_graphique_suit_ses_requetes():
    q = saved.create_saved("Top", "", [], _q("Top"))
    c = store.create_chart("Poids", "", {"data": {"query": {"id": q["id"]}},
                                         "chart": {"type": "bar", "x": "isin", "y": [{"col": "poids", "fn": "sum"}]}})
    r0 = c["revision"]
    assert store.list_charts()[0]["revision"] == r0
    saved.update_saved(q["id"], query=_q("Top", 5))
    assert store.get_chart(c["id"])["revision"] != r0                                  # la requête a changé


def test_revisions_groupees_et_resultat_complet(monkeypatch):
    monkeypatch.setattr(settings, "preview_rows", 3)
    with TestClient(app) as c:
        q = saved.create_saved("Top", "", [], _q("Top"))
        r = c.post("/api/revisions", json={"requetes": [q["id"], "inconnue"], "graphiques": []}).json()
        assert r["requetes"][q["id"]]["revision"] == q["revision"] and r["requetes"]["inconnue"] is None
        assert c.post("/api/revisions", json={"requetes": "x"}).status_code == 400
        job = c.post("/api/run", json=q["query"]).json()["job_id"]
        for _ in range(100):
            j = c.get(f"/api/jobs/{job}").json()
            if j["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        assert j["status"] == "done" and len(j["rows"]) == 3                      # le job n'en rend que l'aperçu
        d = c.get(f"/api/jobs/{job}/data").json()
        assert d["n_rows"] == 12 and len(d["rows"]) == 12 and not d["truncated"]
        assert [x["name"] for x in d["columns"]] == ["fonds", "isin", "poids"] and d["provenance"][0]["served_date"] == "2026-11-30"
        d = c.get(f"/api/jobs/{job}/data?limit=5").json()
        assert len(d["rows"]) == 5 and d["truncated"]
        assert c.get("/api/jobs/zzz/data").status_code == 404
