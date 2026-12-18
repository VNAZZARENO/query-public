"""API d'exécution : catalogue, listes de valeurs, validation, jobs."""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

from fastapi import APIRouter, Header, HTTPException, Query as Q
from fastapi.responses import JSONResponse, Response

from query import acces, catalog, dimensions, engine, export, folders, jobs, saved, values
from query.provenance import SourceError
from query.schema import parse_query
from query.sources import common, dataloader, nav
from query.steps import StepError

router = APIRouter(prefix="/api", tags=["query"])
JetonGsm = Header(None, alias="X-MANDATES-Token")      # jeton de la personne, jamais enregistré ni journalisé


def _job(job_id: str, jeton: str | None) -> dict:
    """Job demandé ; un résultat protégé ne se relit qu'avec un jeton, quel que soit celui qui l'a lancé."""
    j = jobs.get(job_id)
    if j is None:
        raise HTTPException(404, "Résultat expiré : relancez l'exécution.")
    acces.exiger(j["protection"], jeton)
    return j


def _parse(body: dict):
    try:
        return parse_query(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/catalog")
def get_catalog():
    return catalog.catalog_dict()


@router.get("/values/{kind}")
def get_values(kind: str, fonds: str | None = None, univers: str | None = None, jeton: str | None = JetonGsm):
    try:
        if kind == "fonds":
            return sorted(set(common.fund_codes()) | set(nav.perf_fund_codes()))
        if kind == "parts":
            return nav.share_classes(fonds)
        if kind == "dates":
            if not fonds:
                raise HTTPException(400, "paramètre fonds requis")
            return sorted(common.fund_dates(fonds.upper()), reverse=True)
        if kind == "univers":
            return dataloader.dl_universes()
        if kind == "champs":
            if not univers:
                raise HTTPException(400, "paramètre univers requis")
            return dataloader.dl_fields(univers)
        if kind == "annees":
            y = dt.date.today().year
            return list(range(y, 2021, -1))
    except SourceError as e:
        raise HTTPException(503, str(e))
    raise HTTPException(404, f"liste inconnue : {kind}")


@router.post("/validate")
def validate(body: dict):
    q = _parse(body)
    errors = catalog.validate_query(q)
    cols = [[{"name": c.name, "dtype": c.dtype, "desc": c.desc} for c in step_cols] for step_cols in catalog.columns_after(q)]
    # dates : chaque date relative employée et la date qu'elle vaut aujourd'hui ; arretes : les dates de la série
    arretes = None
    try:
        arretes = dimensions.resolved_arretes(q)
    except ValueError as e:
        errors = errors + [str(e)]
    return {"ok": not errors, "errors": errors, "columns_after": cols, "dates": dimensions.resolved_dates(q), "arretes": arretes}


DISTINCT_MAX = 300


@router.post("/distinct")
def distinct(body: dict, step: int = Q(..., ge=1), col: str = Q(..., min_length=1), limit: int = Q(DISTINCT_MAX, ge=1, le=2000),
             jeton: str | None = JetonGsm):
    """Valeurs prises par une colonne juste avant le bloc « step » (index 0, source = 0) : suggestions des filtres.

    Rejoue les blocs qui précèdent (sources servies par le cache 300 s, que l'exécution réutilise ensuite) ;
    valeurs triées par fréquence décroissante, puis alphabétiquement."""
    q = _parse(body)
    if step > len(q.steps):
        raise HTTPException(400, f"bloc {step + 1} hors de la requête")
    prefix = q.model_copy(update={"steps": q.steps[:step]})
    errors = catalog.validate_query(prefix)
    if errors:
        raise HTTPException(400, " ; ".join(errors))
    if col not in {c.name for c in catalog.columns_after(prefix)[-1]}:
        raise HTTPException(400, f"colonne inconnue « {col} » avant le bloc {step + 1}")
    acces.exiger(catalog.protections(q), jeton)
    try:
        n_rows, ordered = values.value_counts(prefix, col)
    except (SourceError, StepError, ValueError) as e:
        raise HTTPException(502 if isinstance(e, SourceError) else 400, str(e))
    return {"col": col, "n_rows": n_rows, "n_distinct": len(ordered), "truncated": len(ordered) > limit,
            "values": [{"value": v, "n": int(n)} for v, n in ordered[:limit]]}


@router.post("/run", status_code=202)
def run(body: dict, no_cache: bool = Q(False), jeton: str | None = JetonGsm):
    q = _parse(body)
    errors = catalog.validate_query(q)
    if errors:
        raise HTTPException(400, " ; ".join(errors))
    acces.exiger(catalog.protections(q), jeton)
    return JSONResponse({"job_id": jobs.submit(q, no_cache)}, status_code=202)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, jeton: str | None = JetonGsm):
    return _job(job_id, jeton)


