"""Graphiques sauvegardés : création, mise à jour, requêtes figées par identifiant et nom, seed par nom."""
import json

import pandas as pd
import pytest

from query import catalog, engine, saved
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query.viz import data, store


def _src(id_, df, cols):
    return Source(id_, id_, "Svc", "", (Param("fonds", "str", False, ""),), cols,
                  lambda p, d: (df.copy(), Provenance(id_, "Svc (:1)", "http://x", d, "2026-10-31", "now", len(df))))


@pytest.fixture(autouse=True)
def requetes(monkeypatch):
    perf = pd.DataFrame({"fonds": ["FUND_A", "FUND_B", "FUND_C"], "perf": [5.0, 18.0, 15.0], "date": ["2026-10-31"] * 3})
    coll = pd.DataFrame({"fonds": ["FUND_A", "FUND_B", "XXX"], "collecte": [-0.3, -1.1, 9.0], "date": ["2026-11-01"] * 3})
    lignes = pd.DataFrame({"fonds": ["FUND_A", "FUND_A", "FUND_B"], "isin": ["A", "B", "A"], "poids": [3.0, 2.0, 4.0]})
    monkeypatch.setitem(catalog.SOURCES, "perf", _src("perf", perf, (Column("fonds", "str"), Column("perf", "float"), Column("date", "date"))))
    monkeypatch.setitem(catalog.SOURCES, "coll", _src("coll", coll, (Column("fonds", "str"), Column("collecte", "float"), Column("date", "date"))))
    monkeypatch.setitem(catalog.SOURCES, "lignes", _src("lignes", lignes, (Column("fonds", "str"), Column("isin", "str"), Column("poids", "float"))))
    data.DATA_CACHE.clear()
    engine.SOURCE_CACHE.clear()          # les sources factices portent le même nom d'un fichier de test à l'autre
    return {n: saved.create_saved(n, "", [], {"steps": [{"type": "source", "source": n, "params": {}}]})["id"] for n in ("perf", "coll", "lignes")}


def test_graphiques_sauvegardes_et_seed(requetes, tmp_path):
    viz = {"data": {"query": {"name": "perf"}}, "chart": {"type": "bar", "x": "fonds", "y": [{"col": "perf", "fn": "sum"}]}}
    c = store.create_chart("Perf par fonds", "desc", viz, "Gestion")
    assert c["viz"]["data"]["query"] == {"id": requetes["perf"], "name": "perf"} and c["type"] == "bar" and c["groupe"] == "Gestion"
    assert [x["name"] for x in store.list_charts(requetes["perf"])] == ["Perf par fonds"] and store.list_charts(requetes["coll"]) == []
    with pytest.raises(ValueError, match="existe déjà"):
        store.create_chart("Perf par fonds", "", viz)
    with pytest.raises(ValueError, match="n'existe plus"):
        store.create_chart("x", "", {**viz, "data": {"query": {"name": "disparue"}}})
    with pytest.raises(ValueError, match="graphique requis"):
        store.create_chart("y", "", {"data": viz["data"]})
    u = store.update_chart(c["id"], name="Perf", viz={**viz, "chart": {**viz["chart"], "horizontal": True}})
    assert u["name"] == "Perf" and u["viz"]["chart"]["horizontal"] is True and u["viz"]["name"] == "Perf"
    p = tmp_path / "seed_charts.json"
    p.write_text(json.dumps([{"name": "Perf", "groupe": "Commercial", "description": "d", "viz": viz}]), encoding="utf-8")
    assert store.seed(p) == 1 and store.seed(p) == 1 and len(store.list_charts()) == 1 and store.get_chart(c["id"])["groupe"] == "Gestion"   # groupe du seed : création seulement
    assert store.delete_chart(c["id"]) is True and store.get_chart(c["id"]) is None


def test_ordre_par_defaut_absent_de_la_definition(requetes):
    """Sinon la révision de toutes les courbes enregistrées avant ce réglage changerait, et Trame les dirait modifiées."""
    viz = {"data": {"query": {"name": "perf"}}, "chart": {"type": "line", "x": "fonds", "y": [{"col": "perf", "fn": "sum"}]}}
    c = store.create_chart("Courbe", "", viz)
    assert "order" not in c["viz"]["chart"]
    d = store.update_chart(c["id"], viz={**viz, "chart": {**viz["chart"], "order": "data"}})
    assert d["viz"]["chart"]["order"] == "data" and d["revision"] != c["revision"]


def test_lecture_des_graphiques_ne_bloque_pas_une_ecriture(requetes, monkeypatch):
    """La liste lit toutes ses lignes avant de calculer les révisions (qui ouvrent une autre connexion) : une
    écriture concurrente (premier dossier créé par une autre requête) passe au lieu de finir en « database is locked »."""
    import sqlite3
    viz = {"data": {"query": {"name": "perf"}}, "chart": {"type": "bar", "x": "fonds", "y": [{"col": "perf", "fn": "sum"}]}}
    c1 = store.create_chart("A", "", viz)
    store.create_chart("B", "", viz)
    vrai = store.chart_revision
    ecrits = []

    def revision_avec_ecriture(v):
        w = sqlite3.connect(saved._PATH, timeout=0.2)
        try:
            w.execute("UPDATE saved_charts SET description = 'x' WHERE id = ?", (c1["id"],))
            w.commit()
            ecrits.append(True)
        finally:
            w.close()
        return vrai(v)

    monkeypatch.setattr(store, "chart_revision", revision_avec_ecriture)
    assert [x["name"] for x in store.list_charts()] == ["A", "B"]
    assert store.get_chart(c1["id"])["name"] == "A"
    assert len(ecrits) == 3
