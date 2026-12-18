/* Menus du clic droit de la page Requêtes (moteur : ctxmenu.js ; listes de requêtes et dossiers : tree.js, saved.js).
   Blocs de l'éditeur et de la vue d'ensemble, sources et colonnes du catalogue, en-têtes et cellules du tableau de
   résultat, et menu de la page. Un filtre ou un regroupement lancé depuis le tableau ajoute un bloc en fin de requête
   (le tableau reste le reflet exact des blocs), puis réexécute quand le bloc est complet. */
(function () {
  const E = () => QueryEditor, R = () => QueryResult;
  const fmt = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 4 });
  const INSERT = ['filter', 'select', 'compute', 'sort', 'limit', 'group', 'window', 'total', 'join'];
  const ICON = { filter: 'filter', select: 'columns', compute: 'edit', sort: 'down', limit: 'minus', group: 'group', window: 'table', total: 'plus', join: 'link', source: 'table' };
  const showSources = () => document.querySelector('#side-seg [data-side="catalog"]')?.click();

  /* ── Blocs (éditeur et vue d'ensemble) ── */
  function stepSpec(i, fromFlow) {
    const steps = E().state.steps, step = steps[i]; if (!step) return null;
    const label = E().LABELS[step.type];
    const src = step.type === 'source' ? (QueryCatalog.source(step.source) || {}).label : null;
    const edit = () => fromFlow ? QueryFlow.openEditor(i) : E().focusStep(i);
    const insert = { label: 'Insérer après', icon: 'plus', sub: INSERT.map(t => ({ label: E().LABELS[t], icon: ICON[t], run: () => E().insertStep(t, i + 1, true) })) };
    if (i === 0) return { title: `1 · ${label}`, subtitle: src, items: [
      { label: 'Modifier', icon: 'edit', hint: fromFlow ? 'Entrée' : undefined, run: edit },
      insert,
      { label: 'Changer de source', icon: 'table', run: () => { showSources(); E().focusStep(0); document.querySelector('#steps .step-source select')?.focus(); } },
    ] };
    return { title: `${i + 1} · ${label}`, subtitle: src, items: [
      { label: 'Modifier', icon: 'edit', hint: fromFlow ? 'Entrée' : undefined, run: edit },
      insert,
      { label: 'Dupliquer le bloc', icon: 'copy', disabled: i >= E().finUtile(), run: () => E().duplicateStep(i) },
      '-',
      { label: 'Monter', icon: 'up', disabled: i <= 1 || i >= E().finUtile(), run: () => E().moveTo(i, i - 1) },
      { label: 'Descendre', icon: 'down', disabled: i >= E().finUtile() - 1, run: () => E().moveTo(i, i + 1) },
      '-',
      { label: 'Supprimer le bloc', icon: 'trash', danger: true, run: () => E().removeStep(i) },
    ] };
  }
  QueryMenu.register('#steps .step', (n) => stepSpec(Number(n.dataset.index), false));
  QueryMenu.register('#flow .flow-node[data-index]', (n) => stepSpec(Number(n.dataset.index), true));

  /* ── Catalogue : source et colonne ── */
  function joinSource(id) {
    const st = E().state.steps; if (!st.length) return startFrom(id);
    const at = E().insertStep('join', st.length, true); if (at < 0) return;
    const j = E().state.steps[at]; j.right.steps[0] = { type: 'source', source: id, params: {} }; j.on = [{ left: '', right: '' }];
    E().render(); E().focusStep(at);
    toast('Bloc Joindre ajouté : choisissez les clés de jointure', 'ok');
  }
  async function startFrom(id) {
    const s = QueryCatalog.source(id);
    await QuerySaved.newQuery({}, null);
    if (E().state.steps.length) return;            // nouvelle requête refusée (modifications gardées)
    E().load({ name: s.label, as_of: 'latest', steps: [{ type: 'source', source: id, params: {} }] });
  }
  QueryMenu.register('#catalog-list .col-pick', (n) => {
    const src = n.dataset.src, col = n.dataset.col, on = n.classList.contains('on');
    const uses = E().state.steps.some(s => (s.type === 'source' && s.source === src) || (s.type === 'join' && s.right.steps[0].source === src));
    return { title: col, subtitle: (QueryCatalog.source(src) || {}).label, items: [
      { label: on ? 'Retirer du bloc Colonnes' : 'Ajouter au bloc Colonnes', icon: 'columns', run: () => n.click() },
      { label: 'Filtrer sur cette colonne', icon: 'filter', disabled: !uses, run: () => addFilter(col, '==', '', false) },
      '-',
      { label: 'Copier le nom', icon: 'copy', run: () => QueryMenu.copy(col, 'Nom copié') },
    ] };
  });
  QueryMenu.register('#catalog-list .src', (n) => {
    const s = QueryCatalog.source(n.dataset.src); if (!s) return null;
    return { title: s.label, subtitle: s.service, items: [
      { label: 'Partir de cette source', icon: 'plus', run: () => startFrom(s.id) },
      { label: 'Joindre à la requête en cours', icon: 'link', disabled: !E().state.steps.length, run: () => joinSource(s.id) },
      '-',
      { label: 'Afficher les colonnes', icon: 'columns', run: () => { const d = n.querySelector('details'); if (d) d.open = !d.open; } },
      { label: "Copier l'identifiant", icon: 'copy', hint: s.id, run: () => QueryMenu.copy(s.id, 'Identifiant copié') },
    ] };
  });

  /* ── Tableau de résultat ── */
  function addFilter(col, op, value, runIt = true) {
    const clause = { col, op }; if (!['is_null', 'not_null'].includes(op)) clause.value = value;
    const at = E().appendStep({ type: 'filter', where: [clause] }); if (at < 0) return;
    if (runIt) R().run(); else E().focusStep(at);
  }
  const shown = (v, dtype) => v == null ? '(vide)' : typeof v === 'number' ? fmt.format(v) : dtype === 'date' ? QueryUI.dateCourte(String(v)) : QueryMenu.short(String(v), 28);
  const tsv = v => v == null ? '' : typeof v === 'number' ? String(v).replace('.', ',') : String(v).replace(/[\t\n\r]+/g, ' ');
  QueryMenu.register('#result-table th', (th) => {
    const i = Number(th.dataset.index), c = R().columns[i]; if (!c) return null;
    const s = R().sort;
    return { title: c.name, subtitle: QueryUI.DTYPES[c.dtype] || c.dtype, items: [
      { label: 'Trier décroissant', icon: 'down', checked: !!s && s.i === i && s.desc, run: () => R().setSort(i, true) },
      { label: 'Trier croissant', icon: 'up', checked: !!s && s.i === i && !s.desc, run: () => R().setSort(i, false) },
      s && s.i === i ? { label: "Ordre d'origine", icon: 'undo', run: () => R().setSort(null) } : null,
      '-',
      { label: 'Filtrer sur cette colonne', icon: 'filter', run: () => addFilter(c.name, '==', '', false) },
      // Nombre de lignes par valeur : compté sur une autre colonne (compter la clé elle-même rendrait 0 pour les vides).
      { label: 'Regrouper par cette colonne', icon: 'group', run: () => {
        const other = (R().columns.find(x => x.name !== c.name) || c).name;
        E().appendStep({ type: 'group', by: [c.name], aggs: [{ col: other, fn: 'count', as: 'nombre' }] }); R().run(); } },
      { label: 'Retirer la colonne', icon: 'x', disabled: R().columns.length <= 1, run: () => R().removeColumn(c.name) },
      '-',
      { label: 'Copier le nom', icon: 'copy', run: () => QueryMenu.copy(c.name, 'Nom copié') },
    ] };
  });
  QueryMenu.register('#result-table tbody td', (td) => {
    const tr = td.parentElement, k = [...tr.parentElement.children].indexOf(tr), i = [...tr.children].indexOf(td);
    const row = R().sortedRows()[k], c = R().columns[i]; if (!row || !c) return null;
    const v = row[i], txt = shown(v, c.dtype), ordered = c.dtype === 'float' || c.dtype === 'int' || c.dtype === 'date';
    return { title: c.name, subtitle: txt, items: [
      { label: 'Copier la valeur', icon: 'copy', disabled: v == null, run: () => QueryMenu.copy(tsv(v), 'Valeur copiée') },
      '-',
      ...(v == null ? [
        { label: 'Garder les lignes vides', icon: 'filter', run: () => addFilter(c.name, 'is_null') },
        { label: 'Exclure les lignes vides', icon: 'x', run: () => addFilter(c.name, 'not_null') },
      ] : [
        { label: `Filtrer : égal à « ${txt} »`, icon: 'filter', run: () => addFilter(c.name, '==', v) },
        { label: `Exclure « ${txt} »`, icon: 'x', run: () => addFilter(c.name, '!=', v) },
        ordered ? { label: `Supérieur ou égal à ${txt}`, icon: 'up', run: () => addFilter(c.name, '>=', v) } : null,
        ordered ? { label: `Inférieur ou égal à ${txt}`, icon: 'down', run: () => addFilter(c.name, '<=', v) } : null,
      ]),
      '-',
      { label: 'Copier la ligne', icon: 'table', run: () => QueryMenu.copy([R().columns.map(x => x.name).join('\t'), row.map(tsv).join('\t')].join('\n'), 'Ligne copiée') },
      { label: 'Copier le tableau', icon: 'copy', run: () => R().copyTsv() },
    ] };
  });

  /* ── Menu de la page ── */
  QueryMenu.page = () => {
    const has = E().state.steps.length > 0, compact = document.getElementById('pane-editor').classList.contains('compact');
    return [
      { label: 'Exécuter', icon: 'play', disabled: !has, run: () => R().run() },
      { label: 'Sauvegarder', icon: 'download', disabled: !has, run: () => QuerySaved.save() },
      { label: 'Nouvelle requête', icon: 'plus', run: (t) => QuerySaved.newQuery({}, t) },
      { label: 'Nouveau dossier', icon: 'folder', run: (t) => QuerySaved.tree.newFolder(t) },
      '-',
      { label: compact ? 'Afficher les blocs' : 'Masquer les blocs', icon: 'list', run: () => document.getElementById('sw-blocks').click() },
      E().jsonOpen() ? { label: 'Appliquer le JSON', icon: 'check', run: () => E().toggleJson(true) }
                     : { label: 'Éditer le JSON', icon: 'edit', run: () => E().toggleJson() },
      { label: 'Copier le tableau', icon: 'copy', disabled: !R().columns.length, run: () => R().copyTsv() },
    ];
  };
})();
