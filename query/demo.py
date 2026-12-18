"""Demo mode: an httpx transport that serves fictitious funds in the exact JSON shapes of the real services.

Mode démo : transport httpx simulé. `QUERY_DEMO=1` l'installe au démarrage (query_api.py) ; les adaptateurs de
sources ne changent pas, seul le réseau est remplacé. Tout est déterministe (graines crc32) : deux lectures de la
même date rendent les mêmes lignes.

Services simulés :
  portfolios   GET /api/funds, /api/fund/{f}/holdings?date=, /api/fund/{f}/cash?date=
  performances GET /api/funds, /api/nav/{f}, /api/shares/{f}/{part}, /api/funds/{f}/aum
"""
from __future__ import annotations

import datetime as dt
import zlib
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
import numpy as np
import pandas as pd

from config import settings

FUNDS = {
    "FUND_A": {"name": "Demo Europe Equity", "classes": ["I", "R", "IU"], "aum0": 180e6, "n": 32, "pool": (1, 60)},
    "FUND_B": {"name": "Demo Europe Small Caps", "classes": ["I", "R"], "aum0": 65e6, "n": 26, "pool": (30, 90)},
    "FUND_C": {"name": "Demo Quality Growth", "classes": ["I"], "aum0": 120e6, "n": 24, "pool": (10, 70)},
    "FUND_D": {"name": "Demo Balanced", "classes": ["I", "R"], "aum0": 45e6, "n": 22, "pool": (1, 90)},
}
START = "2024-01-02"
_EXCH = ["FP", "GY", "NA", "IM", "SQ", "LN", "SE", "BB"]
_PAYS = {"FP": "FR", "GY": "DE", "NA": "NL", "IM": "IT", "SQ": "ES", "LN": "GB", "SE": "CH", "BB": "BE"}
_DEV = {"FP": "EUR", "GY": "EUR", "NA": "EUR", "IM": "EUR", "SQ": "EUR", "LN": "GBP", "SE": "CHF", "BB": "EUR"}
_FX = {"EUR": 1.0, "GBP": 1.17, "CHF": 1.05}
_ICB = [1010, 1510, 2010, 3010, 3510, 4010, 4510, 5010, 5510, 6010, 6510]
_FEES = {"I": 0.0, "IU": 0.0, "R": 0.009}       # frais annuels de plus que la part I


def _rng(*parts) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32("|".join(map(str, parts)).encode()))


@lru_cache(maxsize=1)
def calendar() -> tuple[str, ...]:
    end = dt.date.today() - dt.timedelta(days=1)
    return tuple(d.strftime("%Y-%m-%d") for d in pd.bdate_range(START, end))


def ticker(i: int) -> str:
    return f"ACM{i} {_EXCH[(i - 1) % len(_EXCH)]}"


def isin(*parts) -> str:
    return "XX" + f"{zlib.crc32('|'.join(map(str, parts)).encode()) % 10**10:010d}"


@lru_cache(maxsize=None)
def _walk(key: str, drift: float, vol: float) -> np.ndarray:
    rng = _rng("walk", key)
    n = len(calendar())
    chocs = rng.standard_normal(n) * vol / np.sqrt(252) + (drift - vol**2 / 2) / 252
    chocs[0] = 0.0
    return np.exp(np.cumsum(chocs))


def price(i: int, k: int) -> float:
    """Cours du titre i à l'indice de date k, en devise de cotation."""
    base = 10 + _rng("px0", i).random() * 190
    return float(round(base * _walk(f"px{i}", 0.06, 0.28)[k], 2))


def _members(fonds: str, k: int) -> list[int]:
    """Composition : fixe par trimestre, quelques titres remplacés d'un trimestre à l'autre."""
    f = FUNDS[fonds]
    d = pd.Timestamp(calendar()[k])
    q = d.year * 4 + (d.month - 1) // 3
    lo, hi = f["pool"]
    noyau = sorted(_rng("core", fonds).choice(np.arange(lo, hi + 1), f["n"] - 4, replace=False).tolist())
    reste = [i for i in range(lo, hi + 1) if i not in noyau]
    return noyau + sorted(_rng("sat", fonds, q).choice(reste, 4, replace=False).tolist())


