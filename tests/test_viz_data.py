"""Jeu de données d'un graphique : requêtes sauvegardées exécutées, jointes, préparées. Sources factices."""
import pandas as pd
import pytest

from query import catalog, engine, saved
from query.catalog import Column, Param, Source
from query.provenance import Provenance
from query.viz import data, run as viz_run
from query.viz.schema import VizData, parse_viz
from query.viz.shape import VizError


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


def _data(d):
    return VizData.model_validate(d)


def test_colonnes_d_une_jointure_sans_execution(requetes):
    c = data.columns(_data({"query": {"id": requetes["perf"]}, "joins": [{"query": {"name": "coll"}, "on": [{"left": "fonds", "right": "fonds"}]}]}))
    assert c.errors == [] and [(x.name, x.dtype) for x in c.final] == [("fonds", "str"), ("perf", "float"), ("date", "date"), ("collecte", "float"), ("date_droite", "date")]
    assert [x.name for x in c.base] == ["fonds", "perf", "date"] and [x.name for x in c.joins[0]["right"]] == ["fonds", "collecte", "date"]


def test_erreurs_de_cles_et_de_preparation(requetes):
    c = data.columns(_data({"query": {"name": "perf"}, "joins": [{"query": {"name": "coll"}, "on": [{"left": "perf", "right": "fonds"}, {"left": "zz", "right": "yy"}]}],
                            "steps": [{"type": "compute", "as": "r", "expr": "perf / nope"}]}))
    assert "jointure 1 : « perf » (float) et « fonds » (str) ne sont pas du même type" in c.errors
    assert "jointure 1 : clé inconnue « zz »" in c.errors and "jointure 1 : clé inconnue dans « coll » : « yy »" in c.errors
    assert "préparation 1 : colonne inconnue « nope »" in c.errors
    assert data.columns(_data({"query": {"name": "disparue"}})).errors == ["la requête « disparue » n'existe plus"]


def test_requete_retrouvee_par_nom_si_l_identifiant_a_change(requetes):
    assert data.resolve_ref(_data({"query": {"id": "ancien", "name": "perf"}}).query)["id"] == requetes["perf"]


def test_jointure_gauche_externe_et_preparation(requetes):
    d = {"query": {"name": "perf"}, "joins": [{"query": {"name": "coll"}, "on": [{"left": "fonds", "right": "fonds"}], "how": "left"}],
         "steps": [{"type": "filter", "where": [{"col": "collecte", "op": "not_null"}]}, {"type": "compute", "as": "ratio", "expr": "collecte / perf"}]}
    ds = data.load(_data(d))
    assert list(ds.df.columns) == ["fonds", "perf", "date", "collecte", "date_droite", "ratio"] and list(ds.df["fonds"]) == ["FUND_A", "FUND_B"]
    assert [c.name for c in ds.columns] == list(ds.df.columns) and ds.queries[1] == {"id": requetes["coll"], "name": "coll", "n_rows": 3}
    assert [g["query"] for g in ds.provenance] == ["perf", "coll"] and ds.provenance[0]["items"][0]["source"] == "perf"
    outer = data.load(_data({**d, "joins": [{**d["joins"][0], "how": "outer"}], "steps": []}))
    assert sorted(outer.df["fonds"]) == ["FUND_A", "FUND_B", "FUND_C", "XXX"]      # la clé de gauche reprend celle de droite


def test_deuxieme_jointure_suffixe_et_cle_repetee_signalee(requetes):
    ds = data.load(_data({"query": {"name": "perf"}, "joins": [
        {"query": {"name": "coll"}, "on": [{"left": "fonds", "right": "fonds"}]},
        {"query": {"name": "coll"}, "on": [{"left": "fonds", "right": "fonds"}]}]}))
    assert list(ds.df.columns) == ["fonds", "perf", "date", "collecte", "date_droite", "collecte_droite2", "date_droite2"]
    ds = data.load(_data({"query": {"name": "lignes"}, "joins": [{"query": {"name": "lignes"}, "on": [{"left": "fonds", "right": "fonds"}]}]}))
    assert len(ds.df) == 5 and "se répète des deux côtés" in ds.warnings[0]
    ds = data.load(_data({"query": {"name": "perf"}, "joins": [{"query": {"name": "lignes"}, "on": [{"left": "perf", "right": "poids"}]}]}))
    assert len(ds.df) == 0 and ds.warnings == ["jointure 1 : aucune ligne commune avec « lignes » sur perf"]


def test_le_tableau_est_memorise_et_relu_sans_cache(requetes, monkeypatch):
    d = _data({"query": {"name": "perf"}})
    assert data.load(d).from_cache is False and data.load(d).from_cache is True
    assert data.load(d, no_cache=True).from_cache is False
    saved.update_saved(requetes["perf"], description="modifiée")          # requête modifiée : le tableau est relu
    import time; time.sleep(1.1)
    saved.update_saved(requetes["perf"], description="encore")
    assert data.load(d).from_cache is False


def test_controle_du_graphique(requetes):
    cols = data.columns(_data({"query": {"name": "perf"}})).final
    bad = parse_viz({"data": {"query": {"name": "perf"}}, "chart": {"type": "bar", "x": "fonds", "bucket": "month",
                     "y": [{"col": "fonds", "fn": "sum"}, {"col": "zz", "fn": "count"}]}}).chart
    assert data.check_chart(bad, cols) == ["mesure « somme de fonds » : « fonds » n'est pas numérique (str)",
                                           "mesure « nombre de zz » : colonne inconnue « zz »",
                                           "regroupement des dates : « fonds » n'est pas une date (str)"]
    ok = parse_viz({"data": {"query": {"name": "perf"}}, "chart": {"type": "scatter", "x": "perf", "y": "perf", "label": "fonds"}}).chart
    assert data.check_chart(ok, cols) == []


def test_execution_complete_et_graphique_propose(requetes):
    r = viz_run.run(parse_viz({"data": {"query": {"name": "perf"}}, "chart": {"type": "bar", "x": "fonds", "y": [{"col": "perf", "fn": "sum"}]}}))
    assert r["chart"]["categories"] == ["FUND_B", "FUND_C", "FUND_A"] and r["n_rows"] == 3 and r["suggested"] is None
    assert {"name": "date", "dtype": "date"} in r["columns"] and r["rows"][0] == ["FUND_A", 5.0, "2026-10-31"]
    r = viz_run.run(parse_viz({"data": {"query": {"name": "perf"}}}))          # sans graphique : proposé au vu des données
    assert r["suggested"]["type"] == "bar" and r["suggested"]["x"] == "fonds" and r["chart"]["type"] == "bar"
    with pytest.raises(VizError, match="colonne inconnue « zz »"):
        viz_run.run(parse_viz({"data": {"query": {"name": "perf"}}, "chart": {"type": "histogram", "x": "zz"}}))


def test_suggestion_selon_les_donnees():
    cols = [Column("arrete", "date"), Column("fonds", "str"), Column("encours", "float")]
    serie = pd.DataFrame({"arrete": ["2026-01-31", "2026-02-28", "2026-03-31"] * 2, "fonds": ["A"] * 3 + ["B"] * 3, "encours": range(6)})
    assert data.suggest(serie, cols) == {"type": "line", "x": "arrete", "y": [{"col": "encours", "fn": "sum"}], "series": "fonds"}
    photo = serie.assign(arrete="2026-03-31")                                   # une seule date : pas une courbe
    assert data.suggest(photo, cols)["type"] == "bar"
    nums = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})
    assert data.suggest(nums, [Column("a", "float"), Column("b", "float")]) == {"type": "scatter", "x": "a", "y": "b"}
