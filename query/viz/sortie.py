"""Sortie d'un graphique exécuté, prête à convertir dans un autre outil (Trame, 10/12/2026, Q2).

Ce que la page dessine sort de `shape.py` ; ce module le réécrit sous une forme stable et explicite, sans rien recalculer :
- abscisse : type (date, number, category, bins), colonne, regroupement des dates, et pour un histogramme les classes
  « [a ; b[ » avec leurs bornes ;
- séries : nom, rôle (mesure ou tendance), valeurs (ou points d'un nuage), valeurs BRUTES quand la page affiche une
  transformation (base 100, empilement 100 %, histogramme en %), et l'UNITÉ de chaque série ;
- options du graphique (empilement, horizontal, aire, base 100, anneau, échelles logarithmiques, taille des bulles…),
  pour que l'outil qui importe refuse explicitement ce qu'il ne sait pas tracer au lieu de le dessiner autrement.

Unités, jamais devinées sur les valeurs : `percent-points` (7,45 = 7,45 %, convention de Query), `percent` (part calculée
par le graphique, en points elle aussi), `index` (base 100), `count` (nombre de lignes), `eur`, `number`. Celle d'une
colonne vient de son nom et de sa description au catalogue (« % de l'actif net », suffixe `_pct`, `poids`, `part`)."""
from __future__ import annotations

import math
import re

from ..catalog import Column

_PCT_NAME = re.compile(r"(^|_)(poids|part|pct|perf|performance|rendement|variation|taux)(_|$)")
_EUR_NAME = re.compile(r"(^|_)(eur|valeur_eur|encours|montant|montant_eur|actif_net|valeur)(_|$)")
COUNT_FNS = ("count", "nunique")
FORMAT = 1                          # version de cette sortie : à augmenter si sa forme change


def column_unit(name: str | None, columns: dict[str, Column]) -> str:
    """Unité d'une colonne : pourcentage en points, euros, ou nombre."""
    if not name:
        return "number"
    c = columns.get(name)
    desc = (c.desc if c else "").casefold()
    if _PCT_NAME.search(name.casefold()) or "%" in desc or "en points" in desc:
        return "percent-points"
    if _EUR_NAME.search(name.casefold()) or re.search(r"\beur\b|€", desc):
        return "eur"
    return "number"


def measure_unit(m, columns: dict[str, Column]) -> str:
    return "count" if m.col is None or m.fn in COUNT_FNS else column_unit(m.col, columns)


def _num_fr(v: float, decimals: int) -> str:
    s = f"{v:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−") if v < 0 else s


def bin_labels(edges: list[float]) -> list[dict]:
    """Classes d'un histogramme : « [a ; b[ », la dernière fermée « [a ; b] » (comme numpy). Décimales d'après la largeur."""
    if len(edges) < 2:
        return []
    width = min(b - a for a, b in zip(edges, edges[1:])) or 1.0
    dec = max(0, min(4, 1 - math.floor(math.log10(abs(width))))) if width else 0
    out = []
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        close = "]" if i == len(edges) - 2 else "["
        out.append({"from": a, "to": b, "label": f"[{_num_fr(a, dec)} ; {_num_fr(b, dec)}{close}"})
    return out


def _series(s: dict, unit: str, raw_unit: str | None) -> dict:
    out = {"name": s["name"], "role": s.get("role", "measure"), "unit": unit}
    if s.get("of"):
        out["of"] = s["of"]
    if "values" in s:
        out["values"] = s["values"]
    if "raw" in s:
        out["raw"], out["raw_unit"] = s["raw"], raw_unit
    return out


