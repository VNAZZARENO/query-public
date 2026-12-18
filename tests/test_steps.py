import pandas as pd
import pytest

from query.schema import parse_query
from query.steps import StepError, apply_step


@pytest.fixture
def pos():
    return pd.DataFrame({
        "fonds": ["FUND_A"] * 4, "isin": ["A", "B", "C", "D"], "asset_type": ["Equity", "Equity", "Bond", "Equity"],
        "poids": [3.0, 1.0, 2.0, None], "nom": ["Alpha", "Beta", "Gamma", "Delta"],
    })


def _steps(*steps):
    q = parse_query({"steps": [{"type": "source", "source": "x", "params": {}}, *steps]})
    return q.steps[1:]


def test_filter_ops(pos):
    eq, in_, gt, cont, nul, notnul = _steps(
        {"type": "filter", "where": [{"col": "asset_type", "op": "==", "value": "Equity"}]},
        {"type": "filter", "where": [{"col": "isin", "op": "in", "value": ["A", "C"]}]},
        {"type": "filter", "where": [{"col": "poids", "op": ">", "value": 1}]},
        {"type": "filter", "where": [{"col": "nom", "op": "contains", "value": "lph"}]},
        {"type": "filter", "where": [{"col": "poids", "op": "is_null"}]},
        {"type": "filter", "where": [{"col": "poids", "op": "not_null"}]},
    )
    assert apply_step(pos, eq)["isin"].tolist() == ["A", "B", "D"]
    assert apply_step(pos, in_)["isin"].tolist() == ["A", "C"]
    assert apply_step(pos, gt)["isin"].tolist() == ["A", "C"]
    assert apply_step(pos, cont)["isin"].tolist() == ["A"]
    assert apply_step(pos, nul)["isin"].tolist() == ["D"]
    assert apply_step(pos, notnul)["isin"].tolist() == ["A", "B", "C"]


def test_filter_contains_insensible_a_la_casse(pos):
    (s,) = _steps({"type": "filter", "where": [{"col": "nom", "op": "contains", "value": "ALPHA"}]})
    assert apply_step(pos, s)["isin"].tolist() == ["A"]


def test_filter_clauses_en_et(pos):
    (s,) = _steps({"type": "filter", "where": [{"col": "asset_type", "op": "==", "value": "Equity"},
                                                {"col": "poids", "op": ">=", "value": 3}]})
    assert apply_step(pos, s)["isin"].tolist() == ["A"]


def test_filter_valeur_numerique_en_texte_convertie(pos):
    (s,) = _steps({"type": "filter", "where": [{"col": "poids", "op": ">", "value": "1"}]})
    assert apply_step(pos, s)["isin"].tolist() == ["A", "C"]


def test_select_et_rename(pos):
    (s,) = _steps({"type": "select", "cols": ["isin", "poids"], "rename": {"poids": "w"}})
    out = apply_step(pos, s)
    assert out.columns.tolist() == ["isin", "w"]


def test_compute(pos):
    (s,) = _steps({"type": "compute", "as": "double", "expr": "poids * 2"})
    assert apply_step(pos, s)["double"].tolist()[:3] == [6.0, 2.0, 4.0]


def test_sort_nan_en_dernier(pos):
    (s,) = _steps({"type": "sort", "by": [{"col": "poids", "desc": True}]})
    assert apply_step(pos, s)["isin"].tolist() == ["A", "C", "B", "D"]


def test_limit(pos):
    (s,) = _steps({"type": "limit", "n": 2})
    assert len(apply_step(pos, s)) == 2


def test_group_par_colonne(pos):
    (s,) = _steps({"type": "group", "by": ["asset_type"],
                   "aggs": [{"col": "poids", "fn": "sum", "as": "poids_total"}, {"col": "isin", "fn": "count", "as": "n"}]})
    out = apply_step(pos, s).sort_values("asset_type").reset_index(drop=True)
    assert out.columns.tolist() == ["asset_type", "poids_total", "n"]
    assert out.loc[0].tolist() == ["Bond", 2.0, 1]
    assert out.loc[1].tolist() == ["Equity", 4.0, 3]


def test_group_global(pos):
    (s,) = _steps({"type": "group", "by": [], "aggs": [{"col": "poids", "fn": "sum", "as": "total"},
                                                       {"col": "poids", "fn": "min"}]})
    out = apply_step(pos, s)
    assert len(out) == 1 and out.columns.tolist() == ["total", "min_poids"]
    assert out.iloc[0].tolist() == [6.0, 1.0]


