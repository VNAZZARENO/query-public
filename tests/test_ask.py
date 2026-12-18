import json

import pytest

from query import ask
from query.sources import positions  # noqa: F401


def _valid():
    return json.dumps({"name": "Top 10", "as_of": "2026-10-31", "steps": [
        {"type": "source", "source": "positions", "params": {"fonds": "FUND_A"}},
        {"type": "sort", "by": [{"col": "poids", "desc": True}]}, {"type": "limit", "n": 10},
        {"type": "group", "by": [], "aggs": [{"col": "poids", "fn": "sum", "as": "poids_top10"}]}]})


def test_prompt_systeme_decrit_le_catalogue():
    p = ask.system_prompt()
    assert "positions" in p and "esg_positions" in p and "poids" in p
    assert "\"type\": \"join\"" in p or "join" in p
    assert "Poids du top 10" in p          # exemples issus du seed


def test_extract_json_premier_objet_equilibre():
    assert ask.extract_json('Voici : {"a": {"b": 1}} et du bruit }')["a"]["b"] == 1
    with pytest.raises(ValueError):
        ask.extract_json("pas de json")


def test_compose_valide_du_premier_coup():
    out = ask.compose("poids du top 10 de FUND_A au 31/10", None, llm=lambda msgs: "```json\n" + _valid() + "\n```")
    assert out["attempts"] == 1 and out["query"]["steps"][2]["n"] == 10
    assert "10" in out["summary"] and "FUND_A" in out["summary"]


def test_compose_retente_avec_l_erreur():
    seen = []
    def llm(msgs):
        seen.append(msgs)
        return '{"steps": [{"type": "limit", "n": 5}]}' if len(seen) == 1 else _valid()
    out = ask.compose("q", None, llm=llm)
    assert out["attempts"] == 2
    assert "premier bloc" in seen[1][-1]["content"]        # l'erreur de validation est renvoyée au modèle


def test_compose_echoue_apres_deux_essais():
    with pytest.raises(ask.AskError, match="deux essais"):
        ask.compose("q", None, llm=lambda m: "je ne sais pas")


def test_compose_refuse_une_source_inconnue():
    bad = json.dumps({"steps": [{"type": "source", "source": "bourse", "params": {}}]})
    with pytest.raises(ask.AskError, match="source inconnue"):
        ask.compose("q", None, llm=lambda m: bad)


def test_compose_transmet_la_requete_courante():
    seen = []
    def llm(msgs):
        seen.append(msgs)
        return _valid()
    cur = json.loads(_valid())
    ask.compose("ajoute un filtre ESG < 3", cur, llm=llm)
    assert "Requête actuelle" in seen[0][-1]["content"] and "positions" in seen[0][-1]["content"]


def test_summarize():
    from query.schema import parse_query
    s = ask.summarize(parse_query(json.loads(_valid())))
    assert s.startswith("Positions FUND_A") and "tri poids décroissant" in s and "10 lignes" in s and "somme(poids)" in s


def test_route_compose_valide_le_corps():
    from fastapi.testclient import TestClient
    from query_api import app
    with TestClient(app) as c:
        assert c.post("/api/ask/compose", json={"question": ""}).status_code == 400
        assert c.post("/api/ask/compose", json={"question": "x" * 2001}).status_code == 400


# ── Valeurs des filtres texte confrontées aux données ───────────────────────────────────────────────

import pandas as pd

from query import catalog, values
from query.catalog import Column, Source
from query.provenance import Provenance


@pytest.fixture
def pays_source(monkeypatch):
    df = pd.DataFrame({"pays": ["FR", "GB", "NL", "FR", "DE"], "secteur": ["Banques", "Énergie", "Banques", "Santé", "Santé"]})
    sid = "fake_pays_ask"
    monkeypatch.setitem(catalog.SOURCES, sid, Source(
        sid, "Fake", "Svc", "", (), (Column("pays", "str"), Column("secteur", "str")),
        lambda p, d: (df, Provenance(sid, "Svc (:1)", "http://x", d, "2026-10-31", "now", len(df)))))
    return sid


def _q(sid, where):
    return json.dumps({"name": "t", "steps": [{"type": "source", "source": sid, "params": {}},
                                             {"type": "filter", "where": where}]})


def test_align_remplace_noms_de_pays_et_casse(pays_source):
    from query.schema import parse_query
    q = parse_query(json.loads(_q(pays_source, [{"col": "pays", "op": "in", "value": ["France", "Royaume-Uni", "nl"]},
                                                {"col": "secteur", "op": "==", "value": "energie"}])))
    a = values.align(q)
    w = a.query.steps[1].where
    assert w[0].value == ["FR", "GB", "NL"] and w[1].value == "Énergie"
    assert len(a.fixed) == 4 and not a.unresolved
    assert q.steps[1].where[0].value == ["France", "Royaume-Uni", "nl"]   # requête d'origine intacte


