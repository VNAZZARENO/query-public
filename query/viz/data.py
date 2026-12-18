"""Données d'un graphique : chaque requête sauvegardée est exécutée telle qu'elle est (son périmètre de fonds, ses
dates), les résultats sont joints, puis filtrés et complétés par les blocs de préparation.

`columns` décrit le tableau sans rien exécuter (la page s'en sert pour proposer les colonnes) ; `load` l'exécute.

Pour Trame (10/12/2026, Q2) : `inline` donne la définition figée de chaque requête (clé = identifiant, sinon nom), qui
remplace la requête sauvegardée ; `overrides` (`as_of`, `fonds`) remplace la date d'arrêté et le périmètre de TOUTES les
requêtes du graphique. Les deux sont facultatifs : sans eux, rien ne change."""
from __future__ import annotations

import dataclasses
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import pandas as pd

from config import settings
from .. import acces, catalog, engine, saved
from ..cache import TTLCache
from ..catalog import Column
from ..schema import JoinKey, parse_query
from ..steps import StepError, apply_step
from .schema import Measure, QueryRef, VizData
from .shape import NUMERIC, NUMERIC_FNS, VizError

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="viz-data")
DATA_CACHE = TTLCache(settings.cache_ttl_s)
MAX_ROWS = 2_000_000          # garde-fou d'une jointure qui multiplie les lignes


@dataclass
class Columns:
    final: list[Column] = field(default_factory=list)                  # colonnes du tableau du graphique
    errors: list[str] = field(default_factory=list)
    base: list[Column] = field(default_factory=list)                   # colonnes de la requête de départ
    joins: list[dict] = field(default_factory=list)                    # par jointure : {"left": [...], "right": [...]}
    before_steps: list[list[Column]] = field(default_factory=list)     # colonnes avant chaque bloc de préparation


@dataclass
class Dataset:
    df: pd.DataFrame
    columns: list[Column]
    provenance: list[dict]        # [{"query": nom, "items": [provenance d'un appel]}]
    warnings: list[str]
    queries: list[dict]           # [{"id", "name", "n_rows"}]
    from_cache: bool = False
    notes: list[str] = field(default_factory=list)     # dits sous le graphique, sans en faire un avertissement


OVERRIDE_KEYS = ("as_of", "fonds")


def resolve_ref(ref: QueryRef, inline: dict | None = None, overrides: dict | None = None) -> dict:
    """Requête désignée par `ref` : copie en ligne (`inline`, par identifiant puis par nom), sinon requête sauvegardée
    par identifiant, sinon par nom. `overrides` remplace la date d'arrêté et le périmètre de fonds."""
    rec = _inline_ref(ref, inline) or _saved_ref(ref)
    if overrides:
        rec = {**rec, "query": {**rec["query"], **{k: overrides[k] for k in OVERRIDE_KEYS if overrides.get(k) is not None}}}
    return rec


def _inline_ref(ref: QueryRef, inline: dict | None) -> dict | None:
    if not inline:
        return None
    q = inline.get(ref.id) if ref.id else None
    if q is None and ref.name:
        q = inline.get(ref.name)
    if q is None:
        return None
    return {"id": ref.id or ref.name, "name": ref.name or q.get("name") or ref.id, "query": q, "updated_at": saved.revision(q)}


def _saved_ref(ref: QueryRef) -> dict:
    rec = saved.get_saved(ref.id) if ref.id else None
    if rec is None and ref.name:
        hit = next((s for s in saved.list_saved() if s["name"] == ref.name), None)
        rec = saved.get_saved(hit["id"]) if hit else None
    if rec is None:
        raise VizError(f"la requête « {ref.name or ref.id} » n'existe plus")
    return rec


def protections(data: VizData, inline: dict | None = None) -> list[str]:
    """Protections des requêtes du graphique. Une requête disparue est passée : l'exécution la refusera."""
    out: set[str] = set()
    for ref in [data.query] + [j.query for j in data.joins]:
        try:
            out.update(catalog.protections(resolve_ref(ref, inline)["query"]))
        except VizError:
            continue
    return sorted(out)


def _renames(left: list[str], right: list[str], right_keys: list[str], k: int) -> dict[str, str]:
    """Nouveau nom des colonnes de droite déjà présentes à gauche : « x_droite » (1re jointure), « x_droite2 »…"""
    suffix = "_droite" if k == 0 else f"_droite{k + 1}"
    taken, out = set(left), {}
    for c in right:
        if c in right_keys:
            continue
        name = c
        while name in taken:
            name += suffix
        taken.add(name)
        if name != c:
            out[c] = name
    return out


def join_columns(left: list[Column], right: list[Column], on: list[JoinKey], k: int) -> list[Column]:
    keys = [j.right for j in on]
    ren = _renames([c.name for c in left], [c.name for c in right], keys, k)
    return list(left) + [Column(ren.get(c.name, c.name), c.dtype, c.desc) for c in right if c.name not in keys]


