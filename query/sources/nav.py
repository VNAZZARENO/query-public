"""Source vl : PerformanceService (:5009), VL officielles par part, avec ISIN, et encours.

Une ligne par fonds, part et date. Part vide = part de référence du fonds (celle de la VL de référence de
PerformanceService, série identique vérifiée le 25/11/2026 sur les neuf fonds) ; « toutes » = chaque part
déclarée ; un code (I, R, IU…) = cette part.
"""
from __future__ import annotations

import pandas as pd

from ..catalog import Column, Param, Source, register
from ..provenance import Provenance, SourceError, now_iso
from . import common

_SVC = "performances"
TOUTES = "TOUTES"
COLUMNS = ["fonds", "part", "isin", "devise", "date", "vl", "actif_net_part", "nb_parts", "nb_parts_estime", "encours"]


def _funds() -> list[dict]:
    return common.get_json_memo(_SVC, "/api/funds")


def perf_fund_codes() -> list[str]:
    return sorted(f["code"] for f in _funds() if f.get("active", True))


def _fund_meta(fonds: str) -> dict:
    meta = next((f for f in _funds() if f.get("code") == fonds), None)
    if meta is None:
        raise SourceError(common.SERVICE_LABELS[_SVC], f"{common.base_url(_SVC)}/api/funds", 404,
                          f"fonds {fonds} inconnu de PerformanceService")
    return meta


def share_classes(fonds: str | None = None) -> list[str]:
    """Parts proposées dans l'éditeur : celles du ou des fonds, sinon toutes les parts connues, dans l'ordre déclaré."""
    codes = [c.upper() for c in common.split_list(fonds)] if fonds and str(fonds).lower() != "tous" else []
    out: list[str] = []
    for f in _funds():
        if (codes and f.get("code") not in codes) or not f.get("active", True):
            continue
        for sc in f.get("share_classes") or []:
            if sc not in out:
                out.append(sc)
    return ["toutes"] + out


def _parts(fonds: str, meta: dict, part: str) -> list[str | None]:
    classes = meta.get("share_classes") or []
    if not part:
        return [meta.get("reference_share") or (classes[0] if classes else None)]
    if part == TOUTES:
        return list(classes) or [None]
    if part in classes:
        return [part]
    raise SourceError(common.SERVICE_LABELS[_SVC], f"{common.base_url(_SVC)}/api/funds", 404,
                      f"pas de part {part} pour {fonds} (parts : {', '.join(classes) or 'aucune'})")


def _one_share(fonds: str, meta: dict, cls: str | None, start: str | None, end: str | None) -> pd.DataFrame:
    params = {"from": start, "to": end, "limit": 20000}
    if cls is None:
        # Fonds sans part déclarée : la VL de référence seule.
        path = f"/api/nav/{fonds}"
        pts = common.get_json(_SVC, path, params).get("points") or []
        rows = [{"date": p["nav_date"], "vl": p["nav"]} for p in pts]
        isin, devise = None, "EUR"
    else:
        path = f"/api/shares/{fonds}/{cls}"
        data = common.get_json(_SVC, path, params)
        pts = data.get("points") or []
        rows = [{"date": p["nav_date"], "vl": p["nav"], "actif_net_part": p.get("net_assets"),
                 "nb_parts": p.get("shares_outstanding"), "nb_parts_estime": p.get("shares_is_derived")} for p in pts]
        isin = data.get("isin") or (meta.get("share_isins") or {}).get(cls)
        devise = data.get("currency") or (meta.get("share_currencies") or {}).get(cls) or "EUR"
    if not rows:
        raise SourceError(common.SERVICE_LABELS[_SVC], f"{common.base_url(_SVC)}{path}", 404,
                          f"aucune VL pour {fonds}{f' part {cls}' if cls else ''} sur la période demandée")
    df = pd.DataFrame(rows)
    df.insert(0, "fonds", fonds)
    df.insert(1, "part", cls or "")
    df.insert(2, "isin", isin)
    df.insert(3, "devise", devise)
    # Le service filtre déjà sur from/to ; on refiltre localement par sûreté (bornes incluses).
    if start:
        df = df[df["date"] >= start]
    if end:
        df = df[df["date"] <= end]
    return df


