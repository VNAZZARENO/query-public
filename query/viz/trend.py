"""Tendances : droite des moindres carrés et moyenne mobile. Fonctions pures, sans pandas."""
from __future__ import annotations

import math

import numpy as np

MIN_POINTS = 3


def linear_fit(x, y) -> dict | None:
    """Droite y = slope · x + intercept sur les couples finis ; None s'il y a moins de 3 points ou si x est constant.

    r2 = part de la variance de y expliquée par la droite (0 si y est constant)."""
    xs, ys = np.asarray(x, dtype="float64"), np.asarray(y, dtype="float64")
    ok = np.isfinite(xs) & np.isfinite(ys)
    xs, ys = xs[ok], ys[ok]
    if len(xs) < MIN_POINTS or float(np.ptp(xs)) == 0.0:
        return None
    slope, intercept = np.polyfit(xs, ys, 1)
    ss_tot = float(((ys - ys.mean()) ** 2).sum())
    ss_res = float(((ys - (slope * xs + intercept)) ** 2).sum())
    r2 = 0.0 if ss_tot == 0.0 else max(0.0, 1.0 - ss_res / ss_tot)
    return {"slope": float(slope), "intercept": float(intercept), "r2": r2, "n": int(len(xs))}


def moving_average(values: list, window: int) -> list:
    """Moyenne des `window` derniers points ; vide tant que la fenêtre n'est pas pleine ou si elle contient un vide."""
    out: list = []
    for i in range(len(values)):
        w = values[i - window + 1:i + 1] if i + 1 >= window else []
        ok = len(w) == window and all(v is not None and math.isfinite(v) for v in w)
        out.append(sum(w) / window if ok else None)
    return out
