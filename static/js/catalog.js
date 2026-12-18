/* Catalogue des sources (colonnes typées) et listes de valeurs mémoïsées. */
(function () {
  const values = new Map();
  const C = {
    data: null,
    async load() {
      C.data = await QueryApi.get('/api/catalog');
      try { localStorage.setItem('query.nCatalog', String(C.data.sources.length)); } catch (e) {}
      C.renderList('', true); return C.data;
    },
    /* Squelette à la hauteur du catalogue final (nombre de sources mémorisé au dernier chargement). */
    skeleton() {
      let k = 12; try { k = parseInt(localStorage.getItem('query.nCatalog'), 10) || 12; } catch (e) {}
      const root = document.getElementById('catalog-list');
      root.replaceChildren(...Array.from({ length: k }, () => { const r = el('div', 'skel-row'); r.append(el('div', 'skel'), el('div', 'skel')); return r; }));
    },
    source(id) { return (C.data?.sources || []).find(s => s.id === id); },
    async values(kind, params = {}) {
      const key = kind + JSON.stringify(params);
      if (!values.has(key)) values.set(key, QueryApi.get('/api/values/' + kind + '?' + new URLSearchParams(params)).catch(e => { toast(e.message, 'err'); values.delete(key); return []; }));
      return values.get(key);
    },
    /* Session MANDATES fermée : la liste des comptes (noms de clients) ne reste pas en mémoire de la page. */
    oublierComptes() { for (const k of [...values.keys()]) if (k.startsWith('comptes_gsm')) values.delete(k); },
    /* Une ligne par source : nom (démarre une requête), description, colonnes repliées. Le service est en info-bulle. */
    renderList(filter, animate = false) {
      if (!C.data) return;
      const root = document.getElementById('catalog-list');
      root.replaceChildren();
      const f = filter.trim().toLowerCase();
      let k = 0;
      for (const s of C.data.sources) {
        const hit = !f || s.id.includes(f) || s.label.toLowerCase().includes(f) || s.columns.some(c => c.name.includes(f));
        if (!hit) continue;
        const row = el('div', 'src');
        const name = el('button', 'src-name', s.label); name.type = 'button';
        if (s.protection) name.append(QueryUI.verrou([s.protection]));
        name.title = `Démarrer une requête avec cette source (service ${s.service})`;
        name.addEventListener('click', () => { if (window.QuerySaved) QuerySaved.currentId = null; QueryEditor.load({ name: s.label, as_of: 'latest', steps: [{ type: 'source', source: s.id, params: {} }] }); });
        const det = document.createElement('details');
        det.append(el('summary', '', QueryUI.plural(s.columns.length, 'colonne')));
        const cols = el('div', 'src-cols');
        for (const c of s.columns) {
          const t = el('button', 'code col-pick', c.name); t.type = 'button'; t.dataset.src = s.id; t.dataset.col = c.name;
          t.title = `${QueryUI.DTYPES[c.dtype] || c.dtype} · ${c.desc} · cliquer pour l'ajouter à la requête ou l'en retirer`;
          if (c.dtype === 'float' || c.dtype === 'int') t.dataset.num = '';
          t.addEventListener('click', () => pick(s, c.name, t));
          cols.append(t);
        }
        if (f) det.open = s.columns.some(c => c.name.includes(f));
        det.append(cols);
        row.dataset.src = s.id;
        row.append(name, el('div', 'src-desc', s.desc), det);
        root.append(animate ? QueryUI.enter(row, k) : row); k++;
      }
      if (!k) root.append(el('div', 'hint', 'Aucune source ne correspond.'));
      C.markPicked();
    },
  };
  /* Clic sur une colonne : la coche ou la décoche dans le bloc Colonnes final ; requête vide = nouvelle requête sur la source. */
  function pick(s, col, btn) {
    const r = QueryEditor.pickColumn(s.id, col);
    const name = `« ${r.name || col} »`;
    if (r.action === 'unavailable') return toast(`${name} n'existe plus à la fin de la requête (après un regroupement par exemple)`, 'warn');
    if (r.action === 'new') toast(`Nouvelle requête sur « ${s.label} », colonne ${name}`, 'ok');
    QueryUI.pulse(btn);
    const steps = QueryEditor.state.steps, last = QueryEditor.finUtile() - 1;
    if (steps[last] && steps[last].type === 'select') {
      const node = document.querySelector(`#flow .flow-node[data-index="${last}"]:not(.sub)`); if (node) QueryUI.pulse(node);
    }
  }
  /* Repères : sources utilisées par la requête, colonnes cochées dans le bloc Colonnes final. */
  C.markPicked = function () {
    if (!window.QueryEditor) return;
    const steps = QueryEditor.state.steps;
    const used = new Set(steps.flatMap(s => s.type === 'source' ? [s.source] : s.type === 'join' ? [s.right.steps[0].source] : []));
    const last = steps[QueryEditor.finUtile() - 1];
    const cols = new Set(last && last.type === 'select' ? last.cols : []);
    document.querySelectorAll('#catalog-list .src').forEach(r => r.classList.toggle('in-query', used.has(r.dataset.src)));
    document.querySelectorAll('#catalog-list .col-pick').forEach(b => {
      const on = used.has(b.dataset.src) && (cols.has(b.dataset.col) || cols.has(b.dataset.col + '_droite'));
      b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on));
    });
  };
  document.addEventListener('query:changed', () => C.markPicked());
  window.QueryCatalog = C;
})();
