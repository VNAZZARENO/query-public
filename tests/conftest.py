"""Transport httpx factice : chaque test déclare les routes qu'il attend, tout le reste est une erreur."""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import httpx
import pytest

from config import settings
from query import saved
from query.sources import common

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeServices:
    def __init__(self):
        # (méthode, chemin) ou (méthode, hôte:port, chemin) -> (status, payload | callable(request))
        self.routes: dict[tuple, object] = {}
        self.calls: list[str] = []

    def add(self, path: str, payload, method: str = "GET", status: int = 200, host: str | None = None):
        key = (method, host, path) if host else (method, path)
        self.routes[key] = (status, payload)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        host = request.url.netloc.decode()
        hit = self.routes.get((request.method, host, request.url.path)) or self.routes.get((request.method, request.url.path))
        if hit is None:
            return httpx.Response(599, json={"error": f"route non simulée : {request.method} {host}{request.url.path}"})
        status, payload = hit
        if callable(payload):
            payload = payload(request)
        if isinstance(payload, httpx.Response):      # réponse qui dépend de la requête (jeton refusé)
            return payload
        return httpx.Response(status, json=payload)


@pytest.fixture
def services():
    fake = FakeServices()
    common.set_transport(httpx.MockTransport(fake.handler))
    yield fake
    common.set_transport(None)


@pytest.fixture(autouse=True)
def donnees_temporaires(tmp_path, monkeypatch):
    """Aucun test n'ouvre la base réelle data/query.db : chaque test a son dossier data."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    saved.init_db(tmp_path / "query.db")
    yield


# ── Faux binaire claude (claude -p) pour les moteurs de l'assistant ──

_FAUX = '''import json, os, sys, time
entree = sys.stdin.read()
with open(os.environ["FAUX_TRACE"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": entree, "cwd": os.getcwd()}) + "\\n")
time.sleep(float(os.environ.get("FAUX_DORMIR", "0")))
sorties = json.load(open(os.environ["FAUX_SORTIES"]))
n = sum(1 for _ in open(os.environ["FAUX_TRACE"])) - 1
print(sorties[min(n, len(sorties) - 1)])
sys.exit(int(os.environ.get("FAUX_CODE", "0")))
'''


@pytest.fixture
def faux_claude(tmp_path, monkeypatch):
    """Faux binaire claude : rejoue les sorties données dans l'ordre, trace argv, stdin et dossier courant."""
    exe = tmp_path / "claude"
    exe.write_text(f"#!{sys.executable}\n" + _FAUX)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    trace, sorties = tmp_path / "trace.jsonl", tmp_path / "sorties.json"
    monkeypatch.setattr(settings, "claude_bin", str(exe))
    monkeypatch.setenv("FAUX_TRACE", str(trace))
    monkeypatch.setenv("FAUX_SORTIES", str(sorties))

    class Faux:
        def repond(self, *textes, is_error=False):
            sorties.write_text(json.dumps([json.dumps({"type": "result", "is_error": is_error, "result": t}) for t in textes]))

        def brut(self, *lignes):
            sorties.write_text(json.dumps(list(lignes)))

        @property
        def appels(self):
            return [json.loads(l) for l in trace.read_text().splitlines()] if trace.exists() else []
    return Faux()


