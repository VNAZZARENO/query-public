"""Page Visualize : fichiers servis, Chart.js local, zones de la page."""
import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from query_api import app

VENDOR = Path(__file__).resolve().parents[1] / "static" / "vendor"


def test_chartjs_local_et_empreinte():
    name = "chart-4.4.1.umd.min.js"
    attendu = dict(line.split()[::-1] for line in (VENDOR / "SHA256SUMS").read_text().splitlines())[name]
    assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == attendu
    with TestClient(app) as c:
        assert c.get(f"/static/vendor/{name}").status_code == 200


def test_rendu_couvre_les_cinq_types_sans_calcul():
    with TestClient(app) as c:
        js = c.get("/static/js/viz/render.js").text
    assert "const BUILD = { bar, line, pie, scatter, histogram }" in js and "window.VizRender" in js
    assert "polyfit" not in js and "reduce((a, b) => a + b" not in js      # aucun agrégat ni ajustement dans la page
    assert "cdn." not in js and "prefers-reduced-motion" in js


IDS = ("viz-name", "viz-save", "viz-refresh", "viz-run", "viz-data-errors", "viz-query", "viz-joins", "viz-add-join",
       "viz-steps", "viz-add-filter", "viz-add-compute", "viz-columns", "viz-type", "viz-encodings", "viz-title",
       "viz-status", "viz-warnings", "viz-notes", "viz-canvas-wrap", "viz-canvas", "viz-empty", "viz-stats", "viz-png",
       "viz-copy", "viz-table", "viz-rows", "viz-provenance", "viz-list", "side-search")
SCRIPTS = ("api.js", "ui.js", "prov.js", "viz/render.js", "viz/state.js", "viz/data-panel.js", "viz/chart-panel.js",
           "viz/preview.js", "viz/charts-list.js", "viz/main.js")


def test_page_visualize_zones_et_scripts():
    with TestClient(app) as c:
        html = c.get("/visualize", headers={"X-Proxy-Prefix": "/Query"}).text
    for id_ in IDS:
        assert f'id="{id_}"' in html, id_
    for js in SCRIPTS:
        assert f"/Query/static/js/{js}" in html, js
    assert "/Query/static/vendor/chart-4.4.1.umd.min.js" in html
    assert "jsdelivr" not in html and "cdnjs" not in html
    assert "editor.js" not in html and "QueryAsk.compose" not in html   # l'éditeur de blocs et sa composition restent sur Requêtes


def test_bascule_entre_requetes_et_graphiques():
    with TestClient(app) as c:
        index = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
        viz = c.get("/visualize", headers={"X-Proxy-Prefix": "/Query"}).text
    for html in (index, viz):
        assert 'href="/Query/"' in html and 'href="/Query/visualize"' in html
    assert 'data-module="index" aria-current="page"' in index and 'data-module="visualize" aria-current="page"' in viz
    assert 'id="pane-editor"' in index and 'id="pane-editor"' not in viz


def test_scripts_de_la_page_servis_et_sans_dialogue_natif():
    with TestClient(app) as c:
        js = "".join(c.get(f"/static/js/{n}").text for n in SCRIPTS if n.startswith("viz/"))
        ui = c.get("/static/js/ui.js").text
    assert "window.prompt" not in js and "window.confirm" not in js and "alert(" not in js
    assert "window.el" in ui and "function shell" in ui


def test_panneau_donnees():
    with TestClient(app) as c:
        state = c.get("/static/js/viz/state.js").text
        panel = c.get("/static/js/viz/data-panel.js").text
    assert "window.VizState" in state and "/api/viz/columns" in state and "viz:changed" in state and "viz:columns" in state
    assert "window.VizDataPanel" in panel and "/?saved=" in panel
    for texte in ("Lignes communes", "Toutes les lignes de gauche", "Toutes les lignes", "Ajouter une clé"):
        assert texte in panel


def test_panneau_graphique_et_apercu():
    with TestClient(app) as c:
        panel = c.get("/static/js/viz/chart-panel.js").text
        preview = c.get("/static/js/viz/preview.js").text
        prov = c.get("/static/js/prov.js").text
        result = c.get("/static/js/result.js").text
        index = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
    for texte in ("Barres", "Courbe", "Circulaire", "Nuage de points", "Histogramme", "Nombre de lignes", "Droite de tendance",
                  "Base 100", "Regrouper les dates", "Échelle logarithmique"):
        assert texte in panel, texte
    assert "/api/viz/run" in preview and "VizRender.draw" in preview and "VizRender.statLine" in preview and "QueryProv.render" in preview
    assert "window.QueryProv" in prov and "QueryProv.render" in result and "/Query/static/js/prov.js" in index


