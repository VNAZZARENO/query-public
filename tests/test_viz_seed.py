"""Graphiques de référence : chacun est cohérent avec les requêtes de référence, sans appeler de service."""
import json
from pathlib import Path

import query_api  # noqa: F401  (enregistre les sources)
from query import saved
from query.viz import data, store
from query.viz.schema import parse_viz

ROOT = Path(__file__).resolve().parents[1]


def test_seed_charts_du_depot_est_valide():
    saved.seed(ROOT / "seed_queries.json")
    items = json.loads((ROOT / "seed_charts.json").read_text(encoding="utf-8"))
    assert store.seed(ROOT / "seed_charts.json") == len(items) == 7
    for c in store.list_charts():
        v = parse_viz(store.get_chart(c["id"])["viz"])
        cols = data.columns(v.data)
        assert cols.errors == [], (c["name"], cols.errors)
        assert data.check_chart(v.chart, cols.final) == [], c["name"]
    assert store.seed(ROOT / "seed_charts.json") == 7 and len(store.list_charts()) == 7      # réappliqué sans doublon
