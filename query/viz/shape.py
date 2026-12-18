"""Du tableau au graphique : agrégation par abscisse et par série, top N et « Autres », classes d'un histogramme,
nuage de points, tendances. Fonctions pures pandas, aucune entrée/sortie : la page ne fait que dessiner ce qui sort d'ici.

Les colonnes de date du moteur sont des textes AAAA-MM-JJ : le type vient du catalogue (`dtypes`), pas du DataFrame."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import trend as tr
from .schema import BarChart, HistogramChart, LineChart, Measure, PieChart, ScatterChart

OTHERS = "Autres"
EMPTY = "(vide)"
MAX_CATEGORIES = 200       # barres sans top N
MAX_X_POINTS = 5000        # abscisses d'une courbe
MAX_SERIES = 12            # au-delà : les 11 premières séries et « Autres »
MAX_HIST_SERIES = 6
MAX_POINTS = 5000          # points tracés d'un nuage (la tendance garde tous les points)
NUMERIC = ("float", "int")
NUMERIC_FNS = ("sum", "mean", "min", "max", "median")
_FREQ = {"month": "M", "quarter": "Q", "year": "Y"}

class VizError(ValueError):
    pass

def _need(df: pd.DataFrame, *cols: str | None) -> None:
    missing = [c for c in cols if c and c not in df.columns]
    if missing:
        raise VizError("colonne absente des données : " + ", ".join(f"« {c} »" for c in missing))

def _num(df: pd.DataFrame, col: str, dtypes: dict[str, str], what: str) -> pd.Series:
    if dtypes.get(col, "float") not in NUMERIC and not pd.api.types.is_numeric_dtype(df[col]):
        raise VizError(f"{what} : « {col} » n'est pas numérique")
    return pd.to_numeric(df[col], errors="coerce").astype("float64")

def _clean(v):
    """Valeur sérialisable en JSON : NaN et infinis deviennent vides."""
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, np.bool_):
        return bool(v)
    return v

def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n <= 1 else (many or one + 's')}"

def bucket_dates(s: pd.Series, bucket: str | None) -> pd.Series:
    """Dates AAAA-MM-JJ ramenées au début de leur période (lundi pour une semaine) ; illisible = vide."""
    d = pd.to_datetime(s, errors="coerce", format="mixed")
    if bucket == "week":
        d = d.dt.normalize() - pd.to_timedelta(d.dt.day_of_week, unit="D")
    elif bucket in _FREQ:
        d = d.dt.to_period(_FREQ[bucket]).dt.start_time
    else:
        d = d.dt.normalize()
    return d.dt.strftime("%Y-%m-%d").astype("object").where(d.notna(), None)

def _x_keys(df: pd.DataFrame, col: str, dtypes: dict[str, str], bucket: str | None, notes: list[str]) -> tuple[pd.Series, str]:
    """Clé d'abscisse par ligne (None = ligne écartée) et son type : date, number ou category."""
    dtype = dtypes.get(col, "str")
    s = df[col]
    if dtype == "date":
        keys, kind = bucket_dates(s, bucket), "date"
    elif dtype in NUMERIC or (dtype != "bool" and pd.api.types.is_numeric_dtype(s)):
        num = pd.to_numeric(s, errors="coerce")
        as_int = dtype == "int" or bool((num.dropna() % 1 == 0).all())          # 2024 et non 2024.0
        keys = num.astype("object").where(num.notna(), None).map(lambda v: None if v is None else int(v) if as_int else float(v))
        kind = "number"
    else:
        keys, kind = s.astype("object").where(s.notna(), None).map(_text), "category"
    n = int(keys.isna().sum())
    if n:
        notes.append(f"{_plural(n, 'ligne')} sans valeur dans « {col} » : non {'tracée' if n == 1 else 'tracées'}")
    return keys, kind

def _text(v):
    """Libellé d'une catégorie : oui/non pour un booléen, vide inchangé."""
    if v is None:
        return None
    if isinstance(v, (bool, np.bool_)):
        return "oui" if v else "non"
    return str(v)


def _series_keys(df: pd.DataFrame, col: str | None) -> pd.Series | None:
    if not col:
        return None
    s = df[col]
    return s.astype("object").where(s.notna(), None).map(lambda v: EMPTY if v is None else _text(v))

