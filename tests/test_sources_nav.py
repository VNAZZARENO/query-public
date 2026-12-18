import pandas as pd
import pytest

from query.catalog import SOURCES
from query.provenance import SourceError
from query.sources import nav
from tests.conftest import fixture


def _arm(services):
    services.add("/api/funds", fixture("performances_funds.json"))
    services.add("/api/nav/FUND_A", fixture("performances_nav.json"))
    services.add("/api/funds/FUND_A/aum", fixture("performances_aum.json"))


def test_vl_historique(services):
    _arm(services)
    df, prov = SOURCES["vl"].fetch({"fonds": "FUND_A", "start": "2026-10-28"}, "2026-11-03")
    assert df.columns.tolist() == nav.COLUMNS
    # Fonds sans part déclarée (fixture minimale) : VL de référence, part et ISIN vides.
    assert (df["part"] == "").all() and df["isin"].isna().all()
    assert len(df) == 5 and df["date"].is_monotonic_increasing
    assert df["encours"].notna().all()
    assert prov.served_date == "2026-11-03"
    assert any("from=2026-10-28" in c and "to=2026-11-03" in c for c in services.calls)


def test_vl_derniere_valeur_sans_start(services):
    _arm(services)
    df, prov = SOURCES["vl"].fetch({"fonds": "FUND_A"}, "2026-11-01")
    assert len(df) == 1 and df.iloc[0]["date"] == "2026-10-30"
    assert prov.warnings == ["demandé 2026-11-01, servi 2026-10-30"]


def test_vl_tous_les_fonds_actifs(services):
    _arm(services)
    services.add("/api/nav/FUND_C", {"fund_code": "FUND_C", "points": [{"nav_date": "2026-11-03", "nav": 126.0}]})
    services.add("/api/funds/FUND_C/aum", {"points": [{"nav_date": "2026-11-03", "aum_total": 1.0}]})
    df, _ = SOURCES["vl"].fetch({}, "2026-11-03")
    assert sorted(df["fonds"].unique()) == ["FUND_A", "FUND_C"]


def test_vl_fonds_sans_point(services):
    _arm(services)
    services.add("/api/nav/FUND_A", {"fund_code": "FUND_A", "points": []})
    with pytest.raises(SourceError, match="aucune VL"):
        SOURCES["vl"].fetch({"fonds": "FUND_A"}, "2026-11-03")


def test_vl_tous_les_fonds_omet_un_fonds_sans_vl(services):
    # FUND_C lancé plus tard : pas de VL à cette date. Les autres fonds restent, FUND_C est signalé.
    _arm(services)
    services.add("/api/nav/FUND_C", {"fund_code": "FUND_C", "points": []})
    df, prov = SOURCES["vl"].fetch({}, "2026-11-03")
    assert df["fonds"].unique().tolist() == ["FUND_A"]
    assert prov.warnings == ["sans VL sur la période, omis : FUND_C"]


def test_vl_tous_les_fonds_sans_aucune_vl(services):
    _arm(services)
    services.add("/api/nav/FUND_A", {"fund_code": "FUND_A", "points": []})
    services.add("/api/nav/FUND_C", {"fund_code": "FUND_C", "points": []})
    with pytest.raises(SourceError, match="aucune VL ≤ 2026-11-03 pour FUND_A, FUND_C"):
        SOURCES["vl"].fetch({}, "2026-11-03")


# --- Parts : ISIN, part de référence, « toutes », part absente --------------------------------------------------

_OI29 = {"code": "FUND_E", "name": "Oblig Impact 2029", "active": True, "share_classes": ["I", "R"],
         "reference_share": "I", "share_currencies": {"I": "EUR", "R": "EUR"},
         "share_isins": {"I": "XX0000000018", "R": "XX0000000019"}}
_KRYS = {"code": "FUND_H", "name": "FUND_H", "active": True, "share_classes": ["I"], "reference_share": "I",
         "share_currencies": {"I": "EUR"}, "share_isins": {"I": "XX0000000017"}}


def _share(cls, isin, navs, derived=False):
    return {"fund_code": "FUND_E", "share_class": cls, "isin": isin, "currency": "EUR",
            "points": [{"nav_date": d, "nav": v, "net_assets": 1000.0 * v, "shares_outstanding": 1000.0,
                        "shares_is_derived": derived} for d, v in navs]}


