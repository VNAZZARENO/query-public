"""Composition d'un graphique par le moteur choisi (IA locale ou Claude). Le modèle ne voit que la liste des requêtes
sauvegardées et leurs colonnes (calculées sans rien exécuter) ; il répond par un JSON validé par le schéma du graphique
puis par les contrôles de colonnes de la page. Aucune donnée ne lui est montrée."""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Callable

from config import BASE_DIR
from .. import catalog, saved
from ..ask import AskError, call_llm, extract_json
from ..schema import parse_query
from . import data
from .schema import FN_LABEL, MAX_JOINS, Viz, parse_viz
from .shape import VizError

log = logging.getLogger("query.viz.ask")

TYPE_FR = {"bar": "barres", "line": "courbe", "pie": "circulaire", "scatter": "nuage de points", "histogram": "histogramme"}

_GRAMMAR = f"""Graphique (JSON) : {{"name": "<titre court>", "data": {{...}}, "chart": {{...}}}}.
data :
- "query": {{"name": "<nom exact d'une requête sauvegardée>"}}  (la requête est exécutée telle qu'elle est sauvegardée :
  son périmètre de fonds et ses dates ne se changent pas ici)
- "joins" (optionnel, {MAX_JOINS} au plus) : [{{"query": {{"name": "..."}}, "on": [{{"left": "<colonne>", "right": "<colonne>"}}],
  "how": "inner|left|outer"}}] ; les colonnes de droite déjà présentes à gauche prennent le suffixe _2, _3…
- "steps" (optionnel) : blocs de préparation, dans l'ordre :
  {{"type": "filter", "where": [{{"col": "<colonne>", "op": "==|!=|>|>=|<|<=|in|not_in|contains|is_null|not_null", "value": ...}}]}}
  {{"type": "compute", "as": "<nouvelle colonne>", "expr": "poids * 100"}}  (+ - * /, abs, min, max, round, nz(x))
chart, un des cinq types :
- {{"type": "bar", "x": "<colonne>", "y": [<mesure>, ...], "series": "<colonne>"?, "bucket": "day|week|month|quarter|year"?,
   "stack": "none|stacked|percent", "horizontal": false, "sort": "value_desc|value_asc|x", "top": 20, "others": true}}
- {{"type": "line", "x": "<colonne date ou numérique>", "y": [<mesure>, ...], "series": "<colonne>"?, "bucket": ...?,
   "area": false, "base100": false, "order": "x|data" (x de texte : alphabétique, ou ordre des lignes de la requête), "trend": {{"kind": "linear|moving_average", "window": 3}}?}}
- {{"type": "pie", "x": "<colonne catégorie>", "y": <mesure>, "donut": true, "top": 8, "others": true}}
- {{"type": "scatter", "x": "<colonne numérique>", "y": "<colonne numérique>", "series"?, "size": "<numérique>"?,
   "label": "<colonne>"?, "log_x": false, "log_y": false, "trend": {{"kind": "linear"}}?}}
- {{"type": "histogram", "x": "<colonne numérique>", "bins": null, "series"?, "percent": false}}
mesure : {{"col": "<colonne>", "fn": "{'|'.join(FN_LABEL)}", "label": "<libellé>"?}} ; {{"col": null, "fn": "count"}} = nombre de lignes.
Une colonne "series" ne se combine qu'avec une seule mesure. "bucket" seulement si x est une date. "title" optionnel.
Règles : réponds UNIQUEMENT par un objet JSON, sans commentaire. Désigne les requêtes par leur nom exact dans la liste ;
n'utilise que les colonnes du tableau (colonnes de la requête, de ses jointures, et colonnes calculées par la préparation).
Choisis la requête dont le périmètre et les dates répondent déjà à la question ; sinon prends la plus proche et filtre."""


def _queries() -> str:
    lines = []
    for s in saved.list_saved():
        rec = saved.get_saved(s["id"])
        try:
            cols = catalog.columns_after(parse_query(rec["query"]))[-1]
        except (ValueError, KeyError, TypeError):
            continue
        desc = f" : {s['description']}" if s.get("description") else ""
        grp = f" [{s['groupe']}]" if s.get("groupe") else ""
        lines.append(f"- « {s['name']} »{grp}{desc}\n  colonnes : " + ", ".join(f"{c.name} ({c.dtype})" for c in cols))
    return "\n".join(lines)


