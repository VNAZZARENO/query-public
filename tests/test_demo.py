"""Mode démo : transport httpx simulé qui sert des fonds fictifs au format des vrais services."""
import json
from pathlib import Path

import pytest

from query import demo, engine
from query.schema import parse_query
from query.sources import common, nav, positions  # noqa: F401  (enregistrent les sources)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def mode_demo():
    common.set_transport(demo.transport())
    engine.SOURCE_CACHE.clear()
    yield
    common.set_transport(None)
    engine.SOURCE_CACHE.clear()


def test_fonds_et_dates(mode_demo):
    assert common.fund_codes() == ["FUND_A", "FUND_B", "FUND_C", "FUND_D"]
    dates = common.fund_dates("FUND_A")
    assert dates == sorted(dates) and dates[0] == "2024-01-02" and len(dates) > 400


def test_positions_coherentes_avec_l_encours(mode_demo):
    d = common.fund_dates("FUND_A")[-1]
    df, prov = positions.fetch_positions({"fonds": "FUND_A"}, d)
    cash, _ = positions.fetch_cash({"fonds": "FUND_A"}, d)
    assert 20 <= len(df) <= 40 and prov.served_date == d
    assert df["ticker"].str.match(r"^ACM\d+ [A-Z]{2}$").all() and df["isin"].str.startswith("XX").all()
    assert abs(df["poids"].sum() + cash["poids"].sum() - 100) < 1e-6
    vl, _ = nav.fetch_vl({"fonds": "FUND_A", "part": "TOUTES"}, d)
    assert set(vl["part"]) == {"I", "R", "IU"}
    encours = vl["encours"].iloc[0]
    assert abs(df["valeur_eur"].sum() + cash["valeur"].sum() - encours) / encours < 1e-9


def test_deterministe(mode_demo):
    d = common.fund_dates("FUND_B")[-30]
    a, _ = positions.fetch_positions({"fonds": "FUND_B"}, d)
    common.set_transport(demo.transport())
    b, _ = positions.fetch_positions({"fonds": "FUND_B"}, d)
    assert a.equals(b)


def test_serie_de_vl_filtree(mode_demo):
    df, _ = nav.fetch_vl({"fonds": "FUND_C", "start": "2025-01-01", "end": "2025-03-31"}, None)
    assert df["date"].min() >= "2025-01-01" and df["date"].max() <= "2025-03-31" and len(df) > 50
    assert (df["vl"] > 0).all()


@pytest.mark.parametrize("item", json.loads((ROOT / "seed_queries.json").read_text(encoding="utf-8")),
                         ids=lambda i: i["name"])
def test_chaque_requete_seed_tourne_en_demo(mode_demo, item):
    r = engine.run(parse_query(item["query"]))
    assert len(r.df) >= 1, item["name"]


def test_query_demo_installe_le_transport(monkeypatch):
    import importlib
    import sys
    from config import settings
    monkeypatch.setattr(settings, "demo", True)
    sys.modules.pop("query_api", None)
    try:
        importlib.import_module("query_api")
        assert common.fund_codes()[0] == "FUND_A"
    finally:
        common.set_transport(None)
        sys.modules.pop("query_api", None)
