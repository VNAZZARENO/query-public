"""Composition d'une requête par le LLM brut du lab. Le modèle ne répond que par un JSON validé par le schéma ;
il ne voit aucune donnée et n'appelle aucun outil : les blocs sont ses seuls outils."""
from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Callable

import httpx

from config import BASE_DIR, settings
from . import catalog, dates, dimensions, values
from .schema import Query, parse_query

log = logging.getLogger("query.ask")


class AskError(Exception):
    pass


class AskProtege(AskError):
    """Donnée protégée en jeu : elle ne part pas vers Claude."""


_GRAMMAR = """Blocs disponibles (JSON, dans l'ordre d'exécution ; le premier est toujours une source) :
- {"type": "source", "source": "<id>", "params": {...}}  (option "as_of" : arrêté propre à ce bloc, pour comparer deux dates)
- {"type": "filter", "where": [{"col": "<colonne>", "op": "==|!=|>|>=|<|<=|in|not_in|contains|is_null|not_null", "value": ...}]}  (ET entre clauses)
- {"type": "select", "cols": ["..."], "rename": {"ancien": "nouveau"}}
- {"type": "compute", "as": "<nouvelle_colonne>", "expr": "poids * 2"}  (colonnes numériques, + - * /, abs, min, max, round, nz(x) = vide compté 0 ; décimales avec un point : 0.5 ; min et max ignorent le vide ; pas de %, ^, comparaison ni condition)
- {"type": "sort", "by": [{"col": "<colonne>", "desc": true}]}
- {"type": "limit", "n": 10}
- {"type": "group", "by": ["<colonne>"], "aggs": [{"col": "<colonne>", "fn": "sum|mean|min|max|count|nunique|first|last", "as": "<nom>"}]}  (by vide = agrégat global)
- {"type": "window", "fn": "part|rang", "col": "<colonne numérique>", "by": ["<colonne>"], "desc": true, "as": "<nom>"}  (part = valeur en % du total du groupe ; rang = 1, 2, 3… dans le groupe, desc true = 1 pour la plus grande ; by vide = tout le tableau ; les lignes restent toutes)
- {"type": "total", "cols": ["<colonne numérique>"], "labels": {"<colonne texte>": "Total"}}  (ajoute une ligne de somme ; toujours le DERNIER bloc, jamais dans une jointure ; seulement si un total est demandé)
- {"type": "join", "right": {"steps": [{"type": "source", ...}, ...]}, "on": [{"left": "isin", "right": "isin"}], "how": "inner|left|outer"}
Enveloppe : {"name": "<titre court>", "as_of": "AAAA-MM-JJ" ou "latest", "fonds": ["FUND_A"] ou "tous", "steps": [...]}.
Règles : réponds UNIQUEMENT par un objet JSON, sans commentaire. N'invente ni source ni colonne hors catalogue.
Périmètre de fonds : mets les fonds dans "fonds" de l'enveloppe (liste de codes, ou "tous" pour tous les fonds) et laisse
vide le paramètre fonds des sources, qui en héritent ; une source se répète alors pour chaque fonds, colonne fonds remplie.
Ne remplis le paramètre fonds d'une source que si elle doit lire un autre fonds que le périmètre.
Pour croiser deux sources, utilise une jointure sur fonds et isin (positions × esg_positions) ou sur fonds/date (positions × vl).
Dates : as_of et les paramètres de type date acceptent une date AAAA-MM-JJ ou une date relative, calculée par rapport à la
date d'arrêté : debut_annee, fin_annee_precedente, debut_trimestre, fin_trimestre_precedent, debut_mois, fin_mois_precedent,
ou un décalage -30j, -3m, -1a (jours, mois, années). « Depuis le début de l'année » → "debut_annee" ; « sur trois mois » → "-3m".
Plusieurs arrêtés (historique, évolution mois par mois) : ajoute à l'enveloppe "arretes": {"debut": "debut_annee", "pas": "mois|trimestre|semaine"}
(option "fin") ou "arretes": {"dates": ["2026-06-30", "2026-09-30"]}. Les sources lues à une date d'arrêté (positions, cash,
esg_positions, vl sans start, gsm_*) sont alors lues à chaque date et gagnent une colonne "arrete" en tête : regroupe ou joins dessus.
Comparer deux dates (entrées, sorties, variations) : jointure "outer" sur fonds et isin avec la même source dont le bloc porte
"as_of" (par exemple "fin_mois_precedent") ; les colonnes de droite prennent le suffixe _droite ; variation = nz(poids) - nz(poids_droite).
Les N premiers par groupe (top 10 de chaque fonds) : bloc window rang par fonds, puis filtre rang <= N ; un bloc limit ne
garde que les N premières lignes du tableau entier. Poids dans un total (encours consolidé) : bloc window part.
Les colonnes pays contiennent des codes ISO à deux lettres (FR, DE, GB, NL…), pas des noms ; devise = code ISO (EUR, USD).
Les fonds Acme AM sont FUND_A, FUND_B, FUND_C, FUND_D, FUND_E, FUND_I, FUND_F, FUND_G, FUND_H. Une date « au 31/10 » devient as_of 2026-10-31
(année courante si absente). « Dernière » ou sans date = "latest"."""

