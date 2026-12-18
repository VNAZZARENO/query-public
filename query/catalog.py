"""Catalogue des sources (colonnes typées, paramètres) et validation statique d'une requête.

`columns_after` reproduit, sans exécuter, l'effet de chaque bloc sur les colonnes : l'éditeur s'en sert
pour proposer les bonnes colonnes à chaque étape, Ask pour connaître le vocabulaire, le moteur pour refuser
une requête incohérente avant tout appel réseau.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

import pandas as pd

from . import dates
from .provenance import Provenance
from .schema import AGG_FNS, OPS, Pipeline, Query

Dtype = Literal["str", "float", "int", "date", "bool"]
FetchFn = Callable[[dict, str | None], tuple[pd.DataFrame, Provenance]]

NUMERIC = {"float", "int"}
TEXT_ONLY_OPS = {"contains"}
ORDER_OPS = {">", ">=", "<", "<="}
NUMERIC_AGGS = {"sum", "mean"}
STEP_TYPES = ("source", "filter", "select", "compute", "sort", "limit", "group", "window", "total", "join")


@dataclass(frozen=True)
class Column:
    name: str
    dtype: Dtype
    desc: str = ""


@dataclass(frozen=True)
class Param:
    name: str
    dtype: Dtype
    required: bool
    desc: str
    values: str | None = None      # clé d'une liste de valeurs servie par /api/values/{values}
    default: object = None
    # Dimension « fonds » : le paramètre vide hérite du périmètre de la requête et admet plusieurs fonds ou « tous ».
    # Le moteur répète alors la source, un appel par fonds (voir query/dimensions.py).
    dimension: str | None = None
    all_values: Callable[[], list[str]] | None = None   # liste des fonds que couvre « tous » pour cette source
    all_native: bool = False       # « tous » = paramètre vide, la source rend déjà tous les fonds en un appel
    list_native: bool = False      # la source prend la liste entière en un appel (« FUND_A, FUND_B »)
    origine: bool = False          # date de début qui admet « origine » (toute la période disponible)


@dataclass(frozen=True)
class Source:
    id: str
    label: str
    service: str
    desc: str
    params: tuple[Param, ...]
    columns: tuple[Column, ...]
    fetch: FetchFn
    # Source « photo » : son contenu est celui d'une date d'arrêté. Sur une série d'arrêtés, le moteur la lit à chaque
    # date et ajoute la colonne « arrete ». `snapshot_unless` : paramètre qui, rempli, en fait une source de période
    # (vl avec une date de début rend un historique).
    snapshot: bool = False
    snapshot_unless: str | None = None
    # Donnée sous mot de passe (« mandates ») : lue seulement avec le jeton de la personne (query/acces.py).
    protection: str | None = None

    def is_snapshot(self, params: dict) -> bool:
        return self.snapshot and not (self.snapshot_unless and params.get(self.snapshot_unless) not in (None, ""))

    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "service": self.service, "desc": self.desc,
                "protection": self.protection,
                "snapshot": self.snapshot, "snapshot_unless": self.snapshot_unless,
                "params": [{"name": p.name, "dtype": p.dtype, "required": p.required, "desc": p.desc,
                            "values": p.values, "default": p.default, "dimension": p.dimension,
                            "origine": p.origine} for p in self.params],
                "columns": [{"name": c.name, "dtype": c.dtype, "desc": c.desc} for c in self.columns]}


SOURCES: dict[str, Source] = {}


def register(source: Source) -> Source:
    SOURCES[source.id] = source
    return source


def get_source(source_id: str) -> Source:
    return SOURCES[source_id]


def _sources_de(requete) -> list[str]:
    if not isinstance(requete, dict):
        return [s.source for s in requete.source_steps()]
    out: list[str] = []
    for s in requete.get("steps") or []:
        if s.get("type") == "source":
            out.append(s.get("source"))
        elif s.get("type") == "join":
            out.extend(_sources_de(s.get("right") or {}))
    return out


def protections(requete) -> list[str]:
    """Protections des sources d'une requête (objet ou JSON enregistré), jointures comprises."""
    trouvees = (SOURCES[s].protection for s in _sources_de(requete) if s in SOURCES)
    return sorted({p for p in trouvees if p})


def catalog_dict() -> dict:
    return {"sources": [s.to_dict() for s in SOURCES.values()], "ops": list(OPS), "agg_fns": list(AGG_FNS),
            "step_types": list(STEP_TYPES), "date_tokens": dates.TOKENS}


