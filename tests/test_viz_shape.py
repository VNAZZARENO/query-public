"""Du tableau au graphique : fonctions pures, sans service ni base."""
import json

import numpy as np
import pandas as pd
import pytest

from query.viz import shape as sh, trend as tr
from query.viz.schema import parse_viz

DT = {"fonds": "str", "pays": "str", "poids": "float", "date": "date"}


def chart(d):
    return parse_viz({"data": {"query": {"name": "q"}}, "chart": d}).chart


@pytest.fixture
def df():
    d = pd.DataFrame({"fonds": ["FUND_A", "FUND_A", "FUND_B", "FUND_B", "FUND_C", None], "pays": ["FR", "DE", "FR", "IT", "FR", "FR"],
                      "poids": [10.0, 5.0, 7.0, None, 2.0, 1.0],
                      "date": ["2026-01-15", "2026-01-20", "2026-02-03", "2026-02-10", "2026-03-01", "2026-03-02"]})
    return d.astype({"fonds": "string", "pays": "string", "date": "string"})


def _json(p):
    json.dumps(p, allow_nan=False)      # tout le résultat doit être sérialisable, sans NaN
    return p


def test_barres_somme_triee_et_vide_reste_vide(df):
    p = _json(sh.shape(df, chart({"type": "bar", "x": "pays", "y": [{"col": "poids", "fn": "sum"}]}), DT))
    assert p["categories"] == ["FR", "DE", "IT"]
    assert p["series"][0]["values"] == [20.0, 5.0, None]          # IT : seule valeur vide, donc vide et non 0
    assert p["table"]["rows"][0] == ["FR", 20.0] and p["x"]["kind"] == "category"


def test_barres_top_n_et_autres_recalcule_sur_les_lignes(df):
    p = sh.shape(df, chart({"type": "bar", "x": "pays", "y": [{"col": "poids", "fn": "sum"}], "top": 1}), DT)
    assert p["categories"] == ["FR", "Autres"] and p["series"][0]["values"] == [20.0, 5.0]
    assert p["notes"] == ["2 catégories regroupées dans « Autres »"]
    p = sh.shape(df, chart({"type": "bar", "x": "pays", "y": [{"col": "poids", "fn": "mean"}], "top": 1, "others": False}), DT)
    assert p["categories"] == ["FR"] and p["series"][0]["values"] == [5.0]
    assert "hors du graphique" in p["notes"][0]


def test_barres_comptage_par_serie_en_pourcentage(df):
    p = _json(sh.shape(df, chart({"type": "bar", "x": "pays", "y": [{"fn": "count"}], "series": "fonds", "stack": "percent"}), DT))
    assert {s["name"] for s in p["series"]} == {"FUND_A", "FUND_B", "FUND_C", "(vide)"}
    fr = [s["values"][0] for s in p["series"] if s["values"][0] is not None]
    assert abs(sum(fr) - 100) < 1e-9 and p["series"][0]["raw"][0] is not None


def test_dates_regroupees_par_mois_et_plusieurs_mesures(df):
    p = _json(sh.shape(df, chart({"type": "bar", "x": "date", "bucket": "month",
                                  "y": [{"fn": "count"}, {"col": "poids", "fn": "sum"}]}), DT))
    assert p["categories"] == ["2026-01-01", "2026-02-01", "2026-03-01"] and p["x"] == {"col": "date", "kind": "date", "bucket": "month"}
    assert [s["name"] for s in p["series"]] == ["nombre de lignes", "somme de poids"]
    assert p["series"][0]["values"] == [2.0, 2.0, 2.0] and p["series"][1]["values"] == [15.0, 7.0, 3.0]


def test_semaine_commence_le_lundi():
    s = sh.bucket_dates(pd.Series(["2026-11-10", "2026-11-15", "x", None]), "week")
    assert list(s) == ["2026-11-09", "2026-11-09", None, None]