def join_frames(left: pd.DataFrame, right: pd.DataFrame, on: list[JoinKey], how: str, k: int) -> pd.DataFrame:
    """Jointure de deux résultats. Les clés de droite ne restent pas ; en jointure « outer », la clé de gauche
    reprend celle de droite pour les lignes présentes à droite seulement."""
    keys = [j.right for j in on]
    tmp = {key: f"__cle{i}" for i, key in enumerate(dict.fromkeys(keys))}
    ren = _renames(list(left.columns), list(right.columns), keys, k)
    right = right.rename(columns={**ren, **tmp})
    out = left.merge(right, how=how, left_on=[j.left for j in on], right_on=[tmp[j.right] for j in on])
    if how == "outer":
        for j in on:
            out[j.left] = out[j.left].combine_first(out[tmp[j.right]])
    return out.drop(columns=list(tmp.values()))


def _compatible(a: str, b: str) -> bool:
    return a == b or (a in NUMERIC and b in NUMERIC)


def _query_columns(ref: QueryRef, errs: list[str], inline=None, overrides=None) -> tuple[str, list[Column]]:
    rec = resolve_ref(ref, inline, overrides)
    try:
        q = parse_query(rec["query"])
    except ValueError as e:
        raise VizError(f"« {rec['name']} » : {e}") from None
    errs.extend(f"« {rec['name']} » : {e}" for e in catalog.validate_query(q))
    return rec["name"], list(catalog.columns_after(q)[-1])


def columns(data: VizData, inline: dict | None = None, overrides: dict | None = None) -> Columns:
    """Colonnes typées du tableau du graphique, sans rien exécuter, et les erreurs de cohérence."""
    out = Columns()
    try:
        _, cols = _query_columns(data.query, out.errors, inline, overrides)
    except VizError as e:
        out.errors.append(str(e))
        return out
    out.base = cols
    for k, j in enumerate(data.joins):
        lab = f"jointure {k + 1}"
        try:
            name, right = _query_columns(j.query, out.errors, inline, overrides)
        except VizError as e:
            out.errors.append(f"{lab} : {e}")
            out.joins.append({"left": cols, "right": []})
            continue
        out.joins.append({"left": cols, "right": right})
        by_l, by_r = {c.name: c for c in cols}, {c.name: c for c in right}
        for key in j.on:
            l, r = by_l.get(key.left), by_r.get(key.right)
            if l is None:
                out.errors.append(f"{lab} : clé inconnue « {key.left} »")
            if r is None:
                out.errors.append(f"{lab} : clé inconnue dans « {name} » : « {key.right} »")
            if l and r and not _compatible(l.dtype, r.dtype):
                out.errors.append(f"{lab} : « {key.left} » ({l.dtype}) et « {key.right} » ({r.dtype}) ne sont pas du même type")
        cols = join_columns(cols, right, j.on, k)
    for i, step in enumerate(data.steps):
        out.before_steps.append(cols)
        out.errors.extend(catalog.check_step(step, cols, f"préparation {i + 1}"))
        cols = catalog.after_step(cols, step)
    out.final = cols
    return out


def check_chart(chart, cols: list[Column]) -> list[str]:
    """Erreurs du graphique au vu des colonnes du tableau : colonne inconnue, mesure ou axe non numérique."""
    by = {c.name: c for c in cols}
    errs: list[str] = []

    def need(name: str | None, what: str, numeric: bool = False) -> Column | None:
        if not name:
            return None
        c = by.get(name)
        if c is None:
            errs.append(f"{what} : colonne inconnue « {name} »")
        elif numeric and c.dtype not in NUMERIC:
            errs.append(f"{what} : « {name} » n'est pas numérique ({c.dtype})")
        return c

    def measure(m: Measure) -> None:
        need(m.col, f"mesure « {m.out} »", numeric=m.fn in NUMERIC_FNS)

    if chart.type in ("bar", "line"):
        x = need(chart.x, "abscisse")
        for m in chart.y:
            measure(m)
        need(chart.series, "série")
        if chart.bucket and x is not None and x.dtype != "date":
            errs.append(f"regroupement des dates : « {chart.x} » n'est pas une date ({x.dtype})")
    elif chart.type == "pie":
        need(chart.x, "catégorie")
        measure(chart.y)
    elif chart.type == "scatter":
        need(chart.x, "abscisse", numeric=True)
        need(chart.y, "ordonnée", numeric=True)
        need(chart.size, "taille", numeric=True)
        need(chart.series, "série")
        need(chart.label, "étiquette")
    elif chart.type == "histogram":
        need(chart.x, "histogramme", numeric=True)
        need(chart.series, "série")
    return errs