# ---------------------------------------------------------------------------------------------------
# Inférence des colonnes
# ---------------------------------------------------------------------------------------------------

def _agg_dtype(fn: str, col: Column) -> Dtype:
    if fn in ("count", "nunique"):
        return "int"
    if fn == "mean":
        return "float"
    return col.dtype


def _after(cols: list[Column], step, ctx: Query | None = None) -> list[Column]:
    by_name = {c.name: c for c in cols}
    if step.type in ("filter", "sort", "limit", "total"):
        return cols
    if step.type == "select":
        kept = [by_name[n] for n in step.cols if n in by_name] if step.cols else list(cols)
        return [Column(step.rename.get(c.name, c.name), c.dtype, c.desc) for c in kept]
    if step.type == "compute":
        return [c for c in cols if c.name != step.as_] + [Column(step.as_, "float", f"= {step.expr}")]
    if step.type == "window":
        what = "part en % du total" if step.fn == "part" else "rang"
        par = f" par {', '.join(step.by)}" if step.by else ""
        return [c for c in cols if c.name != step.as_] + [Column(step.as_, "float" if step.fn == "part" else "int", f"{what} de {step.col}{par}")]
    if step.type == "group":
        out = [by_name[n] for n in step.by if n in by_name]
        for a in step.aggs:
            src = by_name.get(a.col, Column(a.col, "float"))
            out.append(Column(a.out, _agg_dtype(a.fn, src), f"{a.fn}({a.col})"))
        return out
    if step.type == "join":
        right_cols = columns_after(step.right, ctx)[-1]
        right_keys = {k.right for k in step.on}
        left_names = {c.name for c in cols}
        out = list(cols)
        for c in right_cols:
            if c.name in right_keys:
                continue
            out.append(Column(f"{c.name}_droite", c.dtype, c.desc) if c.name in left_names else c)
        return out
    raise ValueError(f"bloc inconnu : {step.type}")


def after_step(cols: list[Column], step, ctx: Query | None = None) -> list[Column]:
    """Colonnes après un bloc (hors source), au vu des colonnes avant lui."""
    return _after(cols, step, ctx)


ARRETE = Column("arrete", "date", "date d'arrêté demandée (série d'arrêtés)")


def in_series(step, ctx: Query | None) -> bool:
    """Le bloc source est lu à chaque arrêté de la série : requête en série, source photo, pas d'arrêté propre."""
    src = SOURCES.get(step.source)
    return bool(ctx is not None and ctx.arretes and src and step.as_of is None and src.is_snapshot(step.params))


def columns_after(pipeline: Pipeline, ctx: Query | None = None) -> list[list[Column]]:
    """Colonnes disponibles après chaque bloc. Une source inconnue donne une liste vide.

    `ctx` = la requête entière quand `pipeline` est une source jointe : la série d'arrêtés ajoute « arrete »."""
    if ctx is None and isinstance(pipeline, Query):
        ctx = pipeline
    first = pipeline.steps[0]
    src = SOURCES.get(first.source)
    cols: list[Column] = list(src.columns) if src else []
    if in_series(first, ctx):
        cols = [ARRETE] + cols
    out = [cols]
    for step in pipeline.steps[1:]:
        cols = _after(cols, step, ctx)
        out.append(cols)
    return out


# ---------------------------------------------------------------------------------------------------
# Validation statique
# ---------------------------------------------------------------------------------------------------