def _agg(w: pd.DataFrame, by: list[str], k: int, m: Measure) -> pd.Series:
    g = w.groupby(by, sort=False, dropna=False)[f"_m{k}"]
    if m.col is None:
        return g.size().astype("float64")
    if m.fn == "sum":                      # toutes les valeurs vides : vide, pas 0
        return g.sum(min_count=1).astype("float64")
    return g.agg(m.fn).astype("float64")

def _work(df: pd.DataFrame, x: pd.Series, s: pd.Series | None, measures: list[Measure], dtypes: dict[str, str]) -> pd.DataFrame:
    w = pd.DataFrame({"_x": x, "_s": s if s is not None else ""}, index=df.index)
    for k, m in enumerate(measures):
        if m.col is None:
            w[f"_m{k}"] = 1.0
        elif m.fn in NUMERIC_FNS:
            w[f"_m{k}"] = _num(df, m.col, dtypes, f"mesure « {m.out} »")
        else:
            w[f"_m{k}"] = df[m.col]
    return w[w["_x"].notna()]

def _cap(w: pd.DataFrame, key: str, m: Measure, keep: int, others: bool, what: str, notes: list[str]) -> pd.DataFrame:
    """Garde les `keep` premières valeurs de `key` (par |mesure| décroissante) ; le reste devient « Autres » ou sort."""
    totals = _agg(w, [key], 0, m).abs().sort_values(ascending=False, kind="mergesort")
    if len(totals) <= keep:
        return w
    kept = set(totals.index[:keep])
    rest = len(totals) - keep
    if others:
        notes.append(f"{_plural(rest, what)} regroupées dans « {OTHERS} »")
        return w.assign(**{key: w[key].where(w[key].isin(kept), OTHERS)})
    notes.append(f"{_plural(rest, what)} hors du graphique (au-delà des {keep} premières)")
    return w[w[key].isin(kept)]

def _order(values: list, kind: str) -> list:
    if kind == "category":
        return sorted(values, key=lambda v: str(v).casefold())
    return sorted(values)

def _table(x_col: str, x_dtype: str, categories: list, series: list[dict]) -> dict:
    cols = [{"name": x_col, "dtype": x_dtype}] + [{"name": s["name"], "dtype": "float"} for s in series]
    rows = [[c] + [s["values"][i] for s in series] for i, c in enumerate(categories)]
    return {"columns": cols, "rows": rows}

def _measured(df: pd.DataFrame, chart, dtypes: dict[str, str], top: int | None, others: bool, sort: str) -> tuple[dict, list[str]]:
    """Barres et courbes : une valeur par abscisse et par série (colonne de série, ou une série par mesure)."""
    notes: list[str] = []
    _need(df, chart.x, chart.series, *(m.col for m in chart.y))
    x, kind = _x_keys(df, chart.x, dtypes, chart.bucket, notes)
    w = _work(df, x, _series_keys(df, chart.series), chart.y, dtypes)
    if w.empty:
        raise VizError("aucune ligne à tracer")
    m0 = chart.y[0]
    if kind != "date" and top is not None:
        w = _cap(w, "_x", m0, top, others, "catégorie", notes)
    if chart.series:
        w = _cap(w, "_s", m0, MAX_SERIES - 1, True, "série", notes)
    totals = _agg(w, ["_x"], 0, m0)
    cats = list(totals.index)
    if kind == "category" and sort == "data":      # ordre des lignes de la requête (maturités d'une courbe des taux…)
        cats = [c for c in dict.fromkeys(w["_x"]) if c != OTHERS] + [c for c in cats if c == OTHERS]
    elif kind == "date" or sort in ("x", "data"):
        cats = _order([c for c in cats if c != OTHERS], kind) + [c for c in cats if c == OTHERS]
    else:
        ranked = totals.sort_values(ascending=(sort == "value_asc"), kind="mergesort", na_position="last")
        cats = [c for c in ranked.index if c != OTHERS] + [c for c in ranked.index if c == OTHERS]
    limit = MAX_X_POINTS if chart.type == "line" else MAX_CATEGORIES
    if len(cats) > limit:
        raise VizError(f"{len(cats)} valeurs en abscisse, {limit} au plus : regrouper les dates, filtrer ou limiter aux premières catégories")
    series: list[dict] = []
    if chart.series:
        wide = _agg(w, ["_x", "_s"], 0, m0).unstack("_s").reindex(cats)
        size = _agg(w, ["_s"], 0, m0).abs().sort_values(ascending=False, kind="mergesort")
        names = [n for n in size.index if n != OTHERS] + [n for n in size.index if n == OTHERS]
        series = [{"name": str(n), "role": "measure", "values": [_clean(v) for v in wide[n]]} for n in names]
    else:
        for k, m in enumerate(chart.y):
            vals = totals if k == 0 else _agg(w, ["_x"], k, m)
            series.append({"name": m.out, "role": "measure", "values": [_clean(v) for v in vals.reindex(cats)]})
    payload = {"type": chart.type, "x": {"col": chart.x, "kind": kind, "bucket": chart.bucket if kind == "date" else None},
               "categories": [_clean(c) for c in cats], "series": series, "stats": []}
    return payload, notes

