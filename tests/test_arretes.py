"""Série d'arrêtés : sources photo lues à chaque date, colonne « arrete », arrêté propre à un bloc, plafond."""
import datetime as dt

import pandas as pd
import pytest

from config import settings
from query import catalog, dimensions, engine
from query.catalog import Column, Param, Source
from query.provenance import Provenance, SourceError
from query.schema import parse_query

CALLS: list[tuple] = []
LANCEMENT = {"NEUF": "2026-09-01"}       # fonds lancé en cours de période : rien avant


def _served(as_of):
    """Dernier jour ouvré à la date demandée ou avant (week-end -> vendredi)."""
    d = dt.date(2026, 11, 9) if as_of == "latest" else dt.date.fromisoformat(as_of)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d.isoformat()


def _fetch_pos(params, as_of):
    fonds = params["fonds"]
    CALLS.append((fonds, as_of))
    served = "2026-03-02" if fonds == "VIEUX" else _served(as_of)      # VIEUX : une seule pièce, ancienne
    if fonds in LANCEMENT and served < LANCEMENT[fonds]:
        raise SourceError("Svc (:1)", "http://x", 404, f"aucune date disponible au {as_of} ou avant")
    df = pd.DataFrame({"fonds": [fonds], "date": [served], "isin": ["A"], "poids": [1.0]})
    df["fonds"], df["date"], df["isin"] = df["fonds"].astype("string"), df["date"].astype("string"), df["isin"].astype("string")
    requested = None if as_of == "latest" else as_of
    warn = [f"demandé {requested}, servi {served}"] if requested and requested != served else []
    return df, Provenance("pos", "Svc (:1)", "http://x", requested, served, "now", 1, warnings=warn)


def _fetch_flux(params, as_of):
    CALLS.append(("flux", as_of))
    return pd.DataFrame({"fonds": ["FUND_A"], "montant": [1.0]}), Provenance("flux", "Svc (:2)", "http://y", None, as_of, "now", 1)


@pytest.fixture(autouse=True)
def sources(monkeypatch):
    CALLS.clear()
    cols = (Column("fonds", "str"), Column("date", "date"), Column("isin", "str"), Column("poids", "float"))
    fonds = Param("fonds", "str", True, "", dimension="fonds", all_values=lambda: ["FUND_A", "FUND_B", "NEUF"])
    monkeypatch.setitem(catalog.SOURCES, "pos", Source("pos", "pos", "Svc", "", (fonds,), cols, _fetch_pos, snapshot=True))
    monkeypatch.setitem(catalog.SOURCES, "flux", Source("flux", "flux", "Svc", "", (), (Column("fonds", "str"), Column("montant", "float")), _fetch_flux))
    monkeypatch.setitem(catalog.SOURCES, "hist", Source(
        "hist", "hist", "Svc", "", (Param("start", "date", False, ""),), (Column("fonds", "str"), Column("montant", "float")), _fetch_flux,
        snapshot=True, snapshot_unless="start"))
    engine.SOURCE_CACHE.clear()


def _q(steps=None, **kw):
    return parse_query({"steps": steps or [{"type": "source", "source": "pos", "params": {}}], **kw})


MENSUEL = {"debut": "2026-08-01", "pas": "mois"}


def test_schema_des_arretes():
    assert _q(arretes={"dates": "2026-10-30, fin_mois_precedent"}).arretes.dates == ["2026-10-30", "fin_mois_precedent"]
    assert _q(arretes={"debut": "debut_annee", "pas": "trimestre"}).arretes.pas == "trimestre"
    for bad, msg in [({"debut": "2026-01-01"}, "« debut » et « pas »"), ({"dates": ["2026-01-31"], "pas": "mois"}, "pas les deux"),
                     ({"dates": ["hier"]}, "Dates choisies"), ({"debut": "2026-01-01", "pas": "jour"}, "pas")]:
        with pytest.raises(ValueError, match=msg):
            _q(arretes=bad)
    with pytest.raises(ValueError, match="Arrêté du bloc"):
        _q([{"type": "source", "source": "pos", "params": {}, "as_of": "31/10/2026"}])


