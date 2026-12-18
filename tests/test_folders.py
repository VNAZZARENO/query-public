"""Dossiers de la barre latérale : création, arbre, renommage et suppression répercutés sur les éléments, API."""
import pytest
from fastapi.testclient import TestClient

from query import folders, saved


def _q(name="t"):
    return {"name": name, "as_of": "latest", "steps": [{"type": "source", "source": "vl", "params": {}}]}


def _noms(espace="requetes"):
    return {f["nom"]: f for f in folders.list_folders(espace)}


def test_groupes_employes_deviennent_des_dossiers_racine():
    saved.create_saved("A", "", [], _q("A"), groupe="Gestion")
    saved.create_saved("B", "", [], _q("B"))
    f = _noms()
    assert set(f) == {"Gestion"} and f["Gestion"]["parent_id"] is None and f["Gestion"]["couleur"] is None
    assert folders.list_folders("graphiques") == []       # table des graphiques pas encore créée : liste vide
    folders.list_folders("requetes")
    assert len(folders.list_folders("requetes")) == 1      # pas de doublon à la relecture


def test_creation_nom_unique_couleur_et_espace():
    d = folders.create_folder("requetes", " Perf ", couleur=3, description=" suivi ")
    assert (d["nom"], d["couleur"], d["description"]) == ("Perf", 3, "suivi")
    assert folders.create_folder("graphiques", "Perf")["espace"] == "graphiques"     # un arbre par espace
    for kw, msg in (({"nom": "Perf"}, "existe déjà"), ({"nom": ""}, "nom requis"), ({"nom": "Autres"}, "réservé"),
                    ({"nom": "X", "couleur": 9}, "couleur"), ({"nom": "Y", "parent_id": "absent"}, "parent inconnu")):
        with pytest.raises(ValueError, match=msg):
            folders.create_folder("requetes", **kw)
    with pytest.raises(ValueError, match="espace"):
        folders.create_folder("autre", "Z")


def test_sous_dossiers_et_cycle_refuse():
    a = folders.create_folder("requetes", "A")
    b = folders.create_folder("requetes", "B", parent_id=a["id"])
    c = folders.create_folder("requetes", "C", parent_id=b["id"])
    g = folders.create_folder("graphiques", "G")
    with pytest.raises(ValueError, match="lui-même"):
        folders.update_folder(a["id"], parent_id=c["id"])
    with pytest.raises(ValueError, match="lui-même"):
        folders.update_folder(a["id"], parent_id=a["id"])
    with pytest.raises(ValueError, match="parent inconnu"):
        folders.update_folder(a["id"], parent_id=g["id"])        # autre espace
    assert folders.update_folder(c["id"], parent_id="")["parent_id"] is None
    assert folders.update_folder(c["id"], couleur="")["couleur"] is None
    assert folders.update_folder(c["id"], description="x")["parent_id"] is None      # champs absents inchangés


def test_renommage_repercute_sur_les_elements():
    s = saved.create_saved("A", "", [], _q("A"), groupe="Gestion")
    other = saved.create_saved("B", "", [], _q("B"), groupe="Back office")
    d = _noms()["Gestion"]
    folders.update_folder(d["id"], nom="Gestion actions", couleur=2)
    assert saved.get_saved(s["id"])["groupe"] == "Gestion actions"
    assert saved.get_saved(other["id"])["groupe"] == "Back office"
    assert set(_noms()) == {"Gestion actions", "Back office"}


def test_suppression_remonte_le_contenu_dans_le_parent():
    a = folders.create_folder("requetes", "A")
    b = folders.create_folder("requetes", "B", parent_id=a["id"])
    c = folders.create_folder("requetes", "C", parent_id=b["id"])
    in_b = saved.create_saved("dans B", "", [], _q("dans B"), groupe="B")
    in_a = saved.create_saved("dans A", "", [], _q("dans A"), groupe="A")
    assert folders.delete_folder(b["id"]) is True
    assert saved.get_saved(in_b["id"])["groupe"] == "A" and folders.get_folder(c["id"])["parent_id"] == a["id"]
    assert folders.delete_folder(a["id"]) is True
    assert saved.get_saved(in_a["id"])["groupe"] == "" and saved.get_saved(in_b["id"])["groupe"] == ""
    assert folders.get_folder(c["id"])["parent_id"] is None
    assert folders.delete_folder(a["id"]) is False


def test_deplacer_une_requete_sans_la_revalider():
    s = saved.create_saved("A", "", [], _q("A"))
    assert saved.set_groupe(s["id"], " Gestion ")["groupe"] == "Gestion"
    assert saved.get_saved(s["id"])["query"] == s["query"]
    assert saved.set_groupe("absent", "x") is None


def test_api_dossiers_et_deplacement():
    from query_api import app
    with TestClient(app) as c:
        s = c.post("/api/saved", json={"name": "A", "query": _q("A")}).json()
        r = c.post("/api/dossiers", json={"espace": "requetes", "nom": "Perf", "couleur": 4, "description": "d"})
        assert r.status_code == 201 and r.json()["couleur"] == 4
        fid = r.json()["id"]
        assert c.post("/api/dossiers", json={"espace": "requetes", "nom": "Perf"}).status_code == 400
        sub = c.post("/api/dossiers", json={"espace": "requetes", "nom": "Sous", "parent_id": fid}).json()
        assert sub["parent_id"] == fid
        assert c.put(f"/api/dossiers/{fid}", json={"parent_id": sub["id"]}).status_code == 400
        assert c.put(f"/api/saved/{s['id']}/dossier", json={"groupe": "Sous"}).json()["groupe"] == "Sous"
        assert c.put("/api/saved/absent/dossier", json={"groupe": "x"}).status_code == 404
        assert c.put(f"/api/dossiers/{sub['id']}", json={"nom": "Sous-dossier"}).json()["nom"] == "Sous-dossier"
        assert c.get(f"/api/saved/{s['id']}").json()["groupe"] == "Sous-dossier"
        assert {f["nom"] for f in c.get("/api/dossiers?espace=requetes").json()} >= {"Perf", "Sous-dossier"}
        assert c.get("/api/dossiers?espace=autre").status_code == 400
        assert c.delete(f"/api/dossiers/{sub['id']}").status_code == 204
        assert c.get(f"/api/saved/{s['id']}").json()["groupe"] == "Perf"
        assert c.delete(f"/api/dossiers/{sub['id']}").status_code == 404
        assert c.put("/api/viz/saved/absent/dossier", json={"groupe": "x"}).status_code == 404
