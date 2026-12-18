import pandas as pd
import pytest

from query.catalog import SOURCES
from query.provenance import SourceError
from query.sources import dataloader


class FakeReader:
    def __init__(self, fail=False):
        self.fail = fail

    def membership_mask(self, universe, index, **kw):
        if self.fail:
            raise OSError("partage inaccessible")
        return pd.DataFrame([[True, False, True]], index=index, columns=["AAA FP", "BBB GY", "CCC IM"])

    def read(self, universe, fields=None, layer="raw", start=None, end=None, tickers=None, wide=True, **kw):
        if self.fail:
            raise OSError("partage inaccessible")
        return pd.DataFrame({"date": pd.to_datetime(["2026-10-30", "2026-10-31"]), "ticker": ["AAA FP", "AAA FP"],
                             "field": fields[0], "layer": layer, "value": [1.0, 2.0]})


@pytest.fixture
def members(services):
    services.add("/api/universes/sxxr/members", [
        {"ticker": "AAA FP", "name": "Alpha", "entry": "2013-01-01", "exit": None},
        {"ticker": "BBB GY", "name": "Beta", "entry": "2013-01-01", "exit": "2024-01-01"},
        {"ticker": "CCC IM", "name": "Gamma", "entry": "2025-01-01", "exit": None}])
    return services


def test_membres_depuis_le_store(members, monkeypatch):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader())
    df, prov = SOURCES["univers_membres"].fetch({"univers": "sxxr"}, "2026-10-31")
    assert df.columns.tolist() == ["univers", "date", "ticker", "nom"]
    assert df["ticker"].tolist() == ["AAA FP", "CCC IM"] and df["nom"].tolist() == ["Alpha", "Gamma"]
    assert prov.served_date == "2026-10-31" and prov.warnings == []


def test_membres_repli_api_signale(members, monkeypatch):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader(fail=True))
    df, prov = SOURCES["univers_membres"].fetch({"univers": "sxxr"}, "2026-10-31")
    assert df["ticker"].tolist() == ["AAA FP", "CCC IM"]
    assert prov.warnings and "dates d'entrée et de sortie déclarées" in prov.warnings[0]
    assert "store" not in prov.warnings[0]


def test_membres_latest_prend_aujourdhui(members, monkeypatch):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader())
    df, prov = SOURCES["univers_membres"].fetch({"univers": "sxxr"}, None)
    assert prov.served_date == pd.Timestamp.today().strftime("%Y-%m-%d")


def test_series_format_long(monkeypatch, services):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader())
    df, prov = SOURCES["series"].fetch({"univers": "sxxr", "champ": "price", "start": "2026-10-30", "tickers": "AAA FP"},
                                       "2026-10-31")
    assert df.columns.tolist() == ["univers", "date", "ticker", "champ", "valeur"]
    assert df["date"].tolist() == ["2026-10-30", "2026-10-31"] and df["champ"].iloc[0] == "price"
    assert prov.service == "DataLoader (:7016)" and "store" in prov.url


def test_series_sans_start_garde_la_derniere_date(monkeypatch, services):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader())
    df, prov = SOURCES["series"].fetch({"univers": "sxxr", "champ": "price"}, "2026-10-31")
    assert df["date"].tolist() == ["2026-10-31"] and prov.served_date == "2026-10-31"


def test_series_sans_repli(monkeypatch, services):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader(fail=True))
    with pytest.raises(SourceError, match="partage inaccessible"):
        SOURCES["series"].fetch({"univers": "sxxr", "champ": "price"}, "2026-10-31")


def test_benchmarks(monkeypatch, services):
    monkeypatch.setattr(dataloader, "store_reader", lambda: FakeReader())
    df, _ = SOURCES["benchmarks"].fetch({"tickers": ["EURNE Index"]}, "2026-10-31")
    assert df.columns.tolist() == ["date", "ticker", "valeur"]
    assert df["date"].tolist() == ["2026-10-31"]


def test_tickers_chaine_ou_liste():
    assert dataloader._tickers("A, B") == ["A", "B"]
    assert dataloader._tickers(["A", "B"]) == ["A", "B"]
    assert dataloader._tickers(None) is None and dataloader._tickers("") is None


def test_courbes_taux(monkeypatch, services):
    jours = {"GDBR10 Index": ("2026-12-07", 3.222), "USGG3M Index": ("2026-12-07", 4.3257), "USGG10YR Index": ("2026-12-07", 4.9935),
             "GTDEM3M Govt": ("2026-12-04", 2.715)}

    class Lecteur:
        def read(self, univers, fields, layer, start, end, tickers, pit_members, wide):
            assert univers == "reunion_gestion" and start == "2026-11-27" and end == "2026-12-07" and len(tickers) == 18
            return pd.DataFrame([{"date": d, "ticker": t, "value": v} for t, (j, w) in jours.items()
                                 for d, v in (("2026-12-03", 1.0), (j, w))])
    monkeypatch.setattr(dataloader, "store_reader", lambda: Lecteur())
    df, prov = SOURCES["courbes_taux"].fetch({}, "2026-12-07")
    assert df[["pays", "maturite", "mois", "taux"]].values.tolist() == [
        ["Allemagne", "3M", 3, 2.715], ["Allemagne", "10Y", 120, 3.222], ["États-Unis", "3M", 3, 4.3257], ["États-Unis", "10Y", 120, 4.9935]]
    assert prov.served_date == "2026-12-07" and df["date"].tolist()[0] == "2026-12-04"       # retard gardé ET signalé
    assert "Allemagne 6M" in prov.warnings[0] and prov.warnings[1] == "Taux antérieurs au 07/12/2026 : Allemagne 3M (04/12/2026)."


def test_courbes_taux_meme_maturites_pour_les_deux_pays():
    par = {}
    for pays, mat, mois, _ in dataloader.COURBES:
        par.setdefault(pays, []).append((mois, mat))
    a, b = par.values()
    assert a == b == sorted(a) and len({c[3] for c in dataloader.COURBES}) == 18