def test_serie_resolue_par_rapport_a_l_arrete():
    today = dt.date(2026, 11, 10)
    assert dimensions.resolved_arretes(_q(arretes=MENSUEL), today) == ["2026-08-31", "2026-09-30", "2026-10-31", "2026-11-10"]
    assert dimensions.resolved_arretes(_q(arretes=MENSUEL, as_of="2026-09-30"), today) == ["2026-08-31", "2026-09-30"]
    assert dimensions.resolved_arretes(_q(arretes={"dates": ["fin_mois_precedent", "2026-06-30", "2026-06-30"]}), today) == ["2026-06-30", "2026-10-31"]
    assert dimensions.resolved_arretes(_q(), today) is None
    assert dimensions.resolved_dates(_q(arretes={"debut": "debut_annee", "pas": "mois"}), today) == {"debut_annee": "2026-01-01"}
    with pytest.raises(ValueError, match="série d'arrêtés vide"):
        dimensions.resolved_arretes(_q(arretes={"debut": "2026-12-01", "pas": "mois"}), today)


def test_colonne_arrete_seulement_pour_les_sources_photo():
    names = lambda q, i=0: [c.name for c in catalog.columns_after(q)[i]]  # noqa: E731
    assert names(_q(fonds=["FUND_A"], arretes=MENSUEL)) == ["arrete", "fonds", "date", "isin", "poids"]
    assert names(_q(fonds=["FUND_A"])) == ["fonds", "date", "isin", "poids"]
    assert names(_q([{"type": "source", "source": "flux", "params": {}}], arretes=MENSUEL)) == ["fonds", "montant"]
    assert names(_q([{"type": "source", "source": "hist", "params": {}}], arretes=MENSUEL)) == ["arrete", "fonds", "montant"]
    assert names(_q([{"type": "source", "source": "hist", "params": {"start": "2026-01-01"}}], arretes=MENSUEL)) == ["fonds", "montant"]
    # arrêté propre au bloc : une seule photo, pas de colonne arrete ; la jointure voit les colonnes de droite en série
    q = _q([{"type": "source", "source": "pos", "params": {}, "as_of": "2026-10-30"},
            {"type": "join", "right": {"steps": [{"type": "source", "source": "pos", "params": {}}]}, "on": [{"left": "isin", "right": "isin"}]}],
           fonds=["FUND_A"], arretes=MENSUEL)
    assert names(q) == ["fonds", "date", "isin", "poids"]
    assert names(q, 1) == ["fonds", "date", "isin", "poids", "arrete", "fonds_droite", "date_droite", "poids_droite"]
    assert catalog.validate_query(q) == []


def test_lecture_a_chaque_arrete_et_glissement_court_silencieux():
    r = engine.run(_q(fonds=["FUND_A", "FUND_B"], arretes=MENSUEL, as_of="2026-10-31"))
    assert sorted(CALLS) == sorted((f, d) for f in ("FUND_A", "FUND_B") for d in ("2026-08-31", "2026-09-30", "2026-10-31"))
    assert r.df.columns.tolist() == ["arrete", "fonds", "date", "isin", "poids"] and len(r.df) == 6
    assert r.df["arrete"].tolist() == ["2026-08-31", "2026-09-30", "2026-10-31"] * 2
    assert r.df["date"].tolist()[:3] == ["2026-08-31", "2026-09-30", "2026-10-30"]      # le 31/10 est un samedi
    assert r.warnings == []                                                              # glissement d'un jour : pas d'alerte
    assert [(p.scope, p.arrete) for p in r.provenance][:2] == [("FUND_A", "2026-08-31"), ("FUND_A", "2026-09-30")]
    assert r.provenance[2].requested_date == "2026-10-31" and r.provenance[2].served_date == "2026-10-30"


def test_un_seul_fonds_en_serie():
    r = engine.run(_q([{"type": "source", "source": "pos", "params": {"fonds": "FUND_A"}}], arretes={"dates": ["2026-06-30", "2026-09-30"]}))
    assert r.df[["arrete", "fonds"]].values.tolist() == [["2026-06-30", "FUND_A"], ["2026-09-30", "FUND_A"]]
    assert [(p.scope, p.arrete) for p in r.provenance] == [("", "2026-06-30"), ("", "2026-09-30")]