def test_courbe_base_100_et_tendance_lineaire(df):
    p = _json(sh.shape(df, chart({"type": "line", "x": "date", "bucket": "month", "y": [{"col": "poids", "fn": "sum"}],
                                  "base100": True, "trend": {"kind": "linear"}}), DT))
    assert p["series"][0]["values"][0] == 100.0 and p["series"][0]["raw"] == [15.0, 7.0, 3.0]
    assert p["series"][1]["role"] == "trend" and p["series"][1]["of"] == "somme de poids"
    assert p["stats"][0]["n"] == 3 and p["stats"][0]["per"] == "jour" and p["stats"][0]["slope"] < 0


def test_courbe_moyenne_mobile_et_series(df):
    p = sh.shape(df, chart({"type": "line", "x": "date", "y": [{"col": "poids", "fn": "sum"}],
                            "trend": {"kind": "moving_average", "window": 2}}), DT)
    assert p["series"][1]["values"][:2] == [None, 7.5]
    p = sh.shape(df, chart({"type": "line", "x": "date", "bucket": "month", "y": [{"col": "poids", "fn": "sum"}], "series": "fonds"}), DT)
    assert p["series"][0] == {"name": "FUND_A", "role": "measure", "values": [15.0, None, None]}


def test_circulaire_parts_et_refus_des_negatifs(df):
    p = _json(sh.shape(df, chart({"type": "pie", "x": "fonds", "y": {"col": "poids", "fn": "sum"}, "top": 2}), DT))
    assert p["categories"] == ["FUND_A", "FUND_B", "Autres"] and abs(sum(p["series"][0]["shares"]) - 100) < 1e-9
    with pytest.raises(sh.VizError, match="négative"):
        sh.shape(df.assign(poids=[-5.0, 1, 1, 1, 1, 1]), chart({"type": "pie", "x": "fonds", "y": {"col": "poids"}}), DT)


def test_nuage_tendance_series_et_echelle_log():
    rng = np.random.default_rng(0)
    x = rng.uniform(1, 100, 300)
    sc = pd.DataFrame({"x": x, "y": 2 * x + 5 + rng.normal(0, 1, 300), "g": np.where(x > 50, "A", "B"),
                       "nom": [f"t{i}" for i in range(300)]})
    dt = {"x": "float", "y": "float", "g": "str", "nom": "str"}
    p = _json(sh.shape(sc, chart({"type": "scatter", "x": "x", "y": "y", "series": "g", "label": "nom", "trend": {"kind": "linear"}}), dt))
    st = p["stats"][0]
    assert abs(st["slope"] - 2) < 0.01 and st["r2"] > 0.99 and st["n"] == 300
    assert [s["role"] for s in p["series"]] == ["measure", "measure", "trend"] and len(p["series"][-1]["points"]) == 2
    assert p["series"][0]["points"][0][3].startswith("t")
    p = sh.shape(sc, chart({"type": "scatter", "x": "x", "y": "y", "log_x": True, "trend": {"kind": "linear"}}), dt)
    assert len(p["series"][-1]["points"]) == 40 and p["stats"][0]["x"] == "log10"
    with pytest.raises(sh.VizError, match="n'est pas numérique"):
        sh.shape(sc, chart({"type": "scatter", "x": "nom", "y": "y"}), dt)


def test_nuage_plafonne_les_points_traces_pas_la_tendance():
    big = pd.DataFrame({"x": np.arange(12000.0), "y": np.arange(12000.0)})
    p = sh.shape(big, chart({"type": "scatter", "x": "x", "y": "y", "trend": {"kind": "linear"}}), {"x": "float", "y": "float"})
    assert len(p["series"][0]["points"]) == sh.MAX_POINTS and p["n_points"] == 12000 and p["stats"][0]["n"] == 12000
    assert "5000 points tracés sur 12000" in p["notes"][0]


