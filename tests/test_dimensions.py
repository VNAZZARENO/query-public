"""Périmètre de fonds : héritage, surcharge, « tous », omission d'un fonds sans donnée, dates servies divergentes."""
import datetime as dt

import pandas as pd
import pytest

from query import catalog, dimensions, engine
from query.catalog import Column, Param, Source
from query.provenance import Provenance, SourceError
from query.schema import parse_query

SERVED = {"FUND_A": "2026-10-31", "FUND_B": "2026-10-31", "FUND_C": "2026-10-30"}
CALLS: list[tuple] = []


def _fetch_pos(params, as_of):
    fonds = params["fonds"]
    CALLS.append(("pos", fonds, as_of))
    if fonds == "VIDE":
        raise SourceError("Svc (:1)", "http://x", 404, "aucune date disponible")
    if fonds == "KO":
        raise SourceError("Svc (:1)", "http://x", 503, "connexion refusée")
    df = pd.DataFrame({"fonds": [fonds] * 2, "isin": ["A", "B"], "poids": [1.0, 2.0]})
    warn = ["demandé 2026-11-01, servi " + SERVED[fonds]] if as_of == "2026-11-01" else []
    return df, Provenance("pos", "Svc (:1)", f"http://x/{fonds}", None if as_of == "latest" else as_of, SERVED[fonds], "now", 2, warnings=warn)


def _fetch_vl(params, as_of):
    CALLS.append(("vl", params.get("fonds"), params.get("start")))
    codes = [params["fonds"]] if params.get("fonds") else ["FUND_A", "FUND_B", "FUND_C"]
    df = pd.DataFrame({"fonds": codes, "vl": [100.0] * len(codes)})
    return df, Provenance("vl", "Svc (:2)", "http://y", None, "2026-10-31", "now", len(df))


def _fetch_liste(params, as_of):
    CALLS.append(("liste", params.get("fonds")))
    df = pd.DataFrame({"isin": ["A"], "valeur": [1.0]})
    return df, Provenance("liste", "Svc (:3)", "http://z", None, None, "now", 1)


@pytest.fixture(autouse=True)
def sources(monkeypatch):
    CALLS.clear()
    tous = lambda: ["FUND_A", "FUND_B", "FUND_C"]  # noqa: E731
    cols = (Column("fonds", "str"), Column("isin", "str"), Column("poids", "float"))
    monkeypatch.setitem(catalog.SOURCES, "pos", Source(
        "pos", "pos", "Svc", "", (Param("fonds", "str", True, "", values="fonds", dimension="fonds", all_values=tous),), cols, _fetch_pos))
    monkeypatch.setitem(catalog.SOURCES, "vl", Source(
        "vl", "vl", "Svc", "", (Param("fonds", "str", False, "", dimension="fonds", all_native=True), Param("start", "date", False, "")),
        (Column("fonds", "str"), Column("vl", "float")), _fetch_vl))
    monkeypatch.setitem(catalog.SOURCES, "liste", Source(
        "liste", "liste", "Svc", "", (Param("fonds", "str", False, "", dimension="fonds", all_values=tous, list_native=True),),
        (Column("isin", "str"), Column("valeur", "float")), _fetch_liste))
    engine.SOURCE_CACHE.clear()


def _q(source="pos", params=None, **kw):
    return parse_query({"steps": [{"type": "source", "source": source, "params": params or {}}], **kw})


def test_perimetre_normalise():
    assert _q(fonds="FUND_A, FUND_B ;FUND_A").fonds == ["FUND_A", "FUND_B"]
    assert _q(fonds=["FUND_A", "Tous"]).fonds == "tous" and _q(fonds="*").fonds == "tous"
    assert _q(fonds=[]).fonds is None and _q(params={"fonds": "FUND_A"}).fonds is None


def test_fonds_requis_satisfait_par_le_perimetre():
    assert catalog.validate_query(_q(fonds=["FUND_A"])) == []
    assert catalog.validate_query(_q()) == ["bloc 1 : paramètre « fonds » requis (ou un périmètre de fonds sur la requête)"]


def test_la_source_herite_du_perimetre():
    r = engine.run(_q(fonds=["FUND_A", "FUND_B"]))
    assert r.df["fonds"].tolist() == ["FUND_A", "FUND_A", "FUND_B", "FUND_B"] and r.rows_after == [4]
    assert [(p.source, p.scope) for p in r.provenance] == [("pos", "FUND_A"), ("pos", "FUND_B")]
    assert r.warnings == []


def test_la_valeur_du_bloc_prime():
    r = engine.run(_q(params={"fonds": "FUND_C"}, fonds=["FUND_A", "FUND_B"]))
    assert r.df["fonds"].unique().tolist() == ["FUND_C"] and r.provenance[0].scope == ""
    r = engine.run(_q(params={"fonds": "FUND_A, FUND_C"}, fonds=["FUND_B"]))
    assert sorted(r.df["fonds"].unique()) == ["FUND_A", "FUND_C"]


def test_un_seul_fonds_garde_la_cle_de_cache_d_avant():
    engine.run(_q(params={"fonds": "FUND_A"}))
    engine.run(_q(fonds=["FUND_A"]))                       # même appel élémentaire : servi par le cache
    assert [c for c in CALLS if c[0] == "pos"] == [("pos", "FUND_A", "latest")]
    r = engine.run(_q(fonds="tous"))                    # FUND_A vient du cache, les deux autres sont lus
    assert sorted(c[1] for c in CALLS) == ["FUND_A", "FUND_B", "FUND_C"]
    assert [p.from_cache for p in r.provenance] == [True, False, False]


