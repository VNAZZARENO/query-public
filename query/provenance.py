"""Traçabilité d'un appel source et erreurs nommées."""
from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import dataclass, field


@dataclass
class Provenance:
    source: str
    service: str
    url: str
    requested_date: str | None
    served_date: str | None
    fetched_at: str
    rows: int
    from_cache: bool = False
    warnings: list[str] = field(default_factory=list)
    scope: str = ""          # fonds de l'appel quand la source est répétée sur un périmètre (« FUND_A »), vide sinon
    arrete: str = ""         # arrêté demandé quand la source est répétée sur une série d'arrêtés, vide sinon

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


class SourceError(Exception):
    """Un service a répondu en erreur ou n'a pas répondu. Jamais de repli : on remonte le nom et l'URL."""

    def __init__(self, service: str, url: str, status: int | None, message: str):
        self.service, self.url, self.status, self.message = service, url, status, message
        super().__init__(f"{service} ({url}) : {message}")


def now_iso() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def resolve_date(requested: str | None, available: list[str]) -> tuple[str | None, str | None]:
    """Date servie parmi `available` (AAAA-MM-JJ) : la plus récente ≤ requested, ou la dernière si None.

    Retourne (servie, warning). Un glissement est toujours signalé ; l'absence de date donne (None, message).
    """
    dates = sorted(d for d in available if d)
    if not dates:
        return None, f"aucune date disponible au {requested} ou avant" if requested else "aucune date disponible"
    if requested is None:
        return dates[-1], None
    earlier = [d for d in dates if d <= requested]
    if not earlier:
        return None, f"aucune date disponible au {requested} ou avant"
    served = earlier[-1]
    return served, (None if served == requested else f"demandé {requested}, servi {served}")
