"""Contre les services réels : à lancer à la main sur la prod (.venv/bin/pytest -m integration -q)."""
import json
from pathlib import Path

import pytest

from query import engine
from query.schema import parse_query
from query.sources import positions, nav, dataloader  # noqa: F401

SEED = json.loads((Path(__file__).resolve().parents[1] / "seed_queries.json").read_text(encoding="utf-8"))


@pytest.mark.integration
@pytest.mark.parametrize("item", SEED, ids=[s["name"] for s in SEED])
def test_requete_seed_s_execute(item):
    r = engine.run(parse_query(item["query"]))
    assert len(r.df) >= 1
    assert all(p.rows >= 1 for p in r.provenance)
    print(f"\n{item['name']} : {len(r.df)} ligne(s) ; " +
          " ; ".join(f"{p.source} servi {p.served_date} ({p.rows} l.)" for p in r.provenance) +
          (f" ; avertissements : {r.warnings}" if r.warnings else "") +
          "\n" + r.df.head(3).to_string(index=False))


CHARTS = json.loads((Path(__file__).resolve().parents[1] / "seed_charts.json").read_text(encoding="utf-8"))


@pytest.mark.integration
@pytest.mark.parametrize("item", CHARTS, ids=[c["name"] for c in CHARTS])
def test_graphique_seed_se_trace(item):
    from query import saved
    from query.viz import run as viz_run
    from query.viz.schema import parse_viz
    saved.seed(Path(__file__).resolve().parents[1] / "seed_queries.json")
    r = viz_run.run(parse_viz({**item["viz"], "name": item["name"]}))
    assert r["n_rows"] > 0 and r["chart"]["series"]