_FN_FR = {"sum": "somme", "mean": "moyenne", "min": "min", "max": "max", "count": "nombre", "nunique": "distincts",
          "first": "premier", "last": "dernier"}
# Libellés de l'éditeur et de la vue d'ensemble (static/js/ui.js OPS, editor.js renderJoin) : le résumé parle comme l'écran.
_OP_FR = {"==": "égal à", "!=": "différent de", ">": "supérieur à", ">=": "supérieur ou égal à", "<": "inférieur à",
          "<=": "inférieur ou égal à", "in": "dans la liste", "not_in": "hors de la liste", "contains": "contient",
          "is_null": "est vide", "not_null": "n'est pas vide"}
_HOW_FR = {"inner": "lignes communes", "left": "toutes les lignes de gauche", "outer": "toutes les lignes"}


def _src_label(source_id: str) -> str:
    src = catalog.SOURCES.get(source_id)
    return src.label if src is not None else source_id


def _examples() -> str:
    try:
        items = json.loads((BASE_DIR / "seed_queries.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return "\n".join(f"Question : {it['description']}\nRéponse : {json.dumps(it['query'], ensure_ascii=False)}" for it in items)


def system_prompt() -> str:
    cat = catalog.catalog_dict()
    lines = []
    for s in cat["sources"]:
        params = ", ".join(f"{p['name']}{'' if p['required'] else '?'} ({p['dtype']}) : {p['desc']}" for p in s["params"]) or "aucun"
        cols = ", ".join(f"{c['name']} ({c['dtype']})" for c in s["columns"])
        lines.append(f"- {s['id']} [{s['service']}] : {s['desc']}\n  paramètres : {params}\n  colonnes : {cols}")
    return (f"Tu traduis des questions en français en requêtes par blocs pour l'outil Query de Acme AM. "
            f"Date du jour : {dt.date.today().isoformat()}.\n\nSources :\n" + "\n".join(lines) + "\n\n" + _GRAMMAR +
            "\n\nExemples :\n" + _examples())


def extract_json(text: str) -> dict:
    start = text.find("{")
    if start < 0:
        raise ValueError("aucun objet JSON dans la réponse")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("objet JSON non terminé")


def summarize(q: Query) -> str:
    parts = []
    quand = " (dernière date)" if q.as_of == "latest" else f" (arrêté : {dates.label(q.as_of)})" if dates.is_relative(q.as_of) else f" au {q.as_of}"
    for s in q.steps:
        if s.type == "source":
            p = " ".join(dates.label(v) if dates.is_relative(v) else str(v) for v in s.params.values() if v not in (None, ""))
            fp = dimensions.fund_param(catalog.SOURCES.get(s.source))
            if fp is not None and s.params.get(fp.name) in (None, "") and q.fonds:   # périmètre hérité de la requête
                p = ("tous les fonds" if q.fonds == "tous" else ", ".join(q.fonds)) + (f" {p}" if p else "")
            src = catalog.SOURCES.get(s.source)
            if s.as_of:
                ici = f" (arrêté : {dates.label(s.as_of)})" if dates.is_relative(s.as_of) else f" au {s.as_of}"
            elif q.arretes is not None and src is not None and src.is_snapshot(s.params):
                a = q.arretes
                ici = f" à {len(a.dates)} dates" if a.dates else f" à chaque fin de {a.pas} depuis {dates.label(a.debut) if dates.is_relative(a.debut) else a.debut}"
            else:
                ici = quand
            parts.append(f"{_src_label(s.source)} {p}".strip() + ici)
        elif s.type == "filter":
            parts.append("filtre " + " et ".join(f"{c.col} {_OP_FR.get(c.op, c.op)} {c.value if c.value is not None else ''}".strip()
                                                 for c in s.where))
        elif s.type == "select":
            parts.append("colonnes " + ", ".join(s.cols or ["toutes"]))
        elif s.type == "compute":
            parts.append(f"calcul {s.as_} = {s.expr}")
        elif s.type == "sort":
            parts.append("tri " + ", ".join(f"{k.col} {'décroissant' if k.desc else 'croissant'}" for k in s.by))
        elif s.type == "limit":
            parts.append(f"{s.n} lignes")
        elif s.type == "window":
            parts.append(("part" if s.fn == "part" else "rang") + f" de {s.col}" + (f" par {', '.join(s.by)}" if s.by else ""))
        elif s.type == "group":
            aggs = ", ".join(f"{_FN_FR.get(a.fn, a.fn)}({a.col})" for a in s.aggs)
            parts.append((f"par {', '.join(s.by)} : " if s.by else "") + aggs)
        elif s.type == "total":
            parts.append(f"ligne Total ({', '.join(s.cols)})")
        elif s.type == "join":
            r0 = s.right.steps[0]
            parts.append(f"jointure ({_HOW_FR.get(s.how, s.how)}) avec {_src_label(r0.source)}" + ((f" (arrêté : {dates.label(r0.as_of)})" if dates.is_relative(r0.as_of) else f" au {r0.as_of}") if r0.as_of else "")
                         + " sur " + ", ".join(k.left for k in s.on))
    return ", ".join(parts)


def _read_key() -> str:
    try:
        return Path(settings.llm_key_file).read_text(encoding="utf-8").strip()
    except OSError as e:
        raise AskError("clé du lab LLM introuvable sur le serveur") from e


def call_llm(messages: list[dict]) -> str:
    key = _read_key()
    body = {"model": settings.llm_model, "messages": messages, "temperature": 0, "max_tokens": 1500, "stream": False}
    try:
        r = httpx.post(settings.llm_url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=settings.llm_timeout_s)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    except httpx.HTTPError as e:
        raise AskError(f"lab LLM injoignable : {e}") from e
    except (KeyError, ValueError, IndexError, TypeError) as e:
        raise AskError("réponse du lab LLM illisible") from e


def _transcript(messages: list[dict]) -> str:
    """Échange hors system, en texte pour l'entrée standard de claude -p (un seul tour, sans session)."""
    rest = [m for m in messages if m["role"] != "system"]
    if len(rest) == 1:
        return rest[0]["content"]
    out = []
    for m in rest:
        if m["role"] == "assistant":
            out.append(f"Ta réponse précédente :\n{m['content']}")
        else:
            out.append(("Correction demandée :\n" if out else "") + m["content"])
    return "\n\n".join(out)


def claude_llm(deadline: float) -> Callable[[list[dict]], str]:
    """Rend un `llm(messages)` qui lance claude -p sans outil, sans MCP, sans réglages ni session ; le temps restant
    avant `deadline` (time.monotonic) borne chaque appel."""
    def llm(messages: list[dict]) -> str:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        cmd = [settings.claude_bin, "-p", "--output-format", "json", "--model", settings.claude_model,
               "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
               "--system-prompt", system]
        left = deadline - time.monotonic()
        if left <= 1:
            raise AskError("Claude : délai dépassé")
        work = Path(settings.data_dir) / "claude_travail"   # dossier courant vide : rien à lire autour
        work.mkdir(parents=True, exist_ok=True)
        try:
            p = subprocess.run(cmd, input=_transcript(messages), capture_output=True, text=True, timeout=left, cwd=str(work))
        except subprocess.TimeoutExpired as e:
            raise AskError("Claude : délai dépassé") from e
        except OSError as e:
            raise AskError("Claude introuvable sur le serveur") from e
        try:
            out = json.loads(p.stdout)
        except ValueError:
            log.warning("claude -p code %s : %s", p.returncode, (p.stderr or p.stdout)[-500:])
            raise AskError(f"Claude : réponse illisible (code {p.returncode})") from None
        if p.returncode != 0 or out.get("is_error") or not isinstance(out.get("result"), str):
            log.warning("claude -p en erreur : %s", str(out.get("result"))[:500])
            raise AskError(f"Claude : {str(out.get('result') or 'erreur')[:300]}")
        return out["result"]
    return llm


ENGINES = ("locale", "claude")


def llm_for(moteur: str) -> Callable[[list[dict]], str]:
    if moteur == "locale":
        return call_llm
    if moteur == "claude":
        return claude_llm(time.monotonic() + settings.claude_budget_s)
    raise ValueError(f"moteur inconnu : {moteur}")


def comment(question: str, system: str, data: str, llm: Callable[[list[dict]], str] = call_llm) -> str:
    """Commentaire libre d'un résultat : le modèle ne voit que le bloc de données fourni."""
    user = question[:4000]
    if data:
        user = f"Données :\n{data[:12000]}\n\n{user}"
    msgs = [{"role": "system", "content": "Réponds en français, en markdown sobre. " + system[:1500]},
            {"role": "user", "content": user}]
    return llm(msgs).strip()


def _validate(text: str) -> tuple[Query | None, str | None]:
    try:
        data = extract_json(text)
        q = parse_query(data)
    except ValueError as e:
        return None, str(e)
    errs = catalog.validate_query(q)
    return (q, None) if not errs else (None, " ; ".join(errs))


def compose(question: str, current_query: dict | None, llm: Callable[[list[dict]], str] = call_llm,
            align: Callable[[Query], "values.Alignment"] = values.align, garde: Callable[[Query], None] | None = None) -> dict:
    """Le modèle propose ; le schéma valide ; les valeurs des filtres texte sont confrontées aux données
    (correspondance évidente remplacée, sinon un essai de plus avec les valeurs présentes). `garde` voit chaque requête
    proposée avant cette comparaison et peut la refuser (AskProtege)."""
    user = question.strip()
    if current_query:
        user = f"Requête actuelle :\n{json.dumps(current_query, ensure_ascii=False)}\n\nDemande : {user}\nRenvoie la requête complète modifiée."
    messages = [{"role": "system", "content": system_prompt()}, {"role": "user", "content": user}]
    schema_fails, attempt, best = 0, 0, None   # best : dernière requête valide, rendue si l'essai de correction échoue
    while True:
        attempt += 1
        text = llm(messages)
        q, err = _validate(text)
        if q is None:
            schema_fails += 1
            log.info("compose essai %d refusé : %s", attempt, "données protégées" if "gsm_" in text else err)
            if best is not None:
                return _answer(best, attempt)
            if schema_fails >= 2:
                raise AskError(f"le modèle n'a pas produit de requête valide en deux essais ({err})")
            messages += [{"role": "assistant", "content": text},
                         {"role": "user", "content": f"Réponse refusée : {err}. Renvoie uniquement un objet JSON corrigé."}]
            continue
        if garde is not None:
            garde(q)                  # avant la comparaison, qui enverrait les valeurs présentes au modèle
        a = align(q)
        if a.unresolved and best is None:
            best = a
            detail = f"{len(a.unresolved)} filtre(s), données protégées" if catalog.protections(q) else a.unresolved
            log.info("compose essai %d : valeurs absentes des données : %s", attempt, detail)      # jamais un nom de compte au journal
            messages += [{"role": "assistant", "content": text},
                         {"role": "user", "content": "Valeurs de filtre absentes des données : " + " ; ".join(a.unresolved)
                          + ". Utilise exactement une des valeurs présentes et renvoie uniquement l'objet JSON corrigé."}]
            continue
        return _answer(a, attempt)


def _answer(a: "values.Alignment", attempt: int) -> dict:
    nom = "données protégées" if catalog.protections(a.query) else a.query.name      # le modèle peut nommer la requête d'après un compte
    log.info("compose ok en %d essai(s) : %s", attempt, nom)
    return {"query": a.query.model_dump(by_alias=True), "summary": summarize(a.query), "attempts": attempt,
            "fixed": a.fixed, "unresolved": a.unresolved}