def test_join_inner_et_left(pos):
    esg = pd.DataFrame({"isin": ["A", "B", "Z"], "esg_score": [3.0, 4.0, 1.0], "fonds": ["FUND_A", "FUND_A", "FUND_A"]})
    (inner,) = _steps({"type": "join", "right": {"steps": [{"type": "source", "source": "x", "params": {}}]},
                       "on": [{"left": "isin", "right": "isin"}]})
    out = apply_step(pos, inner, right=esg)
    assert out["isin"].tolist() == ["A", "B"]
    assert "fonds_droite" in out.columns and "esg_score" in out.columns
    (left,) = _steps({"type": "join", "right": {"steps": [{"type": "source", "source": "x", "params": {}}]},
                      "on": [{"left": "isin", "right": "isin"}], "how": "left"})
    out = apply_step(pos, left, right=esg)
    assert len(out) == 4 and pd.isna(out.loc[out["isin"] == "C", "esg_score"]).all()


def test_colonne_absente_a_l_execution(pos):
    (s,) = _steps({"type": "sort", "by": [{"col": "zzz"}]})
    with pytest.raises(StepError, match="zzz"):
        apply_step(pos, s)


def test_jointure_externe_garde_les_deux_cotes():
    from query.schema import JoinStep
    left = pd.DataFrame({"isin": ["A", "B"], "poids": [1.0, 2.0]})
    right = pd.DataFrame({"code": ["B", "C"], "poids": [2.5, 3.0]})
    step = JoinStep.model_validate({"type": "join", "right": {"steps": [{"type": "source", "source": "x", "params": {}}]},
                                    "on": [{"left": "isin", "right": "code"}], "how": "outer"})
    out = apply_step(left, step, right=right).sort_values("isin").reset_index(drop=True)
    assert out.columns.tolist() == ["isin", "poids", "poids_droite"]
    assert out["isin"].tolist() == ["A", "B", "C"]                      # C n'existe qu'à droite : la clé est reprise
    assert out["poids"].isna().tolist() == [False, False, True] and out["poids_droite"].isna().tolist() == [True, False, False]


def test_part_du_total_par_groupe(pos):
    (s,) = _steps({"type": "window", "fn": "part", "col": "poids", "by": ["asset_type"], "as": "part"})
    out = apply_step(pos, s)
    assert len(out) == 4 and out.columns.tolist()[-1] == "part"
    assert out["part"].round(2).tolist()[:3] == [75.0, 25.0, 100.0] and pd.isna(out["part"].iloc[3])   # poids vide : part vide


def test_part_sur_tout_le_tableau_et_total_nul(pos):
    (s,) = _steps({"type": "window", "fn": "part", "col": "poids", "as": "part"})
    assert apply_step(pos, s)["part"].round(2).tolist()[:3] == [50.0, 16.67, 33.33]
    zero = pd.DataFrame({"g": ["a", "a"], "v": [0.0, 0.0]})
    (s,) = _steps({"type": "window", "fn": "part", "col": "v", "by": ["g"], "as": "part"})
    assert apply_step(zero, s)["part"].isna().all()


def test_rang_par_groupe_sans_ex_aequo(pos):
    (s,) = _steps({"type": "window", "fn": "rang", "col": "poids", "by": ["asset_type"], "as": "rang"})
    out = apply_step(pos, s)
    assert out["rang"].tolist()[:3] == [1, 2, 1] and pd.isna(out["rang"].iloc[3]) and str(out["rang"].dtype) == "Int64"
    (s,) = _steps({"type": "window", "fn": "rang", "col": "poids", "desc": False, "as": "rang"})
    assert apply_step(pos, s)["rang"].tolist()[:3] == [3, 1, 2]
    egal = pd.DataFrame({"v": [5.0, 5.0, 1.0]})
    (s,) = _steps({"type": "window", "fn": "rang", "col": "v", "as": "rang"})
    assert apply_step(egal, s)["rang"].tolist() == [1, 2, 3]                    # égalité départagée par l'ordre des lignes


def test_window_colonne_texte_refusee(pos):
    (s,) = _steps({"type": "window", "fn": "part", "col": "nom", "as": "part"})
    with pytest.raises(StepError, match="n'est pas numérique"):
        apply_step(pos, s)
