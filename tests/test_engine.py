import pandas as pd
import pytest

from query import catalog, engine
from query.catalog import Column, Param, Source
from query.provenance import Provenance, SourceError
from query.schema import parse_query


def _src(id_, df, warn=None, fail=False):
    def fetch(params, as_of):
        if fail:
            raise SourceError("Svc (:1)", "http://x", 503, "connexion refusée")
        return df.copy(), Provenance(id_, "Svc (:1)", "http://x", as_of, "2026-10-31", "now", len(df),
                                     warnings=[warn] if warn else [])
    return Source(id_, id_, "Svc", "", (Param("fonds", "str", True, "", values="fonds"),),
                  tuple(Column(c, "float" if df[c].dtype.kind == "f" else "str") for c in df.columns), fetch)


@pytest.fixture(autouse=True)
def sources(monkeypatch):
    pos = pd.DataFrame({"fonds": ["FUND_A"] * 3, "isin": ["A", "B", "C"], "poids": [3.0, 1.0, 2.0]})
    esg = pd.DataFrame({"fonds": ["FUND_A"] * 2, "isin": ["A", "B"], "esg_score": [3.5, 2.0]})
    monkeypatch.setitem(catalog.SOURCES, "pos", _src("pos", pos, warn="demandé 2026-11-01, servi 2026-10-31"))
    monkeypatch.setitem(catalog.SOURCES, "esg", _src("esg", esg))
    monkeypatch.setitem(catalog.SOURCES, "ko", _src("ko", pos, fail=True))
    engine.SOURCE_CACHE.clear()


def test_run_pipeline_complet():
    q = parse_query({"as_of": "2026-11-01", "steps": [
        {"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "esg", "params": {"fonds": "FUND_A"}}]},
         "on": [{"left": "isin", "right": "isin"}], "how": "left"},
        {"type": "sort", "by": [{"col": "poids", "desc": True}]},
        {"type": "limit", "n": 2},
        {"type": "group", "by": [], "aggs": [{"col": "poids", "fn": "sum", "as": "top2"}, {"col": "esg_score", "fn": "min", "as": "pire_esg"}]},
    ]})
    r = engine.run(q)
    assert r.df.iloc[0].tolist() == [5.0, 3.5]
    assert [p.source for p in r.provenance] == ["pos", "esg"]
    assert r.warnings == ["pos : demandé 2026-11-01, servi 2026-10-31"]
    assert r.rows_after == [3, 3, 3, 2, 1] and r.branch_rows == {"2": 2}


def test_run_valide_avant_de_fetcher(monkeypatch):
    q = parse_query({"steps": [{"type": "source", "source": "pos", "params": {}}]})
    with pytest.raises(ValueError, match="bloc 1 : paramètre « fonds » requis"):
        engine.run(q)


def test_run_source_en_erreur_remonte_le_service():
    q = parse_query({"steps": [{"type": "source", "source": "ko", "params": {"fonds": "FUND_A"}}]})
    with pytest.raises(SourceError, match="Svc \\(:1\\)"):
        engine.run(q)


def test_cache_par_source_et_date(monkeypatch):
    calls = []
    orig = catalog.SOURCES["pos"].fetch
    monkeypatch.setitem(catalog.SOURCES, "pos", Source("pos", "pos", "Svc", "", catalog.SOURCES["pos"].params,
                                                        catalog.SOURCES["pos"].columns,
                                                        lambda p, d: (calls.append(d), orig(p, d))[1]))
    q = parse_query({"as_of": "2026-10-31", "steps": [{"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}}]})
    engine.run(q)
    r2 = engine.run(q)
    assert calls == ["2026-10-31"] and r2.provenance[0].from_cache is True
    engine.run(q, no_cache=True)
    assert calls == ["2026-10-31", "2026-10-31"]
    engine.run(parse_query({"as_of": "2026-10-30", "steps": q.model_dump(by_alias=True)["steps"]}))
    assert calls[-1] == "2026-10-30"


def test_jointure_vide_avertit():
    q = parse_query({"steps": [
        {"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}},
        {"type": "filter", "where": [{"col": "isin", "op": "==", "value": "C"}]},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "esg", "params": {"fonds": "FUND_A"}}]},
         "on": [{"left": "isin", "right": "isin"}]}]})
    r = engine.run(q)
    assert len(r.df) == 0 and any("0 ligne après la jointure" in w for w in r.warnings)


def test_avertissement_rattache_au_bon_bloc_quand_la_source_revient_deux_fois(monkeypatch):
    # « pos » est lue deux fois : seule la lecture jointe (date glissée) avertit, et c'est le bloc Joindre qui est marqué.
    df = pd.DataFrame({"fonds": ["FUND_A"], "isin": ["A"], "poids": [1.0]})

    def fetch(params, as_of):
        warn = ["demandé 2026-10-31, servi 2026-10-30"] if as_of == "2026-10-31" else []
        return df.copy(), Provenance("pos", "Svc (:1)", "http://x", as_of, "2026-10-30", "now", 1, warnings=warn)
    monkeypatch.setitem(catalog.SOURCES, "pos", Source("pos", "pos", "Svc", "", (Param("fonds", "str", True, ""),),
                                                        (Column("fonds", "str"), Column("isin", "str"), Column("poids", "float")), fetch, snapshot=True))
    q = parse_query({"as_of": "2026-11-09", "steps": [
        {"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}},
        {"type": "filter", "where": [{"col": "poids", "op": ">", "value": 0}]},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}, "as_of": "2026-10-31"}]},
         "on": [{"left": "isin", "right": "isin"}], "how": "outer"}]})
    r = engine.run(q)
    assert r.warnings == ["pos : demandé 2026-10-31, servi 2026-10-30"] and r.warning_blocks == [3]


def test_blocs_des_avertissements_source_et_jointure_vide():
    q = parse_query({"as_of": "2026-11-01", "steps": [
        {"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}},
        {"type": "filter", "where": [{"col": "isin", "op": "==", "value": "C"}]},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "esg", "params": {"fonds": "FUND_A"}}]},
         "on": [{"left": "isin", "right": "isin"}]}]})
    r = engine.run(q)
    assert [w.split(" : ")[0] for w in r.warnings] == ["pos", "bloc 3"] and r.warning_blocks == [1, 3]
