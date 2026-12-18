"""Exécution d'une requête : validation, collecte parallèle des sources, enchaînement des blocs."""
from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import pandas as pd

from config import settings
from . import acces, catalog, dimensions
from .cache import TTLCache
from .provenance import Provenance, SourceError
from .schema import Pipeline, Query, SourceStep
from .sources import common
from .steps import apply_step

log = logging.getLogger("query.engine")
SOURCE_CACHE = TTLCache(settings.cache_ttl_s)
_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="query-src")


@dataclass
class Result:
    df: pd.DataFrame
    provenance: list[Provenance] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # bloc du pipeline principal (1 = source) que chaque avertissement concerne ; une source jointe = son bloc Joindre
    warning_blocks: list[int | None] = field(default_factory=list)
    rows_after: list[int] = field(default_factory=list)       # lignes après chaque bloc du pipeline principal
    branch_rows: dict[str, int] = field(default_factory=dict)  # "N" (bloc N = jointure) -> lignes de la partie droite


def _cache_key(step: SourceStep, as_of: str) -> str:
    return json.dumps([step.source, step.params, as_of], sort_keys=True, default=str)


def fetch_source(step: SourceStep, as_of: str, no_cache: bool = False):
    key = _cache_key(step, as_of)
    if not no_cache:
        hit = SOURCE_CACHE.get(key)
        if hit is not None:
            df, prov = hit
            prov2 = Provenance(**{**prov.to_dict(), "from_cache": True})
            return df.copy(), prov2
    df, prov = catalog.get_source(step.source).fetch(step.params, as_of)
    SOURCE_CACHE.set(key, (df, prov))
    return df.copy(), prov


def _execute(pipeline: Pipeline, fetched: dict[int, pd.DataFrame], warnings: list[str],
             label: str = "", rows_after: list[int] | None = None, branch_rows: dict[str, int] | None = None) -> pd.DataFrame:
    df = fetched[id(pipeline.steps[0])]
    if rows_after is not None:
        rows_after.append(len(df))
    for i, step in enumerate(pipeline.steps[1:], start=2):
        if step.type == "join":
            right = _execute(step.right, fetched, warnings, f"{label}bloc {i}, jointure, ")
            if branch_rows is not None:
                branch_rows[str(i)] = len(right)
            df = apply_step(df, step, right=right)
            if len(df) == 0:
                keys = ", ".join(k.left for k in step.on)
                warnings.append(f"{label}bloc {i} : 0 ligne après la jointure sur {keys}")
        else:
            df = apply_step(df, step)
        if rows_after is not None:
            rows_after.append(len(df))
    return df


_BLOC = re.compile(r"^bloc (\d+)")


def _blocks(pipeline: Pipeline, top: int | None = None, out: dict[int, int] | None = None) -> dict[int, int]:
    """id(bloc source) -> numéro du bloc du pipeline principal qui le porte (le bloc Joindre pour une source jointe)."""
    out = {} if out is None else out
    for i, s in enumerate(pipeline.steps, start=1):
        if s.type == "source":
            out[id(s)] = top or i
        elif s.type == "join":
            _blocks(s.right, top or i, out)
    return out


def _outcome(future):
    try:
        return future.result()
    except SourceError as e:
        return e


def run(query: Query, *, no_cache: bool = False, fetch=fetch_source) -> Result:
    errors = catalog.validate_query(query)
    if errors:
        raise ValueError(" ; ".join(errors))
    acces.verifier_contexte(catalog.protections(query))      # avant les caches, communs à tous
    if no_cache:
        common.clear_memo()                    # listes de fonds et de dates relues elles aussi
    query = dimensions.resolve(query)          # dates relatives -> dates
    steps = query.source_steps()
    # Chaque bloc source se déplie en appels élémentaires (un par fonds du périmètre), tous lus en parallèle.
    plans = {id(s): dimensions.expand(s, query) for s in steps}
    total = sum(len(p) for p in plans.values())
    if total > settings.max_fanout:
        detail = ", ".join(f"{s.source} {len(plans[id(s)])}" for s in steps)
        raise ValueError(f"{total} lectures pour cette requête ({detail}), plafond {settings.max_fanout} ; "
                         "réduire la période, le pas ou le périmètre de fonds")
    futures = {id(s): [_POOL.submit(acces.dans_contexte(fetch, c.step, c.as_of, no_cache)) for c in plans[id(s)]] for s in steps}
    fetched: dict[int, pd.DataFrame] = {}
    provenance: list[Provenance] = []
    warnings: list[str] = []
    where: list[int | None] = []
    block_of = _blocks(query)
    for s in steps:                             # la première SourceError remonte telle quelle
        df, provs, notes = dimensions.combine(plans[id(s)], [_outcome(f) for f in futures[id(s)]])
        fetched[id(s)] = df
        provenance.extend(provs)
        warnings.extend(f"{s.source} : {w}" for w in notes)
        where.extend(block_of[id(s)] for _ in notes)
    rows_after: list[int] = []
    branch_rows: dict[str, int] = {}
    df = _execute(query, fetched, warnings, rows_after=rows_after, branch_rows=branch_rows)
    for w in warnings[len(where):]:             # avertissements des blocs eux-mêmes : « bloc N : … »
        m = _BLOC.match(w)
        where.append(int(m.group(1)) if m else None)
    return Result(df.reset_index(drop=True), provenance, warnings, where, rows_after, branch_rows)
