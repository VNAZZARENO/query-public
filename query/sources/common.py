"""Client HTTP partagé par les adaptateurs. Toute erreur devient une SourceError nommée ; jamais de repli."""
from __future__ import annotations

import logging
import threading
import time

import httpx

from config import settings
from ..provenance import SourceError

log = logging.getLogger("query.sources")

SERVICE_LABELS = {
    "portfolios": "PortfolioService (:5002)",
    "performances": "PerformanceService (:5009)",
    "dataloader": "DataLoader (:7016)",
}
_BASES = {
    "portfolios": lambda: settings.portfolios_url,
    "performances": lambda: settings.performances_url,
    "dataloader": lambda: settings.dataloader_url,
}
_transport: httpx.BaseTransport | None = None
_client: httpx.Client | None = None
_lock = threading.Lock()


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """Tests : injecte un MockTransport (None pour revenir au réseau)."""
    global _transport, _client
    with _lock:
        _transport = transport
        if _client is not None:
            _client.close()
        _client = None
    clear_memo()


def _get_client() -> httpx.Client:
    global _client
    with _lock:
        if _client is None:
            _client = httpx.Client(timeout=settings.http_timeout_s, transport=_transport)
        return _client


def base_url(service: str) -> str:
    return _BASES[service]().rstrip("/")


def _request(method: str, service: str, path: str, **kw):
    url = f"{base_url(service)}{path}"
    label = SERVICE_LABELS[service]
    try:
        r = _get_client().request(method, url, **kw)
    except httpx.ConnectError as e:
        raise SourceError(label, url, None, "connexion refusée") from e
    except httpx.TimeoutException as e:
        raise SourceError(label, url, None, f"délai dépassé ({settings.http_timeout_s:.0f} s)") from e
    except httpx.HTTPError as e:
        raise SourceError(label, url, None, str(e)) from e
    if r.status_code >= 400:
        detail = ""
        try:
            body = r.json()
            detail = body.get("error") or body.get("detail") or "" if isinstance(body, dict) else ""
        except ValueError:
            pass
        raise SourceError(label, url, r.status_code, f"HTTP {r.status_code}{' : ' + str(detail) if detail else ''}")
    try:
        data = r.json()
    except ValueError as e:
        raise SourceError(label, url, r.status_code, "réponse non JSON") from e
    if isinstance(data, dict) and data.get("success") is False:
        raise SourceError(label, url, r.status_code, str(data.get("error") or "success=false"))
    return data


def get_json(service: str, path: str, params: dict | None = None, headers: dict | None = None, timeout: float | None = None):
    extra = {} if timeout is None else {"timeout": timeout}
    return _request("GET", service, path, params={k: v for k, v in (params or {}).items() if v is not None},
                    headers=headers, **extra)


# Listes que chaque lecture redemande à l'identique (fonds et dates disponibles, encours d'un fonds) : sur une requête
# multi-fonds ou une série d'arrêtés, la même URL partait des dizaines de fois. PortfolioService sert /api/funds en
# 0,5 s et une demande à la fois : 117 lectures de positions y passaient 58 s sur 66 (mesuré le 10/11/2026).
MEMO_TTL_S = 60.0
_memo: dict[tuple, tuple[float, object]] = {}
_memo_locks: dict[tuple, threading.Lock] = {}
_memo_guard = threading.Lock()


def get_json_memo(service: str, path: str, params: dict | None = None, headers: dict | None = None):
    """GET mémorisé 60 s. Un seul appel part pour une même URL, les lectures parallèles attendent sa réponse.
    Une erreur n'est pas mémorisée. « Réexécuter sans cache » vide cette mémoire (`clear_memo`)."""
    key = (service, path, tuple(sorted((k, str(v)) for k, v in (params or {}).items() if v is not None)))
    with _memo_guard:
        lock = _memo_locks.setdefault(key, threading.Lock())
    with lock:
        hit = _memo.get(key)
        if hit is not None and time.monotonic() - hit[0] < MEMO_TTL_S:
            return hit[1]
        data = get_json(service, path, params, headers)
        _memo[key] = (time.monotonic(), data)
        return data


def clear_memo() -> None:
    with _memo_guard:
        _memo.clear()
        _memo_locks.clear()


def post_json(service: str, path: str, body: dict, headers: dict | None = None):
    return _request("POST", service, path, json=body, headers=headers)


def split_list(value) -> list[str]:
    """« A, B ;C » -> ["A", "B", "C"] (paramètres de type liste saisis à la main)."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value).replace(";", ",").split(",") if v.strip()]


def as_of_or_none(as_of: str | None) -> str | None:
    return None if as_of in (None, "", "latest") else as_of


def fund_codes() -> list[str]:
    """Codes de fonds connus de PortfolioService (liste de valeurs de l'éditeur)."""
    return sorted(get_json_memo("portfolios", "/api/funds")["funds"].keys())


def fund_dates(fonds: str) -> list[str]:
    funds = get_json_memo("portfolios", "/api/funds")["funds"]
    if fonds not in funds:
        raise SourceError(SERVICE_LABELS["portfolios"], f"{base_url('portfolios')}/api/funds", 404,
                          f"fonds inconnu « {fonds} »")
    return list(funds[fonds].get("available_dates") or [])
