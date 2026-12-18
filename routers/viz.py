"""API du module Visualize : colonnes d'un jeu de données, exécution en job, graphiques sauvegardés, export."""
from __future__ import annotations

import io

import pandas as pd
from fastapi import APIRouter, HTTPException, Query as Q
from fastapi.responses import JSONResponse, Response

from query import acces, catalog, export as export_mod, jobs
from query.provenance import SourceError
from query.steps import StepError
from query.viz import data, run as viz_run, store
from query.schema import parse_query
from query.viz.schema import CHART_TYPES, FN_LABEL, VizData, parse_viz
from routers.api import JetonGsm, _ascii_filename

router = APIRouter(prefix="/api/viz", tags=["visualize"])


def _parse(body: dict):
    try:
        return parse_viz(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _cols(cols) -> list[dict]:
    return [{"name": c.name, "dtype": c.dtype, "desc": c.desc} for c in cols]


@router.get("/grammar")
def grammar():
    return {"chart_types": list(CHART_TYPES), "measure_fns": list(FN_LABEL), "buckets": ["day", "week", "month", "quarter", "year"]}


@router.post("/columns")
def columns(body: dict):
    """Colonnes du tableau du graphique sans rien exécuter : `body` = la partie « data » du graphique."""
    try:
        d = VizData.model_validate(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    c = data.columns(d)
    return {"ok": not c.errors, "errors": c.errors, "columns": _cols(c.final), "base": _cols(c.base),
            "joins": [{"left": _cols(j["left"]), "right": _cols(j["right"])} for j in c.joins],
            "before_steps": [_cols(x) for x in c.before_steps]}


MAX_INLINE = 1 + 3            # requête de départ et jointures


def _extras(inline, overrides) -> tuple[dict | None, dict | None]:
    """Copies figées des requêtes (`inline` : identifiant ou nom → requête complète) et surcharges (`overrides` :
    `as_of`, `fonds`) envoyées par Trame ; validées ici pour répondre 400 plutôt qu'un job en erreur."""
    if inline is not None:
        if not (isinstance(inline, dict) and 1 <= len(inline) <= MAX_INLINE
                and all(isinstance(k, str) and k and isinstance(v, dict) for k, v in inline.items())):
            raise HTTPException(400, f"inline : 1 à {MAX_INLINE} requêtes {{identifiant : requête}} attendues")
        for k, q in inline.items():
            try:
                errors = catalog.validate_query(parse_query(q))
            except ValueError as e:
                raise HTTPException(400, f"inline « {k} » : {e}")
            if errors:
                raise HTTPException(400, f"inline « {k} » : " + " ; ".join(errors))
    if overrides is not None:
        if not isinstance(overrides, dict) or set(overrides) - set(data.OVERRIDE_KEYS):
            raise HTTPException(400, "overrides : { as_of, fonds } attendu")
        try:                                       # mêmes règles que les champs d'une requête
            parse_query({"steps": [{"type": "source", "source": "_", "params": {}}],
                         **{k: v for k, v in overrides.items() if v is not None}})
        except ValueError as e:
            raise HTTPException(400, f"overrides : {e}")
    return inline or None, overrides or None


@router.post("/run", status_code=202)
def run(body: dict, no_cache: bool = Q(False), jeton: str | None = JetonGsm):
    """Exécute un graphique. Facultatif (Trame) : `inline` = définitions figées des requêtes du graphique, `overrides` =
    date d'arrêté et périmètre de fonds appliqués à toutes ses requêtes. Le job porte `export` (voir viz/sortie.py)."""
    body = dict(body)
    inline, overrides = _extras(body.pop("inline", None), body.pop("overrides", None))
    viz = _parse(body)
    as_of = (overrides or {}).get("as_of") or ""
    prot = data.protections(viz.data, inline)
    acces.exiger(prot, jeton)
    return JSONResponse({"job_id": jobs.submit_task(viz.name, lambda job_id: viz_run.run(viz, no_cache, inline, overrides), as_of, prot)},
                        status_code=202)


@router.get("/saved")
def saved_list(query: str | None = None):
    return store.list_charts(query)


@router.post("/saved", status_code=201)
def saved_create(body: dict):
    try:
        return store.create_chart(body.get("name", ""), body.get("description", ""), body.get("viz") or {}, body.get("groupe", ""))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/saved/{id_}")
def saved_get(id_: str):
    s = store.get_chart(id_)
    if s is None:
        raise HTTPException(404, "graphique inconnu")
    return s


@router.put("/saved/{id_}")
def saved_update(id_: str, body: dict):
    try:
        s = store.update_chart(id_, **{k: v for k, v in body.items() if k in ("name", "description", "groupe", "viz")})
    except ValueError as e:
        raise HTTPException(400, str(e))
    if s is None:
        raise HTTPException(404, "graphique inconnu")
    return s


@router.put("/saved/{id_}/dossier")
def saved_move(id_: str, body: dict):
    s = store.set_groupe(id_, body.get("groupe", ""))
    if s is None:
        raise HTTPException(404, "graphique inconnu")
    return s


@router.delete("/saved/{id_}", status_code=204)
def saved_delete(id_: str):
    if not store.delete_chart(id_):
        raise HTTPException(404, "graphique inconnu")
    return Response(status_code=204)


@router.post("/export")
def export(body: dict, format: str = Q("xlsx"), jeton: str | None = JetonGsm):
    """Données du graphique (ce qui est tracé) ; en XLSX, le tableau complet et la provenance en plus."""
    viz = _parse(body)
    if format not in ("csv", "xlsx"):
        raise HTTPException(400, "format : csv ou xlsx")
    acces.exiger(data.protections(viz.data), jeton)
    try:
        r = viz_run.run(viz)
        ds = data.load(viz.data)
    except (SourceError, StepError, ValueError) as e:
        raise HTTPException(502 if isinstance(e, SourceError) else 400, str(e))
    t = r["chart"]["table"]
    table = pd.DataFrame(t["rows"], columns=[c["name"] for c in t["columns"]])
    if format == "csv":
        payload, mime = table.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"), "text/csv; charset=utf-8"
    else:
        prov = [{"Requête": g["query"], "Source": p["source"], "Périmètre": p["scope"], "Arrêté": p["arrete"], "Service": p["service"],
                 "URL": p["url"], "Date demandée": p["requested_date"], "Date servie": p["served_date"],
                 "Heure d'appel": p["fetched_at"], "Lignes": p["rows"]} for g in r["provenance"] for p in g["items"]]
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            export_mod.write_sheet(xw, "Graphique", table)
            export_mod.write_sheet(xw, "Données", ds.df)
            pd.DataFrame(prov).to_excel(xw, sheet_name="Provenance", index=False)
        payload, mime = buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(payload, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{_ascii_filename(viz.name, format)}"'})
