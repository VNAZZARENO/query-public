import json

import pytest

from query import saved


@pytest.fixture(autouse=True)
def db(tmp_path):
    saved.init_db(tmp_path / "q.db")
    yield


def _q(name="t"):
    return {"name": name, "as_of": "latest", "steps": [{"type": "source", "source": "vl", "params": {}}]}


def test_crud():
    s = saved.create_saved("Top 10", "desc", ["réglementaire"], _q("Top 10"))
    assert s["id"] and s["tags"] == ["réglementaire"]
    assert [x["name"] for x in saved.list_saved()] == ["Top 10"]
    assert "query" not in saved.list_saved()[0]
    assert saved.get_saved(s["id"])["query"]["steps"][0]["source"] == "vl"
    assert saved.update_saved(s["id"], description="d2")["description"] == "d2"
    assert saved.delete_saved(s["id"]) is True and saved.get_saved(s["id"]) is None


def test_create_refuse_une_requete_invalide():
    with pytest.raises(ValueError):
        saved.create_saved("x", "", [], {"steps": []})


def test_seed_upsert_par_nom(tmp_path):
    p = tmp_path / "seed.json"
    p.write_text(json.dumps([{"name": "A", "description": "v1", "tags": [], "query": _q("A")}]))
    saved.seed(p)
    saved.seed(p)
    assert len(saved.list_saved()) == 1
    p.write_text(json.dumps([{"name": "A", "description": "v2", "tags": ["x"], "query": _q("A")}]))
    saved.seed(p)
    row = saved.list_saved()[0]
    assert row["description"] == "v2" and row["tags"] == ["x"]


def test_seed_du_depot_est_valide():
    from pathlib import Path
    saved.seed(Path(__file__).resolve().parents[1] / "seed_queries.json")
    rows = saved.list_saved()
    assert len(rows) == 17
    assert all(r["groupe"] for r in rows)
    assert {r["groupe"] for r in rows} == {"Gestion", "Back office", "Réglementaire & ESG"}


def test_groupe_cree_modifie_et_garde_par_le_seed(tmp_path):
    s = saved.create_saved("G", "", [], _q("G"), groupe=" Middle office ")
    assert s["groupe"] == "Middle office"
    assert saved.update_saved(s["id"], description="x")["groupe"] == "Middle office"      # inchangé si absent
    assert saved.update_saved(s["id"], groupe="")["groupe"] == ""
    p = tmp_path / "seed.json"
    p.write_text(json.dumps([{"name": "G", "groupe": "Back office", "query": _q("G")}, {"name": "H", "groupe": "Back office", "query": _q("H")}]))
    saved.seed(p)
    rows = {r["name"]: r["groupe"] for r in saved.list_saved()}
    assert rows == {"G": "", "H": "Back office"}            # le groupe du seed ne sert qu'à la création


def test_base_anterieure_sans_groupe_migree(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE saved_queries (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT '',
        tags TEXT NOT NULL DEFAULT '[]', query_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    c.execute("INSERT INTO saved_queries VALUES ('a1','Vieille','','[]',?,'2026-01-01','2026-01-01')", (json.dumps(_q("Vieille")),))
    c.commit(); c.close()
    saved.init_db(path)
    assert saved.list_saved()[0]["groupe"] == ""
    assert saved.create_saved("Neuve", "", [], _q("Neuve"), groupe="Gestion")["groupe"] == "Gestion"


def test_requete_de_reference_signalee():
    """Une requête du seed est marquée « reference » (l'écran prévient qu'elle revient ou sera réécrite), pas les autres."""
    ref = saved.create_saved("Poids du top 10", "", [], _q("Poids du top 10"))
    perso = saved.create_saved("Ma requête", "", [], _q("Ma requête"))
    assert ref["reference"] is True and perso["reference"] is False
    assert {x["name"]: x["reference"] for x in saved.list_saved()} == {"Ma requête": False, "Poids du top 10": True}