def shape_bar(df: pd.DataFrame, chart: BarChart, dtypes: dict[str, str]) -> dict:
    payload, notes = _measured(df, chart, dtypes, chart.top if chart.top is not None else MAX_CATEGORIES, chart.others, chart.sort)
    payload.update(stack=chart.stack, horizontal=chart.horizontal)
    if chart.stack == "percent":
        totals = [sum(abs(s["values"][i] or 0.0) for s in payload["series"]) for i in range(len(payload["categories"]))]
        for s in payload["series"]:
            s["raw"] = s["values"]
            s["values"] = [None if v is None or not t else abs(v) / t * 100 for v, t in zip(s["raw"], totals)]
    payload.update(notes=notes, table=_table(chart.x, dtypes.get(chart.x, "str"), payload["categories"], payload["series"]))
    return payload

def _x_numbers(categories: list, kind: str) -> list[float]:
    """Abscisses en nombres pour une tendance : jours depuis la première date, la valeur, ou le rang."""
    if kind == "date":
        d = pd.to_datetime(pd.Series(categories))
        return [float(v) for v in (d - d.iloc[0]).dt.days]
    if kind == "number":
        return [float(c) for c in categories]
    return [float(i) for i in range(len(categories))]

def shape_line(df: pd.DataFrame, chart: LineChart, dtypes: dict[str, str]) -> dict:
    payload, notes = _measured(df, chart, dtypes, None, False, chart.order)
    payload.update(area=chart.area, base100=chart.base100)
    if chart.base100:
        for s in payload["series"]:
            first = next((v for v in s["values"] if v is not None), None)
            if not first:
                notes.append(f"« {s['name']} » : base 100 impossible (première valeur nulle ou vide)")
                continue
            s["raw"] = s["values"]
            s["values"] = [None if v is None else v / first * 100 for v in s["raw"]]
    if chart.trend:
        xs = _x_numbers(payload["categories"], payload["x"]["kind"])
        for s in [s for s in payload["series"] if s["role"] == "measure"]:
            if chart.trend.kind == "moving_average":
                vals = tr.moving_average(s["values"], chart.trend.window)
                name = f"{s['name']} · moyenne mobile {chart.trend.window}"
            else:
                pairs = [(x, v) for x, v in zip(xs, s["values"]) if v is not None]
                fit = tr.linear_fit([p[0] for p in pairs], [p[1] for p in pairs])
                if fit is None:
                    notes.append(f"« {s['name']} » : tendance non calculée (moins de {tr.MIN_POINTS} points)")
                    continue
                vals = [fit["slope"] * x + fit["intercept"] for x in xs]
                name = f"{s['name']} · tendance"
                unit = "jour" if payload["x"]["kind"] == "date" else "unité" if payload["x"]["kind"] == "number" else "point"
                payload["stats"].append({"series": s["name"], "kind": "linear", "per": unit, **fit})
            payload["series"].append({"name": name, "role": "trend", "of": s["name"], "values": [_clean(v) for v in vals]})
    payload.update(notes=notes, table=_table(chart.x, dtypes.get(chart.x, "str"), payload["categories"], payload["series"]))
    return payload

