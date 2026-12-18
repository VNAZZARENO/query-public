import pytest

from query.schema import Query, parse_query


def _q(steps, **kw):
    return {"name": "t", "as_of": "2026-10-31", "steps": steps, **kw}


def test_requete_minimale():
    q = parse_query(_q([{"type": "source", "source": "positions", "params": {"fonds": "FUND_A"}}]))
    assert isinstance(q, Query)
    assert q.steps[0].type == "source"
    assert q.as_of == "2026-10-31"


def test_as_of_latest_par_defaut():
    q = parse_query({"steps": [{"type": "source", "source": "vl", "params": {}}]})
    assert q.as_of == "latest"
    assert q.name == "Sans nom"


def test_as_of_mal_forme_refuse():
    with pytest.raises(ValueError, match="Date d'arrêté"):
        parse_query(_q([{"type": "source", "source": "vl", "params": {}}], as_of="31/10/2026"))


def test_premier_bloc_doit_etre_une_source():
    with pytest.raises(ValueError, match="premier bloc"):
        parse_query(_q([{"type": "limit", "n": 5}]))


def test_source_apres_le_premier_bloc_refusee():
    with pytest.raises(ValueError, match="bloc 2"):
        parse_query(_q([{"type": "source", "source": "vl", "params": {}},
                        {"type": "source", "source": "vl", "params": {}}]))


def test_tous_les_blocs():
    q = parse_query(_q([
        {"type": "source", "source": "positions", "params": {"fonds": "FUND_A"}},
        {"type": "filter", "where": [{"col": "asset_type", "op": "==", "value": "Equity"}]},
        {"type": "select", "cols": ["isin", "poids"], "rename": {"poids": "w"}},
        {"type": "compute", "as": "w2", "expr": "w * 2"},
        {"type": "sort", "by": [{"col": "w2", "desc": True}]},
        {"type": "limit", "n": 10},
        {"type": "group", "by": [], "aggs": [{"col": "w2", "fn": "sum", "as": "total"}]},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "vl", "params": {"fonds": "FUND_A"}}]},
         "on": [{"left": "fonds", "right": "fonds"}], "how": "left"},
    ]))
    assert [s.type for s in q.steps] == ["source", "filter", "select", "compute", "sort", "limit", "group", "join"]
    assert q.steps[3].as_ == "w2"
    assert q.steps[6].aggs[0].as_ == "total"


def test_op_inconnu_refuse():
    with pytest.raises(ValueError, match="op"):
        parse_query(_q([{"type": "source", "source": "vl", "params": {}},
                        {"type": "filter", "where": [{"col": "vl", "op": "like", "value": 1}]}]))


def test_limit_zero_refuse():
    with pytest.raises(ValueError):
        parse_query(_q([{"type": "source", "source": "vl", "params": {}}, {"type": "limit", "n": 0}]))


def test_profondeur_de_jointure_limitee():
    def nest(depth):
        inner = {"steps": [{"type": "source", "source": "vl", "params": {}}]}
        for _ in range(depth):
            inner = {"steps": [{"type": "source", "source": "vl", "params": {}},
                               {"type": "join", "right": inner, "on": [{"left": "fonds", "right": "fonds"}]}]}
        return inner
    parse_query(_q(nest(3)["steps"]))
    with pytest.raises(ValueError, match="profondeur"):
        parse_query(_q(nest(4)["steps"]))


def test_dump_rend_les_alias_json():
    q = parse_query(_q([{"type": "source", "source": "vl", "params": {}},
                        {"type": "compute", "as": "x", "expr": "vl*2"}]))
    d = q.model_dump(by_alias=True)
    assert d["steps"][1]["as"] == "x"