def _one_fund(fonds: str, part: str, start: str | None, end: str | None) -> pd.DataFrame:
    meta = _fund_meta(fonds)
    frames = []
    for cls in _parts(fonds, meta, part):
        try:
            frames.append(_one_share(fonds, meta, cls, start, end))
        except SourceError as e:
            # « toutes » : une part lancée après la période est omise, pas le fonds entier.
            if part != TOUTES or e.status != 404:
                raise
    if not frames:
        raise SourceError(common.SERVICE_LABELS[_SVC], f"{common.base_url(_SVC)}/api/shares/{fonds}", 404,
                          f"aucune VL pour {fonds} sur la période demandée")
    df = pd.concat(frames, ignore_index=True)
    aum_pts = common.get_json_memo(_SVC, f"/api/funds/{fonds}/aum").get("points") or []
    aum = pd.DataFrame([{"date": p["nav_date"], "encours": p["aum_total"]} for p in aum_pts],
                       columns=["date", "encours"])
    return df.merge(aum, on="date", how="left")


def fetch_vl(params: dict, as_of: str | None):
    requested = common.as_of_or_none(as_of)
    start = params.get("start") or None
    end = params.get("end") or requested
    fonds = str(params.get("fonds") or "").upper()
    part = str(params.get("part") or "").strip().upper()
    codes = [fonds] if fonds else perf_fund_codes()
    frames, sans = [], []
    for c in codes:
        try:
            frames.append(_one_fund(c, part, start, end))
        except SourceError as e:
            # Tous les fonds : un fonds sans VL sur la période (lancé plus tard) ou sans la part demandée est omis
            # et signalé, les autres restent.
            if fonds or e.status != 404:
                raise
            sans.append(c)
    if not frames or all(f.empty for f in frames):
        quelle = f" (part {part.lower() if part == TOUTES else part})" if part else ""
        raise SourceError(common.SERVICE_LABELS[_SVC], f"{common.base_url(_SVC)}/api/shares/{{fonds}}", 404,
                          f"aucune VL ≤ {end} pour {', '.join(codes)}{quelle}")
    df = pd.concat(frames, ignore_index=True)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = None
    df = df[COLUMNS].sort_values(["fonds", "part", "date"], kind="mergesort")
    warnings: list[str] = []
    if sans:
        quoi = f"sans part {part} ou sans VL sur la période" if part and part != TOUTES else "sans VL sur la période"
        warnings.append(f"{quoi}, omis : {', '.join(sans)}")
    if not start:
        df = df.groupby(["fonds", "part"], as_index=False, sort=False).tail(1)
        served = df["date"].max()
        if requested and served != requested:
            warnings.append(f"demandé {requested}, servi {served}")
    else:
        served = df["date"].max()
    df = df.reset_index(drop=True)
    for c in ("vl", "actif_net_part", "nb_parts", "encours"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["nb_parts_estime"] = df["nb_parts_estime"].astype("boolean")
    for c in ("fonds", "part", "isin", "devise", "date"):
        df[c] = df[c].astype("string")
    url = f"{common.base_url(_SVC)}/api/shares/{{fonds}}/{{part}}?from={start or ''}&to={end or ''}"
    return df, Provenance("vl", common.SERVICE_LABELS[_SVC], url, requested, str(served), now_iso(), len(df),
                          warnings=warnings)


register(Source(
    id="vl", label="VL et encours", service="PerformanceService",
    desc="VL officielle par part, avec ISIN, et encours du fonds. Sans date de début : la dernière VL à la date "
         "d'arrêté. Part vide = part de référence du fonds ; « toutes » = une ligne par part.",
    params=(Param("fonds", "str", False, "code du fonds ; vide = tous les fonds actifs", values="fonds",
                  dimension="fonds", all_native=True),
            Param("part", "str", False, "part (I, R, IU…) ; vide = part de référence du fonds ; toutes = chaque part",
                  values="parts"),
            Param("start", "date", False, "début de l'historique (AAAA-MM-JJ, ou origine = toute la période "
                  "disponible) ; vide = dernière VL seulement", origine=True),
            Param("end", "date", False, "fin de l'historique ; vide = date d'arrêté de la requête")),
    columns=(Column("fonds", "str", "code du fonds"),
             Column("part", "str", "part (classe) ; part de référence si le paramètre part est vide"),
             Column("isin", "str", "ISIN de la part"),
             Column("devise", "str", "devise de cotation de la part"),
             Column("date", "date", "date de VL"),
             Column("vl", "float", "valeur liquidative de la part, dans sa devise"),
             Column("actif_net_part", "float", "actif net de la part, EUR"),
             Column("nb_parts", "float", "nombre de parts en circulation"),
             Column("nb_parts_estime", "bool", "nombre de parts estimé (actif net / VL), non publié par le dépositaire"),
             Column("encours", "float", "encours total du fonds, toutes parts, EUR")),
    fetch=fetch_vl, snapshot=True, snapshot_unless="start",
))