def test_tous_signale_les_dates_servies_differentes():
    r = engine.run(_q(fonds="tous"))
    assert len(r.df) == 6
    assert r.warnings == ["pos : dates servies différentes selon les fonds : 2026-10-31 (FUND_A, FUND_B) ; 2026-10-30 (FUND_C)"]


def test_avertissements_identiques_regroupes_par_fonds():
    r = engine.run(_q(fonds=["FUND_A", "FUND_B"], as_of="2026-11-01"))
    assert r.warnings == ["pos : demandé 2026-11-01, servi 2026-10-31 (FUND_A, FUND_B)"]


def test_tous_omet_un_fonds_sans_donnee(monkeypatch):
    p = catalog.SOURCES["pos"].params[0]
    monkeypatch.setitem(catalog.SOURCES, "pos", Source("pos", "pos", "Svc", "", (
        Param("fonds", "str", True, "", dimension="fonds", all_values=lambda: ["FUND_A", "VIDE"]),), catalog.SOURCES["pos"].columns, _fetch_pos))
    r = engine.run(_q(fonds="tous"))
    assert r.df["fonds"].unique().tolist() == ["FUND_A"]
    assert r.warnings == ["pos : 1 fonds sans donnée, omis : VIDE (aucune date disponible)"]
    assert p.dimension == "fonds"


def test_fonds_nomme_sans_donnee_est_une_erreur():
    with pytest.raises(SourceError, match="aucune date disponible"):
        engine.run(_q(fonds=["FUND_A", "VIDE"]))


def test_tous_ne_masque_pas_une_panne(monkeypatch):
    monkeypatch.setitem(catalog.SOURCES, "pos", Source("pos", "pos", "Svc", "", (
        Param("fonds", "str", True, "", dimension="fonds", all_values=lambda: ["FUND_A", "KO"]),), catalog.SOURCES["pos"].columns, _fetch_pos))
    with pytest.raises(SourceError, match="connexion refusée"):
        engine.run(_q(fonds="tous"))


def test_tous_sans_aucune_donnee_remonte_l_erreur(monkeypatch):
    monkeypatch.setitem(catalog.SOURCES, "pos", Source("pos", "pos", "Svc", "", (
        Param("fonds", "str", True, "", dimension="fonds", all_values=lambda: ["VIDE"]),), catalog.SOURCES["pos"].columns, _fetch_pos))
    with pytest.raises(SourceError, match="aucune date disponible"):
        engine.run(_q(fonds="tous"))


def test_source_qui_rend_deja_tous_les_fonds():
    engine.run(_q("vl", fonds="tous"))
    assert CALLS == [("vl", None, None)]                # un seul appel, paramètre vide
    CALLS.clear()
    r = engine.run(_q("vl", fonds=["FUND_A", "FUND_B"]))
    assert sorted(CALLS) == [("vl", "FUND_A", None), ("vl", "FUND_B", None)] and r.df["fonds"].tolist() == ["FUND_A", "FUND_B"]
    CALLS.clear()
    engine.SOURCE_CACHE.clear()
    engine.run(_q("vl", params={"fonds": "tous"}, fonds=["FUND_A"]))   # « tous » dans le bloc prime sur le périmètre
    assert CALLS == [("vl", None, None)]


def test_source_qui_prend_la_liste_entiere():
    engine.run(_q("liste", fonds=["FUND_A", "FUND_B"]))
    engine.run(_q("liste", fonds="tous"))
    assert CALLS == [("liste", "FUND_A, FUND_B"), ("liste", "FUND_A, FUND_B, FUND_C")]


def test_jointure_herite_aussi():
    q = parse_query({"fonds": ["FUND_A", "FUND_B"], "steps": [
        {"type": "source", "source": "pos", "params": {}},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "vl", "params": {}}]}, "on": [{"left": "fonds", "right": "fonds"}]}]})
    r = engine.run(q)
    assert len(r.df) == 4 and r.df["vl"].notna().all() and r.branch_rows == {"2": 2}


def test_dates_relatives_resolues_avant_la_lecture():
    q = _q("vl", params={"start": "fin_annee_precedente"}, as_of="2026-06-30")
    engine.run(q)
    assert CALLS == [("vl", None, "2025-12-31")]
    assert q.steps[0].params["start"] == "fin_annee_precedente"          # la requête d'origine n'est pas modifiée
    today = dt.date(2026, 11, 10)
    assert dimensions.resolve(_q(as_of="fin_mois_precedent", fonds=["FUND_A"]), today).as_of == "2026-10-31"
    assert dimensions.resolved_dates(_q("vl", params={"start": "debut_annee"}, as_of="fin_mois_precedent"), today) == {
        "fin_mois_precedent": "2026-10-31", "debut_annee": "2026-01-01"}


def test_parametre_date_mal_forme_refuse():
    errs = catalog.validate_query(_q("vl", params={"start": "hier"}))
    assert errs == ["bloc 1 : « start » attend une date AAAA-MM-JJ ou une date relative, reçu « hier »"]