def shape_pie(df: pd.DataFrame, chart: PieChart, dtypes: dict[str, str]) -> dict:
    notes: list[str] = []
    _need(df, chart.x, chart.y.col)
    is_date = dtypes.get(chart.x) == "date"
    x = df[chart.x].astype("object").where(df[chart.x].notna(), None).map(lambda v: EMPTY if v is None else str(v)[:10] if is_date else _text(v))
    w = _work(df, x, None, [chart.y], dtypes)
    if w.empty:
        raise VizError("aucune ligne à tracer")
    w = _cap(w, "_x", chart.y, chart.top, chart.others, "catégorie", notes)
    vals = _agg(w, ["_x"], 0, chart.y).dropna()
    neg = [str(c) for c, v in vals.items() if v < 0]
    if neg:
        raise VizError(f"un graphique circulaire n'accepte pas de valeur négative ({', '.join(neg[:3])}) : utiliser des barres")
    total = float(vals.sum())
    if total <= 0:
        raise VizError("total nul : rien à répartir")
    vals = vals.sort_values(ascending=False, kind="mergesort")
    cats = [c for c in vals.index if c != OTHERS] + [c for c in vals.index if c == OTHERS]
    values = [_clean(vals[c]) for c in cats]
    shares = [v / total * 100 for v in values]
    return {"type": "pie", "x": {"col": chart.x, "kind": "category", "bucket": None}, "donut": chart.donut, "categories": cats,
            "series": [{"name": chart.y.out, "role": "measure", "values": values, "shares": shares}], "total": total, "stats": [],
            "notes": notes, "table": {"columns": [{"name": chart.x, "dtype": "str"}, {"name": chart.y.out, "dtype": "float"},
                                                  {"name": "part_pct", "dtype": "float"}],
                                      "rows": [[c, v, s] for c, v, s in zip(cats, values, shares)]}}

def shape_scatter(df: pd.DataFrame, chart: ScatterChart, dtypes: dict[str, str]) -> dict:
    notes: list[str] = []
    _need(df, chart.x, chart.y, chart.series, chart.size, chart.label)
    w = pd.DataFrame({"x": _num(df, chart.x, dtypes, "abscisse"), "y": _num(df, chart.y, dtypes, "ordonnée")}, index=df.index)
    w["size"] = _num(df, chart.size, dtypes, "taille") if chart.size else np.nan
    w["label"] = df[chart.label].astype("object").where(df[chart.label].notna(), None) if chart.label else None
    s = _series_keys(df, chart.series)
    w["_s"] = s if s is not None else chart.y
    ok = w["x"].notna() & w["y"].notna()
    if (~ok).any():
        n = int((~ok).sum())
        notes.append(f"{_plural(n, 'ligne')} sans « {chart.x} » ou sans « {chart.y} » : non {'tracée' if n == 1 else 'tracées'}")
    for axis, log in (("x", chart.log_x), ("y", chart.log_y)):
        bad = ok & log & (w[axis] <= 0)
        if bad.any():
            notes.append(f"{_plural(int(bad.sum()), 'ligne')} à valeur négative ou nulle : hors de l'échelle logarithmique")
            ok &= ~bad
    w = w[ok]
    if w.empty:
        raise VizError("aucun point à tracer")
    stats, trend_series = [], []
    if chart.trend:
        fx = np.log10(w["x"]) if chart.log_x else w["x"]
        fy = np.log10(w["y"]) if chart.log_y else w["y"]
        fit = tr.linear_fit(fx, fy)
        if fit is None:
            notes.append(f"tendance non calculée (moins de {tr.MIN_POINTS} points, ou abscisse constante)")
        else:
            grid = np.linspace(float(fx.min()), float(fx.max()), 40 if (chart.log_x or chart.log_y) else 2)
            line = fit["slope"] * grid + fit["intercept"]
            pts = [[float(10 ** gx if chart.log_x else gx), float(10 ** gy if chart.log_y else gy)] for gx, gy in zip(grid, line)]
            trend_series.append({"name": "Tendance", "role": "trend", "points": pts})
            stats.append({"series": "Tendance", "kind": "linear", "x": "log10" if chart.log_x else "linear",
                          "y": "log10" if chart.log_y else "linear", **fit})
    n_all = len(w)
    if n_all > MAX_POINTS:
        w = w.iloc[np.linspace(0, n_all - 1, MAX_POINTS).astype(int)]
        notes.append(f"{MAX_POINTS} points tracés sur {n_all} (répartis sur tout le tableau) ; la tendance porte sur tous les points")
    if chart.series:
        counts = w["_s"].value_counts()
        if len(counts) > MAX_SERIES:
            keep = set(counts.index[:MAX_SERIES - 1])
            notes.append(f"{_plural(len(counts) - len(keep), 'série')} regroupées dans « {OTHERS} »")
            w = w.assign(_s=w["_s"].where(w["_s"].isin(keep), OTHERS))
        names = [n for n in w["_s"].value_counts().index if n != OTHERS] + ([OTHERS] if (w["_s"] == OTHERS).any() else [])
    else:
        names = [chart.y]
    series = [{"name": str(n), "role": "measure",
               "points": [[_clean(r.x), _clean(r.y), _clean(r.size), _clean(r.label)] for r in w[w["_s"] == n].itertuples(index=False)]}
              for n in names]
    cols = [{"name": chart.x, "dtype": "float"}, {"name": chart.y, "dtype": "float"}]
    extra = [(c, k) for c, k in ((chart.series, "_s"), (chart.size, "size"), (chart.label, "label")) if c]
    cols += [{"name": c, "dtype": "float" if k == "size" else "str"} for c, k in extra]
    rows = [[_clean(r["x"]), _clean(r["y"])] + [_clean(r[k]) for _, k in extra] for r in w.to_dict("records")]
    return {"type": "scatter", "x": {"col": chart.x, "kind": "number", "bucket": None}, "y": {"col": chart.y},
            "size": chart.size, "label": chart.label, "log_x": chart.log_x, "log_y": chart.log_y, "n_points": n_all,
            "series": series + trend_series, "stats": stats, "notes": notes, "table": {"columns": cols, "rows": rows}}

