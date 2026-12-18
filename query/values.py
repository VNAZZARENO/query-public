"""Valeurs réellement prises par une colonne à un point du pipeline : suggestions des filtres de l'éditeur
et alignement des filtres composés par Ask (« France » → « FR » quand la colonne contient des codes).

Les blocs en amont sont rejoués (sources servies par le cache de l'engine) ; le filtre lui-même n'est pas appliqué."""
from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass, field

from . import acces, catalog, engine
from .provenance import SourceError
from .schema import Pipeline, Query
from .steps import StepError

log = logging.getLogger("query.values")

CHECKED_OPS = {"==", "!=", "in", "not_in", "contains"}

# Noms usuels (français, anglais) et codes non ISO → code ISO 3166 alpha-2. Utilisés seulement si le code
# figure dans la colonne : une colonne de noms de pays garde « France ».
_COUNTRIES = {
    "FR": ["france"], "DE": ["allemagne", "germany", "deutschland"], "GB": ["royaume-uni", "royaume uni", "uk",
    "united kingdom", "grande-bretagne", "grande bretagne", "great britain", "angleterre", "england"],
    "NL": ["pays-bas", "pays bas", "netherlands", "hollande", "holland"], "BE": ["belgique", "belgium"],
    "LU": ["luxembourg"], "CH": ["suisse", "switzerland"], "AT": ["autriche", "austria"], "IT": ["italie", "italy"],
    "ES": ["espagne", "spain"], "PT": ["portugal"], "IE": ["irlande", "ireland"], "DK": ["danemark", "denmark"],
    "SE": ["suede", "sweden"], "NO": ["norvege", "norway"], "FI": ["finlande", "finland"], "IS": ["islande", "iceland"],
    "PL": ["pologne", "poland"], "CZ": ["republique tcheque", "tchequie", "czech republic", "czechia"],
    "HU": ["hongrie", "hungary"], "GR": ["grece", "greece", "el"], "US": ["etats-unis", "etats unis", "usa",
    "united states", "amerique"], "CA": ["canada"], "MX": ["mexique", "mexico"], "BR": ["bresil", "brazil"],
    "JP": ["japon", "japan"], "CN": ["chine", "china"], "HK": ["hong kong", "hong-kong"], "KR": ["coree du sud",
    "south korea", "coree"], "TW": ["taiwan"], "IN": ["inde", "india"], "AU": ["australie", "australia"],
    "SG": ["singapour", "singapore"], "IL": ["israel"], "ZA": ["afrique du sud", "south africa"],
    "JE": ["jersey"], "GG": ["guernesey", "guernsey"], "BM": ["bermudes", "bermuda"], "KY": ["iles caimans",
    "cayman islands"],
}


def fold(v) -> str:
    """Comparaison sans casse, sans accents ni espaces de bord."""
    t = unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode()
    return " ".join(t.casefold().split())


_ALIAS = {fold(name): code for code, names in _COUNTRIES.items() for name in names}


def value_counts(query: Query, col: str) -> tuple[int, list[tuple[str, int]]]:
    """(lignes, [(valeur, n)]) de « col » en fin de « query », par fréquence décroissante puis alphabétique."""
    df = engine.run(query).df
    if col not in df.columns:
        raise StepError(f"colonne inconnue « {col} »")
    s = df[col].dropna().astype(str)
    s = s[s.str.strip() != ""]
    return len(df), sorted(s.value_counts().items(), key=lambda kv: (-kv[1], kv[0].lower()))


def match(value, present: list[str]) -> str | None:
    """Valeur présente qui correspond à « value » : identique sans casse ni accents, ou code d'un nom de pays."""
    by_fold = {}
    for p in present:
        by_fold.setdefault(fold(p), p)
    f = fold(value)
    if f in by_fold:
        return by_fold[f]
    code = _ALIAS.get(f)
    if code and fold(code) in by_fold:
        return by_fold[fold(code)]
    if code and present and all(len(p) == 2 and p.isalpha() and p.isupper() for p in present):
        return code   # colonne de codes pays où ce pays n'apparaît pas : le code reste juste (0 ligne)
    return None


@dataclass
class Alignment:
    query: Query
    fixed: list[str] = field(default_factory=list)       # remplacements faits, lisibles
    unresolved: list[str] = field(default_factory=list)  # valeurs absentes sans correspondance, avec exemples


def _filters(pipeline: Pipeline, ctx: Query, label: str = ""):
    """(préfixe exécutable, libellé, clause) pour chaque clause texte à vérifier, sous-pipelines compris.
    Le préfixe garde les réglages de la requête (date d'arrêté, périmètre de fonds)."""
    cols_by_step = catalog.columns_after(pipeline, ctx)
    for i, step in enumerate(pipeline.steps):
        if step.type == "join":
            yield from _filters(step.right, ctx, f"{label}bloc {i + 1}, jointure, ")
        if step.type != "filter":
            continue
        dtypes = {c.name: c.dtype for c in cols_by_step[i - 1]}
        for cl in step.where:
            if cl.op in CHECKED_OPS and dtypes.get(cl.col) == "str" and cl.value not in (None, "", []):
                yield ctx.model_copy(update={"name": "prefix", "steps": pipeline.steps[:i]}), f"{label}bloc {i + 1}", cl


def align(query: Query, examples: int = 40) -> Alignment:
    """Remplace dans les filtres texte les valeurs absentes de la colonne par leur correspondance présente ;
    liste celles qui n'en ont pas. Une source indisponible laisse la clause telle quelle."""
    q = query.model_copy(deep=True)
    out = Alignment(q)
    memo: dict[str, list[tuple[str, int]] | None] = {}
    for prefix, where, cl in list(_filters(q, q)):
        key = prefix.model_dump_json() + "|" + cl.col
        if key not in memo:
            try:
                memo[key] = value_counts(prefix, cl.col)[1]
            except (SourceError, StepError, ValueError, acces.AccesVerrouille) as e:
                log.info("valeurs de %s indisponibles (%s) : %s", cl.col, where, e)
                memo[key] = None
        counts = memo[key]
        if not counts:
            continue
        present = [v for v, _ in counts]
        known = set(present)
        multi = isinstance(cl.value, (list, tuple))
        vals = [str(v) for v in (cl.value if multi else [cl.value])]
        new_vals = []
        for v in vals:
            if cl.op == "contains" and any(fold(v) in fold(p) for p in present):
                new_vals.append(v)
                continue
            if v in known:
                new_vals.append(v)
                continue
            m = match(v, present)
            if m is not None:
                out.fixed.append(f"{where} : {cl.col} « {v} » → « {m} »")
                new_vals.append(m)
            else:
                out.unresolved.append(f"{where} : {cl.col} « {v} » absent ; valeurs présentes : "
                                      + ", ".join(present[:examples]) + (" …" if len(present) > examples else ""))
                new_vals.append(v)
        cl.value = new_vals if multi else new_vals[0]
    return out
