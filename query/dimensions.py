"""Dimensions d'une requête : périmètre de fonds, dates relatives, série d'arrêtés.

Une dimension est un réglage de la requête, hérité par les sources et surchargeable dans un bloc source. Les
connecteurs restent mono-fonds et mono-date : ce module déplie un bloc source en appels élémentaires (un fonds et un
arrêté chacun), le moteur les lit en parallèle, puis `combine` empile les résultats et rend la provenance appel par appel.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import re
from dataclasses import dataclass

import pandas as pd

from config import settings
from . import catalog, dates
from .provenance import Provenance, SourceError
from .schema import TOUS, Arretes, Pipeline, Query, SourceStep, fund_scope


@dataclass(frozen=True)
class Call:
    step: SourceStep     # bloc source concret : un seul fonds (ou la liste entière si la source la prend d'un coup)
    as_of: str
    scope: str = ""      # fonds de l'appel, vide si la source n'est pas répétée sur plusieurs fonds
    arrete: str = ""     # arrêté demandé quand la source est lue sur une série d'arrêtés
    optional: bool = False   # sans donnée (404), l'appel est omis avec un avertissement au lieu d'échouer
    key: str | None = ""     # fonds nommé par la requête (au moins une lecture doit aboutir) ; None = venu de « tous »


def fund_param(source: catalog.Source | None) -> catalog.Param | None:
    return next((p for p in source.params if p.dimension == "fonds"), None) if source else None


# ---------------------------------------------------------------------------------------------------
# Dates relatives et séries d'arrêtés
# ---------------------------------------------------------------------------------------------------

def _resolve_pipeline(pipeline: Pipeline, ref: dt.date) -> None:
    for step in pipeline.steps:
        if step.type == "join":
            _resolve_pipeline(step.right, ref)
        elif step.type == "source":
            if dates.is_relative(step.as_of):
                step.as_of = dates.resolve(step.as_of, ref)
            src = catalog.SOURCES.get(step.source)
            for p in (src.params if src else ()):
                v = step.params.get(p.name)
                if p.dtype == "date" and (dates.is_relative(v) or (p.origine and v == dates.ORIGINE)):
                    step.params[p.name] = dates.resolve(v, ref)


def arretes_dates(arretes: Arretes, ref: dt.date) -> list[str]:
    """Dates d'une série d'arrêtés, croissantes et sans doublon. `ref` = arrêté de la requête, ou aujourd'hui."""
    if arretes.dates:
        return sorted({dates.resolve(d, ref) for d in arretes.dates})
    debut = dt.date.fromisoformat(dates.resolve(arretes.debut, ref))
    fin = dt.date.fromisoformat(dates.resolve(arretes.fin, ref)) if arretes.fin else ref
    return dates.series(debut, fin, arretes.pas)


def resolve(query: Query, today: dt.date | None = None) -> Query:
    """Copie concrète de la requête : dates relatives remplacées par leur date, série d'arrêtés dépliée en dates."""
    q = query.model_copy(deep=True)
    q.as_of = dates.resolve_as_of(q.as_of, today)
    ref = dates.reference(q.as_of, today)
    _resolve_pipeline(q, ref)
    if q.arretes is not None:
        q.arretes = Arretes(dates=arretes_dates(q.arretes, ref))
    return q


def _relative_exprs(pipeline: Pipeline) -> list[str]:
    out: list[str] = []
    for step in pipeline.steps:
        if step.type == "join":
            out.extend(_relative_exprs(step.right))
        elif step.type == "source":
            out.extend(v for v in [step.as_of, *step.params.values()] if dates.is_relative(v))
    return out


def resolved_dates(query: Query, today: dt.date | None = None) -> dict[str, str]:
    """Date relative -> date résolue, pour toutes celles que la requête emploie (affichage de l'éditeur)."""
    out: dict[str, str] = {}
    if dates.is_relative(query.as_of):
        out[query.as_of] = dates.resolve_as_of(query.as_of, today)
    ref = dates.reference(query.as_of, today)
    exprs = _relative_exprs(query)
    if query.arretes is not None:
        exprs += [v for v in [query.arretes.debut, query.arretes.fin, *query.arretes.dates] if dates.is_relative(v)]
    for expr in exprs:
        out.setdefault(expr, dates.resolve(expr, ref))
    return out