DATA_MAX = 5000


@router.get("/jobs/{job_id}/data")
def get_job_data(job_id: str, limit: int = Q(DATA_MAX, ge=1, le=DATA_MAX), jeton: str | None = JetonGsm):
    """Résultat COMPLET d'une requête exécutée (le job n'en rend que les premières lignes) : colonnes typées et lignes,
    jusqu'à `limit`. Sert aux outils qui importent un résultat (Trame) ; `truncated` dit si des lignes manquent."""
    j = _job(job_id, jeton)
    if j["status"] in ("queued", "running"):
        raise HTTPException(409, "Exécution en cours.")
    if j["status"] == "error":
        raise HTTPException(400, j["error"] or "exécution en erreur")
    result = jobs.get_result(job_id)
    if result is None:
        raise HTTPException(404, "Ce job n'a pas de tableau de résultat (graphique ?).")
    columns, rows = jobs.preview(result.df, limit)
    return {"job_id": job_id, "name": j["name"], "as_of": j["as_of"], "status": j["status"], "columns": columns,
            "rows": rows, "n_rows": int(len(result.df)), "truncated": len(result.df) > limit,
            "warnings": j["warnings"], "provenance": j["provenance"], "protection": j["protection"]}


@router.get("/jobs/{job_id}/chart")
def get_job_chart(job_id: str, jeton: str | None = JetonGsm):
    """Graphique exécuté, prêt à convertir (Trame) : sortie stable de viz/sortie.py (abscisse, séries, valeurs brutes,
    unités, options), avec les avertissements et la provenance du job."""
    j = _job(job_id, jeton)
    if j["status"] in ("queued", "running"):
        raise HTTPException(409, "Exécution en cours.")
    if j["status"] == "error":
        raise HTTPException(400, j["error"] or "exécution en erreur")
    if j.get("kind") != "viz" or not j.get("export"):
        raise HTTPException(404, "Ce job n'est pas un graphique.")
    return {"job_id": job_id, "name": j["name"], "as_of": j["as_of"], "status": j["status"], "chart": j["export"],
            "n_rows": j["n_rows"], "warnings": j["warnings"], "provenance": j["provenance"], "queries": j.get("queries", []),
            "protection": j["protection"]}


@router.post("/revisions")
def revisions(body: dict):
    """Révisions groupées, sans rien exécuter : `{"requetes": [id…], "graphiques": [id…]}` → pour chaque id, `{id, name,
    groupe, revision, updated_at}` ou null s'il n'existe plus. Trame l'appelle à l'ouverture d'une présentation."""
    from query.viz import store as viz_store
    out = {"requetes": {}, "graphiques": {}}
    for espace, get in (("requetes", saved.get_saved), ("graphiques", viz_store.get_chart)):
        ids = body.get(espace) or []
        if not isinstance(ids, list) or len(ids) > 500 or not all(isinstance(i, str) for i in ids):
            raise HTTPException(400, f"{espace} : liste d'identifiants (500 au plus) attendue")
        for i in ids:
            rec = get(i)
            out[espace][i] = None if rec is None else {k: rec[k] for k in ("id", "name", "groupe", "revision", "updated_at")}
    return out