def test_align_valeur_sans_correspondance_listee(pays_source):
    from query.schema import parse_query
    a = values.align(parse_query(json.loads(_q(pays_source, [{"col": "pays", "op": "==", "value": "Japon"},
                                                             {"col": "secteur", "op": "==", "value": "Tech"}]))))
    assert a.query.steps[1].where[0].value == "JP"          # colonne de codes pays : le code, même sans ligne
    assert a.query.steps[1].where[1].value == "Tech"
    assert len(a.unresolved) == 1 and "Banques, Santé, Énergie" in a.unresolved[0]


def test_compose_aligne_france_sur_fr(pays_source):
    out = ask.compose("lignes françaises", None, llm=lambda m: _q(pays_source, [{"col": "pays", "op": "==", "value": "France"}]))
    assert out["query"]["steps"][1]["where"][0]["value"] == "FR" and out["attempts"] == 1
    assert out["fixed"] and "France" in out["fixed"][0] and out["unresolved"] == []


def test_compose_redemande_avec_les_valeurs_presentes(pays_source):
    seen = []
    def llm(msgs):
        seen.append(msgs)
        return _q(pays_source, [{"col": "secteur", "op": "==", "value": "Tech" if len(seen) == 1 else "Santé"}])
    out = ask.compose("q", None, llm=llm)
    assert out["attempts"] == 2 and out["query"]["steps"][1]["where"][0]["value"] == "Santé"
    assert "absentes des données" in seen[1][-1]["content"] and "Banques" in seen[1][-1]["content"]


def test_compose_garde_la_requete_si_la_correction_echoue(pays_source):
    replies = iter([_q(pays_source, [{"col": "secteur", "op": "==", "value": "Tech"}]), "pas de json"])
    out = ask.compose("q", None, llm=lambda m: next(replies))
    assert out["query"]["steps"][1]["where"][0]["value"] == "Tech" and out["unresolved"]


def test_align_source_indisponible_laisse_la_clause(monkeypatch):
    from query.provenance import SourceError
    from query.schema import parse_query
    def boom(p, d):
        raise SourceError("Svc", "http://x", None, "service coupé")
    monkeypatch.setitem(catalog.SOURCES, "fake_down", Source("fake_down", "Down", "Svc", "", (), (Column("pays", "str"),), boom))
    a = values.align(parse_query(json.loads(_q("fake_down", [{"col": "pays", "op": "==", "value": "France"}]))))
    assert a.query.steps[1].where[0].value == "France" and not a.fixed and not a.unresolved


def test_summarize_perimetre_et_dates_relatives():
    from query.schema import parse_query
    q = parse_query({"as_of": "fin_mois_precedent", "fonds": "tous", "steps": [{"type": "source", "source": "positions", "params": {}}]})
    assert ask.summarize(q) == "Positions tous les fonds (arrêté : fin du mois précédent)"
    q = parse_query({"fonds": ["FUND_A", "FUND_B"], "steps": [{"type": "source", "source": "vl", "params": {"start": "-3m"}}]})
    assert ask.summarize(q) == "VL et encours FUND_A, FUND_B il y a 3 mois (dernière date)"


def test_prompt_decrit_le_perimetre_et_les_dates_relatives():
    p = ask.system_prompt()
    assert '"fonds": ["FUND_A"] ou "tous"' in p and "fin_mois_precedent" in p and "-3m" in p
    assert '"fonds": "tous"' in p            # un exemple de requête tous fonds vient des seeds


def test_seeds_valides_contre_le_catalogue():
    from query import catalog
    from query.schema import parse_query
    from config import BASE_DIR
    for it in json.loads((BASE_DIR / "seed_queries.json").read_text(encoding="utf-8")):
        assert catalog.validate_query(parse_query(it["query"])) == [], it["name"]


def test_summarize_serie_et_comparaison_de_dates():
    from query.schema import parse_query
    q = parse_query({"arretes": {"debut": "debut_annee", "pas": "mois"}, "steps": [{"type": "source", "source": "vl", "params": {}}]})
    assert ask.summarize(q) == "VL et encours à chaque fin de mois depuis début d'année"
    q = parse_query({"fonds": ["FUND_A"], "steps": [
        {"type": "source", "source": "positions", "params": {}},
        {"type": "join", "right": {"steps": [{"type": "source", "source": "positions", "params": {}, "as_of": "fin_mois_precedent"}]},
         "on": [{"left": "fonds", "right": "fonds"}, {"left": "isin", "right": "isin"}], "how": "outer"}]})
    assert ask.summarize(q) == ("Positions FUND_A (dernière date), jointure (toutes les lignes) avec Positions "
                                "(arrêté : fin du mois précédent) sur fonds, isin")
    p = ask.system_prompt()
    assert '"arretes"' in p and "outer" in p and "nz(" in p


def test_summarize_et_prompt_du_bloc_part_et_rang():
    from query.schema import parse_query
    q = parse_query({"fonds": "tous", "steps": [{"type": "source", "source": "positions", "params": {}},
                                               {"type": "window", "fn": "rang", "col": "poids", "by": ["fonds"], "as": "rang"}]})
    assert ask.summarize(q).endswith("rang de poids par fonds")
    assert '"type": "window"' in ask.system_prompt()