def nav(fonds: str, cls: str) -> np.ndarray:
    base = _walk(f"nav{fonds}", 0.07, 0.14)
    frais = np.exp(-_FEES.get(cls, 0.0) * np.arange(len(base)) / 252)
    return np.round(100.0 * (10 if cls == "IU" else 1) * base * frais, 4)


def aum(fonds: str) -> np.ndarray:
    flux = _walk(f"flux{fonds}", 0.03, 0.05)
    return FUNDS[fonds]["aum0"] * _walk(f"nav{fonds}", 0.07, 0.14) * flux


def _class_split(fonds: str) -> dict[str, float]:
    classes = FUNDS[fonds]["classes"]
    w = _rng("split", fonds).dirichlet(np.ones(len(classes)) * 3)
    return dict(zip(classes, w))


def cash_rows(fonds: str, k: int) -> list[dict]:
    d, total = calendar()[k], float(aum(fonds)[k])
    rng = _rng("cash", fonds, d)
    banque = total * (rng.uniform(-0.01, 0.04))
    lignes = [("Bank Account EUR", "Bank Account", "EUR", banque),
              # FUND_B porte un découvert USD récurrent (requête « Découverts de trésorerie »).
              ("Bank Account USD", "Bank Account", "USD",
               total * (-rng.uniform(0.002, 0.01) if fonds == "FUND_B" else rng.uniform(0, 0.005))),
              ("Management Fee", "Management Fee", "EUR", -total * 0.0001 * (1 + pd.Timestamp(d).day / 30)),
              ("Operating Fee", "Operating Fee", "EUR", -total * 0.00003 * (1 + pd.Timestamp(d).day / 30))]
    return [{"Date": d, "Account_Name": n, "Account_Type": t, "Currency": c, "Market_Value": round(v, 2),
             "NAV_Percentage": round(v, 2) / total * 100, "Liquidity_Category": "Cash", "Liquidity_Included": True}
            for n, t, c, v in lignes]


def holding_rows(fonds: str, k: int) -> list[dict]:
    d, total = calendar()[k], float(aum(fonds)[k])
    investi = total - sum(r["Market_Value"] for r in cash_rows(fonds, k))
    membres = _members(fonds, k)
    m = pd.Timestamp(d)
    poids = _rng("w", fonds, m.year, m.month).dirichlet(np.ones(len(membres)) * 2.5)
    rows = []
    for i, w in zip(membres, poids):
        t = ticker(i)
        exch = t.split()[1]
        valeur = investi * w
        px = price(i, k)
        rows.append({
            "Date": d, "ISIN": isin("eq", i), "Bloomberg Code": f"{t}<Equity<", "Bloomberg Code Clean": t,
            "Instr_long_name": f"Demo Company {i}", "Asset_Type": "Equity", "Currency": _DEV[exch],
            "Geo_sect_code": _PAYS[exch], "Eco_sect_code": _ICB[i % len(_ICB)],
            "Quantity": round(valeur / (px * _FX[_DEV[exch]]), 4), "Price": px,
            "Market_Value": round(valeur / _FX[_DEV[exch]], 2), "Market_Value_Incl_Accrued_EUR": valeur,
            "Accrued_Interest_EUR": 0.0, "Weight_Net_Assets_%": valeur / total * 100, "Notation_Retenue": None,
        })
    return rows


# ── Routage HTTP ──

def _index(date: str | None) -> int | None:
    cal = calendar()
    if not date:
        return len(cal) - 1
    k = int(np.searchsorted(cal, date, side="right")) - 1
    return k if k >= 0 else None