# ---------------------------------------------------------------------------------------------------
# Requêtes sauvegardées (sans propriétaire ni mot de passe : règle du portail)
# ---------------------------------------------------------------------------------------------------

@router.get("/saved")
def saved_list():
    return saved.list_saved()


@router.post("/saved", status_code=201)
def saved_create(body: dict):
    try:
        return saved.create_saved(body.get("name", ""), body.get("description", ""), body.get("tags", []), body.get("query") or {},
                                  body.get("groupe", ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/saved/{id_}")
def saved_get(id_: str):
    s = saved.get_saved(id_)
    if s is None:
        raise HTTPException(404, "requête inconnue")
    return s


@router.put("/saved/{id_}")
def saved_update(id_: str, body: dict):
    try:
        s = saved.update_saved(id_, **{k: v for k, v in body.items() if k in ("name", "description", "tags", "query", "groupe")})
    except ValueError as e:
        raise HTTPException(400, str(e))
    if s is None:
        raise HTTPException(404, "requête inconnue")
    return s


@router.put("/saved/{id_}/dossier")
def saved_move(id_: str, body: dict):
    s = saved.set_groupe(id_, body.get("groupe", ""))
    if s is None:
        raise HTTPException(404, "requête inconnue")
    return s


@router.delete("/saved/{id_}", status_code=204)
def saved_delete(id_: str):
    if not saved.delete_saved(id_):
        raise HTTPException(404, "requête inconnue")
    return Response(status_code=204)


# ---------------------------------------------------------------------------------------------------
# Dossiers de la barre latérale (un arbre par espace : requetes, graphiques ; sans propriétaire ni mot de passe)
# ---------------------------------------------------------------------------------------------------

@router.get("/dossiers")
def folders_list(espace: str = "requetes"):
    try:
        return folders.list_folders(espace)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/dossiers", status_code=201)
def folders_create(body: dict):
    try:
        return folders.create_folder(body.get("espace", ""), body.get("nom", ""), body.get("parent_id"),
                                     body.get("couleur"), body.get("description", ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.put("/dossiers/{id_}")
def folders_update(id_: str, body: dict):
    try:
        f = folders.update_folder(id_, **{k: v for k, v in body.items() if k in ("nom", "parent_id", "couleur", "description")})
    except ValueError as e:
        raise HTTPException(400, str(e))
    if f is None:
        raise HTTPException(404, "dossier inconnu")
    return f


@router.delete("/dossiers/{id_}", status_code=204)
def folders_delete(id_: str):
    if not folders.delete_folder(id_):
        raise HTTPException(404, "dossier inconnu")
    return Response(status_code=204)


# ---------------------------------------------------------------------------------------------------
# Export : rejoue la requête complète (pas les 500 lignes affichées), de façon synchrone (cache 300 s)
# ---------------------------------------------------------------------------------------------------

def _ascii_filename(name: str, ext: str) -> str:
    base = unicodedata.normalize("NFKD", name or "requete").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_") or "requete"
    return f"{base}.{ext}"


@router.post("/export")
def export_result(body: dict, format: str = Q("csv"), no_cache: bool = Q(False), jeton: str | None = JetonGsm):
    q = _parse(body)
    if format not in ("csv", "xlsx", "parquet"):
        raise HTTPException(400, "format : csv, xlsx ou parquet")
    acces.exiger(catalog.protections(q), jeton)
    try:
        result = engine.run(q, no_cache=no_cache)
    except (SourceError, StepError, ValueError) as e:
        raise HTTPException(502 if isinstance(e, SourceError) else 400, str(e))
    qd = q.model_dump(by_alias=True)
    if format == "xlsx":
        data, mime = export.to_xlsx(result, qd), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif format == "parquet":
        data, mime = export.to_parquet(result), "application/vnd.apache.parquet"
    else:
        data, mime = export.to_csv(result), "text/csv; charset=utf-8"
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{_ascii_filename(q.name, format)}"'})