def _arm_parts(services):
    services.add("/api/funds", [_OI29, _KRYS])
    services.add("/api/shares/FUND_E/I", _share("I", "XX0000000018", [("2024-06-28", 100.0), ("2024-07-01", 100.5)]))
    services.add("/api/shares/FUND_E/R", _share("R", "XX0000000019", [("2024-06-28", 100.0), ("2024-07-01", 100.4)], True))
    services.add("/api/funds/FUND_E/aum", {"points": [{"nav_date": "2024-06-28", "aum_total": 5000.0}]})
    services.add("/api/shares/FUND_H/I", {"isin": "XX0000000017", "currency": "EUR",
                                        "points": [{"nav_date": "2024-07-01", "nav": 10.0}]})
    services.add("/api/funds/FUND_H/aum", {"points": []})


def test_vl_part_choisie_avec_isin(services):
    _arm_parts(services)
    df, _ = SOURCES["vl"].fetch({"fonds": "FUND_E", "part": "R", "start": "2024-01-01"}, "2024-07-01")
    assert df["part"].unique().tolist() == ["R"] and df["isin"].unique().tolist() == ["XX0000000019"]
    assert df["vl"].tolist() == [100.0, 100.4] and df["nb_parts_estime"].all()
    assert df.loc[0, "encours"] == 5000.0 and pd.isna(df.loc[1, "encours"])
    assert any(c.startswith("GET /api/shares/FUND_E/R?") and "from=2024-01-01" in c for c in services.calls)


def test_vl_part_vide_part_de_reference(services):
    _arm_parts(services)
    df, _ = SOURCES["vl"].fetch({"fonds": "FUND_E"}, "2024-07-01")
    assert df[["part", "isin", "vl"]].values.tolist() == [["I", "XX0000000018", 100.5]]


def test_vl_toutes_les_parts_derniere_valeur(services):
    _arm_parts(services)
    df, _ = SOURCES["vl"].fetch({"fonds": "FUND_E", "part": "toutes"}, "2024-07-01")
    assert df[["part", "isin", "date"]].values.tolist() == [["I", "XX0000000018", "2024-07-01"],
                                                             ["R", "XX0000000019", "2024-07-01"]]


def test_vl_part_absente(services):
    _arm_parts(services)
    # Fonds nommé : erreur explicite avec les parts du fonds.
    with pytest.raises(SourceError, match=r"pas de part R pour FUND_H \(parts : I\)"):
        SOURCES["vl"].fetch({"fonds": "FUND_H", "part": "R"}, "2024-07-01")
    # Tous les fonds : le fonds sans cette part est omis et signalé.
    df, prov = SOURCES["vl"].fetch({"part": "R"}, "2024-07-01")
    assert df["fonds"].unique().tolist() == ["FUND_E"]
    assert prov.warnings == ["sans part R ou sans VL sur la période, omis : FUND_H"]


def test_valeurs_des_parts(services):
    _arm_parts(services)
    assert nav.share_classes("FUND_H") == ["toutes", "I"]
    assert nav.share_classes("FUND_E, FUND_H") == ["toutes", "I", "R"]
    assert nav.share_classes("tous") == nav.share_classes(None) == ["toutes", "I", "R"]


def test_vl_origine_toute_la_periode(services):
    # « origine » : seul « start » de la source vl l'admet ; résolu avant lecture, l'historique part de la 1re VL.
    from query import catalog, dimensions
    from query.schema import parse_query
    _arm_parts(services)
    q = parse_query({"name": "t", "as_of": "latest", "steps": [
        {"type": "source", "source": "vl", "params": {"fonds": "FUND_E", "part": "I", "start": "origine"}}]})
    assert catalog.validate_query(q) == []
    assert "origine" not in dimensions.resolved_dates(q)          # pas de « = 1 janv. 1900 » dans l'éditeur
    assert dimensions.resolve(q).steps[0].params["start"] == "1900-01-01"
    bad = parse_query({"name": "t", "as_of": "latest", "steps": [
        {"type": "source", "source": "vl", "params": {"fonds": "FUND_E", "end": "origine"}}]})
    assert any("« end » attend une date" in e for e in catalog.validate_query(bad))
    with pytest.raises(ValueError):
        parse_query({"name": "t", "as_of": "origine", "steps": [{"type": "source", "source": "vl", "params": {}}]})