def _points(fonds: str, cls: str, q: dict) -> list[dict]:
    cal, v = calendar(), nav(fonds, cls)
    actif = aum(fonds) * _class_split(fonds)[cls]
    lo, hi = q.get("from") or "", q.get("to") or "9999"
    return [{"fund_code": fonds, "nav_date": d, "nav": float(v[k]), "net_assets": round(float(actif[k]), 2),
             "shares_outstanding": round(float(actif[k] / v[k]), 3), "shares_is_derived": False}
            for k, d in enumerate(cal) if lo <= d <= hi]


def _portfolios(path: str, q: dict):
    parts = path.strip("/").split("/")
    if parts == ["api", "funds"]:
        return {"funds": {f: {"available_dates": list(calendar())} for f in FUNDS}}
    if len(parts) == 4 and parts[:2] == ["api", "fund"] and parts[2] in FUNDS:
        fonds, quoi = parts[2], parts[3]
        k = _index(q.get("date"))
        if k is None or (q.get("date") and calendar()[k] != q["date"]):
            return 404, {"success": False, "error": f"no file for {q.get('date')}"}
        if quoi == "holdings":
            rows = holding_rows(fonds, k)
            return {"success": True, "fund_name": fonds, "date": calendar()[k], "total_holdings": len(rows),
                    "holdings": rows}
        if quoi == "cash":
            rows = cash_rows(fonds, k)
            return {"date": calendar()[k], "fund_full_name": FUNDS[fonds]["name"], "cash_holdings": rows,
                    "cash_percentage_of_nav": sum(r["NAV_Percentage"] for r in rows)}
    return None


def _performances(path: str, q: dict):
    parts = path.strip("/").split("/")
    if parts == ["api", "funds"]:
        return [{"code": f, "name": m["name"], "active": True, "share_classes": m["classes"],
                 "reference_share": m["classes"][0],
                 "share_isins": {c: isin("part", f, c) for c in m["classes"]},
                 "share_currencies": {c: "EUR" for c in m["classes"]}} for f, m in FUNDS.items()]
    if len(parts) == 3 and parts[:2] == ["api", "nav"] and parts[2] in FUNDS:
        f = parts[2]
        pts = _points(f, FUNDS[f]["classes"][0], q)
        return {"fund_code": f, "count": len(pts), "points": [{"nav_date": p["nav_date"], "nav": p["nav"]} for p in pts]}
    if len(parts) == 4 and parts[:2] == ["api", "shares"] and parts[2] in FUNDS and parts[3] in FUNDS[parts[2]]["classes"]:
        f, c = parts[2], parts[3]
        pts = _points(f, c, q)
        return {"fund_code": f, "share_class": c, "isin": isin("part", f, c), "currency": "EUR",
                "count": len(pts), "points": pts}
    if len(parts) == 4 and parts[:2] == ["api", "funds"] and parts[2] in FUNDS and parts[3] == "aum":
        f = parts[2]
        a = aum(f)
        return {"fund_code": f, "classes_expected": len(FUNDS[f]["classes"]),
                "points": [{"nav_date": d, "aum_total": round(float(a[k]), 2), "classes_count": len(FUNDS[f]["classes"])}
                           for k, d in enumerate(calendar())]}
    return None


def _port(url: str) -> int | None:
    return urlsplit(url).port


def handler(request: httpx.Request) -> httpx.Response:
    q = dict(request.url.params)
    port = request.url.port
    if port == _port(settings.portfolios_url):
        out = _portfolios(request.url.path, q)
    elif port == _port(settings.performances_url):
        out = _performances(request.url.path, q)
    else:
        out = None
    if out is None:
        return httpx.Response(404, json={"error": f"demo: no route for {request.url.host}:{port}{request.url.path}"})
    status, body = out if isinstance(out, tuple) else (200, out)
    return httpx.Response(status, json=body)


def transport() -> httpx.MockTransport:
    return httpx.MockTransport(handler)
