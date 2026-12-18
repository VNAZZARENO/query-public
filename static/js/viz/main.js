/* Démarrage de la page Graphiques : coque commune (thème, menu), ancres et recherche de la barre latérale,
   requêtes et graphiques sauvegardés, puis liens profonds ?viz=<id> et ?requete=<id>. */
(function () {
  const S = VizState;
  document.addEventListener('DOMContentLoaded', async () => {
    QueryUI.shell({ onTheme: () => window.VizPreview && VizPreview.redraw() });
    const sidebar = document.getElementById('sidebar');
    document.querySelectorAll('.nav-item[data-nav]').forEach(a => a.addEventListener('click', (e) => {
      e.preventDefault(); const t = document.getElementById(a.dataset.nav); if (!t) return;
      sidebar.classList.remove('open');
      t.scrollIntoView({ behavior: QueryUI.reduced() ? 'auto' : 'smooth', block: 'start' });
      document.querySelectorAll('.nav-item[data-nav]').forEach(x => x.classList.toggle('active', x === a));
    }));
    document.getElementById('side-search').addEventListener('input', () => VizCharts.draw());
    document.getElementById('viz-expand').addEventListener('click', () => VizCharts.setAll(true));
    document.getElementById('viz-collapse').addEventListener('click', () => VizCharts.setAll(false));
    document.getElementById('viz-save').addEventListener('click', () => VizCharts.save());
    document.getElementById('viz-new').addEventListener('click', (e) => VizCharts.newChart({}, e.currentTarget));
    document.getElementById('viz-new-folder').addEventListener('click', (e) => VizCharts.tree.newFolder(e.currentTarget));
    // Petit écran : la barre latérale se referme une fois le graphique choisi.
    document.getElementById('pane-side').addEventListener('click', e => { if (e.target.closest('.saved-main') && innerWidth <= 900) sidebar.classList.remove('open'); });

    VizCharts.skeleton(); VizDataPanel.render(); VizChartPanel.render();
    const [queries] = await Promise.all([
      QueryApi.get('/api/saved').catch(e => { S.queriesError = e.message; return []; }),
      VizCharts.refresh(),
    ]);
    S.queries = queries; S.queriesLoaded = true;
    VizDataPanel.render();

    const params = new URLSearchParams(location.search), vizId = params.get('viz'), queryId = params.get('requete');
    if (vizId) await VizCharts.load(vizId);
    else if (queryId) {
      // Un graphique part d'une requête sauvegardée : sans graphique choisi, le serveur propose le premier.
      const q = S.queries.find(x => x.id === queryId);
      if (!q) { toast('La requête demandée n’existe plus : choisissez-en une autre dans Données.', 'err'); return; }
      await S.load({ name: q.name, data: { query: { id: q.id, name: q.name }, joins: [], steps: [] }, chart: null }, {});
      VizCharts.mark();
      VizPreview.run();
    }
  });
})();