def resolved_arretes(query: Query, today: dt.date | None = None) -> list[str] | None:
    """Dates de la série d'arrêtés de la requête (None sans série) ; ValueError si elle est vide."""
    if query.arretes is None:
        return None
    return arretes_dates(query.arretes, dates.reference(query.as_of, today))


# ---------------------------------------------------------------------------------------------------
# Dépliage d'un bloc source : fonds × arrêtés
# ---------------------------------------------------------------------------------------------------

def scope_of(step: SourceStep, query: Query) -> list[str] | str | None:
    """Périmètre du bloc : sa propre valeur si elle est saisie, sinon celui de la requête. None = aucun."""
    p = fund_param(catalog.SOURCES.get(step.source))
    if p is None:
        return None
    return fund_scope(step.params.get(p.name)) or query.fonds


def _funds(step: SourceStep, query: Query) -> list[tuple[object, str, bool, str | None]]:
    """[(valeur du paramètre fonds, étiquette, venu de « tous », fonds nommé)] ; une entrée = un appel par arrêté."""
    p = fund_param(catalog.SOURCES.get(step.source))
    scope = scope_of(step, query)
    if p is None or scope is None:
        return [(None, "", False, "")]
    tous = scope == TOUS
    if tous:
        if p.all_native:
            return [(None, "", False, "")]
        if p.all_values is None:
            raise ValueError(f"{step.source} : « tous » n'est pas disponible, indiquer les fonds")
        scope = [str(c).upper() for c in p.all_values()]
        if not scope:
            raise ValueError(f"{step.source} : aucun fonds connu du service")
    if p.list_native:
        return [(", ".join(scope), ", ".join(scope) if len(scope) > 1 else "", False, "")]
    if len(scope) == 1 and not tous:
        return [(scope[0], "", False, scope[0])]
    return [(code, code, tous, None if tous else code) for code in scope]


def expand(step: SourceStep, query: Query) -> list[Call]:
    """Appels élémentaires d'un bloc source (`query` déjà résolue). Peut lire la liste des fonds du service (« tous »)."""
    p = fund_param(catalog.SOURCES.get(step.source))
    if step.as_of is not None:                       # arrêté propre au bloc
        when = [(step.as_of, "")]
    elif catalog.in_series(step, query):             # source photo sur une série d'arrêtés
        when = [(d, d) for d in query.arretes.dates]
    else:
        when = [(query.as_of, "")]
    funds = _funds(step, query)
    n = len(funds) * len(when)
    if n > settings.max_fanout:
        raise ValueError(f"{step.source} : {len(funds)} fonds × {len(when)} arrêtés = {n} lectures, plafond {settings.max_fanout} ; "
                         "réduire la période, le pas ou le périmètre de fonds")

    def concrete(value) -> SourceStep:
        params = dict(step.params)
        if p is not None:
            params.pop(p.name, None)
            if value not in (None, ""):
                params[p.name] = value
        return step.model_copy(update={"params": params})

    return [Call(concrete(value), as_of, label, arrete, optional=tous or len(when) > 1, key=key)
            for value, label, tous, key in funds for as_of, arrete in when]


# ---------------------------------------------------------------------------------------------------
# Empilement des résultats
# ---------------------------------------------------------------------------------------------------

_GLIDE = re.compile(r"^demandé \d{4}-\d{2}-\d{2}, servi \d{4}-\d{2}-\d{2}$")
GLIDE_DAYS = 5        # sur une série, un arrêté servi jusqu'à 5 jours plus tôt (week-end, férié) ne se signale pas
MAX_NOTES = 6
_EXAMPLES = 4


