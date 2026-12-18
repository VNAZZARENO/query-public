/* Carte Données de la page Graphiques : requête de départ, jointures avec d'autres requêtes sauvegardées, préparation
   (filtres, calculs) et colonnes obtenues. La carte ne lit aucune donnée : les colonnes viennent de /api/viz/columns
   (VizState.cols), qui n'exécute rien. Chaque modification passe par VizState.changed('data'). */
(function () {
  const S = VizState;
  const ORDER = ['Gestion', 'Middle office', 'Back office', 'Réglementaire & ESG', 'Commercial'];
  const AUTRES = 'Autres';
  const KEYS = ['fonds', 'isin', 'arrete', 'date', 'ticker'];      // clés proposées d'office, par ordre de préférence
  const NUM = ['float', 'int'];
  const NO_VALUE = ['is_null', 'not_null'], LISTS = ['in', 'not_in'];
  const HOW = [{ value: 'inner', label: 'Lignes communes', title: 'Seules les lignes présentes des deux côtés restent' },
               { value: 'left', label: 'Toutes les lignes de gauche', title: 'Les lignes de gauche restent, même sans correspondance à droite' },
               { value: 'outer', label: 'Toutes les lignes', title: 'Les lignes de gauche et de droite restent, même sans correspondance' }];
  const EXPR_HELP = '+ − × ÷, parenthèses, abs, min, max, round, nz ; décimales avec un point';
  const rightCache = new Map();      // colonnes d'une requête jointe pas encore appliquée
  const proposed = new WeakSet();    // jointures dont les clés viennent d'être proposées d'office
  let dirty = false;

  const byId = id => document.getElementById(id);
  const card = () => byId('viz-data');
  const data = () => S.viz.data;
  const resolve = ref => !ref ? null : S.queries.find(q => q.id === ref.id) || S.queries.find(q => q.name === ref.name) || null;
  const touch = () => S.changed('data');

  /* ── Briques ── */
  function keyed(node, key) {
    const targets = node.matches('button, select, input, a') ? [node] : [...node.querySelectorAll('button')];
    targets.forEach((t, i) => { t.dataset.focus = targets.length > 1 ? `${key}-${i}` : key; });
    return node;
  }
  function iconBtn(text, title, onClick, key, extra = '') {
    const b = el('button', 'icon-btn' + (extra ? ' ' + extra : ''), text); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title);
    b.addEventListener('click', onClick); return keyed(b, key);
  }
  function addBtn(text, onClick, key) { const b = el('button', 'viz-add', text); b.type = 'button'; b.addEventListener('click', onClick); return keyed(b, key); }
  function labelled(text, control) {
    const w = el(control.tagName === 'DIV' ? 'div' : 'label', 'field'); w.append(el('span', 'field-label', text), control); return w;
  }
  function openLink(q) {
    const a = el('a', 'viz-link', 'Ouvrir la requête'); a.href = (window.QUERY_BASE || '') + '/?saved=' + encodeURIComponent(q.id);
    a.target = '_blank'; a.rel = 'noopener'; a.title = `Ouvrir « ${q.name} » sur la page Requêtes, dans un nouvel onglet`;
    return a;
  }
  /* Liste des requêtes sauvegardées, rangées par groupe dans l'ordre métier, « Autres » en dernier. */
  function querySelect(ref, label, key, onPick) {
    const s = document.createElement('select'); s.className = 'viz-query-select'; s.setAttribute('aria-label', label);
    s.append(new Option('Choisir…', ''));
    const by = new Map();
    for (const q of S.queries) { const g = (q.groupe || '').trim() || AUTRES; if (!by.has(g)) by.set(g, []); by.get(g).push(q); }
    const rank = g => { const i = ORDER.indexOf(g); return i >= 0 ? i : g === AUTRES ? 1e9 : 1e6; };
    for (const g of [...by.keys()].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, 'fr'))) {
      const og = document.createElement('optgroup'); og.label = g;
      for (const q of by.get(g)) og.append(new Option(q.name, q.id));
      s.append(og);
    }
    const hit = resolve(ref);
    if (ref && !hit) s.append(new Option(`${ref.name || ref.id} · requête introuvable`, '?'));
    s.value = hit ? hit.id : ref ? '?' : '';
    if (hit && hit.description) s.title = hit.description;
    s.addEventListener('change', () => { const q = S.queries.find(x => x.id === s.value); onPick(q ? { id: q.id, name: q.name } : null, s); });
    return keyed(s, key);
  }
  /* Liste de colonnes « nom · type ». opts.numeric : colonnes numériques seulement ; opts.none : libellé du choix vide. */
  function colSelect(value, cols, label, key, onChange, opts = {}) {
    const s = document.createElement('select'); s.className = 'col-select'; s.setAttribute('aria-label', label);
    s.append(new Option(opts.none || 'Colonne…', ''));
    for (const c of cols) if (!opts.numeric || NUM.includes(c.dtype)) s.append(new Option(`${c.name} · ${QueryUI.DTYPES[c.dtype] || c.dtype}`, c.name));
    if (value && ![...s.options].some(o => o.value === value)) s.append(new Option(value + ' · inconnue à ce stade', value));
    s.value = value || '';
    s.addEventListener('change', () => onChange(s.value));
    return keyed(s, key);
  }
  function textInput(value, label, key, onChange, cls = '') {
    const i = document.createElement('input'); i.type = 'text'; i.className = 'input' + (cls ? ' ' + cls : ''); i.value = value ?? '';
    i.setAttribute('aria-label', label); i.autocomplete = 'off'; i.spellcheck = false;
    i.addEventListener('change', () => onChange(i.value));
    return keyed(i, key);
  }

  /* ── Requête de départ ── */
  function renderQuery() {
    const box = byId('viz-query');
    if (!S.queriesLoaded) { box.replaceChildren(el('div', 'skel viz-skel-select')); return; }
    const hit = resolve(data().query);
    box.replaceChildren(querySelect(data().query, 'Requête de départ', 'base', pickBase));
    if (hit) box.append(openLink(hit));
    if (hit && hit.description) box.append(el('div', 'hint viz-desc', hit.description));
    if (!S.queries.length && !S.queriesError) {
      const h = el('div', 'hint viz-desc', 'Aucune requête sauvegardée. ');
      const a = el('a', '', 'Page Requêtes'); a.href = (window.QUERY_BASE || '') + '/'; h.append(a); box.append(h);
    }
  }
  /* Changer de requête de départ remet les jointures, la préparation et le graphique à vide (après confirmation si
     l'un d'eux a été rempli à la main ; un graphique seulement proposé par le service ne compte pas). */
  async function pickBase(ref, sel) {
    const d = data(), filled = d.joins.length || d.steps.length || (S.viz.chart && !S.suggested);
    if (d.query && filled) {
      const ok = await QueryUI.modal({ title: 'Changer de requête de départ', text: 'Les jointures, la préparation et le graphique seront remis à vide.',
        confirm: 'Changer de requête' }, sel);
      if (!ok) { render('base'); return; }
    }
    const before = resolve(d.query);
    if (!S.viz.name || S.viz.name === 'Sans nom' || (before && S.viz.name === before.name)) setName(ref ? ref.name : 'Sans nom');
    d.query = ref; d.joins = []; d.steps = []; S.viz.chart = null; S.suggested = false;
    render('base'); touch();
  }
  function setName(name) { S.viz.name = name; byId('viz-name').value = name; document.dispatchEvent(new CustomEvent('viz:name')); }

  /* ── Jointures ── */
  function proposeKeys(left, right) {
    const L = new Map(left.map(c => [c.name, c]));
    const same = c => { const l = L.get(c.name); return l && (l.dtype === c.dtype || (NUM.includes(l.dtype) && NUM.includes(c.dtype))); };
    const common = right.filter(same).map(c => c.name);
    const pref = KEYS.filter(n => common.includes(n));
    const names = pref.length ? pref : common.slice(0, 1);
    return names.map(n => ({ left: n, right: n }));
  }
  async function pickJoin(j, k, ref) {
    j.query = ref; proposed.delete(j);
    if (ref && !j.on.some(x => x.left || x.right)) {
      const right = await S.queryColumns(ref.id); rightCache.set(ref.id, right);
      const keys = proposeKeys(S.leftCols(k), right);
      if (keys.length) { j.on = keys; proposed.add(j); }
    }
    render('join' + k); touch();
  }
  function joinBlock(j, k) {
    const b = el('div', 'sub-source viz-block'), hit = resolve(j.query), id = hit ? hit.id : null;
    const head = el('div', 'row');
    head.append(querySelect(j.query, `Requête jointe ${k + 1}`, 'join' + k, ref => pickJoin(j, k, ref)));
    if (hit) head.append(openLink(hit));
    head.append(iconBtn('✕', 'Retirer la jointure', () => { data().joins.splice(k, 1); render('add-join'); touch(); }, `join${k}-del`, 'danger push'));
    b.append(head);
    b.append(labelled('Lignes gardées', keyed(QueryUI.seg(HOW, j.how || 'inner', v => { j.how = v; touch(); }), `join${k}-how`)));
    const left = S.leftCols(k);
    let right = S.rightCols(k);
    if (!right) {
      right = rightCache.get(id) || [];
      if (id && !rightCache.has(id)) S.queryColumns(id).then(c => { rightCache.set(id, c); soft(); });
    }
    const keys = el('div', 'viz-stack');
    j.on.forEach((key, n) => {
      const row = el('div', 'row');
      row.append(colSelect(key.left, left, 'Clé de gauche', `join${k}-l${n}`, v => { key.left = v; proposed.delete(j); touch(); hints(); }),
                 el('span', 'eq', '='),
                 colSelect(key.right, right, 'Clé de la requête jointe', `join${k}-r${n}`, v => { key.right = v; proposed.delete(j); touch(); hints(); }),
                 iconBtn('✕', 'Retirer la clé', () => { j.on.splice(n, 1); if (!j.on.length) j.on.push({ left: '', right: '' }); render(`join${k}-addkey`); touch(); }, `join${k}-k${n}-del`, 'danger'));
      keys.append(row);
    });
    keys.append(addBtn('Ajouter une clé', () => { j.on.push({ left: '', right: '' }); render(`join${k}-l${j.on.length - 1}`); }, `join${k}-addkey`));
    b.append(labelled('Clés', keys));
    const hint = el('div', 'hint viz-hint'); hint.dataset.join = k; b.append(hint);
    return b;
  }
  function renderJoins() {
    const d = data(), add = byId('viz-add-join');
    byId('viz-joins').replaceChildren(...d.joins.map(joinBlock));
    add.disabled = !d.query || d.joins.length >= 3; add.dataset.focus = 'add-join';
    add.title = d.joins.length >= 3 ? 'Trois jointures au plus' : !d.query ? 'Choisissez d’abord la requête de départ' : '';
  }

  /* ── Préparation : filtres et calculs appliqués après les jointures ── */
  function stepBlock(s, i) {
    const b = el('div', 'sub-source viz-block'), cols = S.stepCols(i), head = el('div', 'row');
    head.append(el('span', 'viz-block-title', s.type === 'filter' ? 'Filtrer' : 'Calculer'),
                iconBtn('✕', 'Retirer le bloc', () => { data().steps.splice(i, 1); render(s.type === 'filter' ? 'add-filter' : 'add-compute'); touch(); }, `step${i}-del`, 'danger push'));
    b.append(head);
    if (s.type === 'filter') {
      s.where.forEach((cl, n) => {
        const row = el('div', 'row');
        row.append(colSelect(cl.col, cols, 'Colonne à filtrer', `step${i}-c${n}`, v => { cl.col = v; touch(); hints(); }));
        const op = document.createElement('select'); op.setAttribute('aria-label', 'Opérateur');
        for (const o of Object.keys(QueryUI.OPS)) op.append(new Option(QueryUI.OPS[o], o));
        op.value = cl.op; op.addEventListener('change', () => { cl.op = op.value; if (NO_VALUE.includes(cl.op)) delete cl.value; render(`step${i}-o${n}`); touch(); });
        row.append(keyed(op, `step${i}-o${n}`));
        if (!NO_VALUE.includes(cl.op)) {
          const list = LISTS.includes(cl.op);
          const val = textInput(Array.isArray(cl.value) ? cl.value.join(', ') : cl.value, 'Valeur', `step${i}-v${n}`,
            v => { cl.value = LISTS.includes(cl.op) ? v.split(',').map(x => x.trim()).filter(Boolean) : v; touch(); });
          val.placeholder = list ? 'FUND_A, FUND_B' : 'valeur'; if (list) val.title = 'Valeurs séparées par des virgules';
          row.append(val);
        }
        row.append(iconBtn('✕', 'Retirer la condition', () => { s.where.splice(n, 1); if (!s.where.length) s.where.push({ col: '', op: '==', value: '' }); render(`step${i}-addcond`); touch(); }, `step${i}-w${n}-del`, 'danger'));
        b.append(row);
      });
      b.append(addBtn('Ajouter une condition', () => { s.where.push({ col: '', op: '==', value: '' }); render(`step${i}-c${s.where.length - 1}`); }, `step${i}-addcond`));
    } else {
      const ex = textInput(s.expr, 'Expression', `step${i}-expr`, v => { s.expr = v; touch(); hints(); }, 'expr-input');
      ex.placeholder = 'perf_ytd_pct / esg_moyen'; ex.title = EXPR_HELP;
      const as = textInput(s.as, 'Nom de la colonne', `step${i}-as`, v => { s.as = v; touch(); hints(); });
      as.placeholder = 'ratio';
      b.append(labelled('Nom de la colonne', as), labelled('Expression', ex), el('div', 'hint viz-help', EXPR_HELP));
    }
    const hint = el('div', 'hint viz-hint'); hint.dataset.step = i; b.append(hint);
    return b;
  }
  function renderSteps() {
    byId('viz-steps').replaceChildren(...data().steps.map(stepBlock));
    for (const [id, key] of [['viz-add-filter', 'add-filter'], ['viz-add-compute', 'add-compute']]) {
      const b = byId(id); b.disabled = !data().query; b.dataset.focus = key;
      b.title = data().query ? '' : 'Choisissez d’abord la requête de départ';
    }
  }

  /* Un bloc incomplet n'est pas appliqué : il le dit, au lieu de produire une erreur pendant la saisie. */
  function hints() {
    card().querySelectorAll('.viz-hint').forEach(h => {
      let text = '';
      if (h.dataset.join != null) {
        const j = data().joins[+h.dataset.join];
        if (j && !j.query) text = 'Choisissez la requête à joindre : la jointure n’est pas encore appliquée.';
        else if (j && !S.joinOk(j)) text = 'Choisissez une clé de chaque côté : la jointure n’est pas encore appliquée.';
        else if (j && proposed.has(j)) text = 'Clés proposées d’office sur les colonnes communes.';
      } else {
        const s = data().steps[+h.dataset.step];
        if (s && !S.stepOk(s)) text = s.type === 'filter' ? 'Choisissez une colonne : le filtre n’est pas encore appliqué.'
          : 'Donnez un nom et une expression : le calcul n’est pas encore appliqué.';
      }
      h.textContent = text; h.hidden = !text;
    });
  }

  /* ── Colonnes obtenues et erreurs : toujours à jour, même pendant une saisie ── */
  function renderInfo() {
    const box = byId('viz-columns'), errs = byId('viz-data-errors'), c = S.cols;
    const list = [...(S.queriesError ? ['Requêtes sauvegardées non lues : ' + S.queriesError] : []), ...((c && c.errors) || [])];
    errs.hidden = !list.length; errs.replaceChildren(...list.map(e => el('div', 'banner err', QueryUI.lisible(e))));
    if (!data().query) { box.replaceChildren(el('span', 'hint', 'Les colonnes s’affichent une fois la requête de départ choisie.')); return; }
    if (!c) { box.replaceChildren(el('div', 'skel viz-skel-cols')); return; }
    const cols = c.columns || [];
    if (!cols.length) { box.replaceChildren(el('span', 'hint', 'Aucune colonne : corrigez les erreurs ci-dessus.')); return; }
    const n = el('span', 'viz-cols-n'); n.append(QueryUI.pluralNode(cols.length, 'colonne'));
    box.replaceChildren(n, ...cols.map(col => {
      const chip = el('span', 'viz-col', col.name); chip.append(el('span', 'sub', ' · ' + (QueryUI.DTYPES[col.dtype] || col.dtype)));
      if (col.desc) chip.title = col.desc;
      return chip;
    }));
  }

  /* Reconstruit la carte depuis l'état ; le champ actif retrouve le focus (data-focus), ou `focusKey` le reçoit. */
  function render(focusKey) {
    const active = document.activeElement, inside = active && card().contains(active);
    const key = focusKey || (inside && active.dataset.focus) || null;
    const c = S.clean(); S.joinIdx = c.joinIdx; S.stepIdx = c.stepIdx;
    dirty = false;
    const name = byId('viz-name'); if (document.activeElement !== name) name.value = S.viz.name || '';
    renderQuery(); renderJoins(); renderSteps(); hints(); renderInfo();
    if (key) { const n = card().querySelector(`[data-focus="${key}"]`); if (n && !n.disabled) n.focus({ preventScroll: true }); }
  }
  /* Colonnes relues : ne pas reconstruire sous les doigts. Pendant une saisie de texte, seules les colonnes obtenues
     et les erreurs se mettent à jour ; le reste suit à la sortie du champ. */
  const typing = () => { const a = document.activeElement; return !!a && card().contains(a) && a.tagName === 'INPUT' && a.type === 'text' && a.id !== 'viz-name'; };
  function soft() { if (typing()) { dirty = true; hints(); renderInfo(); } else render(); }

  document.addEventListener('DOMContentLoaded', () => {
    byId('viz-add-join').addEventListener('click', () => { const d = data(); if (d.joins.length >= 3) return; d.joins.push({ query: null, on: [{ left: '', right: '' }], how: 'inner' }); render('join' + (d.joins.length - 1)); });
    byId('viz-add-filter').addEventListener('click', () => { const st = data().steps; st.push({ type: 'filter', where: [{ col: '', op: '==', value: '' }] }); render(`step${st.length - 1}-c0`); });
    byId('viz-add-compute').addEventListener('click', () => { const st = data().steps; st.push({ type: 'compute', as: '', expr: '' }); render(`step${st.length - 1}-as`); });
    byId('viz-name').addEventListener('input', e => { S.viz.name = e.target.value; document.dispatchEvent(new CustomEvent('viz:name')); });
    card().addEventListener('focusout', () => setTimeout(() => { if (dirty && !typing()) render(); }, 0));
    document.addEventListener('viz:columns', soft);
    document.addEventListener('viz:loaded', () => render());
  });

  window.VizForm = { keyed, iconBtn, addBtn, labelled, colSelect, textInput, NUM };
  window.VizDataPanel = { render };
})();
