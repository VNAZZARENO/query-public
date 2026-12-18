"""Requêtes sauvegardées : SQLite, sans propriétaire ni mot de passe. Le seed réapplique seed_queries.json par nom.

Chaque requête porte un groupe (Gestion, Middle office, Back office…) qui range la liste de la barre latérale ;
vide = « Autres »."""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
import sqlite3
import threading
import uuid
from pathlib import Path

from config import BASE_DIR, settings
from . import catalog
from .schema import parse_query

_PATH: Path | None = None
_LOCK = threading.Lock()


def init_db(path: Path | None = None) -> None:
    global _PATH
    _PATH = Path(path or settings.db_path)
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    with _conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS saved_queries (
            id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '[]', query_json TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
        if "groupe" not in {r["name"] for r in c.execute("PRAGMA table_info(saved_queries)")}:
            c.execute("ALTER TABLE saved_queries ADD COLUMN groupe TEXT NOT NULL DEFAULT ''")


def _conn() -> sqlite3.Connection:
    if _PATH is None:
        init_db()
    c = sqlite3.connect(_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


@functools.cache
def reference_names(filename: str = "seed_queries.json") -> frozenset[str]:
    """Noms des éléments de référence (réécrits par le seed à chaque démarrage) : l'écran le dit avant une suppression
    ou une mise à jour."""
    try:
        return frozenset(it["name"] for it in json.loads((BASE_DIR / filename).read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()


def revision(definition: dict) -> str:
    """Empreinte d'une définition (requête ou graphique) : sha256 du JSON canonique, SANS le nom. Le seed réécrit les
    requêtes de référence à chaque démarrage (`updated_at` change) : la révision, elle, ne bouge que si le calcul
    change. Sert à Trame pour savoir si l'objet qu'il a importé correspond encore à ce que Query contient."""
    d = {k: v for k, v in definition.items() if k != "name"}
    return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def _row(r: sqlite3.Row, with_query: bool) -> dict:
    d = {"id": r["id"], "name": r["name"], "groupe": r["groupe"], "description": r["description"], "tags": json.loads(r["tags"]),
         "created_at": r["created_at"], "updated_at": r["updated_at"], "reference": r["name"] in reference_names(),
         "revision": revision(json.loads(r["query_json"])), "protection": catalog.protections(json.loads(r["query_json"]))}
    if with_query:
        d["query"] = json.loads(r["query_json"])
    return d


def _clean_query(name: str, query: dict) -> str:
    q = parse_query({**query, "name": name})          # ValueError si invalide
    return json.dumps(q.model_dump(by_alias=True), ensure_ascii=False)


def list_saved() -> list[dict]:
    with _conn() as c:
        return [_row(r, False) for r in c.execute("SELECT * FROM saved_queries ORDER BY name COLLATE NOCASE")]


def get_saved(id_: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM saved_queries WHERE id = ?", (id_,)).fetchone()
    return _row(r, True) if r else None


def create_saved(name: str, description: str, tags: list[str], query: dict, groupe: str = "") -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("nom requis")
    qj = _clean_query(name, query)
    now = _now()
    id_ = uuid.uuid4().hex[:10]
    with _LOCK, _conn() as c:
        if c.execute("SELECT 1 FROM saved_queries WHERE name = ?", (name,)).fetchone():
            raise ValueError(f"une requête « {name} » existe déjà")
        c.execute("INSERT INTO saved_queries (id, name, description, tags, query_json, created_at, updated_at, groupe) "
                  "VALUES (?,?,?,?,?,?,?,?)",
                  (id_, name, description or "", json.dumps(list(tags or []), ensure_ascii=False), qj, now, now,
                   (groupe or "").strip()))
    return get_saved(id_)


def update_saved(id_: str, **fields) -> dict | None:
    cur = get_saved(id_)
    if cur is None:
        return None
    name = (fields.get("name") or cur["name"]).strip()
    query = fields.get("query") or cur["query"]
    qj = _clean_query(name, query)
    with _LOCK, _conn() as c:
        other = c.execute("SELECT id FROM saved_queries WHERE name = ? AND id <> ?", (name, id_)).fetchone()
        if other:
            raise ValueError(f"une requête « {name} » existe déjà")
        c.execute("UPDATE saved_queries SET name=?, description=?, tags=?, query_json=?, groupe=?, updated_at=? WHERE id=?",
                  (name, fields.get("description", cur["description"]),
                   json.dumps(list(fields.get("tags", cur["tags"])), ensure_ascii=False), qj,
                   (fields.get("groupe", cur["groupe"]) or "").strip(), _now(), id_))
    return get_saved(id_)


def set_groupe(id_: str, groupe: str) -> dict | None:
    """Range la requête dans un autre dossier sans la revalider (déplacement depuis la barre latérale)."""
    with _LOCK, _conn() as c:
        n = c.execute("UPDATE saved_queries SET groupe = ?, updated_at = ? WHERE id = ?",
                      ((groupe or "").strip(), _now(), id_)).rowcount
    return get_saved(id_) if n else None


def delete_saved(id_: str) -> bool:
    with _LOCK, _conn() as c:
        return c.execute("DELETE FROM saved_queries WHERE id = ?", (id_,)).rowcount > 0


def seed(path: Path) -> int:
    """Upsert par nom des requêtes de référence. Une modification faite dans l'UI sur l'une d'elles est
    réécrite au redémarrage : pour la garder, la sauvegarder sous un autre nom. Le groupe du seed ne sert qu'à la
    création : une requête de référence rangée ailleurs depuis la barre latérale y reste."""
    items = json.loads(Path(path).read_text(encoding="utf-8"))
    n = 0
    for it in items:
        existing = next((s for s in list_saved() if s["name"] == it["name"]), None)
        if existing:
            update_saved(existing["id"], description=it.get("description", ""), tags=it.get("tags", []),
                         query=it["query"])
        else:
            create_saved(it["name"], it.get("description", ""), it.get("tags", []), it["query"], it.get("groupe", ""))
        n += 1
    return n
