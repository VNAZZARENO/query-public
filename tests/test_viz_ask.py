"""Assistant de la page Graphiques : composition d'un graphique par le moteur choisi (IA locale ou Claude)."""
import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from query import ask, catalog, engine, saved
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query.viz import ask as viz_ask, data
from query_api import app


@pytest.fixture(autouse=True)
def requetes(monkeypatch):
    df = pd.DataFrame({"fonds": ["FUND_A", "FUND_B"], "pays": ["FR", "DE"], "poids": [5.0, 18.0]})
    monkeypatch.setitem(catalog.SOURCES, "poids_pays", Source(
        "poids_pays", "Poids par pays", "Svc", "", (Param("fonds", "str", False, ""),),
        (Column("fonds", "str"), Column("pays", "str"), Column("poids", "float")),
        lambda p, d: (df.copy(), Provenance("poids_pays", "Svc (:1)", "http://x", d, "2026-10-31", "now", 2))))
    data.DATA_CACHE.clear()
    engine.SOURCE_CACHE.clear()
    saved.create_saved("Poids par pays", "Poids de chaque fonds par pays", [], {"steps": [{"type": "source", "source": "poids_pays", "params": {}}]},
                       groupe="Gestion")


def _bar(**chart):
    return json.dumps({"name": "Poids par pays", "data": {"query": {"name": "Poids par pays"}},
                       "chart": {"type": "bar", "x": "pays", "y": [{"col": "poids", "fn": "sum"}], **chart}})


def test_prompt_liste_les_requetes_et_leurs_colonnes():
    p = viz_ask.system_prompt()
    assert "« Poids par pays » [Gestion] : Poids de chaque fonds par pays" in p
    assert "fonds (str), pays (str), poids (float)" in p
    assert all(t in p for t in ('"bar"', '"line"', '"pie"', '"scatter"', '"histogram"'))
    assert "Question :" in p            # exemples tirés de seed_charts.json


def test_compose_valide_et_fige_l_identifiant_de_la_requete():
    out = viz_ask.compose_viz("poids par pays en barres", None, llm=lambda m: "Voici :\n" + _bar(series="fonds"))
    assert out["attempts"] == 1 and out["viz"]["chart"]["type"] == "bar"
    q = out["viz"]["data"]["query"]
    assert q["id"] and q["name"] == "Poids par pays"
    assert out["summary"] == "barres : somme de poids par pays, séries fonds, depuis « Poids par pays »"


def test_compose_corrige_une_colonne_inconnue_puis_echoue_apres_deux_refus():
    seen = []
    def llm(msgs):
        seen.append(msgs)
        return _bar(x="secteur") if len(seen) == 1 else _bar()
    out = viz_ask.compose_viz("q", None, llm=llm)
    assert out["attempts"] == 2 and "colonne inconnue « secteur »" in seen[1][-1]["content"]
    with pytest.raises(ask.AskError, match="deux essais"):
        viz_ask.compose_viz("q", None, llm=lambda m: json.dumps({"data": {"query": {"name": "Inexistante"}}, "chart": None}))


def test_compose_transmet_le_graphique_courant():
    seen = []
    cur = json.loads(_bar())
    viz_ask.compose_viz("en camembert", cur, llm=lambda m: seen.append(m) or _bar(stack="stacked"))
    assert "Graphique actuel" in seen[0][1]["content"] and '"x": "pays"' in seen[0][1]["content"]


def test_resumes():
    viz = lambda chart: viz_ask.parse_viz({"data": {"query": {"name": "Q"}, "steps": [{"type": "compute", "as": "p", "expr": "poids * 100"}]}, "chart": chart})
    assert viz_ask.summarize(viz({"type": "pie", "x": "pays", "y": {"col": "poids", "fn": "sum"}})) == \
        "circulaire : somme de poids par pays, depuis « Q », 1 bloc de préparation"
    assert viz_ask.summarize(viz({"type": "line", "x": "date", "y": [{"col": "base_100", "fn": "mean", "label": "base 100"}], "series": "fonds", "base100": True})) == \
        "courbe : base 100 par date, séries fonds, base 100, depuis « Q », 1 bloc de préparation"
    assert viz_ask.summarize(viz(None)).startswith("données de « Q »")


def test_route_viz(faux_claude, monkeypatch):
    monkeypatch.setattr(ask, "call_llm", lambda msgs: _bar())
    with TestClient(app) as c:
        assert c.post("/api/ask/viz", json={"question": ""}).status_code == 400
        assert c.post("/api/ask/viz", json={"question": "q", "moteur": "gpt"}).status_code == 400
        r = c.post("/api/ask/viz", json={"question": "poids par pays"})
        assert r.status_code == 200 and r.json()["moteur"] == "locale" and not faux_claude.appels
        faux_claude.repond(_bar(horizontal=True))
        r = c.post("/api/ask/viz", json={"question": "poids par pays", "moteur": "claude", "current_viz": json.loads(_bar())})
        assert r.status_code == 200 and r.json()["moteur"] == "claude" and r.json()["viz"]["chart"]["horizontal"] is True
        assert "Graphique actuel" in faux_claude.appels[0]["stdin"]
        # le graphique composé passe tel quel l'exécution de la page
        assert c.post("/api/viz/run", json=r.json()["viz"]).status_code == 202
        faux_claude.repond("pas de json")
        assert c.post("/api/ask/viz", json={"question": "q", "moteur": "claude"}).status_code == 502
