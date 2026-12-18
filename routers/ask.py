"""Composition de requêtes et commentaire de résultat par le LLM : la page y envoie le message libre du widget Ask
(intercept) et les presets « Commenter le résultat » et « Commenter le graphique » ;
/api/ask/viz compose un graphique pour la page Graphiques. `moteur` : "locale" (lab, défaut) ou "claude" (claude -p)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from query import acces, ask, catalog
from query.viz import ask as viz_ask, data as viz_data
from query.viz.schema import QueryRef, parse_viz
from routers.api import JetonGsm

router = APIRouter(prefix="/api/ask", tags=["ask"])
PROTEGE = "Données MANDATES : utilisez l'IA du lab."


def _refuser_claude(moteur: str, protections) -> None:
    if moteur == "claude" and protections:
        raise ask.AskProtege(PROTEGE)


def _graphique_protege(viz: dict) -> list[str]:
    try:
        return viz_data.protections(parse_viz(viz).data)
    except ValueError:                       # graphique en cours de saisie : ses requêtes suffisent
        d, out = viz.get("data") or {}, set()
        for ref in [d.get("query")] + [j.get("query") for j in d.get("joins") or [] if isinstance(j, dict)]:
            try:
                out.update(catalog.protections(viz_data.resolve_ref(QueryRef.model_validate(ref))["query"]))
            except ValueError:               # référence vide ou requête disparue (VizError)
                continue
        return sorted(out)


def _moteur(body: dict) -> str:
    moteur = str(body.get("moteur") or "locale")
    if moteur not in ask.ENGINES:
        raise HTTPException(400, f"moteur inconnu : {moteur} (locale ou claude)")
    return moteur


@router.post("/compose")
def compose(body: dict, jeton: str | None = JetonGsm):
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(400, "question vide")
    if len(question) > 2000:
        raise HTTPException(400, "question trop longue (2000 caractères max)")
    moteur = _moteur(body)
    cur = body.get("current_query")
    cur = cur if isinstance(cur, dict) and cur.get("steps") else None
    acces.essayer(jeton)                     # sans jeton, la comparaison aux valeurs présentes est sautée
    try:
        _refuser_claude(moteur, catalog.protections(cur or {}))
        out = ask.compose(question, cur, llm=ask.llm_for(moteur), garde=lambda q: _refuser_claude(moteur, catalog.protections(q)))
    except ask.AskProtege as e:
        raise HTTPException(400, str(e))
    except ask.AskError as e:
        raise HTTPException(502, str(e))
    return {**out, "moteur": moteur}


@router.post("/comment")
def comment(body: dict):
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(400, "question vide")
    if len(question) > 4000:
        raise HTTPException(400, "question trop longue (4000 caractères max)")
    moteur = _moteur(body)
    if moteur == "claude" and not isinstance(body.get("protection"), list):      # la page doit dire si ses données sont protégées
        raise HTTPException(400, "Rechargez la page avant de commenter avec Claude.")
    try:
        _refuser_claude(moteur, body.get("protection"))
        text = ask.comment(question, str(body.get("system") or ""), str(body.get("data") or ""), llm=ask.llm_for(moteur))
    except ask.AskProtege as e:
        raise HTTPException(400, str(e))
    except ask.AskError as e:
        raise HTTPException(502, str(e))
    return {"text": text, "moteur": moteur}


@router.post("/viz")
def compose_viz(body: dict):
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(400, "question vide")
    if len(question) > 2000:
        raise HTTPException(400, "question trop longue (2000 caractères max)")
    moteur = _moteur(body)
    cur = body.get("current_viz")
    cur = cur if isinstance(cur, dict) and (cur.get("data") or {}).get("query") else None
    try:
        _refuser_claude(moteur, _graphique_protege(cur) if cur else [])
        out = viz_ask.compose_viz(question, cur, llm=ask.llm_for(moteur),
                                  garde=lambda v: _refuser_claude(moteur, viz_data.protections(v.data)))
    except ask.AskProtege as e:
        raise HTTPException(400, str(e))
    except ask.AskError as e:
        raise HTTPException(502, str(e))
    return {**out, "moteur": moteur}
