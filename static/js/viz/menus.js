/* Menus du clic droit de la page Graphiques (moteur : ctxmenu.js ; liste des graphiques et dossiers : tree.js,
   charts-list.js). Aperçu (exports, retracer ; sur une barre, une part ou une série : filtrer ou exclure sa valeur),
   blocs de la carte Données (jointures, préparation), et menu de la page.

   Filtrer depuis le graphique ajoute un bloc Filtrer à la préparation (le graphique se retrace seul). L'entrée n'est
   proposée que si la valeur tracée est la valeur brute de la colonne : catégorie d'une colonne texte, jamais
   « Autres » (regroupement du top N) ni une date regroupée par mois ou par année. */
(function () {
  const S = VizState;
  const byId = id => document.getElementById(id);
  const base = window.QUERY_BASE || '';
  const OTHERS = 'Autres', EMPTY = '(vide)';
  const click = id => () => byId(id)?.click();
  const traced = () => !!(window.VizPreview && VizPreview.last);
  const touch = () => { VizDataPanel.render(); S.changed('data'); };

  function addFilter(col, op, value) {
    const clause = { col, op }; if (!['is_null', 'not_null'].includes(op)) clause.value = value;
    S.viz.data.steps.push({ type: 'filter', where: [clause] });
    touch();
    QueryUI.pulse(document.querySelector('#viz-steps .viz-block:last-child'));
    toast(op === '!=' ? `« ${value} » exclu` : op === 'is_null' ? `${col} : lignes vides gardées` : `Filtre « ${col} = ${value} » ajouté à la préparation`, 'ok');
  }
  /* Valeur brute sous le pointeur : [{ col, value }] pour l'abscisse (catégorie) et pour la série, s'il y a lieu. */
  function pointed(e) {
    const canvas = byId('viz-canvas'), chart = window.Chart && Chart.getChart(canvas), payload = VizPreview.last && VizPreview.last.chart;
    if (!chart || !payload || canvas.hidden) return [];
    let hits = [];
    try { hits = chart.getElementsAtEventForMode(e, 'nearest', { intersect: true }, false); } catch (err) { return []; }
    if (!hits.length) return [];
    const { datasetIndex, index } = hits[0], out = [];
    const textCol = col => col && S.colType(col) === 'str';
    const x = payload.x || {};
    if (x.kind === 'category' && Array.isArray(payload.categories) && textCol(x.col)) {
      const v = payload.categories[index];
      if (v !== OTHERS && v !== undefined) out.push({ col: x.col, value: v === EMPTY || v == null ? null : v });
    }
    const c = S.viz.chart || {}, ser = (payload.series || [])[datasetIndex];
    if (c.series && (c.y || []).length <= 1 && ser && textCol(c.series) && ser.name !== OTHERS) out.push({ col: c.series, value: ser.name === EMPTY ? null : ser.name });
    return out;
  }
  function filterItems(found) {
    return found.flatMap(({ col, value }) => value == null
      ? [{ label: `${col} : garder les vides`, icon: 'filter', run: () => addFilter(col, 'is_null') }]
      : [{ label: `Filtrer sur « ${QueryMenu.short(String(value), 24)} »`, icon: 'filter', hint: col, run: () => addFilter(col, '==', value) },
         { label: `Exclure « ${QueryMenu.short(String(value), 24)} »`, icon: 'x', hint: col, run: () => addFilter(col, '!=', value) }]);
  }
  async function copyImage() {
    const canvas = byId('viz-canvas');
    try {
      const blob = await new Promise(r => canvas.toBlob(r, 'image/png'));
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
      toast('Image copiée', 'ok');
    } catch (e) { toast('Copie d’image refusée par le navigateur : téléchargement à la place', 'warn'); byId('viz-png').click(); }
  }

  QueryMenu.register('#viz-canvas-wrap', (node, e) => {
    const on = traced(), found = on ? pointed(e) : [];
    return { title: byId('viz-title').textContent || 'Aperçu', subtitle: found.length ? QueryMenu.short(String(found[0].value ?? EMPTY), 24) : undefined, items: [
      ...filterItems(found), '-',
      { label: "Copier l'image", icon: 'image', disabled: !on, run: copyImage },
      { label: 'Image PNG', icon: 'download', hint: 'titre et source', disabled: !on, run: click('viz-png') },
      { label: 'Copier les données', icon: 'copy', disabled: !on, run: click('viz-copy') },
      { label: 'Exporter', icon: 'table', disabled: !on, sub: [
        { label: 'XLSX', hint: 'données, tableau, provenance', run: () => document.querySelector('[data-viz-export="xlsx"]').click() },
        { label: 'CSV', hint: 'données du graphique', run: () => document.querySelector('[data-viz-export="csv"]').click() },
      ] },
      '-',
      { label: 'Tracer', icon: 'play', disabled: !S.viz.data.query, run: click('viz-run') },
      { label: 'Relire les sources', icon: 'history', disabled: !S.viz.data.query, run: click('viz-refresh') },
    ] };
  });

  /* ── Carte Données ── */
  const openQuery = id => { location.href = base + '/?saved=' + encodeURIComponent(id); };
  const resolveId = ref => ref && (ref.id || ((S.queries || []).find(q => q.name === ref.name) || {}).id);
  QueryMenu.register('#viz-query', () => {
    const id = resolveId(S.viz.data.query); if (!id) return null;
    return { title: S.viz.data.query.name || 'Requête de départ', subtitle: 'Requête de départ', items: [
      { label: 'Ouvrir la requête', icon: 'right', run: () => openQuery(id) },
      { label: 'Ouvrir dans un nouvel onglet', icon: 'arrowup', run: () => window.open(location.origin + base + '/?saved=' + id, '_blank', 'noopener') },
    ] };
  });
  QueryMenu.register('#viz-joins > .viz-block', (node) => {
    const k = [...node.parentElement.children].indexOf(node), j = S.viz.data.joins[k]; if (!j) return null;
    const id = resolveId(j.query);
    return { title: (j.query && j.query.name) || `Jointure ${k + 1}`, subtitle: `Jointure ${k + 1}`, items: [
      { label: 'Ouvrir la requête jointe', icon: 'right', disabled: !id, run: () => openQuery(id) },
      { label: 'Ajouter une clé', icon: 'plus', run: () => { j.on.push({ left: '', right: '' }); touch(); } },
      '-',
      { label: 'Retirer la jointure', icon: 'trash', danger: true, run: () => { S.viz.data.joins.splice(k, 1); touch(); } },
    ] };
  });
  QueryMenu.register('#viz-steps > .viz-block', (node) => {
    const st = S.viz.data.steps, i = [...node.parentElement.children].indexOf(node), s = st[i]; if (!s) return null;
    const move = d => () => { const [x] = st.splice(i, 1); st.splice(i + d, 0, x); touch(); };
    return { title: s.type === 'filter' ? 'Filtrer' : 'Calculer', subtitle: `Bloc ${i + 1}`, items: [
      { label: 'Dupliquer', icon: 'copy', run: () => { st.splice(i + 1, 0, JSON.parse(JSON.stringify(s))); touch(); } },
      { label: 'Monter', icon: 'up', disabled: i === 0, run: move(-1) },
      { label: 'Descendre', icon: 'down', disabled: i === st.length - 1, run: move(1) },
      '-',
      { label: 'Retirer le bloc', icon: 'trash', danger: true, run: () => { st.splice(i, 1); touch(); } },
    ] };
  });

  /* ── Menu de la page ── */
  QueryMenu.page = () => [
    { label: 'Tracer', icon: 'play', disabled: !S.viz.data.query, run: click('viz-run') },
    { label: 'Sauvegarder', icon: 'download', disabled: !S.viz.chart, run: () => VizCharts.save() },
    { label: 'Nouveau graphique', icon: 'plus', run: (t) => VizCharts.newChart({}, t) },
    { label: 'Nouveau dossier', icon: 'folder', run: (t) => VizCharts.tree.newFolder(t) },
    '-',
    { label: 'Image PNG', icon: 'image', disabled: !traced(), run: click('viz-png') },
    { label: 'Copier les données', icon: 'copy', disabled: !traced(), run: click('viz-copy') },
  ];
})();
