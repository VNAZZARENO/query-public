import pytest

from query.catalog import SOURCES
from query.provenance import SourceError
from query.sources import positions  # noqa: F401  (enregistre les sources)
from tests.conftest import fixture


def _arm(services):
    services.add("/api/funds", fixture("portfolios_funds.json"))
    services.add("/api/fund/FUND_A/holdings", fixture("portfolios_holdings.json"))
    services.add("/api/fund/FUND_A/cash", fixture("portfolios_cash.json"))


def test_positions_colonnes_normalisees(services):
    _arm(services)
    df, prov = SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)
    assert df.columns.tolist() == ["fonds", "date", "isin", "ticker", "nom", "asset_type", "devise", "pays",
                                   "secteur_code", "quantite", "prix", "valeur_eur", "poids", "notation"]
    assert len(df) == 3 and (df["fonds"] == "FUND_A").all()
    assert df["poids"].dtype.kind == "f"
    assert prov.service == "PortfolioService (:5002)" and prov.rows == 3
    assert prov.served_date == "2026-11-04" and prov.requested_date is None and prov.warnings == []
    assert any("holdings?date=2026-11-04" in c for c in services.calls)


def test_positions_date_glissee_signalee(services):
    _arm(services)
    df, prov = SOURCES["positions"].fetch({"fonds": "FUND_A"}, "2026-11-05")
    assert prov.requested_date == "2026-11-05" and prov.served_date == "2026-11-04"
    assert prov.warnings == ["demandé 2026-11-05, servi 2026-11-04"]


def test_positions_aucune_date_anterieure(services):
    _arm(services)
    with pytest.raises(SourceError, match="aucune date disponible au 2020-01-01"):
        SOURCES["positions"].fetch({"fonds": "FUND_A"}, "2020-01-01")


def test_positions_fonds_inconnu(services):
    _arm(services)
    with pytest.raises(SourceError, match="fonds inconnu « ZZZ »"):
        SOURCES["positions"].fetch({"fonds": "ZZZ"}, None)


def test_service_injoignable(services):
    with pytest.raises(SourceError) as e:
        SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)
    assert "PortfolioService (:5002)" in str(e.value)


def test_reponse_success_false(services):
    _arm(services)
    services.add("/api/fund/FUND_A/holdings", {"success": False, "error": "No holdings found for date 2026-11-04"})
    with pytest.raises(SourceError, match="No holdings found"):
        SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)


def test_cash(services):
    _arm(services)
    df, prov = SOURCES["cash"].fetch({"fonds": "FUND_A"}, None)
    assert df.columns.tolist() == ["fonds", "date", "compte", "type_compte", "devise", "valeur", "poids"]
    assert len(df) == 2 and prov.source == "cash"


def test_liste_des_fonds_demandee_une_seule_fois(services):
    # Deux lectures de suite : /api/funds ne part qu'une fois (mémoire de 60 s), les positions deux fois.
    from query.sources import common
    _arm(services)
    SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)
    SOURCES["cash"].fetch({"fonds": "FUND_A"}, "2026-11-04")
    assert sum(c.startswith("GET /api/funds?") for c in services.calls) == 1
    common.clear_memo()                                   # « Réexécuter sans cache » : la liste est relue
    SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)
    assert sum(c.startswith("GET /api/funds?") for c in services.calls) == 2


def test_erreur_de_liste_non_memorisee(services):
    with pytest.raises(SourceError):
        SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)   # /api/funds non simulée
    _arm(services)
    df, _ = SOURCES["positions"].fetch({"fonds": "FUND_A"}, None)
    assert len(df) == 3
