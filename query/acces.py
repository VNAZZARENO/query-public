"""Accès aux données protégées (MANDATES : comptes sous mandat).

Le jeton est celui que MANDATES a donné au navigateur contre le mot de passe ; Query ne voit jamais le mot de passe et n'écrit
le jeton nulle part. Trois règles :
- la route appelle `exiger` AVANT toute lecture : les caches (sources, Visualize) sont communs à tous les utilisateurs ;
- le jeton contrôlé voyage dans une variable de contexte, recopiée à chaque passage en thread (`dans_contexte`), jamais
  dans les paramètres d'un bloc (ils sont enregistrés et servent de clé de cache) ;
- le moteur revérifie qu'un jeton est posé (`verifier_contexte`) : une route oubliée refuse au lieu de servir le cache."""
from __future__ import annotations

import contextvars
import hashlib
import re
import threading
import time

from .provenance import SourceError

CODE = "gsm_verrouille"
MESSAGE = "Données MANDATES : mot de passe demandé."
RETENUE_S = 60
DELAI_S = 5             # contrôle d'un jeton : réponse immédiate, ou MANDATES est en panne
JETON: contextvars.ContextVar[str | None] = contextvars.ContextVar("gsm_jeton", default=None)

_FORME = re.compile(r"mandates\.\d{1,12}\.[0-9a-f]{64}")
_VALIDES: dict[str, float] = {}        # empreinte du jeton -> retenu valide jusqu'à (secondes Unix)
_VERROU = threading.Lock()


class AccesVerrouille(Exception):
    """Jeton absent, faux ou expiré : le mot de passe MANDATES est à saisir."""

    def __init__(self):
        super().__init__(MESSAGE)


class AccesIndisponible(Exception):
    """MANDATES ne répond pas : redemander le mot de passe n'y changerait rien."""


def vider() -> None:
    with _VERROU:
        _VALIDES.clear()


def _valide(jeton: str) -> bool:
    if not _FORME.fullmatch(jeton):
        return False
    empreinte, maintenant = hashlib.sha256(jeton.encode()).hexdigest(), time.time()
    with _VERROU:
        if _VALIDES.get(empreinte, 0) > maintenant:
            return True
    from .sources import common            # import tardif : les sources importent ce module
    try:
        rep = common.get_json("mandates", "/api/mandates/session", headers={"Authorization": f"Bearer {jeton}"}, timeout=DELAI_S)
    except SourceError as e:
        if e.status == 401:
            return False
        raise AccesIndisponible("MANDATES ne répond pas : données MANDATES indisponibles.") from e
    limite = min(maintenant + RETENUE_S, float(rep.get("expires_at") or 0))
    with _VERROU:
        for k in [k for k, v in _VALIDES.items() if v <= maintenant]:
            del _VALIDES[k]
        _VALIDES[empreinte] = limite
    return limite > maintenant


def exiger(protections, jeton: str | None) -> None:
    """Contrôle le jeton si la demande touche une donnée protégée, puis le pose pour les lectures qui suivent."""
    if not protections:
        return
    if not jeton or not _valide(jeton):
        raise AccesVerrouille()
    JETON.set(jeton)


def essayer(jeton: str | None) -> bool:
    """Pose le jeton s'il est valide, sans rien refuser (composition par l'IA du lab)."""
    try:
        exiger(("mandates",), jeton)
    except (AccesVerrouille, AccesIndisponible):
        return False
    return True


def verifier_contexte(protections) -> None:
    if protections and JETON.get() is None:
        raise AccesVerrouille()


def dans_contexte(fn, /, *args, **kwargs):
    """Appel à donner à un pool de threads : il s'y exécute avec le contexte d'ici, une copie par tâche."""
    ctx = contextvars.copy_context()
    return lambda: ctx.run(fn, *args, **kwargs)