def _edges(values: np.ndarray, bins: int | None) -> np.ndarray:
    lo, hi = float(values.min()), float(values.max())
    if lo == hi:
        return np.array([lo - 0.5, hi + 0.5])
    if bins is None:
        bins = int(min(40, max(5, len(np.histogram_bin_edges(values, bins="auto")) - 1)))
    return np.linspace(lo, hi, bins + 1)

def shape_histogram(df: pd.DataFrame, chart: HistogramChart, dtypes: dict[str, str]) -> dict:
    notes: list[str] = []
    _need(df, chart.x, chart.series)
    v = _num(df, chart.x, dtypes, "histogramme")
    s = _series_keys(df, chart.series)
    w = pd.DataFrame({"v": v, "_s": s if s is not None else chart.x}, index=df.index)
    n_null = int(w["v"].isna().sum())
    if n_null:
        notes.append(f"{_plural(n_null, 'ligne')} sans valeur dans « {chart.x} » : non {'comptée' if n_null == 1 else 'comptées'}")
    w = w[w["v"].notna()]
    if w.empty:
        raise VizError("aucune valeur à compter")
    counts = w["_s"].value_counts()
    if len(counts) > MAX_HIST_SERIES:
        keep = set(counts.index[:MAX_HIST_SERIES - 1])
        notes.append(f"{_plural(len(counts) - len(keep), 'série')} regroupées dans « {OTHERS} »")
        w = w.assign(_s=w["_s"].where(w["_s"].isin(keep), OTHERS))
        counts = w["_s"].value_counts()
    names = [n for n in counts.index if n != OTHERS] + [n for n in counts.index if n == OTHERS]
    edges = _edges(w["v"].to_numpy(), chart.bins)
    series, stats = [], []
    for n in names:
        vals = w.loc[w["_s"] == n, "v"].to_numpy()
        hist = np.histogram(vals, bins=edges)[0].astype("float64")
        entry = {"name": str(n), "role": "measure", "values": [float(c) for c in hist]}
        if chart.percent:
            entry["raw"] = entry["values"]
            entry["values"] = [float(c) / len(vals) * 100 for c in hist]
        series.append(entry)
        stats.append({"series": str(n), "kind": "distribution", "n": int(len(vals)), "mean": float(vals.mean()),
                      "median": float(np.median(vals)), "min": float(vals.min()), "max": float(vals.max())})
    e = [float(x) for x in edges]
    cols = [{"name": "de", "dtype": "float"}, {"name": "a", "dtype": "float"}] + [{"name": x["name"], "dtype": "float"} for x in series]
    rows = [[e[i], e[i + 1]] + [x["values"][i] for x in series] for i in range(len(e) - 1)]
    return {"type": "histogram", "x": {"col": chart.x, "kind": "number", "bucket": None}, "edges": e, "percent": chart.percent,
            "series": series, "stats": stats, "notes": notes, "table": {"columns": cols, "rows": rows}}

_SHAPERS = {"bar": shape_bar, "line": shape_line, "pie": shape_pie, "scatter": shape_scatter, "histogram": shape_histogram}

def shape(df: pd.DataFrame, chart, dtypes: dict[str, str]) -> dict:
    """Données du graphique, prêtes à dessiner. `dtypes` : type catalogue de chaque colonne (str, float, int, date, bool)."""
    return _SHAPERS[chart.type](df, chart, dtypes)
