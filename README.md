# Query — no-code, block-based queries over federated financial services

Query lets non-developers (portfolio managers, middle and back office) build data requests without writing SQL or
code. A query is a **stack of typed blocks**:

```
source → filter → columns → compute → sort → limit → group → share & rank → total → join
```

It is **executed on the fly against the services that own the data** (positions, cash, NAV, market data store).
Query has no warehouse of its own. Every result comes with its **provenance**: which service answered, the date
asked for, the date actually served, and the rows read. Results can be charted, saved, organised in folders and
exported to XLSX, CSV or parquet.

This is a public edition of an internal tool I built and run at an asset management firm. Connectors to internal
services that hold client or order data have been removed. **The remaining services are simulated by a deterministic
demo transport** (four fictitious funds), so everything runs on any machine.

![Block editor: top 10 weight of a fund](docs/editor.png)

## Quick start

```bash
make demo   # venv + server on http://localhost:7025 with QUERY_DEMO=true (fictitious funds FUND_A…FUND_D)
make test   # unit and API tests, no network
```

Python 3.11+. The demo comes with 17 reference queries and 7 charts (fund weights, currency and country exposure,
overdrafts, NAV in base 100, monthly performance, concentration…). Open one and press **Exécuter**, or use a deep
link: `/?saved=<id>`.

![Chart page: funds rebased to 100 since the start of the year](docs/chart.png)

## How it works

```
 browser (vanilla JS editor, Chart.js)                          FastAPI (query_api.py, routers/)
 ─ blocks, typed columns at every step  ── POST /api/run ──▶   schema.parse_query  (pydantic, typed blocks)
 ─ provenance, exports, charts          ◀── job id, poll ──    dimensions.resolve  (funds × as-of dates fan-out)
                                                               engine.run ──▶ catalog.SOURCES[...].fetch
                                                                     │            │
                                                                     │            └─ sources/common.get_json ──▶ services
                                                                     ▼                (httpx; demo: MockTransport)
                                                               steps.apply_step (pandas), cache, provenance
```

- **Typed catalog.** Each source declares its parameters and output columns (`query/catalog.py`). The editor knows
  the columns available after every block (`/api/validate`), so a filter or a group-by only offers what exists at
  that point.
- **Federation without silent fallback.** Sources call the owning services through one HTTP client
  (`query/sources/common.py`). Any failure becomes a named `SourceError` that shows the service, the URL and the
  status. A query never quietly switches to another source.
- **Dimensions.** "All funds" and series of as-of dates ("every month-end since…", relative dates like
  `fin_mois_precedent`) fan out into elementary reads (`query/dimensions.py`). Fan-out is bounded, and a fund
  with no data is omitted and reported rather than failing the whole query.
- **Asynchronous jobs.** `POST /api/run` returns a job id, and the browser polls for the result. A short-lived
  cache absorbs repeated reads, and a "re-read sources" action bypasses it.
- **Charts** (bar, line, pie, scatter, histogram) are built from saved queries with optional joins and
  preparation steps (`query/viz/`). Each chart carries a stable revision hash of itself and of the queries it
  depends on, so a downstream tool can detect changes without re-running anything.
- **Ask (optional).** An LLM translates a sentence into blocks, which the user reviews before running.
  The model only returns JSON, and that JSON is validated against the same schema as the editor, with one retry
  and then an explicit failure (`query/ask.py`). The engine is either any OpenAI-compatible endpoint
  (`QUERY_LLM_URL`, `QUERY_LLM_MODEL`) or a headless `claude -p` with no tools.
- **Demo transport** (`query/demo.py`). This `httpx.MockTransport` serves the real JSON shapes of the portfolio and
  performance services: holdings, cash accounts, NAV per share class and AUM. The values are deterministic and
  consistent with each other (holdings + cash = AUM). The source adapters are the production ones, and only the
  network is swapped.

## Layout

| Path | Role |
|---|---|
| `query/schema.py` | pydantic models of a query and its blocks |
| `query/catalog.py` | source registry, column typing through the block stack, validation |
| `query/engine.py`, `query/steps.py`, `query/expr.py` | execution, block semantics (pandas), safe expression language for computed columns |
| `query/dimensions.py`, `query/dates.py` | fund and date fan-out, relative dates |
| `query/sources/` | connectors: positions & cash, NAV by share class, market data store (optional, see below) |
| `query/viz/` | chart data preparation, shaping, saved charts |
| `query/demo.py` | simulated services for the demo |
| `routers/`, `templates/`, `static/` | API and front end (no build step) |

The `series`, `univers_membres`, `benchmarks` and `courbes_taux` sources read the parquet store of
[data_loader-public](https://github.com/VNAZZARENO/data_loader-public) when a clone sits next to this one
(`QUERY_DATALOADER_DIR`). Without it, they return an explicit error.

## Notes

- The UI and code comments are in French, the team's working language. Identifiers are in English.
- No authentication, by design: the tool runs behind an intranet proxy (`X-Proxy-Prefix` is honoured).
- All figures shown by the demo are fictitious.

---

## Français

**Query** permet de composer des requêtes sans code, sous forme de **pile de blocs** (source, filtre, colonnes,
calcul, tri, limite, regroupement, part et rang, total, jointure). Les blocs sont exécutés à la volée contre les
services qui détiennent les données : positions, trésorerie, VL par part, store de marché. Chaque résultat porte sa
**provenance** : service interrogé, date demandée, date servie, lignes lues. Les résultats se tracent en graphiques,
se sauvegardent, se rangent en dossiers et s'exportent en XLSX, CSV ou parquet.

Cette édition publique d'un outil interne en retire les connecteurs vers les données clients et le carnet d'ordres.
Les services restants y sont **simulés par un transport de démonstration déterministe** : quatre fonds fictifs,
avec des positions, de la trésorerie, des VL et des encours cohérents entre eux.

```bash
make demo   # serveur sur http://localhost:7025, fonds fictifs FUND_A…FUND_D
make test   # tests sans réseau
```

Points d'architecture :

- **Catalogue typé** : les colonnes sont connues à chaque bloc.
- **Fédération sans repli silencieux** : toute panne devient une erreur nommée.
- **Démultiplication** par fonds et par dates d'arrêté, bornée ; un fonds sans donnée est omis et signalé.
- **Exécution asynchrone** avec cache court.
- **Graphiques versionnés** par empreinte.
- **Composition par IA** validée par le même schéma que l'éditeur.

L'interface et les commentaires sont en français. Les données de la démo sont fictives.
