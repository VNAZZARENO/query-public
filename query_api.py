"""Point d'entrée du service Query (port 7025 par défaut).

Requêtes no-code par blocs sur les données Acme AM : positions, cash, VL, ESG EsgScreen, univers et séries
DataLoader. Fédération à la volée, moteur pandas, jobs asynchrones, Ask composeur de blocs.
"""
from __future__ import annotations

import hashlib
import logging
import logging.handlers
import re
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import BASE_DIR, settings
from query import acces, saved

VERSION = "0.1.0"
_PREFIX_RE = re.compile(r"^/[A-Za-z0-9_/-]*$")


def _setup_logging():
    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers):
        return
    root.setLevel(settings.log_level)
    h = logging.handlers.RotatingFileHandler(settings.log_file, maxBytes=5_000_000, backupCount=3)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s"))
    root.addHandler(h)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # une ligne INFO par appel source sinon


@asynccontextmanager
async def lifespan(app: FastAPI):
    _setup_logging()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("query.api")
    try:
        saved.init_db(settings.db_path)
        n = saved.seed(BASE_DIR / "seed_queries.json")
        log.info("%d requêtes de référence réappliquées", n)
    except Exception as e:  # un seed cassé ne doit pas empêcher le service de démarrer
        log.error("seed des requêtes de référence impossible : %s", e)
    try:
        from query.viz import store as viz_store
        log.info("%d graphiques de référence réappliqués", viz_store.seed(BASE_DIR / "seed_charts.json"))
    except Exception as e:  # un graphique de référence cassé ne doit pas empêcher le service de démarrer
        log.error("seed des graphiques de référence impossible : %s", e)
    log.info("Démarrage de Query v%s", VERSION)
    yield
    logging.getLogger("query.api").info("Arrêt")


app = FastAPI(title="Query", description="Requêtes no-code par blocs sur les données Acme AM.",
              version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(acces.AccesVerrouille)
async def acces_verrouille(request: Request, exc: acces.AccesVerrouille):
    return JSONResponse({"detail": str(exc), "code": acces.CODE}, status_code=401)


@app.exception_handler(acces.AccesIndisponible)
async def acces_indisponible(request: Request, exc: acces.AccesIndisponible):
    return JSONResponse({"detail": str(exc)}, status_code=503)


app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
# Change dès qu'un script ou une feuille de style change : jamais d'ancien et de nouveau fichier mêlés dans le cache du navigateur.
templates.env.globals["v"] = hashlib.sha256(b"".join(p.read_bytes() for p in sorted((BASE_DIR / "static").rglob("*"))
                                                       if p.suffix in (".js", ".css"))).hexdigest()[:10]

from query.sources import positions, nav, dataloader  # noqa: F401,E402  (enregistrent les sources au chargement)

if settings.demo:
    from query import demo
    from query.sources import common as _common

    _common.set_transport(demo.transport())
from routers import api as api_router, ask as ask_router, viz as viz_router  # noqa: E402
app.include_router(api_router.router)
app.include_router(ask_router.router)
app.include_router(viz_router.router)


def _base_url(request: Request) -> str:
    """Préfixe des URL de la page : annoncé par le portail dans X-Proxy-Prefix (validé), vide en direct."""
    prefix = request.headers.get("X-Proxy-Prefix")
    if prefix and _PREFIX_RE.match(prefix):
        return prefix.rstrip("/")
    return settings.base_url or settings.root_path or ""


@app.get("/", include_in_schema=False)
def page_index(request: Request):
    return templates.TemplateResponse(request, "index.html",
                                      {"base_url": _base_url(request), "version": VERSION, "page": "index"})


@app.get("/visualize", include_in_schema=False)
def page_visualize(request: Request):
    return templates.TemplateResponse(request, "visualize.html",
                                      {"base_url": _base_url(request), "version": VERSION, "page": "visualize"})


@app.get("/api/health", tags=["exploitation"])
def health():
    return {"service": "Query", "status": "ok", "version": VERSION, "port": settings.api_port}


if __name__ == "__main__":
    uvicorn.run(app, host=settings.api_host, port=settings.api_port, log_level="info")