def test_histogramme_classes_series_et_statistiques():
    rng = np.random.default_rng(1)
    d = pd.DataFrame({"x": rng.uniform(0, 10, 300), "g": ["A"] * 200 + ["B"] * 100})
    dt = {"x": "float", "g": "str"}
    p = _json(sh.shape(d, chart({"type": "histogram", "x": "x", "bins": 10, "series": "g", "percent": True}), dt))
    assert len(p["edges"]) == 11 and [s["name"] for s in p["series"]] == ["A", "B"]
    assert abs(sum(p["series"][0]["values"]) - 100) < 1e-9 and [s["n"] for s in p["stats"]] == [200, 100]
    p = sh.shape(d, chart({"type": "histogram", "x": "x"}), dt)
    assert 5 <= len(p["edges"]) - 1 <= 40 and sum(p["series"][0]["values"]) == 300
    p = sh.shape(pd.DataFrame({"x": [3.0, 3.0, None]}), chart({"type": "histogram", "x": "x"}), {"x": "float"})
    assert p["edges"] == [2.5, 3.5] and p["series"][0]["values"] == [2.0] and p["notes"] == ["1 ligne sans valeur dans « x » : non comptée"]


def test_tendance_refuse_trop_peu_de_points():
    assert tr.linear_fit([1, 1, 1], [1, 2, 3]) is None and tr.linear_fit([1, 2], [1, 2]) is None
    assert tr.linear_fit([0, 1, 2], [5, 5, 5])["r2"] == 0.0
    assert tr.moving_average([1.0, None, 3.0, 5.0], 2) == [None, None, None, 4.0]


@pytest.mark.parametrize("bad", [
    {"type": "bar", "x": "a", "y": [{"col": "b"}, {"col": "c"}], "series": "s"},       # série + plusieurs mesures
    {"type": "bar", "x": "a", "y": [{"fn": "sum"}]},                                    # somme sans colonne
    {"type": "scatter", "x": "a", "y": "b", "trend": {"kind": "moving_average"}},
    {"type": "camembert", "x": "a", "y": {"col": "b"}},
])
def test_schema_refuse(bad):
    with pytest.raises(ValueError):
        chart(bad)


def test_abscisse_entiere_et_booleenne():
    d = pd.DataFrame({"annee": [2024, 2025, 2025], "ok": [True, False, True], "v": [1.0, 2.0, 3.0]})
    dt = {"annee": "int", "ok": "bool", "v": "float"}
    p = _json(sh.shape(d, chart({"type": "bar", "x": "annee", "y": [{"col": "v", "fn": "sum"}], "sort": "x"}), dt))
    assert p["categories"] == [2024, 2025] and p["x"]["kind"] == "number" and p["series"][0]["values"] == [1.0, 5.0]
    p = sh.shape(d, chart({"type": "bar", "x": "ok", "y": [{"fn": "count"}]}), dt)
    assert p["categories"] == ["oui", "non"] and p["series"][0]["values"] == [2.0, 1.0]


def test_courbe_dans_l_ordre_de_la_requete():
    d = pd.DataFrame({"maturite": ["3M", "1Y", "10Y"] * 2, "pays": ["DE"] * 3 + ["US"] * 3, "taux": [2.7, 3.0, 3.2, 4.3, 4.7, 5.0]})
    dt, c = {"maturite": "str", "pays": "str", "taux": "float"}, {"type": "line", "x": "maturite", "y": [{"col": "taux", "fn": "mean"}], "series": "pays"}
    assert sh.shape(d, chart(c), dt)["categories"] == ["10Y", "1Y", "3M"]
    p = _json(sh.shape(d, chart({**c, "order": "data"}), dt))
    assert p["categories"] == ["3M", "1Y", "10Y"]
    assert {s["name"]: s["values"] for s in p["series"]} == {"DE": [2.7, 3.0, 3.2], "US": [4.3, 4.7, 5.0]}


def test_ordre_de_la_requete_sans_effet_sur_dates_et_nombres():
    d = pd.DataFrame({"jour": ["2026-02-01", "2026-01-01"], "an": [2, 1], "v": [1.0, 2.0]})
    dt = {"jour": "date", "an": "int", "v": "float"}
    for x, attendu in (("jour", ["2026-01-01", "2026-02-01"]), ("an", [1, 2])):
        assert sh.shape(d, chart({"type": "line", "x": x, "y": [{"col": "v"}], "order": "data"}), dt)["categories"] == attendu