def _examples() -> str:
    try:
        items = json.loads((BASE_DIR / "seed_charts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return "\n".join(f"Question : {it['description']}\nRéponse : {json.dumps({'name': it['name'], **it['viz']}, ensure_ascii=False)}"
                     for it in items if it.get("description"))


def system_prompt() -> str:
    return (f"Tu traduis des demandes en français en graphiques pour la page Graphiques de l'outil Query de Acme AM. "
            f"Un graphique part d'une requête sauvegardée. Date du jour : {dt.date.today().isoformat()}.\n\n"
            f"Requêtes sauvegardées :\n{_queries()}\n\n{_GRAMMAR}\n\nExemples :\n{_examples()}")


def _validate(text: str) -> tuple[Viz | None, str | None]:
    try:
        viz = parse_viz(extract_json(text))
    except ValueError as e:
        return None, str(e)
    cols = data.columns(viz.data)
    errs = list(cols.errors)
    if not errs and viz.chart is not None:
        errs = data.check_chart(viz.chart, cols.final)
    if errs:
        return None, " ; ".join(errs)
    try:      # identifiants des requêtes, pour que le graphique chargé puisse être sauvegardé tel quel
        for ref in [viz.data.query] + [j.query for j in viz.data.joins]:
            rec = data.resolve_ref(ref)
            ref.id, ref.name = rec["id"], rec["name"]
    except VizError as e:
        return None, str(e)
    return viz, None


def summarize(viz: Viz) -> str:
    d = viz.data
    src = f"« {d.query.name or d.query.id} »" + "".join(f", jointe à « {j.query.name or j.query.id} »" for j in d.joins)
    prep = f", {len(d.steps)} bloc{'s' if len(d.steps) > 1 else ''} de préparation" if d.steps else ""
    c = viz.chart
    if c is None:
        return f"données de {src}{prep} (graphique proposé au tracé)"
    if c.type in ("bar", "line"):
        what = ", ".join(m.out for m in c.y) + f" par {c.x}" + (f", séries {c.series}" if c.series else "")
        if c.type == "bar" and c.stack != "none":
            what += ", empilées" if c.stack == "stacked" else ", empilées en %"
        if c.type == "line" and c.base100:
            what += ", base 100"
    elif c.type == "pie":
        what = f"{c.y.out} par {c.x}"
    elif c.type == "scatter":
        what = f"{c.y} selon {c.x}" + (f", séries {c.series}" if c.series else "")
    else:
        what = f"répartition de {c.x}" + (f", séries {c.series}" if c.series else "")
    return f"{TYPE_FR[c.type]} : {what}, depuis {src}{prep}"


def compose_viz(question: str, current_viz: dict | None, llm: Callable[[list[dict]], str] = call_llm,
                garde: Callable[[Viz], None] | None = None) -> dict:
    """Le modèle propose ; le schéma et les contrôles de colonnes valident ; un essai de correction avec les erreurs."""
    user = question.strip()
    if current_viz:
        user = f"Graphique actuel :\n{json.dumps(current_viz, ensure_ascii=False)}\n\nDemande : {user}\nRenvoie le graphique complet modifié."
    messages = [{"role": "system", "content": system_prompt()}, {"role": "user", "content": user}]
    for attempt in (1, 2):
        text = llm(messages)
        viz, err = _validate(text)
        if viz is not None:
            if garde is not None:
                garde(viz)
            log.info("graphique composé en %d essai(s) : %s", attempt, "données protégées" if data.protections(viz.data) else viz.name)
            return {"viz": viz.model_dump(by_alias=True), "summary": summarize(viz), "attempts": attempt}
        log.info("graphique, essai %d refusé : %s", attempt, err)
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": f"Réponse refusée : {err}. Renvoie uniquement un objet JSON corrigé."}]
    raise AskError(f"le modèle n'a pas produit de graphique valide en deux essais ({err})")