def suggest(df: pd.DataFrame, cols: list[Column]) -> dict | None:
    """Premier graphique proposé au vu des données : courbe s'il y a une date qui varie, barres s'il y a une
    catégorie (2 à 60 valeurs), nuage s'il y a deux mesures, sinon comptage ou histogramme."""
    def nunique(name: str) -> int:
        return int(df[name].nunique(dropna=True)) if name in df.columns else 0

    nums = [c.name for c in cols if c.dtype in NUMERIC and nunique(c.name) > 1]
    dates = [c.name for c in cols if c.dtype == "date" and nunique(c.name) >= 3]
    texts = [c.name for c in cols if c.dtype == "str" and 2 <= nunique(c.name) <= 60]
    if dates and nums:
        x = "arrete" if "arrete" in dates else dates[0]
        series = next((t for t in texts if nunique(t) <= 12 and len(df) > nunique(x)), None)
        return {"type": "line", "x": x, "y": [{"col": nums[0], "fn": "sum"}], "series": series}
    if texts and nums:
        x = min(texts, key=nunique) if len(df) > 60 else texts[0]
        return {"type": "bar", "x": x, "y": [{"col": nums[0], "fn": "sum"}]}
    if len(nums) >= 2:
        return {"type": "scatter", "x": nums[0], "y": nums[1]}
    if texts:
        return {"type": "bar", "x": texts[0], "y": [{"fn": "count"}]}
    if nums:
        return {"type": "histogram", "x": nums[0]}
    return None


def _key(data: VizData, recs: list[dict]) -> str:
    """Clé du tableau mémorisé : le graphique et la définition EFFECTIVE de chaque requête (copie en ligne et surcharges
    comprises), pas seulement son identifiant."""
    return json.dumps([data.model_dump(by_alias=True), [[r["id"], r["updated_at"], saved.revision(r["query"])] for r in recs]],
                      sort_keys=True, default=str)


def load(data: VizData, no_cache: bool = False, inline: dict | None = None, overrides: dict | None = None) -> Dataset:
    """Exécute les requêtes (en parallèle, une fois chacune), les joint et applique la préparation.

    Le tableau obtenu est mémorisé (durée du cache des sources) : changer de graphique ne relit rien."""
    recs = [resolve_ref(data.query, inline, overrides)] + [resolve_ref(j.query, inline, overrides) for j in data.joins]
    acces.verifier_contexte(sorted({p for r in recs for p in catalog.protections(r["query"])}))
    key = _key(data, recs)
    if not no_cache:
        hit = DATA_CACHE.get(key)
        if hit is not None:
            return dataclasses.replace(hit, from_cache=True)
    static = columns(data, inline, overrides)
    if static.errors:
        raise VizError(" ; ".join(static.errors))
    uniq = {r["id"]: r for r in recs}                              # une requête employée deux fois n'est lue qu'une fois
    requetes, notes = {}, []
    for i, r in uniq.items():
        q = parse_query(r["query"])
        if q.steps[-1].type == "total":                    # tracé comme une catégorie, il fausserait le graphique
            q = q.model_copy(update={"steps": q.steps[:-1]})
            notes.append(f"Ligne Total de « {r['name']} » non tracée")
        requetes[i] = q
    futures = {i: _POOL.submit(acces.dans_contexte(engine.run, q, no_cache=no_cache)) for i, q in requetes.items()}
    by_id = {i: f.result() for i, f in futures.items()}            # SourceError, StepError et ValueError remontent
    results = [by_id[r["id"]] for r in recs]
    warnings = [f"{uniq[i]['name']} : {w}" for i, res in by_id.items() for w in res.warnings]
    df = results[0].df
    for k, (j, rec, res) in enumerate(zip(data.joins, recs[1:], results[1:])):
        lab, keys_l, keys_r = f"jointure {k + 1}", [x.left for x in j.on], [x.right for x in j.on]
        many = bool(df.duplicated(subset=keys_l).any() and res.df.duplicated(subset=keys_r).any())
        try:
            df = join_frames(df, res.df, j.on, j.how, k)
        except (ValueError, KeyError) as e:
            raise VizError(f"{lab} avec « {rec['name']} » : {e}") from e
        if len(df) > MAX_ROWS:
            raise VizError(f"{lab} avec « {rec['name']} » : {len(df)} lignes, la clé multiplie les lignes ; ajouter une clé de jointure")
        if len(df) == 0:
            warnings.append(f"{lab} : aucune ligne commune avec « {rec['name']} » sur {', '.join(keys_l)}")
        elif many:
            warnings.append(f"{lab} : la clé ({', '.join(keys_l)}) se répète des deux côtés, des lignes sont multipliées "
                            f"({len(df)} lignes après la jointure) ; les sommes peuvent compter une valeur plusieurs fois")
    for i, step in enumerate(data.steps):
        try:
            df = apply_step(df, step)
        except StepError as e:
            raise VizError(f"préparation {i + 1} : {e}") from e
    ds = Dataset(df.reset_index(drop=True), static.final,
                 [{"query": r["name"], "items": [p.to_dict() for p in res.provenance]} for r, res in zip(recs, results)],
                 warnings, [{"id": r["id"], "name": r["name"], "n_rows": int(len(res.df))} for r, res in zip(recs, results)], notes=notes)
    DATA_CACHE.set(key, ds)
    return ds
