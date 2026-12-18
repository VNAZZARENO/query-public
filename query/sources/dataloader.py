"""Sources DataLoader : appartenance point-in-time, séries par champ, benchmarks. Lecture du store parquet via le
paquet `dl` de ../data_loader ; l'API :7016 ne sert qu'aux noms, aux listes de valeurs et au repli
des membres (jamais des séries : elle est plafonnée à 8)."""
from __future__ import annotations

import datetime as dt
import logging
import sys

import pandas as pd

from config import settings
from ..catalog import Column, Param, Source, register
from ..provenance import Provenance, SourceError, now_iso
from . import common

_SVC = "dataloader"
_LABEL = common.SERVICE_LABELS[_SVC]


def store_reader():
    """Import paresseux de dl.store.reader (le paquet n'est pas installé : chemin du dépôt data_loader)."""
    d = str(settings.dataloader_dir)
    if d not in sys.path:
        sys.path.insert(0, d)
    from dl.store import reader  # noqa: WPS433
    return reader


def _store_url(univers: str) -> str:
    return f"store parquet DataLoader ({settings.dataloader_dir}, univers {univers})"


def _tickers(value) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = [t.strip() for t in value.split(",") if t.strip()]
    else:
        items = [str(t).strip() for t in value if str(t).strip()]
    return items or None


def _today() -> str:
    return dt.date.today().strftime("%Y-%m-%d")


def dl_universes() -> list[str]:
    return sorted(u["id"] for u in common.get_json(_SVC, "/api/universes"))


def dl_fields(univers: str) -> list[str]:
    f = common.get_json(_SVC, f"/api/universes/{univers}/fields")
    return sorted(set(f.get("clean") or []) | set(f.get("raw") or []))


def _members_api(univers: str) -> list[dict]:
    return common.get_json(_SVC, f"/api/universes/{univers}/members")


def fetch_univers_membres(params: dict, as_of: str | None):
    univers = str(params["univers"])
    requested = common.as_of_or_none(as_of)
    served = requested or _today()
    members = _members_api(univers)
    names = {m["ticker"]: m.get("name") for m in members}
    warnings: list[str] = []
    try:
        mask = store_reader().membership_mask(univers, pd.DatetimeIndex([served]))
        tickers = [t for t in mask.columns if bool(mask.iloc[0][t])]
        url = _store_url(univers)
    except Exception as e:  # import, partage, registre : on bascule sur l'API en le disant ; le détail va au journal
        logging.getLogger(__name__).warning("store DataLoader illisible pour %s, repli sur l'API : %s", univers, e)
        warnings.append("Appartenance calculée sur les dates d'entrée et de sortie déclarées : "
                        "historique point-in-time indisponible.")
        tickers = [m["ticker"] for m in members
                   if (m.get("entry") or "0000") <= served and (m.get("exit") is None or m["exit"] > served)]
        url = f"{common.base_url(_SVC)}/api/universes/{univers}/members"
    df = pd.DataFrame({"univers": univers, "date": served, "ticker": tickers,
                       "nom": [names.get(t) for t in tickers]}, columns=["univers", "date", "ticker", "nom"]).astype("string")
    return df, Provenance("univers_membres", _LABEL, url, requested, served, now_iso(), len(df), warnings=warnings)


def _read_long(univers: str, champ: str, layer: str, start: str | None, end: str | None, tickers, pit: bool):
    try:
        raw = store_reader().read(univers, fields=[champ], layer=layer, start=start, end=end, tickers=tickers,
                                  pit_members=pit, wide=False)
    except Exception as e:
        raise SourceError(_LABEL, _store_url(univers), None, str(e)) from e
    df = pd.DataFrame(raw)
    if df.empty:
        return pd.DataFrame({"date": pd.Series(dtype="string"), "ticker": pd.Series(dtype="string"),
                             "valeur": pd.Series(dtype="float64")})
    df = df.rename(columns={"value": "valeur"})[["date", "ticker", "valeur"]]
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d").astype("string")
    df["ticker"] = df["ticker"].astype("string")
    df["valeur"] = pd.to_numeric(df["valeur"], errors="coerce")
    df = df.dropna(subset=["valeur"])
    if end:
        df = df[df["date"] <= end]
    if not start and len(df):
        df = df[df["date"] == df["date"].max()]     # sans début : dernière date disponible ≤ arrêté seulement
    return df.sort_values(["ticker", "date"], kind="mergesort").reset_index(drop=True)