def test_source_de_periode_lue_une_fois():
    engine.run(_q([{"type": "source", "source": "flux", "params": {}}], arretes=MENSUEL, as_of="2026-10-31"))
    assert CALLS == [("flux", "2026-10-31")]


def test_arrete_servi_trop_loin_signale():
    r = engine.run(_q(fonds=["VIEUX"], arretes={"dates": ["2026-06-30", "2026-09-30"]}))
    assert r.warnings == ["pos : 2 arrêtés servis plus de 5 jours avant la date demandée : 2026-06-30 servi au 2026-03-02 ; 2026-09-30 servi au 2026-03-02"]


def test_fonds_lance_en_cours_de_periode_omis_avant_son_lancement():
    r = engine.run(_q(fonds=["FUND_A", "NEUF"], arretes=MENSUEL, as_of="2026-10-31"))
    assert r.df[r.df["fonds"] == "NEUF"]["arrete"].tolist() == ["2026-09-30", "2026-10-31"]
    assert r.warnings == ["pos : 1 lecture sans donnée, omise : NEUF 2026-08-31 (aucune date disponible au 2026-08-31 ou avant)"]


def test_fonds_nomme_sans_aucune_lecture_reste_une_erreur():
    with pytest.raises(SourceError, match="aucune date disponible"):
        engine.run(_q(fonds=["FUND_A", "NEUF"], arretes={"dates": ["2026-06-30", "2026-07-31"]}))
    r = engine.run(_q(fonds="tous", arretes={"dates": ["2026-06-30", "2026-07-31"]}))     # « tous » : NEUF simplement absent
    assert sorted(r.df["fonds"].unique()) == ["FUND_A", "FUND_B"] and "2 lectures sans donnée, omises" in r.warnings[0]


def test_arrete_propre_au_bloc_et_date_relative():
    q = _q([{"type": "source", "source": "pos", "params": {}},
            {"type": "join", "right": {"steps": [{"type": "source", "source": "pos", "params": {}, "as_of": "fin_mois_precedent"}]},
             "on": [{"left": "fonds", "right": "fonds"}, {"left": "isin", "right": "isin"}], "how": "outer"}],
           fonds=["FUND_A"], as_of="2026-10-30")
    r = engine.run(q)
    assert sorted(CALLS) == [("FUND_A", "2026-09-30"), ("FUND_A", "2026-10-30")]
    assert r.df[["date", "date_droite"]].values.tolist() == [["2026-10-30", "2026-09-30"]]
    assert dimensions.resolved_dates(q, dt.date(2026, 11, 10)) == {"fin_mois_precedent": "2026-09-30"}


def test_arrete_de_bloc_refuse_sur_une_source_de_periode():
    q = _q([{"type": "source", "source": "flux", "params": {}, "as_of": "2026-10-30"}])
    assert catalog.validate_query(q) == ["bloc 1 : « flux » n'est pas lue à une date d'arrêté, l'arrêté propre au bloc ne s'applique pas"]


def test_plafond_de_lectures(monkeypatch):
    monkeypatch.setattr(settings, "max_fanout", 5)
    with pytest.raises(ValueError, match="2 fonds × 3 arrêtés = 6 lectures, plafond 5"):
        engine.run(_q(fonds=["FUND_A", "FUND_B"], arretes=MENSUEL, as_of="2026-10-31"))
    assert CALLS == []                                   # refusé avant toute lecture


def test_plafond_sur_la_requete_entiere(monkeypatch):
    monkeypatch.setattr(settings, "max_fanout", 5)
    q = _q([{"type": "source", "source": "pos", "params": {}},
            {"type": "join", "right": {"steps": [{"type": "source", "source": "pos", "params": {}}]},
             "on": [{"left": "arrete", "right": "arrete"}, {"left": "fonds", "right": "fonds"}]}],
           fonds=["FUND_A"], arretes=MENSUEL, as_of="2026-10-31")
    with pytest.raises(ValueError, match=r"6 lectures pour cette requête \(pos 3, pos 3\), plafond 5"):
        engine.run(q)
    assert CALLS == []