def test_sauvegarde_liens_et_passerelles():
    with TestClient(app) as c:
        charts = c.get("/static/js/viz/charts-list.js").text
        main = c.get("/static/js/viz/main.js").text
        saved_js = c.get("/static/js/saved.js").text
        result = c.get("/static/js/result.js").text
        index = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
    assert "window.VizCharts" in charts and "/api/viz/saved" in charts and "QueryUI.modal" in charts
    assert "'viz'" in main and "'requete'" in main                      # liens profonds ?viz= et ?requete=
    assert 'id="btn-viz"' in index and "/visualize?requete=" in result
    assert "/api/viz/saved?query=" in saved_js                          # graphiques qui emploient la requête à supprimer


def test_exports():
    with TestClient(app) as c:
        html = c.get("/visualize").text
        render = c.get("/static/js/viz/render.js").text
        preview = c.get("/static/js/viz/preview.js").text
    assert 'data-viz-export="csv"' in html and 'data-viz-export="xlsx"' in html
    assert "toPng" in render and "toBlob" in render
    assert "/api/viz/export" in preview and "join('\\t')" in preview


def test_codes_couleur_des_groupes_et_pictogrammes():
    # 12/11/2026 : pastille de couleur par groupe (la couleur suit le nom du groupe) sur les deux listes, pictogramme du
    # type sur chaque graphique sauvegardé et dans le sélecteur de type.
    with TestClient(app) as c:
        ui = c.get("/static/js/ui.js").text
        css = c.get("/static/css/query.css").text
        charts = c.get("/static/js/viz/charts-list.js").text
        saved_js = c.get("/static/js/saved.js").text
        tree = c.get("/static/js/tree.js").text
        panel = c.get("/static/js/viz/chart-panel.js").text
    assert "function groupTone" in ui and "function chartIcon" in ui
    for t in ("bar", "line", "pie", "scatter", "histogram"):
        assert f"{t}: '<" in ui, t                                   # un pictogramme par type de graphique
    assert "--cat-1" in css and '[data-cat="1"]' in css and ".grp-chip" in css and ".saved-mark" in css
    # La couleur est posée par l'arbre de dossiers commun aux deux listes (tree.js, 12/11/2026), qui accepte la couleur
    # choisie pour le dossier.
    assert "QueryUI.groupTone(n.nom, n.f ? n.f.couleur : null)" in tree and "QueryUI.chartIcon" in charts
    assert "QueryTree.create" in charts and "QueryTree.create" in saved_js
    assert "QueryUI.chartIcon" in panel


def test_boutons_nouveau_graphique_et_nouveau_dossier():
    with TestClient(app) as c:
        html = c.get("/visualize", headers={"X-Proxy-Prefix": "/Query"}).text
    for id_ in ("viz-new", "viz-new-folder", "viz-expand"):
        assert f'id="{id_}"' in html
    assert html.index("js/tree.js") < html.index("js/viz/charts-list.js")


def test_menu_contextuel_de_la_page_graphiques():
    with TestClient(app) as c:
        html = c.get("/visualize", headers={"X-Proxy-Prefix": "/Query"}).text
        assert c.get("/static/js/viz/menus.js").status_code == 200
    assert html.index("js/ctxmenu.js") < html.index("js/tree.js") < html.index("js/viz/charts-list.js") < html.index("js/viz/menus.js") < html.index("js/viz/main.js")


def test_page_visualize_assistant_derriere_le_portail():
    with TestClient(app) as c:
        html = c.get("/visualize", headers={"X-Proxy-Prefix": "/Query"}).text
        direct = c.get("/visualize").text
    assert "/shared/ask/ask-widget.js" in html and "VizAsk.compose" in html and "commenter_graphique" in html
    assert html.index("viz/main.js") < html.index("/static/js/ask.js") < html.index("viz/ask.js") < html.index("ask-widget.js")
    assert "ask-widget.js" not in direct          # en accès direct, pas de widget (pas de portail)
