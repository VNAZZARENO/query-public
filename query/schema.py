"""Schéma d'une requête Query : pipeline linéaire de blocs, jointure = sous-pipeline.

Le même schéma valide ce que l'éditeur envoie, ce qu'Ask compose et ce qui est sauvegardé.
"""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import dates

Op = Literal["==", "!=", ">", ">=", "<", "<=", "in", "not_in", "contains", "is_null", "not_null"]
OPS: tuple[str, ...] = Op.__args__  # type: ignore[attr-defined]
AggFn = Literal["sum", "mean", "min", "max", "count", "nunique", "first", "last"]
AGG_FNS: tuple[str, ...] = AggFn.__args__  # type: ignore[attr-defined]
MAX_JOIN_DEPTH = 3
TOUS = "tous"
_SEP = re.compile(r"[,;]")


def fund_scope(value) -> list[str] | str | None:
    """Périmètre de fonds normalisé : None (aucun), « tous », ou la liste des codes en majuscules, sans doublon.

    Accepte une liste, un code, ou une saisie « FUND_A, FUND_B »."""
    if value is None:
        return None
    items = _SEP.split(value) if isinstance(value, str) else list(value) if isinstance(value, (list, tuple)) else [value]
    codes: list[str] = []
    for it in items:
        c = str(it).strip()
        if not c:
            continue
        if c.casefold() in (TOUS, "*"):
            return TOUS
        if c.upper() not in codes:
            codes.append(c.upper())
    return codes or None