def fetch_series(params: dict, as_of: str | None):
    univers, champ = str(params["univers"]), str(params["champ"])
    layer = str(params.get("layer") or "clean")
    requested = common.as_of_or_none(as_of)
    start = params.get("start") or None
    df = _read_long(univers, champ, layer, start, requested, _tickers(params.get("tickers")), pit=True)
    df.insert(0, "univers", univers)
    df.insert(3, "champ", champ)
    df["univers"] = df["univers"].astype("string")
    df["champ"] = df["champ"].astype("string")
    served = str(df["date"].max()) if len(df) else None
    return df, Provenance("series", _LABEL, _store_url(univers) + f", champ {champ}, couche {layer}", requested, served,
                          now_iso(), len(df))


def fetch_benchmarks(params: dict, as_of: str | None):
    requested = common.as_of_or_none(as_of)
    df = _read_long("benchmarks_bbg", "price", "clean", params.get("start") or None, requested,
                    _tickers(params.get("tickers")), pit=False)
    served = str(df["date"].max()) if len(df) else None
    return df, Provenance("benchmarks", _LABEL, _store_url("benchmarks_bbg"), requested, served, now_iso(), len(df))


# Courbes des taux d'État : (pays, maturité, mois, ticker générique), dans l'ordre de la courbe. Univers reunion_gestion.
COURBES = (
    ("Allemagne", "3M", 3, "GTDEM3M Govt"), ("Allemagne", "6M", 6, "GTDEM6M Govt"), ("Allemagne", "1Y", 12, "GTDEM1Y Govt"),
    ("Allemagne", "2Y", 24, "GDBR2 Index"), ("Allemagne", "5Y", 60, "GDBR5 Index"), ("Allemagne", "7Y", 84, "GDBR7 Index"),
    ("Allemagne", "10Y", 120, "GDBR10 Index"), ("Allemagne", "20Y", 240, "GDBR20 Index"), ("Allemagne", "30Y", 360, "GDBR30 Index"),
    ("États-Unis", "3M", 3, "USGG3M Index"), ("États-Unis", "6M", 6, "USGG6M Index"), ("États-Unis", "1Y", 12, "USGG12M Index"),
    ("États-Unis", "2Y", 24, "USGG2YR Index"), ("États-Unis", "5Y", 60, "USGG5YR Index"), ("États-Unis", "7Y", 84, "USGG7YR Index"),
    ("États-Unis", "10Y", 120, "USGG10YR Index"), ("États-Unis", "20Y", 240, "USGG20YR Index"), ("États-Unis", "30Y", 360, "USGG30YR Index"))
COURBES_UNIVERS = "reunion_gestion"
COURBES_RECUL = 10          # jours : un point plus ancien est écarté, jamais tracé comme s'il était du jour


def _jour_fr(d: str) -> str:
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}"


