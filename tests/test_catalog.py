import pandas as pd
import pytest

from query import catalog
from query.catalog import Column, Param, Source
from query.provenance import Provenance, SourceError, resolve_date
from query.schema import parse_query


@pytest.fixture(autouse=True)
def fausse_source(monkeypatch):
    def fetch(params, as_of):
        df = pd.DataFrame({"fonds": ["X"], "isin": ["A"], "poids": [1.0], "date": ["2026-10-31"]})
        return df, Provenance("test", "Test", "http://t", as_of, "2026-10-31", "now", 1)
    src = Source(id="test", label="Test", service="Test", desc="fixture",
                 params=(Param("fonds", "str", True, "code du fonds", values="fonds"),
                         Param("seuil", "float", False, "seuil", default=0.0)),
                 columns=(Column("fonds", "str", ""), Column("isin", "str", ""),
                          Column("poids", "float", "poids en %"), Column("date", "date", "")),
                 fetch=fetch)
    monkeypatch.setitem(catalog.SOURCES, "test", src)


def _q(steps):
    return parse_query({"steps": [{"type": "source", "source": "test", "params": {"fonds": "X"}}, *steps]})


def test_colonnes_apres_chaque_bloc():
    q = _q([{"type": "select", "cols": ["isin", "poids"], "rename": {"poids": "w"}},
            {"type": "compute", "as": "w2", "expr": "w*2"},
            {"type": "group", "by": ["isin"], "aggs": [{"col": "w2", "fn": "sum"}, {"col": "w2", "fn": "count", "as": "n"}]}])
    cols = catalog.columns_after(q)
    assert [c.name for c in cols[0]] == ["fonds", "isin", "poids", "date"]
    assert [c.name for c in cols[1]] == ["isin", "w"]
    assert [(c.name, c.dtype) for c in cols[2]][-1] == ("w2", "float")
    assert [(c.name, c.dtype) for c in cols[3]] == [("isin", "str"), ("sum_w2", "float"), ("n", "int")]


def test_jointure_suffixe_les_collisions():
    q = _q([{"type": "join", "right": {"steps": [{"type": "source", "source": "test", "params": {"fonds": "X"}}]},
             "on": [{"left": "isin", "right": "isin"}]}])
    names = [c.name for c in catalog.columns_after(q)[-1]]
    assert names == ["fonds", "isin", "poids", "date", "fonds_droite", "poids_droite", "date_droite"]


def test_validation_ok():
    assert catalog.validate_query(_q([{"type": "filter", "where": [{"col": "poids", "op": ">", "value": 2}]}])) == []


def test_validation_source_inconnue():
    q = parse_query({"steps": [{"type": "source", "source": "nimporte", "params": {}}]})
    assert catalog.validate_query(q) == ["bloc 1 : source inconnue « nimporte »"]


def test_validation_parametre_manquant_et_inconnu():
    q = parse_query({"steps": [{"type": "source", "source": "test", "params": {"zzz": 1}}]})
    errs = catalog.validate_query(q)
    assert "bloc 1 : paramètre « fonds » requis" in errs
    assert "bloc 1 : paramètre inconnu « zzz »" in errs


def test_validation_colonne_inconnue_et_op_incompatible():
    q = _q([{"type": "filter", "where": [{"col": "nope", "op": "==", "value": 1},
                                         {"col": "poids", "op": "contains", "value": "a"}]}])
    errs = catalog.validate_query(q)
    assert "bloc 2 : colonne inconnue « nope »" in errs
    assert "bloc 2 : « contains » ne s'applique pas à une colonne float (poids)" in errs


def test_validation_tri_et_regroupement():
    errs = catalog.validate_query(_q([{"type": "sort", "by": [{"col": "x"}]},
                                      {"type": "group", "by": ["fonds"], "aggs": [{"col": "isin", "fn": "sum"}]}]))
    assert "bloc 2 : colonne inconnue « x »" in errs
    assert "bloc 3 : « sum » ne s'applique pas à une colonne str (isin)" in errs


def test_validation_jointure_cles_inconnues():
    q = _q([{"type": "join", "right": {"steps": [{"type": "source", "source": "test", "params": {"fonds": "X"}}]},
             "on": [{"left": "isin", "right": "zz"}]}])
    assert catalog.validate_query(q) == ["bloc 2 : clé de jointure droite inconnue « zz »"]


def test_catalog_dict_expose_sources_et_grammaire():
    d = catalog.catalog_dict()
    ids = [s["id"] for s in d["sources"]]
    assert "test" in ids
    assert "ops" in d and "agg_fns" in d and "step_types" in d


def test_resolve_date():
    assert resolve_date(None, ["2026-10-30", "2026-10-31"]) == ("2026-10-31", None)
    assert resolve_date("2026-10-31", ["2026-10-30", "2026-10-31"]) == ("2026-10-31", None)
    served, warn = resolve_date("2026-11-01", ["2026-10-30", "2026-10-31"])
    assert served == "2026-10-31" and "demandé 2026-11-01, servi 2026-10-31" in warn
    assert resolve_date("2026-01-01", ["2026-10-30"]) == (None, "aucune date disponible au 2026-01-01 ou avant")
    assert resolve_date("2026-10-31", []) == (None, "aucune date disponible au 2026-10-31 ou avant")


def test_source_error_message():
    e = SourceError("PortfolioService (:5002)", "http://localhost:5002/api/funds", 503, "connexion refusée")
    assert str(e) == "PortfolioService (:5002) (http://localhost:5002/api/funds) : connexion refusée"


def test_bloc_part_et_rang_colonnes_et_validation():
    q = _q([{"type": "window", "fn": "rang", "col": "poids", "by": ["fonds"], "as": "rang"},
            {"type": "filter", "where": [{"col": "rang", "op": "<=", "value": 10}]},
            {"type": "window", "fn": "part", "col": "poids", "as": "part"}])
    assert catalog.validate_query(q) == []
    last = catalog.columns_after(q)[-1]
    assert [(c.name, c.dtype) for c in last][-2:] == [("rang", "int"), ("part", "float")]
    bad = _q([{"type": "window", "fn": "part", "col": "isin", "by": ["zz"], "as": "p"}])
    assert catalog.validate_query(bad) == ["bloc 2 : « part » ne s'applique pas à une colonne str (isin)", "bloc 2 : colonne inconnue « zz »"]


@pytest.mark.parametrize("expr,msg", [
    ("poids * 0,5", "écrivez les décimales avec un point"),
    ("racine(poids)", "fonction inconnue « racine »"),
    ("round(poids)", "round attend 2 argument(s)"),
    ("poids +", "attendu"),
])
def test_validation_verifie_la_syntaxe_des_expressions(expr, msg):
    errs = catalog.validate_query(_q([{"type": "compute", "as": "c", "expr": expr}]))
    assert len(errs) == 1 and "bloc 2 : expression invalide" in errs[0] and msg in errs[0], errs