class _Base(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


class Clause(_Base):
    col: str = Field(min_length=1)
    op: Op
    value: Any = None


def _date_expr(v, what: str, latest: bool = False):
    if v in (None, ""):
        return None
    v = str(v).strip()
    if not ((latest and v == "latest") or dates.is_date_expr(v)):
        raise ValueError(f"{what} : date AAAA-MM-JJ ou date relative (fin du mois précédent, il y a 30 jours…)")
    return v


class SourceStep(_Base):
    type: Literal["source"]
    source: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    # Arrêté propre à ce bloc : remplace celui de la requête (et la série d'arrêtés) pour cette source seulement.
    as_of: str | None = None

    @field_validator("as_of", mode="before")
    @classmethod
    def _as_of(cls, v):
        return _date_expr(v, "Arrêté du bloc", latest=True)


class FilterStep(_Base):
    type: Literal["filter"]
    where: list[Clause] = Field(min_length=1)


class SelectStep(_Base):
    type: Literal["select"]
    cols: list[str] = Field(default_factory=list)
    rename: dict[str, str] = Field(default_factory=dict)


class ComputeStep(_Base):
    type: Literal["compute"]
    as_: str = Field(alias="as", min_length=1)
    expr: str = Field(min_length=1)


class SortKey(_Base):
    col: str = Field(min_length=1)
    desc: bool = False


class SortStep(_Base):
    type: Literal["sort"]
    by: list[SortKey] = Field(min_length=1)


class LimitStep(_Base):
    type: Literal["limit"]
    n: int = Field(ge=1, le=100_000)


class Agg(_Base):
    col: str = Field(min_length=1)
    fn: AggFn
    as_: str | None = Field(default=None, alias="as")

    @property
    def out(self) -> str:
        return self.as_ or f"{self.fn}_{self.col}"


class GroupStep(_Base):
    type: Literal["group"]
    by: list[str] = Field(default_factory=list)
    aggs: list[Agg] = Field(min_length=1)


class WindowStep(_Base):
    """Part d'une colonne dans le total de son groupe (en %), ou rang dans le groupe. Les lignes restent toutes."""
    type: Literal["window"]
    fn: Literal["part", "rang"]
    col: str = Field(min_length=1)
    by: list[str] = Field(default_factory=list)      # vide = sur tout le tableau
    desc: bool = True                                 # rang : 1 = la plus grande valeur
    as_: str = Field(alias="as", min_length=1)


class TotalStep(_Base):
    """Ligne de total en fin de tableau : somme de `cols`, textes de `labels` (colonne texte -> texte), vide ailleurs."""
    type: Literal["total"]
    cols: list[str] = Field(min_length=1)
    labels: dict[str, str] = Field(default_factory=dict)


class JoinKey(_Base):
    left: str = Field(min_length=1)
    right: str = Field(min_length=1)


class JoinStep(_Base):
    type: Literal["join"]
    right: "Pipeline"
    on: list[JoinKey] = Field(min_length=1)
    how: Literal["inner", "left", "outer"] = "inner"


Step = Annotated[
    Union[SourceStep, FilterStep, SelectStep, ComputeStep, SortStep, LimitStep, GroupStep, WindowStep, TotalStep, JoinStep],
    Field(discriminator="type"),
]


class Pipeline(_Base):
    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def _source_first_and_only(self):
        if self.steps[0].type != "source":
            raise ValueError("le premier bloc doit être une source")
        for i, s in enumerate(self.steps[1:], start=2):
            if s.type == "source":
                raise ValueError(f"bloc {i} : une source ne peut être qu'en premier (utiliser une jointure)")
        return self

    def join_depth(self) -> int:
        return max((1 + s.right.join_depth() for s in self.steps if s.type == "join"), default=0)

    def source_steps(self) -> list[SourceStep]:
        """Toutes les sources, sous-pipelines compris, dans l'ordre de parcours."""
        out: list[SourceStep] = []
        for s in self.steps:
            if s.type == "source":
                out.append(s)
            elif s.type == "join":
                out.extend(s.right.source_steps())
        return out


JoinStep.model_rebuild()


class Arretes(_Base):
    """Série d'arrêtés : une liste de dates, ou début + pas (fins de mois, de trimestre, de semaine) jusqu'à « fin »
    (absente = date d'arrêté de la requête). Les sources « photo » sont lues à chaque arrêté."""
    dates: list[str] = Field(default_factory=list)
    debut: str | None = None
    fin: str | None = None
    pas: Literal["mois", "trimestre", "semaine"] | None = None

    @field_validator("dates", mode="before")
    @classmethod
    def _dates(cls, v):
        items = _SEP.split(v) if isinstance(v, str) else list(v or [])
        return [d for d in (_date_expr(i, "Dates choisies") for i in items) if d]

    @field_validator("debut", "fin", mode="before")
    @classmethod
    def _bornes(cls, v):
        return _date_expr(v, "Série d'arrêtés")

    @model_validator(mode="after")
    def _forme(self):
        if self.dates and (self.debut or self.pas):
            raise ValueError("Série d'arrêtés : des dates choisies, ou « debut » + « pas », pas les deux")
        if not self.dates and not (self.debut and self.pas):
            raise ValueError("Série d'arrêtés : indiquer des dates choisies, ou « debut » et « pas » (mois, trimestre, semaine)")
        return self


class Query(Pipeline):
    name: str = "Sans nom"
    as_of: str = "latest"
    # Périmètre de fonds de la requête, hérité par les sources dont le paramètre « fonds » est vide.
    fonds: list[str] | Literal["tous"] | None = None
    # Série d'arrêtés : les sources « photo » sont lues à chaque date et gagnent une colonne « arrete ».
    arretes: Arretes | None = None

    @field_validator("as_of")
    @classmethod
    def _as_of(cls, v: str) -> str:
        v = (v or "latest").strip()
        if v != "latest" and not dates.is_date_expr(v):
            raise ValueError("Date d'arrêté : dernière disponible, date AAAA-MM-JJ ou date relative "
                             "(fin du mois précédent, il y a 30 jours…)")
        return v

    @field_validator("fonds", mode="before")
    @classmethod
    def _fonds(cls, v):
        return fund_scope(v)

    @model_validator(mode="after")
    def _depth(self):
        if self.join_depth() > MAX_JOIN_DEPTH:
            raise ValueError(f"profondeur de jointure > {MAX_JOIN_DEPTH}")
        return self


def parse_query(data: dict) -> Query:
    """Valide un dict en Query ; les erreurs pydantic deviennent un ValueError lisible (bloc numéroté)."""
    try:
        return Query.model_validate(data)
    except ValidationError as e:
        msgs = []
        for err in e.errors():
            loc = [str(p) for p in err["loc"]]
            where = ""
            if len(loc) >= 2 and loc[0] == "steps" and loc[1].isdigit():
                where = f"bloc {int(loc[1]) + 1} : "
            field = ".".join(p for p in loc[2:] if not p.startswith("function-")) if where else ".".join(loc)
            msg = err["msg"]
            if err["type"] == "value_error":
                # Les validateurs du schéma nomment eux-mêmes le champ avec le libellé de l'écran.
                field, msg = "", msg.removeprefix("Value error, ")
            msgs.append(f"{where}{field + ' : ' if field else ''}{msg}")
        raise ValueError(" ; ".join(msgs)) from None