def check_step(step, before: list[Column], label: str, ctx: Query | None = None) -> list[str]:
    """Erreurs d'un bloc (hors source) au vu des colonnes disponibles juste avant lui. `label` = « bloc 3 ».

    Sert à la validation d'une requête et à celle de la préparation d'un graphique (query/viz/data.py)."""
    errs: list[str] = []
    cols = {c.name: c for c in before}

    def need(name: str, what: str = "colonne") -> Column | None:
        c = cols.get(name)
        if c is None:
            errs.append(f"{label} : {what} inconnue « {name} »")
        return c

    if step.type == "filter":
        for cl in step.where:
            c = need(cl.col)
            if c is None:
                continue
            if cl.op in TEXT_ONLY_OPS and c.dtype != "str":
                errs.append(f"{label} : « {cl.op} » ne s'applique pas à une colonne {c.dtype} ({c.name})")
            if cl.op in ORDER_OPS and c.dtype == "bool":
                errs.append(f"{label} : « {cl.op} » ne s'applique pas à une colonne bool ({c.name})")
    elif step.type == "select":
        for n in step.cols:
            need(n)
        for n in step.rename:
            if n not in cols and n not in step.cols:
                need(n)
    elif step.type == "compute":
        from .expr import ExprError, check_syntax, referenced_columns
        try:
            check_syntax(step.expr)
            for n in referenced_columns(step.expr):
                c = need(n)
                if c is not None and c.dtype not in NUMERIC:
                    errs.append(f"{label} : « {n} » n'est pas numérique dans l'expression")
        except ExprError as e:
            errs.append(f"{label} : expression invalide ({e})")
    elif step.type == "sort":
        for k in step.by:
            need(k.col)
    elif step.type == "group":
        for n in step.by:
            need(n)
        for a in step.aggs:
            c = need(a.col)
            if c is not None and a.fn in NUMERIC_AGGS and c.dtype not in NUMERIC:
                errs.append(f"{label} : « {a.fn} » ne s'applique pas à une colonne {c.dtype} ({c.name})")
    elif step.type == "window":
        c = need(step.col)
        if c is not None and c.dtype not in NUMERIC:
            errs.append(f"{label} : « {step.fn} » ne s'applique pas à une colonne {c.dtype} ({c.name})")
        for n in step.by:
            need(n)
    elif step.type == "total":
        for n in step.cols:
            c = need(n)
            if c is not None and c.dtype not in NUMERIC:
                errs.append(f"{label} : « {n} » n'est pas numérique, pas de total possible")
        for n in step.labels:
            c = need(n)
            if c is not None and c.dtype != "str":
                errs.append(f"{label} : le libellé du total se met dans une colonne texte, pas dans « {n} »")
    elif step.type == "join":
        errs.extend(_validate_pipeline(step.right, f"{label}, jointure, ", ctx))
        right_cols = {c.name for c in columns_after(step.right, ctx)[-1]}
        for k in step.on:
            need(k.left, "clé de jointure gauche")
            if k.right not in right_cols:
                errs.append(f"{label} : clé de jointure droite inconnue « {k.right} »")
    return errs


def _validate_pipeline(pipeline: Pipeline, offset_label: str = "", ctx: Query | None = None) -> list[str]:
    errs: list[str] = []
    label = lambda i: f"{offset_label}bloc {i + 1}"  # noqa: E731
    first = pipeline.steps[0]
    src = SOURCES.get(first.source)
    if src is None:
        return [f"{label(0)} : source inconnue « {first.source} »"]
    known = {p.name: p for p in src.params}
    scope = ctx.fonds if ctx is not None else None
    for p in src.params:
        value = first.params.get(p.name)
        if value in (None, "", []):
            if p.required and not (p.dimension == "fonds" and scope):
                errs.append(f"{label(0)} : paramètre « {p.name} » requis"
                            + (" (ou un périmètre de fonds sur la requête)" if p.dimension == "fonds" else ""))
        elif p.dtype == "date" and not (dates.is_date_expr(value) or (p.origine and value == dates.ORIGINE)):
            errs.append(f"{label(0)} : « {p.name} » attend une date AAAA-MM-JJ ou une date relative, reçu « {value} »")
    for k in first.params:
        if k not in known:
            errs.append(f"{label(0)} : paramètre inconnu « {k} »")

    if first.as_of is not None and not src.snapshot:
        errs.append(f"{label(0)} : « {src.id} » n'est pas lue à une date d'arrêté, l'arrêté propre au bloc ne s'applique pas")
    cols_by_step = columns_after(pipeline, ctx)
    for i, step in enumerate(pipeline.steps[1:], start=1):
        if step.type == "total":
            if offset_label:
                errs.append(f"{label(i)} : pas de bloc Total dans une requête jointe")
            elif i != len(pipeline.steps) - 1:
                errs.append(f"{label(i)} : le bloc Total doit être le dernier, sinon il compterait comme une ligne")
        errs.extend(check_step(step, cols_by_step[i - 1], label(i), ctx))
    return errs


def validate_query(query: Query) -> list[str]:
    """Liste d'erreurs lisibles, vide si la requête est cohérente avec le catalogue."""
    return _validate_pipeline(query, ctx=query)
