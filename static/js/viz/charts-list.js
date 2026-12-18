/* Graphiques sauvegardés (sans propriétaire : tout le monde voit tout) : liste rangée en dossiers dans la barre
   latérale (QueryTree, tree.js, commun avec la page Requêtes), chargement, sauvegarde, suppression, et « Nouveau
   graphique » pour repartir de zéro. */
(function () {
  const S = VizState;
  const C = { items: [], loaded: false, error: null };
  const AUTRES = QueryTree.AUTRES;
  const KEY_SHAPE = 'query.chartsShape';
  const TYPE = { bar: 'Barres', line: 'Courbe', pie: 'Circulaire', scatter: 'Nuage de points', histogram: 'Histogramme' };
  const byId = id => document.getElementById(id);
  const root = () => byId('viz-list');
  const base = window.QUERY_BASE || '';
  const absolute = path => location.origin + base + path;

  const tree = QueryTree.create({
    espace: 'graphiques', root, keyOpen: 'query.groupesGraphiques', keyShape: KEY_SHAPE, idPrefix: 'vgrp-',
    items: () => C.items, currentId: () => S.id, row,
    match: (it, f) => [it.name, it.description, it.groupe, ...(it.queries || []).map(q => q.name)].join(' ').toLowerCase().includes(f),
    moveItem: (id, groupe) => QueryApi.post(`/api/viz/saved/${id}/dossier`, { groupe }, { method: 'PUT' }),
    reload: () => refresh(),
    newHere: (groupe, trigger) => newChart({ groupe }, trigger),
    word: { un: 'graphique', des: 'graphiques', une: 'un graphique', nouveau: 'Nouveau graphique ici', nouvelle: 'Nouveau graphique',
            nouveauHors: 'Nouveau graphique ici' },
    rootSelector: '#viz-list', itemMenu,
    emptyText: (f, typed) => f ? `Aucun graphique ne correspond à « ${typed} ».`
      : 'Aucun graphique sauvegardé. Tracez un graphique, puis sauvegardez-le : il apparaîtra ici.',
  });
  /* Suggestions de dossier : ceux des graphiques et les groupes des requêtes. */
  function groupNames() { return QueryTree.sortNames(new Set([...tree.names(), ...S.queries.map(q => (q.groupe || '').trim()).filter(g => g && g !== AUTRES)])); }

  /* Squelette à la hauteur de la liste finale (en-têtes et lignes ouvertes mémorisés au dernier affichage). */
  function skeleton() {
    let g = 5, r = 0;
    try { const m = JSON.parse(localStorage.getItem(KEY_SHAPE) || 'null'); if (m) { g = m.g; r = m.r; } } catch (e) {}
    const kids = [];
    for (let i = 0; i < g; i++) { const h = el('div', 'skel-group'); h.append(el('div', 'skel')); kids.push(h); }
    for (let i = 0; i < r; i++) { const x = el('div', 'skel-row'); x.append(el('div', 'skel'), el('div', 'skel')); kids.push(x); }
    root().replaceChildren(...kids);
  }
  async function refresh() {
    try { [C.items] = await Promise.all([QueryApi.get('/api/viz/saved'), tree.load()]); C.error = null; }
    catch (e) { C.error = e.message; root().replaceChildren(el('div', 'banner err', 'Graphiques sauvegardés non lus : ' + e.message)); return; }
    const animate = !C.loaded; C.loaded = true;
    draw(animate);
  }

  function row(it) {
    const r = el('div', 'saved-row' + (it.id === S.id ? ' current' : '')); r.dataset.id = it.id;
    const b = el('button', 'saved-main'); b.type = 'button'; b.addEventListener('click', () => load(it.id));
    if (it.id === S.id) b.setAttribute('aria-current', 'true');
    // Pictogramme du type (barres, courbe…) dans la couleur du groupe ; le type est aussi dit en toutes lettres.
    const mark = el('span', 'saved-mark'); mark.append(QueryUI.chartIcon(it.type));
    mark.setAttribute('role', 'img'); mark.setAttribute('aria-label', TYPE[it.type] || it.type); mark.title = TYPE[it.type] || it.type;
    const used = (it.queries || []).map(q => q.name).filter(Boolean);
    const text = el('span', 'saved-text'); const nom = el('span', 'saved-name', it.name); nom.append(QueryUI.verrou(it.protection));
    text.append(nom, el('span', 'saved-desc', used.join(' · ')));
    b.append(mark, text);
    b.title = [TYPE[it.type] || it.type, it.description].filter(Boolean).join(' · ');
    r.append(b);
    return r;
  }

  /* Menu d'un graphique (clic droit sur sa ligne, ou bouton « ⋯ »). */
  function itemMenu(it) {
    const link = absolute('/visualize?viz=' + it.id);
    const queries = (it.queries || []).filter(q => q.id);
    return { title: it.name, subtitle: TYPE[it.type] || it.type, items: [
      { label: 'Ouvrir', icon: 'right', hint: 'Entrée', run: () => load(it.id) },
      { label: 'Ouvrir dans un nouvel onglet', icon: 'arrowup', run: () => window.open(link, '_blank', 'noopener') },
      queries.length ? { label: queries.length > 1 ? 'Requêtes employées' : 'Requête employée', icon: 'list', hint: queries.length > 1 ? String(queries.length) : undefined,
        sub: queries.map(q => ({ label: q.name || q.id, icon: 'list', run: () => { location.href = base + '/?saved=' + encodeURIComponent(q.id); } })) } : null,
      '-',
      { label: 'Nom, dossier et description…', icon: 'edit', run: (t) => edit(it, t) },
      { label: 'Déplacer vers', icon: 'folder', sub: tree.moveSub(it) },
      { label: 'Dupliquer', icon: 'copy', run: () => duplicate(it) },
      { label: 'Copier le lien', icon: 'link', run: () => QueryMenu.copy(link, 'Lien copié') },
      '-',
      { label: 'Supprimer…', icon: 'trash', danger: true, confirm: 'Confirmer la suppression', run: () => remove(it.id) },
    ] };
  }
  function copyName(name, taken) {
    const set = new Set(taken), stem = name.replace(/ \(copie(?: \d+)?\)$/, '');
    for (let k = 1; ; k++) { const n = `${stem} (copie${k > 1 ? ' ' + k : ''})`; if (!set.has(n)) return n; }
  }
  async function duplicate(it) {
    try {
      const src = await QueryApi.get('/api/viz/saved/' + encodeURIComponent(it.id));
      const name = copyName(src.name, C.items.map(x => x.name));
      const s = await QueryApi.post('/api/viz/saved', { name, groupe: src.groupe || '', description: src.description || '', viz: { ...src.viz, name } });
      if (s.groupe) tree.reveal(s.groupe);
      await refresh();
      const rowEl = root().querySelector(`.saved-row[data-id="${s.id}"]`);
      if (rowEl) { rowEl.scrollIntoView({ block: 'nearest' }); QueryUI.pulse(rowEl); }
      toast(`« ${name} » créé`, 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  /* Nom, description et dossier d'un graphique sauvegardé, sans toucher à ses données ni à son tracé. */
  async function edit(it, trigger) {
    const r = await QueryUI.modal({ title: 'Nom, dossier et description',
      fields: [{ name: 'name', label: 'Nom', value: it.name }, tree.itemFolderField(it.groupe),
               { name: 'description', label: 'Description · optionnelle', value: it.description || '', multiline: true }],
      confirm: 'Enregistrer' }, trigger);
    if (!r || !r.name) return;
    try {
      const s = await QueryApi.post('/api/viz/saved/' + it.id, { name: r.name, groupe: r.groupe, description: r.description }, { method: 'PUT' });
      if (S.id === it.id) { S.meta = { groupe: s.groupe, description: s.description }; S.viz.name = s.name; byId('viz-name').value = s.name; document.dispatchEvent(new CustomEvent('viz:name')); mark(); }
      if (r.groupe) tree.reveal(r.groupe);
      await refresh(); toast('Graphique enregistré', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  function draw(animate = false) { if (C.loaded && !C.error) tree.draw(animate); }
  const setAll = open => tree.setAll(open);

  /* Instantané du graphique tel qu'il vient d'être chargé ou sauvegardé : « Nouveau graphique » ne demande
     confirmation que s'il y a des modifications non sauvegardées. */
  function mark() { C.snapshot = JSON.stringify(S.get()); }
  function dirty() {
    const v = S.get();
    if (!v.data.query && !(v.data.steps || []).length && !(v.data.joins || []).length) return false;
    return C.snapshot !== JSON.stringify(v);
  }
  /* Repart de zéro : cartes Données et Graphique, aperçu et adresse vidés, aucun graphique sélectionné.
     groupe : dossier proposé à la première sauvegarde (« Nouveau graphique ici » dans le menu d'un dossier). */
  async function newChart({ groupe = '' } = {}, trigger) {
    if (dirty()) {
      const cur = C.items.find(x => x.id === S.id);
      const ok = await QueryUI.modal({ title: 'Nouveau graphique',
        text: `Les modifications non sauvegardées de « ${S.viz.name || 'Sans nom'} » seront perdues${cur ? ' (la version sauvegardée reste dans la liste)' : ''}.`,
        confirm: 'Abandonner et repartir de zéro', danger: true }, trigger || byId('viz-new'));
      if (!ok) return;
    }
    VizPreview.clear();
    await S.reset();
    S.id = null; S.meta = { groupe, description: '' }; setUrl(null); mark();
    if (groupe) tree.reveal(groupe);
    draw();
    byId('viz-data').scrollIntoView({ behavior: QueryUI.reduced() ? 'auto' : 'smooth', block: 'start' });
    toast(groupe ? `Nouveau graphique dans « ${groupe} » : choisissez une requête de départ` : 'Nouveau graphique : choisissez une requête de départ');
  }

  /* L'adresse suit le graphique chargé : un lien copié rouvre le même graphique. */
  function setUrl(id) {
    const u = new URL(location.href); u.searchParams.delete('requete');
    if (id) u.searchParams.set('viz', id); else u.searchParams.delete('viz');
    history.replaceState(null, '', u);
  }

  async function load(id) {
    let rec;
    try { rec = await QueryApi.get('/api/viz/saved/' + encodeURIComponent(id)); }
    catch (e) { toast(e.message === 'graphique inconnu' ? 'Ce graphique n’existe plus : il a été supprimé.' : e.message, 'err'); return; }
    await S.load(rec.viz, { groupe: rec.groupe, description: rec.description });
    S.id = rec.id; setUrl(rec.id); mark(); draw();
    await VizPreview.run();
  }

  async function save() {
    const viz = S.get(), btn = byId('viz-save');
    if (!viz.chart) return toast('Choisissez un graphique avant de sauvegarder', 'warn');
    const miss = S.missing();
    if (!viz.data.query || miss.length) return toast(!viz.data.query ? 'Choisissez d’abord la requête de départ' : `Graphique à compléter : ${miss.join(', ')}`, 'warn');
    // Une seule modale (nom, dossier, description) ; en mise à jour, le groupe et la description existants sont repris.
    const cur = C.items.find(x => x.id === S.id);
    const r = await QueryUI.modal({ title: cur ? 'Mettre à jour le graphique' : 'Sauvegarder le graphique',
      text: !cur ? 'Visible par tous les utilisateurs de Query.' : cur.reference
        ? 'Graphique de référence : vos changements seront remplacés à la prochaine mise à jour de Query ; sauvegardez-le sous un autre nom pour les garder.'
        : `Remplace la version sauvegardée de « ${cur.name} ».`,
      fields: [{ name: 'name', label: 'Nom', value: viz.name || 'Sans nom' },
               { name: 'groupe', label: 'Dossier · un existant, ou un nouveau nom', value: cur ? cur.groupe || '' : S.meta.groupe || '',
                 options: groupNames(), placeholder: AUTRES },
               { name: 'description', label: 'Description · optionnelle', value: cur ? cur.description || '' : S.meta.description || '', multiline: true }],
      confirm: cur ? 'Mettre à jour' : 'Sauvegarder' }, btn);
    if (!r || !r.name) return;
    const body = { name: r.name, groupe: r.groupe === AUTRES ? '' : r.groupe, description: r.description, viz: { ...viz, name: r.name } };
    btn.setAttribute('aria-busy', 'true');
    try {
      const s = cur ? await QueryApi.post('/api/viz/saved/' + S.id, body, { method: 'PUT' }) : await QueryApi.post('/api/viz/saved', body);
      S.id = s.id; S.meta = { groupe: s.groupe, description: s.description };
      S.viz.name = s.name; byId('viz-name').value = s.name; document.dispatchEvent(new CustomEvent('viz:name'));
      setUrl(s.id); mark();
      if (s.groupe) tree.reveal(s.groupe);
      await refresh();
      const rowEl = root().querySelector(`.saved-row[data-id="${s.id}"]`);
      if (rowEl) { rowEl.scrollIntoView({ block: 'nearest' }); QueryUI.pulse(rowEl); }
      toast(cur ? 'Graphique mis à jour' : 'Graphique sauvegardé', 'ok');
    } catch (e) { toast(e.message, 'err'); }
    finally { btn.removeAttribute('aria-busy'); }
  }

  async function remove(id) {
    const rows = [...root().querySelectorAll('.saved-row')], k = rows.findIndex(x => x.dataset.id === id);
    const next = k >= 0 ? (rows[k + 1] || rows[k - 1]) : null, nextId = next && next.dataset.id;
    try {
      await QueryApi.del('/api/viz/saved/' + id);
      if (S.id === id) { S.id = null; setUrl(null); }
      await refresh(); toast('Graphique supprimé');
      // Le focus ne tombe pas sur la page : ligne voisine, sinon le champ de recherche.
      const target = nextId && root().querySelector(`.saved-row[data-id="${nextId}"] .saved-main`);
      (target || byId('side-search')).focus({ preventScroll: true });
    } catch (e) { toast(e.message, 'err'); }
  }

  window.VizCharts = Object.assign(C, { refresh, draw, load, save, remove, skeleton, setAll, newChart, mark, tree, duplicate });
})();