def _grouped(pairs: list[tuple[str, str]]) -> list[str]:
    """[(lecture, message)] -> un message par texte distinct, suivi des lectures concernées."""
    by_msg: dict[str, list[str]] = {}
    for label, msg in pairs:
        by_msg.setdefault(msg, []).append(label)
    out = [f"{msg} ({', '.join(x for x in labels if x)})" if any(labels) else msg for msg, labels in by_msg.items()]
    if len(out) > MAX_NOTES:
        out = out[:MAX_NOTES - 1] + [f"{len(out) - MAX_NOTES + 1} autres avertissements de lecture (détail en provenance)"]
    return out


def _some(items: list[str]) -> str:
    return " ; ".join(items[:_EXAMPLES]) + (" ; …" if len(items) > _EXAMPLES else "")


def _stale(prov: Provenance) -> bool:
    try:
        gap = dt.date.fromisoformat(prov.requested_date) - dt.date.fromisoformat(prov.served_date)
    except (TypeError, ValueError):
        return False
    return gap.days > GLIDE_DAYS


def combine(calls: list[Call], outcomes: list) -> tuple[pd.DataFrame, list[Provenance], list[str]]:
    """Empile les résultats des appels d'un bloc source.

    `outcomes[i]` est le (DataFrame, Provenance) de `calls[i]`, ou la SourceError qu'il a levée. Rend le tableau,
    une provenance par appel servi et les avertissements du bloc (sans le nom de la source).

    Une lecture facultative sans donnée (404) est omise et signalée : fonds venu de « tous », ou arrêté d'une série
    (un fonds lancé en cours de période n'a rien avant). Un fonds nommé doit aboutir au moins une fois ; toute autre
    erreur remonte. Sur une série, la colonne « arrete » porte la date demandée."""
    serie = any(c.arrete for c in calls)
    frames, provs, omitted, notes, stale = [], [], [], [], []
    served_keys: set = set()
    for call, out in zip(calls, outcomes):
        label = " ".join(x for x in (call.scope, call.arrete) if x)
        if isinstance(out, SourceError):
            if call.optional and out.status == 404:
                omitted.append((call, label, out))
                continue
            raise out
        df, prov = out
        if serie:
            df.insert(0, "arrete", pd.Series(call.arrete, index=df.index, dtype="string"))
        frames.append(df)
        served_keys.add(call.key)
        provs.append(dataclasses.replace(prov, scope=call.scope, arrete=call.arrete) if label else prov)
        for w in prov.warnings:
            if serie and _GLIDE.match(w):        # glissement attendu sur une série : signalé seulement s'il est long
                if _stale(prov):
                    stale.append(f"{label} servi au {prov.served_date}")
            else:
                notes.append((label, w))
    for call, _, err in omitted:                 # un fonds nommé sans aucune lecture aboutie reste une erreur
        if call.key is not None and call.key not in served_keys:
            raise err
    if not frames:
        raise omitted[0][2]
    warnings = _grouped(notes)
    if stale:
        n = len(stale)
        warnings.append(f"{n} arrêté{'s' if n > 1 else ''} servi{'s' if n > 1 else ''} plus de {GLIDE_DAYS} jours avant la date demandée : {_some(stale)}")
    if omitted and serie:
        n = len(omitted)
        warnings.append(f"{n} lecture{'s' if n > 1 else ''} sans donnée, omise{'s' if n > 1 else ''} : "
                        + _some([f"{lab} ({e.message})" for _, lab, e in omitted]))
    elif omitted:
        warnings.append(f"{len(omitted)} fonds sans donnée, omis : " + " ; ".join(f"{lab} ({e.message})" for _, lab, e in omitted))
    by_arrete: dict[str, dict[str, list[str]]] = {}
    for p in provs:
        if p.scope and p.served_date:
            by_arrete.setdefault(p.arrete, {}).setdefault(p.served_date, []).append(p.scope)
    split = {a: d for a, d in by_arrete.items() if len(d) > 1}
    if split and serie:
        warnings.append(f"dates servies différentes selon les fonds pour {len(split)} arrêtés sur {len(by_arrete)} (détail en provenance)")
    elif split:
        warnings.append("dates servies différentes selon les fonds : "
                        + " ; ".join(f"{d} ({', '.join(s)})" for d, s in sorted(split[""].items(), reverse=True)))
    df = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
    return df, provs, warnings
