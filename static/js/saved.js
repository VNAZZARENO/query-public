/* Liste, chargement, sauvegarde et suppression des requêtes (sans propriétaire : tout le monde voit tout).
   La liste est rangée en dossiers (QueryTree, tree.js) : sous-dossiers, couleur et description par dossier,
   glisser-déposer. « Nouvelle requête » vide l'éditeur et le résultat pour repartir de zéro. */
(function () {
  const S = { currentId: null, items: [], charts: [], loaded: false, target: '' };
  const base = window.QUERY_BASE || '';
  const absolute = path => location.origin + base + path;
  const AUTRES = QueryTree.AUTRES;
  const list = () => document.getElementById('saved-list');

  const tree = QueryTree.create({
    espace: 'requetes', root: list, keyOpen: 'query.groupesOuverts', keyShape: 'query.savedShape', idPrefix: 'grp-',
    items: () => S.items, currentId: () => S.currentId, row,
    match: (it, f) => [it.name, it.description, it.groupe, ...(it.tags || [])].join(' ').toLowerCase().includes(f),
    moveItem: (id, groupe) => QueryApi.post(`/api/saved/${id}/dossier`, { groupe }, { method: 'PUT' }),
    reload: () => refresh(),
    newHere: (groupe, trigger) => newQuery({ groupe }, trigger),
    word: { un: 'requête', des: 'requêtes', une: 'une requête', nouveau: 'Nouvelle requête ici', nouvelle: 'Nouvelle requête',
            nouveauHors: 'Nouvelle requête ici' },
    rootSelector: '#saved-list', itemMenu,
    emptyText: (f, typed) => f ? `Aucune requête ne correspond à « ${typed} ».` : 'Aucune requête sauvegardée.',
  });

  /* Squelette à la hauteur de la liste finale (en-têtes et lignes ouvertes mémorisés au dernier affichage). */
  function skeleton() {
    let g = 6, r = 0;
    try { const m = JSON.parse(localStorage.getItem('query.savedShape') || 'null'); if (m) { g = m.g; r = m.r; } } catch (e) {}
    const kids = [];
    for (let i = 0; i < g; i++) { const h = el('div', 'skel-group'); h.append(el('div', 'skel')); kids.push(h); }
    for (let i = 0; i < r; i++) { const x = el('div', 'skel-row'); x.append(el('div', 'skel'), el('div', 'skel')); kids.push(x); }
    list().replaceChildren(...kids);
  }
  async function refresh() {
    // Graphiques : pour le sous-menu « Graphiques qui l'emploient » (liste indisponible : le menu s'en passe).
    try { [S.items, , S.charts] = await Promise.all([QueryApi.get('/api/saved'), tree.load(), QueryApi.get('/api/viz/saved').catch(() => [])]); }
    catch (e) { list().replaceChildren(el('div', 'banner err', e.message)); return; }
    const animate = !S.loaded; S.loaded = true;
    draw(animate);
  }
  function draw(animate = false) { if (S.loaded) tree.draw(animate); }

  function row(it) {
    const r = el('div', 'saved-row' + (it.id === S.currentId ? ' current' : '')); r.dataset.id = it.id;
    const b = el('button', 'saved-main'); b.type = 'button'; b.addEventListener('click', () => load(it.id));
    if (it.id === S.currentId) b.setAttribute('aria-current', 'true');
    const name = el('span', 'saved-name', it.name); name.append(QueryUI.verrou(it.protection));
    if ((it.tags || []).length) name.append(el('span', 'sub', ' · ' + it.tags.join(', ')));
    const text = el('span', 'saved-text'); text.append(name);
    if (it.description) text.append(el('span', 'saved-desc', it.description));
    b.append(el('span', 'saved-dot'), text);
    b.title = it.description || '';
    r.append(b);
    return r;
  }

  /* Menu d'une requête (clic droit sur sa ligne, ou bouton « ⋯ »). */
  function itemMenu(it) {
    const charts = S.charts.filter(c => (c.queries || []).some(q => q.id === it.id));
    const link = absolute('/?saved=' + it.id);
    return { title: it.name, subtitle: (it.groupe || '').trim() || AUTRES, items: [
      { label: 'Ouvrir', icon: 'right', hint: 'Entrée', run: () => load(it.id) },
      { label: 'Ouvrir et exécuter', icon: 'play', run: async () => { if (await load(it.id)) QueryResult.run(); } },
      { label: 'Ouvrir dans un nouvel onglet', icon: 'arrowup', run: () => window.open(link, '_blank', 'noopener') },
      '-',
      { label: 'Visualiser', icon: 'chart', run: () => { location.href = base + '/visualize?requete=' + encodeURIComponent(it.id); } },
      charts.length ? { label: "Graphiques qui l'emploient", icon: 'chart', hint: String(charts.length),
        sub: charts.map(c => ({ label: c.name, icon: QueryUI.chartIcon(c.type), run: () => { location.href = base + '/visualize?viz=' + encodeURIComponent(c.id); } })) } : null,
      '-',
      { label: 'Nom, dossier et description…', icon: 'edit', run: (t) => edit(it, t) },
      { label: 'Déplacer vers', icon: 'folder', sub: tree.moveSub(it) },
      { label: 'Dupliquer', icon: 'copy', run: () => duplicate(it) },
      { label: 'Copier le lien', icon: 'link', run: () => QueryMenu.copy(link, 'Lien copié') },
      '-',
      { label: 'Supprimer…', icon: 'trash', danger: true, run: (t) => confirmRemove(it, t) },
    ] };
  }
  /* Nom libre pour une copie : « Nom (copie) », puis « Nom (copie 2) »… */
  function copyName(name, taken) {
    const set = new Set(taken), stem = name.replace(/ \(copie(?: \d+)?\)$/, '');
    for (let k = 1; ; k++) { const n = `${stem} (copie${k > 1 ? ' ' + k : ''})`; if (!set.has(n)) return n; }
  }
  async function duplicate(it) {
    try {
      const src = await QueryApi.get('/api/saved/' + it.id);
      const name = copyName(src.name, S.items.map(x => x.name));
      const s = await QueryApi.post('/api/saved', { name, groupe: src.groupe || '', description: src.description || '', tags: src.tags || [], query: { ...src.query, name } });
      if (s.groupe) tree.reveal(s.groupe);
      await refresh();
      const rowEl = list().querySelector(`.saved-row[data-id="${s.id}"]`);
      if (rowEl) { rowEl.scrollIntoView({ block: 'nearest' }); QueryUI.pulse(rowEl); }
      toast(`« ${name} » créée`, 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  async function confirmRemove(it, trigger) {
    // Graphiques de la page Graphiques qui emploient cette requête : ils sont nommés avant la suppression.
    let charts = [];
    try { charts = await QueryApi.get('/api/viz/saved?query=' + encodeURIComponent(it.id)); } catch (err) { /* liste indisponible : la suppression reste possible */ }
    const used = charts.length ? ` Employée par ${QueryUI.plural(charts.length, 'graphique')} : ${charts.map(c => c.name).join(', ')}. `
      + `${charts.length > 1 ? 'Ils afficheront' : 'Il affichera'} une erreur tant qu'une requête du même nom n'existe pas.` : '';
    const ok = await QueryUI.modal({ title: 'Supprimer la requête', text: `« ${it.name} » sera supprimée pour tout le monde.${it.reference ? ' Requête de référence : elle reviendra dans la liste.' : ''}${used}`,
      confirm: 'Supprimer', danger: true }, trigger);
    if (ok) await remove(it.id);
  }

  /* Nom, description et dossier d'une requête sauvegardée, sans toucher à ses blocs. */
  async function edit(it, trigger) {
    const r = await QueryUI.modal({ title: 'Nom, dossier et description',
      fields: [{ name: 'name', label: 'Nom', value: it.name }, tree.itemFolderField(it.groupe),
               { name: 'description', label: 'Description · optionnelle', value: it.description || '', multiline: true }],
      confirm: 'Enregistrer' }, trigger);
    if (!r || !r.name) return;
    try {
      await QueryApi.post('/api/saved/' + it.id, { name: r.name, groupe: r.groupe, description: r.description }, { method: 'PUT' });
      if (S.currentId === it.id) { QueryEditor.state.name = r.name; document.getElementById('query-name').value = r.name; mark(); }
      if (r.groupe) tree.reveal(r.groupe);
      await refresh(); toast('Requête enregistrée', 'ok');
    } catch (e) { toast(e.message, 'err'); }
  }

  async function load(id) {
    try { const s = await QueryApi.get('/api/saved/' + id); S.currentId = id; S.target = ''; QueryEditor.load(s.query); mark(); setUrl(id); draw(); return true; }
    catch (e) { toast(e.message, 'err'); return false; }
  }
  /* L'adresse suit la requête chargée : ?saved=<id> rouvre la même requête. */
  function setUrl(id) {
    const u = new URL(location.href);
    if (id) u.searchParams.set('saved', id); else u.searchParams.delete('saved');
    history.replaceState(null, '', u);
  }

  /* Repart de zéro : éditeur, résultat et adresse vidés, aucune requête sélectionnée. groupe : dossier proposé à la
     première sauvegarde (« Nouvelle requête ici » dans le menu d'un dossier). */
  async function newQuery({ groupe = '' } = {}, trigger) {
    const q = QueryEditor.get(), cur = S.items.find(x => x.id === S.currentId);
    if (q.steps.length && !isClean()) {
      const ok = await QueryUI.modal({ title: 'Nouvelle requête',
        text: `Les modifications non sauvegardées de « ${q.name || 'Sans nom'} » seront perdues${cur ? ' (la version sauvegardée reste dans la liste)' : ''}.`,
        confirm: 'Abandonner et repartir de zéro', danger: true }, trigger || document.getElementById('btn-new'));
      if (!ok) return;
    }
    S.currentId = null; S.target = groupe;
    QueryEditor.load({ name: 'Sans nom', steps: [] }); QueryResult.clear(); mark(); setUrl(null);
    if (groupe) tree.reveal(groupe);
    draw();
    document.dispatchEvent(new CustomEvent('query:new'));
    document.getElementById('pane-editor').scrollIntoView({ behavior: QueryUI.reduced() ? 'auto' : 'smooth', block: 'start' });
    toast(groupe ? `Nouvelle requête dans « ${groupe} » : choisissez une source` : 'Nouvelle requête : choisissez une source');
  }

  async function save() {
    const q = QueryEditor.get();
    if (!q.steps.length) return toast('Choisissez d’abord une source', 'warn');
    // Une seule modale (nom, dossier, description) ; en mise à jour, la description et les tags existants sont repris.
    const cur = S.items.find(x => x.id === S.currentId);
    const r = await QueryUI.modal({ title: cur ? 'Mettre à jour la requête' : 'Sauvegarder la requête',
      text: !cur ? 'Visible par tous les utilisateurs de Query.' : cur.reference
        ? 'Requête de référence : vos changements seront remplacés à la prochaine mise à jour de Query ; sauvegardez-la sous un autre nom pour les garder.'
        : `Remplace la version sauvegardée de « ${cur.name} ».`,
      fields: [{ name: 'name', label: 'Nom', value: q.name || 'Sans nom' },
               { name: 'groupe', label: 'Dossier · un existant, ou un nouveau nom', value: cur ? cur.groupe || '' : S.target || '',
                 options: tree.names(), placeholder: AUTRES },
               { name: 'description', label: 'Description · optionnelle', value: cur ? cur.description || '' : '', multiline: true }],
      confirm: cur ? 'Mettre à jour' : 'Sauvegarder' }, document.getElementById('btn-save'));
    if (!r || !r.name) return;
    q.name = r.name;
    const groupe = r.groupe === AUTRES ? '' : r.groupe;
    try {
      const body = { name: r.name, groupe, description: r.description, tags: cur ? cur.tags || [] : [], query: q };
      const s = S.currentId ? await QueryApi.post('/api/saved/' + S.currentId, body, { method: 'PUT' }) : await QueryApi.post('/api/saved', body);
      S.currentId = s.id; S.target = ''; QueryEditor.state.name = r.name; document.getElementById('query-name').value = r.name;
      mark(); setUrl(s.id);
      if (groupe) tree.reveal(groupe);
      await refresh();
      const rowEl = document.querySelector(`#saved-list .saved-row[data-id="${s.id}"]`);
      if (rowEl) { rowEl.scrollIntoView({ block: 'nearest' }); QueryUI.pulse(rowEl); }
      toast(cur ? 'Requête mise à jour' : 'Requête sauvegardée', 'ok');
      return true;
    } catch (e) { toast(e.message, 'err'); }
  }
  /* Instantané de la requête telle qu'elle vient d'être chargée ou sauvegardée. isClean() : l'éditeur montre exactement
     une requête sauvegardée (le bouton « Visualiser » part de la version sauvegardée, pas de l'éditeur). */
  function mark() { S.snapshot = JSON.stringify(QueryEditor.get()); }
  const isClean = () => !!S.currentId && S.snapshot === JSON.stringify(QueryEditor.get());
  async function remove(id) {
    try { await QueryApi.del('/api/saved/' + id); if (S.currentId === id) { S.currentId = null; setUrl(null); } await refresh(); toast('Requête supprimée'); }
    catch (e) { toast(e.message, 'err'); }
  }
  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('btn-save').addEventListener('click', save);
    document.getElementById('btn-new')?.addEventListener('click', (e) => newQuery({}, e.currentTarget));
    document.getElementById('saved-new-folder')?.addEventListener('click', (e) => tree.newFolder(e.currentTarget));
    document.getElementById('saved-expand')?.addEventListener('click', () => tree.setAll(true));
    document.getElementById('saved-collapse')?.addEventListener('click', () => tree.setAll(false));
  });
  window.QuerySaved = Object.assign(S, { refresh, draw, skeleton, load, save, remove, setAll: tree.setAll, mark, isClean, newQuery, tree, duplicate });
})();
