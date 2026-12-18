"""Exécution d'un graphique : données, contrôle du graphique, mise en forme. Rend les champs du job."""
from __future__ import annotations

from config import settings
from .. import jobs
from . import data, shape, sortie
from .schema import Viz, parse_viz
from .shape import VizError

PREVIEW_ROWS = 200


def run(viz: Viz, no_cache: bool = False, inline: dict | None = None, overrides: dict | None = None) -> dict:
    """`inline` et `overrides` : définitions figées des requêtes et surcharges de date et de fonds (voir data.load)."""
    ds = data.load(viz.data, no_cache, inline, overrides)
    chart, suggested = viz.chart, None
    if chart is None:                                   # pas encore de graphique : le premier est proposé
        suggested = data.suggest(ds.df, ds.columns)
        if suggested is None:
            raise VizError("aucune colonne à tracer dans ces données")
        chart = parse_viz({"data": viz.data.model_dump(by_alias=True), "chart": suggested}).chart
        suggested = chart.model_dump(by_alias=True)
    errors = data.check_chart(chart, ds.columns)
    if errors:
        raise VizError(" ; ".join(errors))
    dtypes = {c.name: c.dtype for c in ds.columns}
    payload = shape.shape(ds.df, chart, dtypes)
    payload["notes"] = ds.notes + list(payload.get("notes") or [])
    columns, rows = jobs.preview(ds.df, min(PREVIEW_ROWS, settings.preview_rows))
    for c in columns:                                   # type catalogue : les dates du moteur sont des textes
        c["dtype"] = dtypes.get(c["name"], c["dtype"])
    return {"kind": "viz", "chart": payload, "export": sortie.for_import(payload, chart, ds.columns), "suggested": suggested, "columns": columns, "rows": rows,
            "n_rows": int(len(ds.df)), "warnings": ds.warnings, "provenance": ds.provenance, "queries": ds.queries,
            "data_from_cache": ds.from_cache}