# ── Moteur Claude (claude -p sans tête) ─────────────────────────────────────────────────────────────

import os
import time

from config import settings


def _loin():
    return time.monotonic() + 30


def test_claude_sans_outil_ni_mcp_ni_session(faux_claude):
    faux_claude.repond("bonjour")
    msgs = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "question ?"}]
    assert ask.claude_llm(_loin())(msgs) == "bonjour"
    (a,) = faux_claude.appels
    argv = a["argv"]
    assert argv[:3] == ["-p", "--output-format", "json"]
    assert argv[argv.index("--model") + 1] == settings.claude_model
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv and "--mcp-config" not in argv
    assert argv[argv.index("--system-prompt") + 1] == "SYS"
    assert a["stdin"] == "question ?"
    assert a["cwd"].endswith("claude_travail") and os.listdir(a["cwd"]) == []


def test_claude_reprend_l_echange_de_correction_sur_l_entree(faux_claude):
    faux_claude.repond("x")
    ask.claude_llm(_loin())([{"role": "system", "content": "S"}, {"role": "user", "content": "Q"},
                             {"role": "assistant", "content": "{mauvais}"}, {"role": "user", "content": "Réponse refusée"}])
    stdin = faux_claude.appels[0]["stdin"]
    assert stdin.index("Q") < stdin.index("Ta réponse précédente :\n{mauvais}") < stdin.index("Correction demandée :\nRéponse refusée")


def test_claude_erreurs_deviennent_askerror(faux_claude, monkeypatch):
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "Q"}]
    faux_claude.repond("quota atteint", is_error=True)
    with pytest.raises(ask.AskError, match="quota atteint"):
        ask.claude_llm(_loin())(msgs)
    faux_claude.brut("pas du json")
    with pytest.raises(ask.AskError, match="illisible"):
        ask.claude_llm(_loin())(msgs)
    faux_claude.repond("ok")
    monkeypatch.setenv("FAUX_CODE", "1")
    with pytest.raises(ask.AskError):
        ask.claude_llm(_loin())(msgs)
    monkeypatch.delenv("FAUX_CODE")
    monkeypatch.setenv("FAUX_DORMIR", "5")
    with pytest.raises(ask.AskError, match="délai dépassé"):
        ask.claude_llm(time.monotonic() + 2)(msgs)
    with pytest.raises(ask.AskError, match="délai dépassé"):   # budget épuisé : pas de lancement
        ask.claude_llm(time.monotonic())(msgs)
    monkeypatch.setattr(settings, "claude_bin", "/nulle/part/claude")
    with pytest.raises(ask.AskError, match="introuvable"):
        ask.claude_llm(_loin())(msgs)


def test_compose_par_claude_avec_correction(faux_claude):
    faux_claude.repond('{"steps": [{"type": "limit", "n": 5}]}', "Voici :\n" + _valid())
    out = ask.compose("poids du top 10 de FUND_A au 31/10", None, llm=ask.llm_for("claude"))
    assert out["attempts"] == 2 and out["query"]["steps"][2]["n"] == 10
    assert "Correction demandée" in faux_claude.appels[1]["stdin"]


def test_llm_for():
    assert ask.llm_for("locale") is ask.call_llm
    with pytest.raises(ValueError):
        ask.llm_for("gpt")


def test_routes_moteur(faux_claude, monkeypatch):
    from fastapi.testclient import TestClient
    from query_api import app
    monkeypatch.setattr(ask, "call_llm", lambda msgs: _valid())
    with TestClient(app) as c:
        assert c.post("/api/ask/compose", json={"question": "q", "moteur": "gpt"}).status_code == 400
        r = c.post("/api/ask/compose", json={"question": "top 10 FUND_A"})
        assert r.status_code == 200 and r.json()["moteur"] == "locale" and not faux_claude.appels
        faux_claude.repond(_valid())
        r = c.post("/api/ask/compose", json={"question": "top 10 FUND_A", "moteur": "claude"})
        assert r.status_code == 200 and r.json()["moteur"] == "claude" and len(faux_claude.appels) == 1
        faux_claude.repond("Trois lignes notables.")
        r = c.post("/api/ask/comment", json={"question": "Commente", "system": "N'invente rien.",
                                             "data": "isin;poids\nFR1;3,2", "protection": [], "moteur": "claude"})
        assert r.status_code == 200 and r.json() == {"text": "Trois lignes notables.", "moteur": "claude"}
        a = faux_claude.appels[-1]
        assert "N'invente rien." in a["argv"][a["argv"].index("--system-prompt") + 1]
        assert a["stdin"].startswith("Données :\nisin;poids\nFR1;3,2") and a["stdin"].endswith("Commente")
        faux_claude.repond("refus", is_error=True)
        assert c.post("/api/ask/comment", json={"question": "Commente", "protection": [], "moteur": "claude"}).status_code == 502
        assert c.post("/api/ask/comment", json={"question": ""}).status_code == 400
