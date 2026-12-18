"""Schéma d'un graphique Visualize : des requêtes sauvegardées (jointes au besoin), une préparation légère
(filtres, calculs), puis un graphique. Le même schéma valide ce que la page envoie et ce qui est sauvegardé."""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import Field, ValidationError, model_validator

from ..schema import AggFn, ComputeStep, FilterStep, JoinKey, _Base

MAX_JOINS = 3
Bucket = Literal["day", "week", "month", "quarter", "year"]
MeasureFn = Union[AggFn, Literal["median"]]
FN_LABEL = {"sum": "somme", "mean": "moyenne", "min": "minimum", "max": "maximum", "count": "nombre",
            "nunique": "nombre distinct", "first": "premier", "last": "dernier", "median": "médiane"}

class QueryRef(_Base):
    """Requête sauvegardée : par identifiant, sinon par nom (une requête de référence supprimée revient avec un
    autre identifiant au redémarrage ; le nom sert aussi aux messages)."""
    id: str = ""
    name: str = ""

    @model_validator(mode="after")
    def _one(self):
        if not (self.id or self.name):
            raise ValueError("requête : identifiant ou nom requis")
        return self

class VizJoin(_Base):
    query: QueryRef
    on: list[JoinKey] = Field(min_length=1)
    how: Literal["inner", "left", "outer"] = "inner"

PrepStep = Annotated[Union[FilterStep, ComputeStep], Field(discriminator="type")]

class VizData(_Base):
    query: QueryRef
    joins: list[VizJoin] = Field(default_factory=list, max_length=MAX_JOINS)
    steps: list[PrepStep] = Field(default_factory=list)

class Measure(_Base):
    col: str | None = None            # None : nombre de lignes (fn = count seulement)
    fn: MeasureFn = "sum"
    label: str | None = None

    @model_validator(mode="after")
    def _col(self):
        if self.col is None and self.fn != "count":
            raise ValueError("mesure : une colonne est requise, sauf pour « nombre » (nombre de lignes)")
        return self

    @property
    def out(self) -> str:
        if self.label:
            return self.label
        return "nombre de lignes" if self.col is None else f"{FN_LABEL[self.fn]} de {self.col}"

class Trend(_Base):
    kind: Literal["linear", "moving_average"] = "linear"
    window: int = Field(3, ge=2, le=250)      # moyenne mobile : nombre de points

class _Chart(_Base):
    title: str = ""

class _Measured(_Chart):
    x: str = Field(min_length=1)
    y: list[Measure] = Field(min_length=1, max_length=8)
    series: str | None = None
    bucket: Bucket | None = None       # abscisse de type date : regroupement par jour, semaine, mois, trimestre, année

    @model_validator(mode="after")
    def _series(self):
        if self.series and len(self.y) > 1:
            raise ValueError("une colonne de série se combine avec une seule mesure")
        return self

class BarChart(_Measured):
    type: Literal["bar"]
    stack: Literal["none", "stacked", "percent"] = "none"
    horizontal: bool = False
    sort: Literal["value_desc", "value_asc", "x"] = "value_desc"
    top: int | None = Field(20, ge=1, le=200)     # None : toutes les catégories (200 au plus)
    others: bool = True                            # le reste regroupé dans « Autres »

class LineChart(_Measured):
    type: Literal["line"]
    area: bool = False
    base100: bool = False
    order: Literal["x", "data"] = "x"     # abscisse de texte : ordre alphabétique, ou ordre des lignes de la requête
    trend: Trend | None = None

class PieChart(_Chart):
    type: Literal["pie"]
    x: str = Field(min_length=1)
    y: Measure
    donut: bool = True
    top: int = Field(8, ge=1, le=30)
    others: bool = True

class ScatterChart(_Chart):
    type: Literal["scatter"]
    x: str = Field(min_length=1)
    y: str = Field(min_length=1)
    series: str | None = None
    size: str | None = None
    label: str | None = None
    log_x: bool = False
    log_y: bool = False
    trend: Trend | None = None

    @model_validator(mode="after")
    def _trend(self):
        if self.trend and self.trend.kind != "linear":
            raise ValueError("nuage de points : seule la tendance linéaire s'applique")
        return self

class HistogramChart(_Chart):
    type: Literal["histogram"]
    x: str = Field(min_length=1)
    bins: int | None = Field(None, ge=2, le=100)   # None : choix automatique
    series: str | None = None
    percent: bool = False

Chart = Annotated[Union[BarChart, LineChart, PieChart, ScatterChart, HistogramChart], Field(discriminator="type")]
CHART_TYPES = ("bar", "line", "pie", "scatter", "histogram")

class Viz(_Base):
    name: str = "Sans nom"
    data: VizData
    chart: Chart | None = None       # absent : le service propose un premier graphique au vu des données

def parse_viz(data: dict) -> Viz:
    """Valide un dict en Viz ; les erreurs pydantic deviennent un ValueError lisible."""
    try:
        return Viz.model_validate(data)
    except ValidationError as e:
        msgs = []
        for err in e.errors():
            loc = ".".join(str(p) for p in err["loc"] if not str(p).startswith("function-"))
            msgs.append(f"{loc + ' : ' if loc else ''}{err['msg']}")
        raise ValueError(" ; ".join(msgs)) from None