def fetch_courbes_taux(params: dict, as_of: str | None):
    """Dernier rendement de chaque maturité ≤ arrêté. Chaque maturité garde SA date : un jour férié d'un seul pays ne
    retire pas sa courbe ; les points en retard et les maturités absentes sont signalés."""
    requested = common.as_of_or_none(as_of)
    end = requested or _today()
    start = (dt.date.fromisoformat(end) - dt.timedelta(days=COURBES_RECUL)).isoformat()
    long = _read_long(COURBES_UNIVERS, "price", "clean", start, end, [c[3] for c in COURBES], pit=False)
    last = long.sort_values("date", kind="mergesort").groupby("ticker").tail(1).set_index("ticker")
    rows = [(last.at[t, "date"], pays, mat, mois, t, last.at[t, "valeur"]) for pays, mat, mois, t in COURBES if t in last.index]
    df = pd.DataFrame(rows, columns=["date", "pays", "maturite", "mois", "ticker", "taux"])
    df = df.astype({"date": "string", "pays": "string", "maturite": "string", "mois": "int64", "ticker": "string", "taux": "float64"})
    served = str(df["date"].max()) if len(df) else None
    warnings = []
    absents = [f"{pays} {mat}" for pays, mat, _, t in COURBES if t not in last.index]
    if absents:
        warnings.append(f"Aucun taux depuis le {_jour_fr(start)} : {', '.join(absents)}.")
    retard = [f"{r.pays} {r.maturite} ({_jour_fr(r.date)})" for r in df.itertuples() if r.date < served]
    if retard:
        warnings.append(f"Taux antérieurs au {_jour_fr(served)} : {', '.join(retard)}.")
    return df, Provenance("courbes_taux", _LABEL, _store_url(COURBES_UNIVERS) + ", champ price, couche clean", requested, served,
                          now_iso(), len(df), warnings=warnings)


register(Source(
    id="courbes_taux", label="Courbes des taux d'État", service="DataLoader",
    desc="Rendement des emprunts d'État allemands et américains par maturité (3 mois à 30 ans), à la date d'arrêté. "
         "Lignes dans l'ordre des maturités.",
    params=(),
    columns=(Column("date", "date", "date du taux"), Column("pays", "str", "Allemagne ou États-Unis"),
             Column("maturite", "str", "maturité (3M, 1Y, 10Y…)"), Column("mois", "int", "maturité en mois"),
             Column("ticker", "str", "code Bloomberg"), Column("taux", "float", "rendement, en %")),
    fetch=fetch_courbes_taux,
))

register(Source(
    id="univers_membres", label="Membres d'un univers", service="DataLoader",
    desc="Constituants d'un univers DataLoader (sxxr, spx, FUND_C, igv…) à la date d'arrêté, point-in-time.",
    params=(Param("univers", "str", True, "identifiant de l'univers DataLoader", values="univers"),),
    columns=(Column("univers", "str", "univers"), Column("date", "date", "date d'appartenance"),
             Column("ticker", "str", "code Bloomberg"), Column("nom", "str", "nom")),
    fetch=fetch_univers_membres,
))

register(Source(
    id="series", label="Séries d'un univers", service="DataLoader",
    desc="Un champ (price, Pxtobook, EPS, div_yield…) pour les membres d'un univers, format long, jusqu'à la date d'arrêté.",
    params=(Param("univers", "str", True, "univers DataLoader", values="univers"),
            Param("champ", "str", True, "champ du store (liste dépendante de l'univers)", values="champs"),
            Param("layer", "str", False, "couche : clean (défaut), raw ou fx_eur", default="clean"),
            Param("start", "date", False, "début ; vide = seulement la dernière date disponible ≤ arrêté"),
            Param("tickers", "str", False, "tickers séparés par des virgules ; vide = tous les membres")),
    columns=(Column("univers", "str", "univers"), Column("date", "date", "date d'observation"),
             Column("ticker", "str", "code Bloomberg"), Column("champ", "str", "champ"), Column("valeur", "float", "valeur")),
    fetch=fetch_series,
))

register(Source(
    id="benchmarks", label="Benchmarks", service="DataLoader",
    desc="Niveaux des indices de référence (EURNE, WLSNRE, SPLPEQTY…) de l'univers benchmarks_bbg.",
    params=(Param("tickers", "str", False, "tickers Bloomberg séparés par des virgules ; vide = tous"),
            Param("start", "date", False, "début ; vide = dernière date ≤ arrêté")),
    columns=(Column("date", "date", "date"), Column("ticker", "str", "indice"), Column("valeur", "float", "niveau")),
    fetch=fetch_benchmarks,
))
