from fastapi.testclient import TestClient

from query_api import app


def test_health_repond():
    with TestClient(app) as c:
        r = c.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["service"] == "Query"
    assert body["status"] == "ok"


def test_page_accueil_utilise_le_prefixe_du_proxy():
    with TestClient(app) as c:
        r = c.get("/", headers={"X-Proxy-Prefix": "/Query"})
    assert r.status_code == 200
    assert '/Query/static/css/query.css' in r.text


def test_prefixe_invalide_ignore():
    with TestClient(app) as c:
        r = c.get("/", headers={"X-Proxy-Prefix": "http://evil"})
    assert 'http://evil' not in r.text
