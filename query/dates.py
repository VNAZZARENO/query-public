"""Dates relatives : un jeton (« debut_annee », « -30j »…) se résout par rapport à une date de référence.

La référence est la date d'arrêté de la requête quand elle est fixée, aujourd'hui sinon. Les dates rendues sont
calendaires : une source « photo » sert ensuite la dernière date disponible à cette date ou avant (glissement signalé).
"""
from __future__ import annotations

import calendar
import datetime as dt
import re

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_OFFSET = re.compile(r"^-(\d{1,4})([jma])$")

# jeton -> libellé de l'éditeur
TOKENS: dict[str, str] = {
    "debut_annee": "début d'année",
    "fin_annee_precedente": "fin de l'année précédente",
    "debut_trimestre": "début de trimestre",
    "fin_trimestre_precedent": "fin du trimestre précédent",
    "debut_mois": "début de mois",
    "fin_mois_precedent": "fin du mois précédent",
}
_UNITS = {"j": "jour", "m": "mois", "a": "an"}

# Début d'historique « toute la période disponible » : réservé aux paramètres qui le déclarent (Param.origine), jamais
# offert pour un arrêté. Résolu en une date antérieure à toute donnée, la source rend alors tout son historique.
ORIGINE = "origine"
ORIGINE_LABEL = "toute la période disponible"
ORIGINE_DATE = "1900-01-01"


def is_iso(value) -> bool:
    if not isinstance(value, str) or not _ISO.match(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_relative(value) -> bool:
    return isinstance(value, str) and (value in TOKENS or bool(_OFFSET.match(value)))


def is_date_expr(value) -> bool:
    """Date AAAA-MM-JJ ou date relative."""
    return is_iso(value) or is_relative(value)


def _shift_months(d: dt.date, months: int) -> dt.date:
    idx = d.year * 12 + (d.month - 1) - months
    y, m = divmod(idx, 12)
    return dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def resolve(expr: str, ref: dt.date) -> str:
    """Date ISO d'une date relative (une date ISO est rendue telle quelle). ValueError si l'expression est inconnue."""
    if is_iso(expr):
        return expr
    if expr == ORIGINE:
        return ORIGINE_DATE
    q_start = dt.date(ref.year, 3 * ((ref.month - 1) // 3) + 1, 1)
    if expr == "debut_annee":
        d = dt.date(ref.year, 1, 1)
    elif expr == "fin_annee_precedente":
        d = dt.date(ref.year - 1, 12, 31)
    elif expr == "debut_trimestre":
        d = q_start
    elif expr == "fin_trimestre_precedent":
        d = q_start - dt.timedelta(days=1)
    elif expr == "debut_mois":
        d = ref.replace(day=1)
    elif expr == "fin_mois_precedent":
        d = ref.replace(day=1) - dt.timedelta(days=1)
    else:
        m = _OFFSET.match(expr) if isinstance(expr, str) else None
        if not m:
            raise ValueError(f"date invalide « {expr} » : date AAAA-MM-JJ ou date relative "
                             f"({', '.join(TOKENS.values())}, il y a 30 jours…)")
        n, unit = int(m.group(1)), m.group(2)
        d = ref - dt.timedelta(days=n) if unit == "j" else _shift_months(ref, n * (12 if unit == "a" else 1))
    return d.isoformat()


def label(expr: str) -> str:
    """Libellé lisible d'une date relative (« il y a 30 jours »)."""
    if expr in TOKENS:
        return TOKENS[expr]
    if expr == ORIGINE:
        return ORIGINE_LABEL
    m = _OFFSET.match(expr or "")
    if not m:
        return str(expr)
    n, unit = int(m.group(1)), _UNITS[m.group(2)]
    return f"il y a {n} {unit}{'s' if n > 1 and unit != 'mois' else ''}"


def resolve_as_of(as_of: str, today: dt.date | None = None) -> str:
    """Date d'arrêté concrète : « latest » reste « latest », une date relative part d'aujourd'hui."""
    if as_of in (None, "", "latest"):
        return "latest"
    return resolve(as_of, today or dt.date.today())


def reference(as_of: str, today: dt.date | None = None) -> dt.date:
    """Date de référence des dates relatives des paramètres : l'arrêté s'il est fixé, sinon aujourd'hui."""
    concrete = resolve_as_of(as_of, today)
    return (today or dt.date.today()) if concrete == "latest" else dt.date.fromisoformat(concrete)


PAS = ("mois", "trimestre", "semaine")


def series(debut: dt.date, fin: dt.date, pas: str) -> list[str]:
    """Arrêtés d'une série : fins de période (mois, trimestre, vendredi) dans [debut, fin], puis la date de fin
    elle-même si elle n'en est pas une. Ordre croissant. ValueError si l'intervalle est vide."""
    if pas not in PAS:
        raise ValueError(f"pas inconnu « {pas} » ({', '.join(PAS)})")
    if debut > fin:
        raise ValueError(f"série d'arrêtés vide : début {debut.isoformat()} après la fin {fin.isoformat()}")
    out: list[dt.date] = []
    if pas == "semaine":
        d = debut + dt.timedelta(days=(4 - debut.weekday()) % 7)      # premier vendredi
        while d <= fin:
            out.append(d)
            d += dt.timedelta(days=7)
    else:
        y, m = debut.year, debut.month
        while (y, m) <= (fin.year, fin.month):
            end = dt.date(y, m, calendar.monthrange(y, m)[1])
            if debut <= end <= fin and (pas == "mois" or m % 3 == 0):
                out.append(end)
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    if not out or out[-1] != fin:
        out.append(fin)
    return [d.isoformat() for d in out]
