"""Bloc Total : une ligne de somme en fin de requête, refusé ailleurs, ignoré par un graphique."""
import pandas as pd
import pytest

from query import ask, catalog, engine, saved
from query.catalog import Column, Source
from query.provenance import Provenance
from query.schema import parse_query
from query.steps import apply_step
from query.viz import data, run as viz_run
from query.viz.schema import parse_viz

TOTAL = {"type": "total", "cols": ["valo", "pmvl"], "labels": {"code": "Total"}}
SRC = {"type": "source", "source": "lignes", "params": {}}


@pytest.fixture(autouse=True)
def source(monkeypatch):
    df = pd.DataFrame({"code": pd.array(["A", "B"], dtype="string"), "n": [1, 2], "valo": [10.5, 4.5], "pmvl": [1.0, None]})
    monkeypatch.setitem(catalog.SOURCES, "lignes", Source(
        "lignes", "Lignes", "Svc", "", (), (Column("code", "str"), Column("n", "int"), Column("valo", "float"), Column("pmvl", "float")),
        lambda p, d: (df.copy(), Provenance("lignes", "Svc (:1)", "http://x", d, "2026-11-27", "now", 2))))
    engine.SOURCE_CACHE.clear()
    data.DATA_CACHE.clear()


def _erreurs(*steps):
    return catalog.validate_query(parse_query({"steps": list(steps)}))


def test_ligne_de_total():
    df = engine.run(parse_query({"steps": [SRC, TOTAL]})).df
    assert len(df) == 3 and df["code"].tolist() == ["A", "B", "Total"]
    assert df["valo"].iloc[2] == 15.0 and df["pmvl"].iloc[2] == 1.0 and pd.isna(df["n"].iloc[2])
    assert df["n"].dtype.name == "Int64" and df["n"].iloc[0] == 1                # un entier reste un entier


def test_colonne_vide_et_tableau_vide():
    pas = parse_query({"steps": [SRC, TOTAL]}).steps[1]
    vide = pd.DataFrame({"code": ["A"], "valo": [1.0], "pmvl": [None]}).astype({"pmvl": "float64"})
    assert pd.isna(apply_step(vide, pas)["pmvl"].iloc[1])
    assert len(apply_step(vide.iloc[:0], pas)) == 0


def test_controles():
    assert _erreurs(SRC, TOTAL) == []
    assert any("doit être le dernier" in e for e in _erreurs(SRC, TOTAL, {"type": "limit", "n": 1}))
    jointe = {"type": "join", "right": {"steps": [SRC, TOTAL]}, "on": [{"left": "code", "right": "code"}]}
    assert any("jointe" in e for e in _erreurs(SRC, jointe))
    assert any("numérique" in e for e in _erreurs(SRC, {**TOTAL, "cols": ["code"], "labels": {}}))
    assert any("texte" in e for e in _erreurs(SRC, {**TOTAL, "labels": {"n": "Total"}}))
    assert any("inconnue" in e for e in _erreurs(SRC, {**TOTAL, "cols": ["zz"]}))


def test_un_graphique_ignore_le_total_et_le_dit():
    rec = saved.create_saved("Avec total", "", [], {"steps": [SRC, TOTAL]}, "")
    viz = parse_viz({"data": {"query": {"id": rec["id"]}}, "chart": {"type": "bar", "x": "code", "y": [{"col": "valo", "fn": "sum"}]}})
    r = viz_run.run(viz)
    assert r["n_rows"] == 2 and r["warnings"] == []
    for notes in (r["chart"]["notes"], r["export"]["notes"]):
        assert any("Total" in n and "Avec total" in n for n in notes)


def test_resume_et_consigne_d_ask():
    assert "ligne Total (valo, pmvl)" in ask.summarize(parse_query({"steps": [SRC, TOTAL]}))
    assert '"type": "total"' in ask.system_prompt()
