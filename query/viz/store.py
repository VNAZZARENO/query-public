"""Graphiques sauvegardés : même base SQLite que les requêtes, sans propriétaire ni mot de passe. Le seed réapplique
seed_charts.json par nom, après celui des requêtes (un graphique désigne ses requêtes par leur nom)."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from .. import saved
from . import data
from .schema import Viz, VizData, parse_viz
from .shape import VizError


def _conn():
    c = saved._conn()
    c.execute("""CREATE TABLE IF NOT EXISTS saved_charts (
        id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, groupe TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '', viz_json TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    return c


def _row(r, with_viz: bool) -> dict:
    d = {"id": r["id"], "name": r["name"], "groupe": r["groupe"], "description": r["description"],
         "created_at": r["created_at"], "updated_at": r["updated_at"],
         "reference": r["name"] in saved.reference_names("seed_charts.json")}
    viz = json.loads(r["viz_json"])
    d["type"] = (viz.get("chart") or {}).get("type")
    d["queries"] = [viz["data"]["query"]] + [j["query"] for j in viz["data"].get("joins", [])]
    d["protection"] = data.protections(VizData.model_validate(viz["data"]))
    d["revision"] = chart_revision(viz)
    if with_viz:
        d["viz"] = viz
    return d


def chart_revision(viz: dict) -> str:
    """Empreinte d'un graphique : le graphique (sans nom) ET la définition de chacune de ses requêtes, car un graphique
    désigne ses requêtes par identifiant : modifier une requête change le graphique. Requête disparue : marquée."""
    parts = [saved.revision(viz)]
    for ref in [viz["data"]["query"]] + [j["query"] for j in viz["data"].get("joins", [])]:
        rec = saved.get_saved(ref.get("id", "")) if ref.get("id") else None
        if rec is None and ref.get("name"):
            hit = next((s for s in saved.list_saved() if s["name"] == ref["name"]), None)
            rec = saved.get_saved(hit["id"]) if hit else None
        parts.append(saved.revision(rec["query"]) if rec else "absente:" + (ref.get("name") or ref.get("id") or ""))
    return saved.revision({"parts": parts})


def _clean(name: str, viz: dict) -> str:
    """Valide le graphique et fige, pour chaque requête, son identifiant et son nom du moment."""
    v: Viz = parse_viz({**viz, "name": name})          # ValueError si invalide
    if v.chart is None:
        raise ValueError("graphique requis")
    for ref in [v.data.query] + [j.query for j in v.data.joins]:
        try:
            rec = data.resolve_ref(ref)
        except VizError as e:
            raise ValueError(str(e)) from None
        ref.id, ref.name = rec["id"], rec["name"]
    out = v.model_dump(by_alias=True)
    if out["chart"].get("order") == "x":       # valeur par défaut tue : la révision des graphiques d'avant ce réglage ne bouge pas
        del out["chart"]["order"]
    return json.dumps(out, ensure_ascii=False)


def list_charts(query_id: str | None = None) -> list[dict]:
    """Tous les graphiques, ou ceux qui emploient la requête `query_id`."""
    # Lignes lues en entier AVANT les révisions : chart_revision ouvre une autre connexion, et un curseur resté ouvert
    # ici bloquerait toute écriture concurrente (puis cette seconde lecture) jusqu'à « database is locked ».
    with _conn() as c:
        raw = c.execute("SELECT * FROM saved_charts ORDER BY name COLLATE NOCASE").fetchall()
    rows = [_row(r, False) for r in raw]
    return [r for r in rows if query_id is None or any(q.get("id") == query_id for q in r["queries"])]


def get_chart(id_: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM saved_charts WHERE id = ?", (id_,)).fetchone()
    return _row(r, True) if r else None


def create_chart(name: str, description: str, viz: dict, groupe: str = "") -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("nom requis")
    vj = _clean(name, viz)
    now, id_ = saved._now(), uuid.uuid4().hex[:10]
    with saved._LOCK, _conn() as c:
        if c.execute("SELECT 1 FROM saved_charts WHERE name = ?", (name,)).fetchone():
            raise ValueError(f"un graphique « {name} » existe déjà")
        c.execute("INSERT INTO saved_charts (id, name, groupe, description, viz_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                  (id_, name, (groupe or "").strip(), description or "", vj, now, now))
    return get_chart(id_)


def update_chart(id_: str, **fields) -> dict | None:
    cur = get_chart(id_)
    if cur is None:
        return None
    name = (fields.get("name") or cur["name"]).strip()
    vj = _clean(name, fields.get("viz") or cur["viz"])
    with saved._LOCK, _conn() as c:
        if c.execute("SELECT id FROM saved_charts WHERE name = ? AND id <> ?", (name, id_)).fetchone():
            raise ValueError(f"un graphique « {name} » existe déjà")
        c.execute("UPDATE saved_charts SET name=?, groupe=?, description=?, viz_json=?, updated_at=? WHERE id=?",
                  (name, (fields.get("groupe", cur["groupe"]) or "").strip(), fields.get("description", cur["description"]),
                   vj, saved._now(), id_))
    return get_chart(id_)


def set_groupe(id_: str, groupe: str) -> dict | None:
    """Range le graphique dans un autre dossier sans le revalider : un graphique dont une requête a disparu reste
    déplaçable."""
    with saved._LOCK, _conn() as c:
        n = c.execute("UPDATE saved_charts SET groupe = ?, updated_at = ? WHERE id = ?",
                      ((groupe or "").strip(), saved._now(), id_)).rowcount
    return get_chart(id_) if n else None


def delete_chart(id_: str) -> bool:
    with saved._LOCK, _conn() as c:
        return c.execute("DELETE FROM saved_charts WHERE id = ?", (id_,)).rowcount > 0


def seed(path: Path) -> int:
    """Upsert par nom des graphiques de référence ; à appeler après le seed des requêtes. Le groupe du seed ne sert
    qu'à la création : un graphique de référence rangé ailleurs depuis la barre latérale y reste."""
    items = json.loads(Path(path).read_text(encoding="utf-8"))
    for it in items:
        existing = next((s for s in list_charts() if s["name"] == it["name"]), None)
        if existing:
            update_chart(existing["id"], description=it.get("description", ""), viz=it["viz"])
        else:
            create_chart(it["name"], it.get("description", ""), it["viz"], it.get("groupe", ""))
    return len(items)
