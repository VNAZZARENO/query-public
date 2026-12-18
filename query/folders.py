"""Dossiers de la barre latérale, un arbre par espace (requêtes, graphiques) ; sans propriétaire ni mot de passe.

Un élément (requête ou graphique) désigne son dossier par son nom, dans sa colonne `groupe` : les seeds et Ask n'ont
pas à connaître les dossiers. Un `groupe` employé sans dossier en reçoit un à la racine à la première lecture de la
liste (`sync`). Renommer un dossier renomme le `groupe` de ses éléments ; le supprimer remonte ses éléments et ses
sous-dossiers dans son parent (ou hors dossier, « Autres », à la racine). Couleur : rang 1 à 8 de la palette des
groupes, 0 = gris, NULL = automatique (la couleur suit le nom, comme avant les dossiers)."""
from __future__ import annotations

import sqlite3
import uuid

from . import saved

ESPACES = {"requetes": "saved_queries", "graphiques": "saved_charts"}
AUTRES = "Autres"


def _conn() -> sqlite3.Connection:
    c = saved._conn()
    c.execute("""CREATE TABLE IF NOT EXISTS dossiers (
        id TEXT PRIMARY KEY, espace TEXT NOT NULL, nom TEXT NOT NULL, parent_id TEXT,
        couleur INTEGER, description TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (espace, nom))""")
    return c


def _table(espace: str) -> str:
    if espace not in ESPACES:
        raise ValueError("espace : requetes ou graphiques")
    return ESPACES[espace]


def _has_table(c: sqlite3.Connection, name: str) -> bool:
    return c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "espace": r["espace"], "nom": r["nom"], "parent_id": r["parent_id"], "couleur": r["couleur"],
            "description": r["description"], "created_at": r["created_at"], "updated_at": r["updated_at"]}


def _nom(nom) -> str:
    nom = (nom or "").strip()
    if not nom:
        raise ValueError("nom requis")
    if nom == AUTRES:
        raise ValueError(f"« {AUTRES} » est réservé aux éléments hors dossier")
    return nom


def _couleur(v):
    if v is None or v == "":
        return None
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise ValueError("couleur : 0 à 8") from None
    if not 0 <= v <= 8:
        raise ValueError("couleur : 0 à 8")
    return v


def sync(espace: str) -> None:
    """Crée à la racine un dossier pour chaque `groupe` employé qui n'en a pas."""
    table = _table(espace)
    with saved._LOCK, _conn() as c:
        if not _has_table(c, table):
            return
        known = {r["nom"] for r in c.execute("SELECT nom FROM dossiers WHERE espace = ?", (espace,))}
        used = {r["groupe"] for r in c.execute(f"SELECT DISTINCT groupe FROM {table}")}
        now = saved._now()
        for nom in sorted(g for g in used if g and g != AUTRES and g not in known):
            c.execute("INSERT INTO dossiers (id, espace, nom, parent_id, couleur, description, created_at, updated_at) "
                      "VALUES (?,?,?,NULL,NULL,'',?,?)", (uuid.uuid4().hex[:10], espace, nom, now, now))


def list_folders(espace: str) -> list[dict]:
    sync(espace)
    with _conn() as c:
        return [_row(r) for r in c.execute("SELECT * FROM dossiers WHERE espace = ? ORDER BY nom COLLATE NOCASE", (espace,))]


def get_folder(id_: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM dossiers WHERE id = ?", (id_,)).fetchone()
    return _row(r) if r else None


def _check_parent(c: sqlite3.Connection, espace: str, parent_id, self_id: str | None = None):
    """Parent du même espace ; jamais le dossier lui-même ni l'un de ses descendants."""
    if not parent_id:
        return None
    seen, cur = set(), parent_id
    while cur:
        if cur == self_id:
            raise ValueError("un dossier ne peut pas aller dans lui-même ni dans l'un de ses sous-dossiers")
        if cur in seen:          # base incohérente : on s'arrête plutôt que de boucler
            break
        seen.add(cur)
        r = c.execute("SELECT espace, parent_id FROM dossiers WHERE id = ?", (cur,)).fetchone()
        if r is None or r["espace"] != espace:
            raise ValueError("dossier parent inconnu")
        cur = r["parent_id"]
    return parent_id


def create_folder(espace: str, nom: str, parent_id: str | None = None, couleur=None, description: str = "") -> dict:
    _table(espace)
    nom, couleur = _nom(nom), _couleur(couleur)
    id_, now = uuid.uuid4().hex[:10], saved._now()
    with saved._LOCK, _conn() as c:
        if c.execute("SELECT 1 FROM dossiers WHERE espace = ? AND nom = ?", (espace, nom)).fetchone():
            raise ValueError(f"un dossier « {nom} » existe déjà")
        parent_id = _check_parent(c, espace, parent_id)
        c.execute("INSERT INTO dossiers (id, espace, nom, parent_id, couleur, description, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?)", (id_, espace, nom, parent_id, couleur, (description or "").strip(), now, now))
    return get_folder(id_)


def update_folder(id_: str, **fields) -> dict | None:
    """Champs absents inchangés ; `parent_id` vide = racine, `couleur` vide = automatique."""
    cur = get_folder(id_)
    if cur is None:
        return None
    esp, table = cur["espace"], _table(cur["espace"])
    nom = _nom(fields["nom"]) if "nom" in fields else cur["nom"]
    couleur = _couleur(fields["couleur"]) if "couleur" in fields else cur["couleur"]
    description = (fields.get("description", cur["description"]) or "").strip()
    with saved._LOCK, _conn() as c:
        if c.execute("SELECT 1 FROM dossiers WHERE espace = ? AND nom = ? AND id <> ?", (esp, nom, id_)).fetchone():
            raise ValueError(f"un dossier « {nom} » existe déjà")
        parent_id = _check_parent(c, esp, fields["parent_id"], id_) if "parent_id" in fields else cur["parent_id"]
        c.execute("UPDATE dossiers SET nom=?, parent_id=?, couleur=?, description=?, updated_at=? WHERE id=?",
                  (nom, parent_id, couleur, description, saved._now(), id_))
        if nom != cur["nom"] and _has_table(c, table):
            c.execute(f"UPDATE {table} SET groupe = ? WHERE groupe = ?", (nom, cur["nom"]))
    return get_folder(id_)


def delete_folder(id_: str) -> bool:
    cur = get_folder(id_)
    if cur is None:
        return False
    table = _table(cur["espace"])
    with saved._LOCK, _conn() as c:
        parent = c.execute("SELECT nom FROM dossiers WHERE id = ?", (cur["parent_id"],)).fetchone() if cur["parent_id"] else None
        c.execute("UPDATE dossiers SET parent_id = ? WHERE parent_id = ?", (cur["parent_id"], id_))
        if _has_table(c, table):
            c.execute(f"UPDATE {table} SET groupe = ? WHERE groupe = ?", (parent["nom"] if parent else "", cur["nom"]))
        c.execute("DELETE FROM dossiers WHERE id = ?", (id_,))
    return True
