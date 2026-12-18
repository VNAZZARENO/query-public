from fastapi.testclient import TestClient

from query_api import app


def test_index_contient_les_zones_et_les_scripts():
    with TestClient(app) as c:
        html = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
    for id_ in ("pane-catalog", "pane-editor", "pane-result", "steps", "btn-run", "result-table", "provenance"):
        assert f'id="{id_}"' in html
    for js in ("api.js", "catalog.js", "editor.js", "flow.js", "result.js", "main.js"):
        assert f"/Query/static/js/{js}" in html
    assert 'id="flow"' in html and 'class="sidebar"' in html and 'id="pask-mount"' in html


def test_static_js_servi():
    with TestClient(app) as c:
        assert c.get("/static/js/editor.js").status_code == 200


def test_widget_ask_monte_derriere_le_portail_seulement():
    with TestClient(app) as c:
        avec = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
        sans = c.get("/").text
    assert "PASK_OPTIONS" in avec and "intercept" in avec and "/shared/ask/ask-widget.js" in avec
    assert "ask-widget.js" not in sans
    assert "/Query/static/js/saved.js" in avec and "/Query/static/js/ask.js" in avec


def test_tableau_permet_de_retirer_une_colonne():
    with TestClient(app) as c:
        js = c.get("/static/js/result.js").text
    assert "removeColumn" in js and "th-drop" in js and "type: 'select'" in js


def test_bouton_copier_tabule():
    with TestClient(app) as c:
        html = c.get("/").text
        js = c.get("/static/js/result.js").text
    assert 'id="btn-copy"' in html and "copyTsv" in js and "join('\\t')" in js


def test_interface_sans_dialogues_natifs_ni_capitales():
    # Refonte du 06/11/2026 : modales maison (ui.js), une seule feuille de style, aucune capitale ni espacement de lettres.
    with TestClient(app) as c:
        html = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
        css = c.get("/static/css/query.css").text
        js = "".join(c.get(f"/static/js/{n}.js").text for n in ("ui", "editor", "saved", "result", "main"))
    assert "/Query/static/js/ui.js" in html and "/Query/static/css/query.css" in html and "main.css" not in html
    assert 'id="sw-blocks"' in html and 'id="side-seg"' in html and 'id="asof-seg"' in html
    assert 'id="scope-btn"' in html and 'id="asof-field"' in html and "/static/js/scope.js" in html
    assert "window.prompt" not in js and "window.confirm" not in js and "QueryUI.modal" in js
    assert "uppercase" not in css and "letter-spacing" not in css and "prefers-reduced-motion" in css
    # 08/12/2026 : ni filet coloré d'un seul côté (teinte d'état seule), ni flou d'arrière-plan.
    assert "inset 3px 0 0" not in css and "border-left: 3px" not in css and "backdrop-filter" not in css


def test_un_seul_retour_au_portail_et_pas_de_lien_de_sante():
    # Décision 4 du 08/12/2026 : le logo porte le retour, libellé « Portail » ; ni lien de pied ni JSON de santé.
    with TestClient(app) as c:
        html = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
        viz = c.get("/visualize", headers={"X-Proxy-Prefix": "/Query"}).text
    for page in (html, viz):
        side = page[page.index('class="sidebar"'):page.index('<main')]
        assert side.count("https://localhost/") == 1 and ">Portail<" in side
        assert "api/health" not in side and "Retour" not in side and "Dashboard" not in page


def test_vue_d_ensemble_modifiable_et_panneau_dans_la_barre_laterale():
    # 06/11/2026 : requêtes et sources dans la barre latérale ; bulle d'édition, insertion, suppression et glisser dans la vue d'ensemble.
    with TestClient(app) as c:
        html = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
        flow = c.get("/static/js/flow.js").text
        editor = c.get("/static/js/editor.js").text
    side = html[html.index('class="sidebar"'):html.index('<main')]
    assert 'id="pane-side"' in side and 'id="saved-list"' in side and 'id="catalog-list"' in side
    assert "openEditor" in flow and "openAddMenu" in flow and "node-del" in flow and "dragstart" in flow
    assert "insertStep" in editor and "moveTo" in editor


def test_clic_sur_une_colonne_du_catalogue():
    # 06/11/2026 : raccourci — une colonne du catalogue se coche ou se décoche dans le bloc Colonnes final.
    with TestClient(app) as c:
        catalog = c.get("/static/js/catalog.js").text
        editor = c.get("/static/js/editor.js").text
    assert "col-pick" in catalog and "pickColumn" in catalog and "markPicked" in catalog
    assert "function pickColumn" in editor


def test_guide_des_expressions_dans_le_bloc_calculer():
    with TestClient(app) as c:
        js = c.get("/static/js/editor.js").text
        css = c.get("/static/css/query.css").text
    assert "function exprGuide" in js and "Guide des expressions" in js and "insertAtCursor" in js
    from query.expr import FUNCS
    for f in FUNCS:   # chaque fonction du moteur figure au guide
        assert f"['{f}(" in js
    assert ".expr-guide" in css and ".expr-chip" in css


def test_boutons_nouvelle_requete_et_nouveau_dossier():
    with TestClient(app) as c:
        html = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
    for id_ in ("btn-new", "saved-new-folder", "saved-expand"):
        assert f'id="{id_}"' in html
    assert "/Query/static/js/tree.js" in html and html.index("js/tree.js") < html.index("js/saved.js")


def test_menu_contextuel_charge_avant_les_listes():
    with TestClient(app) as c:
        html = c.get("/", headers={"X-Proxy-Prefix": "/Query"}).text
        js = c.get("/static/js/ctxmenu.js")
    assert js.status_code == 200 and "addEventListener('contextmenu'" in js.text and "e.shiftKey" in js.text
    assert html.index("js/ui.js") < html.index("js/ctxmenu.js") < html.index("js/tree.js") < html.index("js/saved.js")
    assert html.index("js/result.js") < html.index("js/menus.js") < html.index("js/main.js")


def test_bouton_total_present():
    with TestClient(app) as c:
        assert 'data-add="total"' in c.get("/").text


def test_scripts_et_styles_versionnes():
    """Sans version, un navigateur mêle l'ancien et le nouveau code après une mise en prod."""
    import re
    with TestClient(app) as c:
        for page in ("/", "/visualize"):
            liens = re.findall(r'(?:src|href)="(/Query/static/(?:js|css)/[^"]+)"', c.get(page, headers={"X-Proxy-Prefix": "/Query"}).text)
            assert len(liens) > 8 and all(re.search(r"\?v=[0-9a-f]{10}$", l) for l in liens)
            assert c.get(liens[0].removeprefix("/Query")).status_code == 200