def for_import(payload: dict, chart, columns: list[Column]) -> dict:
    """Sortie stable du graphique `chart` dont `payload` est le résultat de shape.shape."""
    cols = {c.name: c for c in columns}
    t = chart.type
    out: dict = {"format": FORMAT, "type": t, "title": chart.title or "", "notes": list(payload.get("notes") or []),
                 "stats": list(payload.get("stats") or [])}
    x = payload.get("x") or {}
    if t in ("bar", "line"):
        m_unit = measure_unit(chart.y[0], cols)
        units = [measure_unit(m, cols) for m in chart.y]
        out["options"] = ({"stack": chart.stack, "horizontal": chart.horizontal, "sort": chart.sort, "top": chart.top,
                           "others": chart.others} if t == "bar" else
                          {"area": chart.area, "base100": chart.base100, "trend": chart.trend.model_dump() if chart.trend else None})
        out["x"] = {"col": chart.x, "kind": x.get("kind"), "bucket": x.get("bucket"), "unit": None}
        out["categories"] = payload["categories"]
        series = []
        for k, s in enumerate(payload["series"]):
            base = m_unit if chart.series else units[min(k, len(units) - 1)] if s.get("role") != "trend" else None
            if s.get("role") == "trend":                                       # la tendance suit l'unité de sa série
                of = next((x for x in series if x["name"] == s.get("of")), None)
                base = of["unit"] if of else m_unit
                series.append(_series(s, base, None))
                continue
            if t == "bar" and chart.stack == "percent":
                series.append(_series(s, "percent", base))
            elif t == "line" and chart.base100 and "raw" in s:
                series.append(_series(s, "index", base))
            else:
                series.append(_series(s, base, None))
        out["series"] = series
        out["unit"] = series[0]["unit"] if series else m_unit
        out["y"] = {"label": chart.y[0].out if len(chart.y) == 1 else "", "unit": out["unit"]}
    elif t == "pie":
        u = measure_unit(chart.y, cols)
        s = payload["series"][0]
        out["options"] = {"donut": chart.donut, "top": chart.top, "others": chart.others}
        out["x"] = {"col": chart.x, "kind": "category", "bucket": None, "unit": None}
        out["categories"] = payload["categories"]
        out["series"] = [{"name": s["name"], "role": "measure", "unit": u, "values": s["values"], "shares": s["shares"],
                          "shares_unit": "percent"}]
        out["total"] = payload.get("total")
        out["unit"] = u
        out["y"] = {"label": chart.y.out, "unit": u}
    elif t == "scatter":
        ux, uy = column_unit(chart.x, cols), column_unit(chart.y, cols)
        out["options"] = {"size": chart.size, "label": chart.label, "log_x": chart.log_x, "log_y": chart.log_y,
                          "trend": chart.trend.model_dump() if chart.trend else None}
        out["x"] = {"col": chart.x, "kind": "number", "bucket": None, "unit": ux}
        series = []
        for s in payload["series"]:
            if s.get("role") == "trend":
                pts = [{"x": p[0], "y": p[1]} for p in s["points"]]
            else:
                pts = [{"x": p[0], "y": p[1], **({"size": p[2]} if chart.size else {}), **({"label": p[3]} if chart.label else {})}
                       for p in s["points"]]
            series.append({"name": s["name"], "role": s.get("role", "measure"), "unit": uy, "points": pts})
        out["series"] = series
        out["n_points"] = payload.get("n_points")
        out["unit"] = uy
        out["y"] = {"label": chart.y, "unit": uy}
    elif t == "histogram":
        bins = bin_labels(payload["edges"])
        unit = "percent" if chart.percent else "count"
        out["options"] = {"bins": chart.bins, "percent": chart.percent}
        out["x"] = {"col": chart.x, "kind": "bins", "bucket": None, "unit": column_unit(chart.x, cols)}
        out["bins"] = bins
        out["categories"] = [b["label"] for b in bins]
        out["series"] = [_series(s, unit, "count" if "raw" in s else None) for s in payload["series"]]
        out["unit"] = unit
        out["y"] = {"label": "part des valeurs (%)" if chart.percent else "nombre de valeurs", "unit": unit}
    return out
