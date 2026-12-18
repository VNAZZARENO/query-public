/* Éditeur de blocs : état = {name, as_of, fonds, arretes, steps}, rendu complet à chaque changement, validation serveur debouncée.
   fonds = périmètre de la requête (null, 'tous' ou liste de codes), hérité par les sources dont le fonds est vide.
   arretes = série d'arrêtés (null, {debut, fin?, pas} ou {dates}) : les sources photo sont lues à chaque date. */
(function () {
  const state = { name: 'Sans nom', as_of: 'latest', fonds: null, arretes: null, steps: [] };
  let resolvedDates = {};  // date relative -> date qu'elle vaut, depuis /api/validate
  let serieDates = null;   // dates de la série d'arrêtés, depuis /api/validate
  let columnsAfter = [];   // par bloc, depuis /api/validate
  let lastStates = {};     // états posés par QueryResult après exécution, réappliqués à chaque rendu
  let timer = null;
  let enterAll = false;    // prochaine passe de rendu : entrée décalée de tous les blocs (chargement d'une requête)
  let enterIdx = -1;       // prochaine passe de rendu : entrée et pulsation du bloc ajouté
  let pickMode = false;    // segment « Choisir » actif avant qu'une date soit saisie

  const LABELS = { source: 'Source', filter: 'Filtrer', select: 'Colonnes', compute: 'Calculer', sort: 'Trier', limit: 'Limiter', group: 'Regrouper', window: 'Part et rang', total: 'Total', join: 'Joindre' };
  const DEFAULTS = {
    filter: () => ({ type: 'filter', where: [{ col: '', op: '==', value: '' }] }),
    select: () => ({ type: 'select', cols: [], rename: {} }),
    compute: () => ({ type: 'compute', as: 'calcul', expr: '' }),
    sort: () => ({ type: 'sort', by: [{ col: '', desc: true }] }),
    limit: () => ({ type: 'limit', n: 10 }),
    group: () => ({ type: 'group', by: [], aggs: [{ col: '', fn: 'sum', as: '' }] }),
    window: () => ({ type: 'window', fn: 'part', col: '', by: [], desc: true, as: 'part' }),
    total: () => ({ type: 'total', cols: [], labels: {} }),
    join: () => ({ type: 'join', right: { steps: [{ type: 'source', source: 'esg_positions', params: {} }] }, on: [{ left: 'isin', right: 'isin' }], how: 'inner' }),
  };

  function get() {
    const q = JSON.parse(JSON.stringify(state));
    if (!q.fonds || (Array.isArray(q.fonds) && !q.fonds.length)) delete q.fonds;
    if (!q.arretes) delete q.arretes;
    return q;
  }
  function load(q) {
    const fonds = Array.isArray(q.fonds) ? (q.fonds.length ? q.fonds.map(String) : null) : (q.fonds || null);
    Object.assign(state, { name: q.name || 'Sans nom', as_of: q.as_of || 'latest', fonds, arretes: q.arretes || null, steps: q.steps || [] });
    pickMode = false; enterAll = true; if (window.QueryFlow) QueryFlow.animate = true;
    render();
  }
  function addStep(type) { return insertStep(type, state.steps.length, true); }
  /* Le bloc Total reste en dernier : tout autre ajout se fait avant lui. Renvoie le nombre de blocs avant lui. */
  function finUtile() { const n = state.steps.length; return n && state.steps[n - 1].type === 'total' ? n - 1 : n; }
  /* Insère un bloc à la position « at » (après la source au plus tôt) ; renvoie sa position, -1 sans source. */
  function insertStep(type, at, scroll = false) {
    if (!state.steps.length) { toast('Choisissez d’abord une source', 'warn'); return -1; }
    if (type === 'total' && finUtile() < state.steps.length) { toast('La requête a déjà un bloc Total', 'warn'); return -1; }
    at = type === 'total' ? state.steps.length : Math.max(1, Math.min(at, finUtile()));
    state.steps.splice(at, 0, DEFAULTS[type]()); enterIdx = at; structure(); render();
    const li = document.querySelectorAll('#steps .step')[at];
    if (li && scroll) li.scrollIntoView({ behavior: QueryUI.reduced() ? 'auto' : 'smooth', block: 'nearest' });
    if (li) QueryUI.pulse(li);
    return at;
  }
  function structure() { document.dispatchEvent(new CustomEvent('query:structure')); }
  /* Copie du bloc i juste après lui (menu du clic droit) ; la source ne se duplique pas. */
  function duplicateStep(i) {
    if (i < 1 || i >= finUtile()) return -1;
    state.steps.splice(i + 1, 0, JSON.parse(JSON.stringify(state.steps[i]))); enterIdx = i + 1; structure(); render();
    const li = document.querySelectorAll('#steps .step')[i + 1]; if (li) QueryUI.pulse(li);
    return i + 1;
  }
  /* Bloc complet ajouté en fin de requête, avant le Total (filtre ou regroupement depuis le tableau de résultat). */
  function appendStep(step) {
    if (!state.steps.length) return -1;
    const at = finUtile(); state.steps.splice(at, 0, step); enterIdx = at; structure(); render();
    return at;
  }
  function removeStep(i) { if (i < 1 || i >= state.steps.length) return; state.steps.splice(i, 1); structure(); render(); }
  function moveStep(i, d) { moveTo(i, i + d); }
  /* Déplace le bloc i à la position j ; la source reste en tête, le Total en dernier. */
  function moveTo(i, j) {
    const fin = finUtile(); j = Math.min(j, fin - 1);
    if (i < 1 || j < 1 || i >= fin || i === j) return;
    const [s] = state.steps.splice(i, 1); state.steps.splice(j, 0, s); structure(); render();
  }

  function changed() {
    clearTimeout(timer);
    timer = setTimeout(validate, 300);
    document.getElementById('query-json').textContent = JSON.stringify(get(), null, 2);
    document.dispatchEvent(new CustomEvent('query:changed'));
  }

  async function validate() {
    const box = document.getElementById('editor-errors');
    if (!state.steps.length) { box.hidden = true; return; }
    try {
      const v = await QueryApi.post('/api/validate', get());
      columnsAfter = v.columns_after;
      resolvedDates = v.dates || {}; serieDates = v.arretes || null; QueryUI.majDates(resolvedDates); syncSerieHint();
      box.hidden = v.ok; box.replaceChildren(...v.errors.map(e => el('div', 'err', e)));
      refreshColumnSelects();
    } catch (e) { box.hidden = false; box.replaceChildren(el('div', 'err', e.message)); }
  }

  function colsBefore(i) { return i > 0 ? (columnsAfter[i - 1] || []) : []; }

  function colSelect(value, cols, onChange, numericOnly = false) {
    const s = document.createElement('select'); s.className = 'col-select';
    s.append(new Option('Colonne…', ''));
    for (const c of cols) if (!numericOnly || c.dtype === 'float' || c.dtype === 'int') s.append(new Option(`${c.name} · ${QueryUI.DTYPES[c.dtype] || c.dtype}`, c.name));
    if (value && ![...s.options].some(o => o.value === value)) s.append(new Option(value + ' · inconnue à ce stade', value));
    s.value = value || '';
    s.addEventListener('change', () => { onChange(s.value); changed(); });
    return s;
  }

  function refreshColumnSelects() {
    if (document.activeElement && document.activeElement.closest('#steps, .flow-pop')) return;
    if (document.querySelector('#steps .enter')) { setTimeout(refreshColumnSelects, 120); return; }   // laisser finir l'entrée des blocs
    render(false);
  }

  function render(revalidate = true) {
    if (suggestOpen) suggestOpen();
    document.getElementById('query-name').value = state.name;
    syncAsof(); syncScope();
    const ol = document.getElementById('steps'); ol.replaceChildren();
    state.steps.forEach((step, i) => {
      const li = renderStep(step, i);
      if (enterAll || i === enterIdx) QueryUI.enter(li, enterAll ? i : 0);
      ol.append(li);
    });
    enterAll = false; enterIdx = -1;
    applyStates();
    if (revalidate) { lastStates = {}; applyStates(); changed(); }
    document.dispatchEvent(new CustomEvent('query:rendered'));
  }

  function renderStep(step, i) {
    const li = el('li', 'step step-' + step.type); li.dataset.index = i;
    const head = el('div', 'step-head');
    head.append(el('span', 'step-n', String(i + 1)), el('span', 'step-type', LABELS[step.type]));
    const tools = el('span', 'step-tools');
    if (i > 0) {
      const up = iconBtn('↑', 'Monter le bloc', () => moveStep(i, -1)); up.disabled = i === 1 || i >= finUtile();
      const down = iconBtn('↓', 'Descendre le bloc', () => moveStep(i, 1)); down.disabled = i >= finUtile() - 1;
      tools.append(up, down, iconBtn('✕', 'Supprimer le bloc', () => removeStep(i), 'danger'));
    }
    head.append(tools); li.append(head, el('div', 'step-msg'));
    const body = el('div', 'step-body');
    ({ source: renderSource, filter: renderFilter, select: renderSelect, compute: renderCompute, sort: renderSort,
       limit: renderLimit, group: renderGroup, window: renderWindow, total: renderTotal, join: renderJoin })[step.type](body, step, i);
    li.append(body);
    return li;
  }

  function renderSource(body, step) {
    const src = QueryCatalog.source(step.source);
    const sel = document.createElement('select');
    for (const s of QueryCatalog.data.sources) sel.append(new Option(s.label, s.id));
    sel.value = step.source;
    sel.addEventListener('change', () => { step.source = sel.value; step.params = {}; render(); });
    body.append(labelled('Source', sel));
    if (!src) return;
    for (const p of src.params) {
      let input, apres = null;
      if (p.dtype === 'bool' && !p.values) {
        const cur = step.params[p.name];
        const v = cur === true || cur === 'true' ? 'true' : cur === false || cur === 'false' ? 'false' : '';
        input = QueryUI.seg([{ value: '', label: emptyLabel(p, 'Tous') }, { value: 'true', label: 'Oui' }, { value: 'false', label: 'Non' }], v,
          nv => { if (nv === '') delete step.params[p.name]; else step.params[p.name] = nv; changed(); });
        input.title = p.desc;
        body.append(labelled(QueryUI.paramLabel(p.name), input, !p.required));
        continue;
      }
      if (p.dtype === 'date') {
        const f = QueryUI.dateField(step.params[p.name] ?? '', v => { if (v === '') delete step.params[p.name]; else step.params[p.name] = v; changed(); }, resolvedDates, QueryUI.paramLabel(p.name), { origine: p.origine });
        f.title = p.desc;
        body.append(labelled(QueryUI.paramLabel(p.name), f, !p.required));
        continue;
      }
      if (p.values) {
        input = document.createElement('select');
        // Paramètre « fonds » : vide = périmètre de la requête s'il existe ; « tous » ou un code = propre à ce bloc.
        const scoped = p.dimension === 'fonds' && state.fonds;
        input.append(new Option(scoped ? `Fonds de la requête (${QueryScope.label(state.fonds)})` : p.required ? 'Choisir…' : emptyLabel(p, 'Vide'), ''));
        if (p.dimension === 'fonds' && (scoped || p.required || step.params[p.name] === QueryScope.TOUS)) input.append(new Option('Tous les fonds', QueryScope.TOUS));
        const dep = p.values === 'champs' ? { univers: step.params.univers || '' }
          : p.values === 'dates' ? { fonds: step.params.fonds || '' }
          : p.values === 'parts' ? { fonds: step.params.fonds || (Array.isArray(state.fonds) ? state.fonds.join(',') : state.fonds || '') } : {};
        const cur = Array.isArray(step.params[p.name]) ? step.params[p.name].join(', ') : step.params[p.name];
        if (cur != null && cur !== '' && cur !== QueryScope.TOUS) input.append(new Option(String(cur), String(cur)));
        input.value = cur != null ? String(cur) : '';
        if (p.values !== 'champs' || step.params.univers) {
          // Ouvrir une requête MANDATES ne demande rien ; la liste des comptes, si : elle attend un clic.
          if (p.values === 'comptes_gsm' && !(window.GsmSession && GsmSession.jeton())) {
            apres = linkBtn('Afficher les comptes', async () => {
              if (!window.GsmSession) toast('Données MANDATES : ouvrez Query par le portail', 'warn');
              else if (await GsmSession.demander()) render();
            });
          } else QueryCatalog.values(p.values, dep).then(vals => {
            for (const v of vals) {
              const val = String(v && typeof v === 'object' ? v.value : v), lib = String(v && typeof v === 'object' ? v.label : v);
              const deja = [...input.options].find(o => o.value === val);
              if (deja) deja.textContent = lib; else input.append(new Option(lib, val));
            }
            input.value = cur != null ? String(cur) : '';
          });
        }
      } else {
        input = document.createElement('input');
        input.type = (p.dtype === 'int' || p.dtype === 'float') ? 'number' : 'text';
        input.placeholder = p.desc;
        input.value = step.params[p.name] ?? '';
      }
      input.title = p.desc;
      input.addEventListener('change', () => {
        const v = input.value; if (v === '') delete step.params[p.name]; else step.params[p.name] = p.dtype === 'int' ? parseInt(v, 10) : p.dtype === 'float' ? parseFloat(v) : v;
        if (p.name === 'univers' || p.name === 'fonds') render(); else changed();
      });
      body.append(labelled(QueryUI.paramLabel(p.name), input, !p.required));
      if (apres) body.append(apres);
    }
    if (isSnapshot(step)) {
      // Source lue à une date d'arrêté : ce bloc peut avoir la sienne (comparer deux dates par une jointure).
      const f = QueryUI.dateField(step.as_of ?? '', v => { if (v === '') delete step.as_of; else step.as_of = v; changed(); }, resolvedDates, 'Arrêté de ce bloc');
      f.title = state.arretes ? 'Vide = chaque arrêté de la série de la requête' : "Vide = date d'arrêté de la requête";
      body.append(labelled('Arrêté', f, true));
    }
  }
  /* Source « photo » : lue à une date d'arrêté (positions, trésorerie, dernière VL…). */
  function isSnapshot(step) {
    const src = QueryCatalog.source(step.source);
    return !!src && src.snapshot && !(src.snapshot_unless && step.params[src.snapshot_unless]);
  }

  function renderFilter(body, step, i) {
    const cols = colsBefore(i);
    step.where.forEach((cl, k) => {
      const row = el('div', 'row');
      row.append(colSelect(cl.col, cols, v => { cl.col = v; }));
      const op = document.createElement('select');
      for (const o of QueryCatalog.data.ops) op.append(new Option(QueryUI.OPS[o] || o, o));
      op.value = cl.op; op.addEventListener('change', () => { cl.op = op.value; render(); });
      row.append(op);
      if (!['is_null', 'not_null'].includes(cl.op)) {
        const val = document.createElement('input'); val.type = 'text';
        val.value = Array.isArray(cl.value) ? cl.value.join(', ') : (cl.value ?? '');
        val.placeholder = ['in', 'not_in'].includes(cl.op) ? 'valeurs séparées par des virgules' : 'valeur';
        val.addEventListener('change', () => { cl.value = ['in', 'not_in'].includes(cl.op) ? val.value.split(',').map(s => s.trim()).filter(Boolean) : val.value; changed(); });
        const c = cols.find(x => x.name === cl.col);
        if (c && c.dtype === 'str' && SUGGEST_OPS.includes(cl.op)) attachSuggest(val, i, cl);
        row.append(val);
      }
      row.append(iconBtn('✕', 'Retirer la condition', () => { step.where.splice(k, 1); if (!step.where.length) step.where.push({ col: '', op: '==', value: '' }); render(); }, 'danger'));
      body.append(row);
    });
    if (state.steps[0].source === 'gsm_comptes' && step.where.some(cl => cl.col === 'compte')) {
      body.append(el('div', 'hint', 'Le nom du compte serait enregistré dans la requête, lisible sans mot de passe : filtrez sur « numero ».'));
    }
    body.append(linkBtn('+ Ajouter une condition', () => { step.where.push({ col: '', op: '==', value: '' }); render(); }));
  }

  /* ── Suggestions de valeurs (colonnes texte) : valeurs réellement présentes juste avant le bloc filtre,
     par fréquence décroissante, avec leur nombre de lignes. Mémoïsées 5 min par (requête amont, colonne). ── */
  const SUGGEST_OPS = ['==', '!=', 'in', 'not_in', 'contains'];
  const SUGGEST_TTL_MS = 300000, SUGGEST_SHOWN = 80;
  const distinctMemo = new Map();
  let suggestOpen = null;   // fermeture de la liste ouverte
  function distinctValues(i, col) {
    const q = get(); q.steps = q.steps.slice(0, i);
    const key = JSON.stringify([q.as_of, q.fonds, q.arretes, q.steps, col]);
    const hit = distinctMemo.get(key);
    if (hit && Date.now() - hit.t < SUGGEST_TTL_MS) return hit.p;
    const p = QueryApi.post(`/api/distinct?step=${i}&col=${encodeURIComponent(col)}`, q);
    distinctMemo.set(key, { t: Date.now(), p });
    p.catch(() => distinctMemo.delete(key));
    return p;
  }
  const fold = t => String(t).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

  function attachSuggest(input, i, cl) {
    const multi = () => ['in', 'not_in'].includes(cl.op);
    let box = null, data = null, err = null, shown = [], active = -1;
    input.setAttribute('autocomplete', 'off'); input.setAttribute('aria-autocomplete', 'list');
    const parts = () => input.value.split(',');
    const token = () => (multi() ? parts().pop() : input.value).trim();
    const chosen = () => multi() ? parts().slice(0, -1).map(t => t.trim()).filter(Boolean) : [];

    function place() {
      if (!box) return;
      if (!input.isConnected) return close();
      const r = input.getBoundingClientRect();
      box.style.minWidth = Math.max(r.width, 220) + 'px';
      const below = innerHeight - r.bottom - 12, up = below < 160 && r.top > below;
      box.style.maxHeight = Math.min(300, (up ? r.top : innerHeight - r.bottom) - 16) + 'px';
      box.style.left = Math.min(r.left, innerWidth - box.offsetWidth - 12) + 'px';
      box.style.top = (up ? r.top - 4 - box.offsetHeight : r.bottom + 4) + 'px';
    }
    function draw() {
      if (!box) return;
      box.replaceChildren(); shown = []; active = -1;
      if (err) { box.append(el('div', 'suggest-note', 'Valeurs indisponibles : ' + err)); return place(); }
      if (!data) { box.append(el('div', 'suggest-note', 'Chargement des valeurs…')); return place(); }
      const t = fold(token()), skip = new Set(chosen());
      const hits = data.values.filter(v => !skip.has(v.value) && (!t || fold(v.value).includes(t)));
      hits.sort((a, b) => (fold(b.value).startsWith(t) - fold(a.value).startsWith(t)));   // préfixes d'abord, fréquence ensuite (tri stable)
      shown = hits.slice(0, SUGGEST_SHOWN);
      shown.forEach((v, k) => {
        const b = el('button', 'suggest-item'); b.type = 'button'; b.tabIndex = -1; b.setAttribute('role', 'option');
        const lab = el('span', 'suggest-val'); const at = t ? fold(v.value).indexOf(t) : -1;
        if (at >= 0) lab.append(v.value.slice(0, at), el('mark', '', v.value.slice(at, at + t.length)), v.value.slice(at + t.length));
        else lab.textContent = v.value;
        b.append(lab, el('span', 'suggest-n', QueryUI.n(v.n)));
        b.title = QueryUI.plural(v.n, 'ligne');
        b.addEventListener('click', () => choose(v.value));
        b.addEventListener('mousemove', () => setActive(k));
        box.append(b);
      });
      if (!shown.length) {
        const ex = data.values.slice(0, 5).map(v => v.value).join(', ');
        box.append(el('div', 'suggest-note', t ? `Aucune valeur ne contient « ${token()} »${ex ? ' ; par exemple : ' + ex : ''}` : 'Aucune autre valeur.'));
      }
      const more = hits.length - shown.length;
      box.append(el('div', 'suggest-foot', `${QueryUI.plural(data.n_distinct, 'valeur distincte', 'valeurs distinctes')}${data.truncated ? ', les plus fréquentes seulement' : ''}${more > 0 ? ` · ${more} de plus, affiner la saisie` : ''}`));
      place();
    }
    function setActive(k) {
      active = k;
      box.querySelectorAll('.suggest-item').forEach((b, j) => b.classList.toggle('active', j === k));
      const b = box.querySelectorAll('.suggest-item')[k]; if (b) b.scrollIntoView({ block: 'nearest' });
    }
    function choose(v) {
      if (multi()) { input.value = [...chosen(), v].join(', ') + ', '; }
      else input.value = v;
      input.dispatchEvent(new Event('change'));
      if (multi()) draw(); else close();
      checkKnown();
    }
    /* Valeur absente de la colonne (liste complète seulement) : anneau d'avertissement et exemples en info-bulle. */
    function checkKnown() {
      if (!data || data.truncated || cl.op === 'contains') { input.classList.remove('value-unknown'); return; }
      const known = new Set(data.values.map(v => v.value));
      const vals = multi() ? parts().map(t => t.trim()).filter(Boolean) : [input.value.trim()].filter(Boolean);
      const bad = vals.filter(v => !known.has(v));
      input.classList.toggle('value-unknown', bad.length > 0);
      input.title = bad.length ? `${bad.map(v => '« ' + v + ' »').join(', ')} : absent de la colonne ${cl.col} ; valeurs présentes : ${data.values.slice(0, 8).map(v => v.value).join(', ')}…` : '';
    }
    function open() {
      if (box) return;
      if (suggestOpen) suggestOpen();
      box = el('div', 'suggest'); box.setAttribute('role', 'listbox');
      box.addEventListener('mousedown', e => { e.preventDefault(); e.stopPropagation(); });   // garder le focus et la bulle d'édition
      document.body.append(box); suggestOpen = close;
      addEventListener('scroll', onScroll, true); addEventListener('resize', place);
      requestAnimationFrame(() => box && box.classList.add('open'));
      draw();
      if (!data && !err) distinctValues(i, cl.col).then(d => { data = d; err = null; }, e => { err = e.message; })
        .then(() => { draw(); checkKnown(); });
    }
    function close() {
      if (!box) return;
      box.remove(); box = null; if (suggestOpen === close) suggestOpen = null;
      removeEventListener('scroll', onScroll, true); removeEventListener('resize', place);
    }
    function onScroll(e) { if (box && !box.contains(e.target)) place(); }
    input.addEventListener('focus', open);
    input.addEventListener('click', open);
    input.addEventListener('blur', () => { close(); checkKnown(); });
    input.addEventListener('input', () => { if (!box) open(); else draw(); });
    input.addEventListener('keydown', e => {
      if (!box) { if (e.key === 'ArrowDown') { e.preventDefault(); open(); } return; }
      if (e.key === 'ArrowDown' && shown.length) { e.preventDefault(); setActive((active + 1) % shown.length); }
      else if (e.key === 'ArrowUp' && shown.length) { e.preventDefault(); setActive(active <= 0 ? shown.length - 1 : active - 1); }
      else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); choose(shown[active].value); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
    // Liste déjà connue (mémo) : avertir tout de suite d'une valeur absente, sans attendre le focus.
    const q = get(); q.steps = q.steps.slice(0, i);
    const hit = distinctMemo.get(JSON.stringify([q.as_of, q.fonds, q.arretes, q.steps, cl.col]));
    if (hit) hit.p.then(d => { data = d; checkKnown(); }, () => {});
  }

  function renderSelect(body, step, i) {
    const cols = colsBefore(i);
    if (!cols.length) { body.append(el('div', 'hint', 'Aucune colonne avant ce bloc : complétez le bloc précédent.')); return; }
    // Barre d'actions + grille de cases compactes ; le renommage se fait par le crayon de la colonne cochée.
    const bar = el('div', 'row cols-bar');
    const kept = step.cols.length ? step.cols.filter(c => cols.some(x => x.name === c)).length : cols.length;
    bar.append(el('span', 'hint', `${QueryUI.plural(kept, 'colonne gardée', 'colonnes gardées')} sur ${QueryUI.n(cols.length)}`));
    const all = linkBtn('Tout cocher', () => { step.cols = cols.map(c => c.name); changed(); render(false); });
    const none = linkBtn('Tout décocher', () => { step.cols = []; changed(); render(false); });
    const inv = linkBtn('Inverser', () => { step.cols = cols.map(c => c.name).filter(c => !step.cols.includes(c)); changed(); render(false); });
    bar.append(all, none, inv); body.append(bar);
    const grid = el('div', 'cols-grid');
    for (const c of cols) {
      const cell = el('label', 'cols-cell' + (step.cols.includes(c.name) ? ' on' : ''));
      const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = step.cols.includes(c.name);
      cb.addEventListener('change', () => { step.cols = cb.checked ? [...step.cols, c.name] : step.cols.filter(x => x !== c.name); cell.classList.toggle('on', cb.checked); changed(); });
      const name = el('span', 'code', c.name); name.title = QueryUI.DTYPES[c.dtype] || c.dtype;
      cell.append(cb, name);
      if (step.rename[c.name]) cell.append(el('span', 'cols-as', '→ ' + step.rename[c.name]));
      const pen = iconBtn('✎', 'Renommer la colonne', null);
      pen.addEventListener('click', async (e) => {
        e.preventDefault();
        const r = await QueryUI.modal({ title: `Renommer « ${c.name} »`, text: "Laisser vide pour garder le nom d'origine.",
          fields: [{ name: 'as', label: 'Nouveau nom', value: step.rename[c.name] || '', placeholder: c.name }], confirm: 'Renommer' }, pen);
        if (r === null) return;
        if (r.as) step.rename[c.name] = r.as; else delete step.rename[c.name];
        changed(); render(false);
      });
      cell.append(pen); grid.append(cell);
    }
    body.append(grid);
  }

  function renderCompute(body, step, i) {
    const as = document.createElement('input'); as.type = 'text'; as.value = step.as; as.addEventListener('change', () => { step.as = as.value; changed(); });
    const ex = document.createElement('input'); ex.type = 'text'; ex.value = step.expr; ex.placeholder = 'poids * valeur_eur / 100';
    ex.addEventListener('change', () => { step.expr = ex.value; changed(); });
    ex.setAttribute('autocomplete', 'off'); ex.spellcheck = false; ex.classList.add('expr-input');
    const nums = colsBefore(i).filter(c => c.dtype === 'float' || c.dtype === 'int').map(c => c.name);
    const chips = el('div', 'row expr-chips');
    // mousedown sans focus : le champ garde le curseur et la sélection où la colonne s'insère
    for (const n of nums) {
      const b = el('button', 'expr-chip', n); b.type = 'button'; b.title = `Insérer « ${n} » dans l'expression`;
      b.addEventListener('mousedown', e => e.preventDefault());
      b.addEventListener('click', () => { insertAtCursor(ex, n); step.expr = ex.value; changed(); });
      chips.append(b);
    }
    if (!nums.length) chips.append(el('span', 'hint', 'Aucune colonne numérique avant ce bloc.'));
    body.append(labelled('Nouvelle colonne', as), labelled('Expression', ex), labelled('Colonnes', chips), exprGuide(ex, step, nums));
  }

  /* Insère « text » au curseur du champ (à la fin s'il n'a pas le focus), avec une espace de chaque côté si besoin. */
  function insertAtCursor(input, text) {
    const v = input.value, focused = document.activeElement === input;
    const s = focused ? input.selectionStart : v.length, e = focused ? input.selectionEnd : v.length;
    const before = v.slice(0, s), after = v.slice(e);
    const ins = (before && !/[\s(]$/.test(before) ? ' ' : '') + text + (after && !/^[\s),]/.test(after) ? ' ' : '');
    input.value = before + ins + after;
    input.focus({ preventScroll: true });
    const at = before.length + ins.length; input.setSelectionRange(at, at);
  }

  /* Guide des expressions du bloc Calculer : ce que le moteur (query/expr.py) accepte, en phrases courtes (ASD-STE100).
     Ouvert ou fermé pour tous les blocs Calculer, gardé d'un rendu à l'autre. Les exemples prennent les vraies colonnes. */
  let guideOpen = false;
  function exprGuide(ex, step, nums) {
    const d = el('details', 'expr-guide'); d.open = guideOpen;
    d.addEventListener('toggle', () => { guideOpen = d.open; });
    d.append(el('summary', '', 'Guide des expressions'));
    const g = el('div', 'expr-guide-body');
    const code = t => el('code', 'code', t);
    const line = (...parts) => { const p = el('p'); p.append(...parts.map(x => typeof x === 'string' ? document.createTextNode(x) : x)); return p; };
    const section = (title, ...nodes) => { const s = el('section'); s.append(el('h4', '', title), ...nodes); return s; };
    const table = rows => { const t = el('div', 'expr-table'); for (const [c, txt] of rows) t.append(code(c), el('span', '', txt)); return t; };

    // colonnes parlantes d'abord (poids, valeur_eur…), sinon les premières du bloc ; noms d'exemple sans colonne
    const pref = ['poids', 'valeur_eur', 'poids_droite', 'quantite', 'prix', 'vl'];
    const order = [...pref.filter(c => nums.includes(c)), ...nums.filter(c => !pref.includes(c))];
    const a = order[0] || 'poids', b = order[1] || (order[0] ? order[0] : 'valeur_eur');
    const exemples = el('div', 'expr-table');
    for (const [x, txt] of [
      [`${a} * 100`, 'Multiplie par 100.'],
      [`${a} / ${b}`, `Divise ${a} par ${b}. Un zéro dans ${b} donne une valeur vide.`],
      [`nz(${a}) - nz(${b})`, 'Calcule l’écart. Une valeur vide compte pour 0.'],
      [`round(${a} / ${b} * 100, 2)`, 'Calcule un pourcentage arrondi à 2 décimales.'],
      [`max(${a}, 0)`, 'Remplace les valeurs négatives par 0.'],
      [`abs(${a})`, 'Donne la valeur absolue.'],
    ]) {
      const btn = el('button', 'expr-ex', x); btn.type = 'button'; btn.title = 'Mettre cet exemple dans le champ Expression';
      btn.addEventListener('click', () => { ex.value = x; step.expr = x; ex.focus({ preventScroll: true }); changed(); });
      exemples.append(btn, el('span', '', txt));
    }

    g.append(
      section('Exemples', exemples, el('p', 'hint', 'Cliquez un exemple pour le mettre dans le champ.')),
      section('Opérateurs',
        line('Signes : ', code('+'), ' ', code('-'), ' ', code('*'), ' ', code('/'), ' et les parenthèses ', code('( )'), '.'),
        line('Le calcul fait ', code('*'), ' et ', code('/'), ' avant ', code('+'), ' et ', code('-'), '. Mettez des parenthèses pour changer l’ordre.'),
        line('Écrivez les décimales avec un point : ', code('0.5'), '. N’utilisez pas la virgule.')),
      section('Colonnes',
        line('Écrivez le nom exact de la colonne. Cliquez une colonne ci-dessus pour l’ajouter.'),
        line('Seules les colonnes numériques sont acceptées.')),
      section('Fonctions', table([
        ['abs(x)', 'Donne la valeur absolue de x.'],
        ['min(a, b)', 'Donne la plus petite des deux valeurs.'],
        ['max(a, b)', 'Donne la plus grande des deux valeurs.'],
        ['round(x, n)', 'Arrondit x à n décimales. n est un nombre entier.'],
        ['nz(x)', 'Remplace une valeur vide par 0.'],
      ])),
      section('Valeurs vides',
        line('Une valeur vide dans ', code('+ - * /'), ' donne une valeur vide. Utilisez ', code('nz()'), ' pour compter 0.'),
        line(code('min'), ' et ', code('max'), ' ignorent une valeur vide : ', code('min(vide, 3)'), ' donne 3.'),
        line('Une division par zéro donne une valeur vide.')),
      section('Non accepté',
        line('Ces signes ne sont pas acceptés : ', code('%'), ' ', code('^'), ' ', code('>'), ' ', code('<'), ' ', code('='), '.'),
        line('Les conditions (si… alors), le texte et les dates ne sont pas acceptés.'),
        line('Pour garder des lignes, utilisez le bloc Filtrer. Pour une part en % ou un rang, utilisez le bloc Part et rang.')),
    );
    d.append(g);
    return d;
  }

  function renderSort(body, step, i) {
    step.by.forEach((k, idx) => {
      const row = el('div', 'row');
      row.append(colSelect(k.col, colsBefore(i), v => { k.col = v; }));
      const dir = QueryUI.seg([{ value: 'desc', label: 'Décroissant' }, { value: 'asc', label: 'Croissant' }], k.desc ? 'desc' : 'asc',
        v => { k.desc = v === 'desc'; changed(); });
      row.append(dir, iconBtn('✕', 'Retirer la clé de tri', () => { step.by.splice(idx, 1); if (!step.by.length) step.by.push({ col: '', desc: true }); render(); }, 'danger'));
      body.append(row);
    });
    body.append(linkBtn('+ Ajouter une clé de tri', () => { step.by.push({ col: '', desc: true }); render(); }));
  }

  function renderLimit(body, step) {
    const n = document.createElement('input'); n.type = 'number'; n.min = 1; n.max = 100000; n.value = step.n;
    n.addEventListener('change', () => { step.n = Math.max(1, parseInt(n.value, 10) || 1); changed(); });
    body.append(labelled('Nombre de lignes', n));
  }

  /* Part d'une colonne dans le total de son groupe (en %), ou rang dans le groupe ; toutes les lignes restent. */
  function renderWindow(body, step, i) {
    const cols = colsBefore(i);
    const fn = QueryUI.seg([{ value: 'part', label: 'Part du total', title: 'Valeur en % du total de son groupe' },
                            { value: 'rang', label: 'Rang', title: 'Rang dans le groupe : 1, 2, 3… sans ex æquo' }], step.fn,
      v => { if (step.as === step.fn) step.as = v; step.fn = v; render(); });
    body.append(labelled('Calcul', fn));
    body.append(labelled('Colonne', colSelect(step.col, cols, v => { step.col = v; }, true)));
    if (step.fn === 'rang') {
      body.append(labelled('Rang 1', QueryUI.seg([{ value: 'true', label: 'La plus grande valeur' }, { value: 'false', label: 'La plus petite' }], String(step.desc !== false),
        v => { step.desc = v === 'true'; changed(); })));
    }
    const by = el('div', 'row wrap');
    for (const c of cols) {
      const lab = el('label', 'chk'); const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = step.by.includes(c.name);
      cb.addEventListener('change', () => { step.by = cb.checked ? [...step.by, c.name] : step.by.filter(x => x !== c.name); render(); });
      lab.append(cb, el('span', 'code', c.name)); by.append(lab);
    }
    body.append(labelled(step.fn === 'part' ? 'Total par' : 'Rang par', by, true));
    if (!step.by.length) body.append(el('div', 'hint', step.fn === 'part' ? 'Aucune colonne cochée : part dans le total de tout le tableau.' : 'Aucune colonne cochée : rang sur tout le tableau.'));
    const name = document.createElement('input'); name.type = 'text'; name.value = step.as || '';
    name.addEventListener('change', () => { step.as = name.value.trim() || step.fn; name.value = step.as; changed(); });
    body.append(labelled('Nouvelle colonne', name));
  }

  function renderTotal(body, step, i) {
    const cols = colsBefore(i), choix = el('div', 'row wrap');
    for (const c of cols.filter(c => c.dtype === 'float' || c.dtype === 'int')) {
      const lab = el('label', 'chk'); const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = step.cols.includes(c.name);
      cb.addEventListener('change', () => { step.cols = cb.checked ? [...step.cols, c.name] : step.cols.filter(x => x !== c.name); changed(); });
      lab.append(cb, el('span', 'code', c.name)); choix.append(lab);
    }
    body.append(labelled('Additionner', choix));
    const [col = '', mot = 'Total'] = Object.entries(step.labels || {})[0] || [];
    const texte = document.createElement('input'); texte.type = 'text'; texte.value = mot;
    const sel = colSelect(col, cols.filter(c => c.dtype === 'str'), v => { step.labels = v ? { [v]: texte.value.trim() || 'Total' } : {}; });
    texte.addEventListener('change', () => { if (sel.value) step.labels = { [sel.value]: texte.value.trim() || 'Total' }; changed(); });
    body.append(labelled('Libellé dans', sel, true), labelled('Texte', texte, true));
    body.append(el('div', 'hint', 'Ajoute une ligne en bas du tableau. Un graphique ne la trace pas.'));
  }

  function renderGroup(body, step, i) {
    const cols = colsBefore(i);
    const by = el('div', 'row wrap');
    for (const c of cols) {
      const lab = el('label', 'chk'); const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = step.by.includes(c.name);
      cb.addEventListener('change', () => { step.by = cb.checked ? [...step.by, c.name] : step.by.filter(x => x !== c.name); changed(); });
      lab.append(cb, el('span', 'code', c.name)); by.append(lab);
    }
    body.append(labelled('Regrouper par', by));
    if (!step.by.length) body.append(el('div', 'hint', 'Aucune colonne cochée : un seul total sur toutes les lignes.'));
    step.aggs.forEach((a, idx) => {
      const row = el('div', 'row');
      row.append(colSelect(a.col, cols, v => { a.col = v; }));
      const fn = document.createElement('select'); for (const f of QueryCatalog.data.agg_fns) fn.append(new Option(QueryUI.AGGS[f] || f, f));
      fn.value = a.fn; fn.addEventListener('change', () => { a.fn = fn.value; changed(); });
      const as = document.createElement('input'); as.type = 'text'; as.placeholder = 'nom de la colonne, optionnel'; as.value = a.as || '';
      as.addEventListener('change', () => { if (as.value) a.as = as.value; else delete a.as; changed(); });
      row.append(fn, as, iconBtn('✕', "Retirer l'agrégat", () => { step.aggs.splice(idx, 1); if (!step.aggs.length) step.aggs.push({ col: '', fn: 'sum' }); render(); }, 'danger'));
      body.append(row);
    });
    body.append(linkBtn('+ Ajouter un agrégat', () => { step.aggs.push({ col: '', fn: 'sum' }); render(); }));
  }

  function renderJoin(body, step, i) {
    const how = QueryUI.seg([{ value: 'inner', label: 'Lignes communes', title: 'Jointure interne (inner)' },
                             { value: 'left', label: 'Toutes les lignes de gauche', title: 'Jointure à gauche (left)' },
                             { value: 'outer', label: 'Toutes les lignes', title: 'Jointure externe (outer) : lignes de gauche et de droite, même sans correspondance' }], step.how,
      v => { step.how = v; changed(); });
    body.append(labelled('Lignes gardées', how));
    const sub = el('div', 'sub-source');
    renderSource(sub, step.right.steps[0]);
    body.append(labelled('Source jointe', sub));
    if (step.right.steps.length > 1) body.append(el('div', 'hint', `${QueryUI.plural(step.right.steps.length - 1, 'autre bloc', 'autres blocs')} dans la source jointe, modifiables en JSON`));
    let rightCols = (QueryCatalog.source(step.right.steps[0].source) || { columns: [] }).columns;
    // série d'arrêtés : la source jointe, si elle est lue à chaque date, porte aussi la colonne « arrete »
    if (state.arretes && isSnapshot(step.right.steps[0]) && !step.right.steps[0].as_of) rightCols = [{ name: 'arrete', dtype: 'date' }, ...rightCols];
    step.on.forEach((k, idx) => {
      const row = el('div', 'row');
      row.append(colSelect(k.left, colsBefore(i), v => { k.left = v; }), el('span', 'eq', '='), colSelect(k.right, rightCols, v => { k.right = v; }));
      row.append(iconBtn('✕', 'Retirer la clé de jointure', () => { step.on.splice(idx, 1); if (!step.on.length) step.on.push({ left: '', right: '' }); render(); }, 'danger'));
      body.append(row);
    });
    body.append(linkBtn('+ Ajouter une clé de jointure', () => { step.on.push({ left: '', right: '' }); render(); }));
  }

  function markStates(states) { lastStates = states || {}; applyStates(); }

  function applyStates() {
    const states = lastStates;
    // Seuls les problèmes se signalent : filet gauche et message lisible sous l'en-tête du bloc.
    document.querySelectorAll('#steps .step, .flow-pop .step').forEach(li => {
      const s = states[li.dataset.index]; const msg = li.querySelector('.step-msg');
      li.classList.remove('state-warn', 'state-err'); msg.textContent = '';
      if (s && s.kind !== 'ok') { li.classList.add('state-' + s.kind); msg.textContent = s.message || ''; }
    });
  }

  function labelled(text, control, optional = false) {
    const w = el(control.tagName === 'DIV' ? 'div' : 'label', 'field'); const lab = el('span', 'field-label', text);
    if (optional) lab.append(el('span', 'opt', ' · optionnel'));
    w.append(lab, control); return w;
  }
  function iconBtn(text, title, onClick, extra = '') {
    const b = el('button', 'icon-btn' + (extra ? ' ' + extra : ''), text); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title);
    if (onClick) b.addEventListener('click', onClick); return b;
  }
  function linkBtn(text, onClick) { const b = el('button', 'link-btn', text); b.type = 'button'; b.addEventListener('click', onClick); return b; }
  /* Libellé de la valeur vide d'un paramètre, tiré de sa description (« vide = tous » → « Tous »). */
  function emptyLabel(p, fallback) {
    const m = /vide = ([^;(]+)/.exec(p.desc || ''); if (!m) return fallback;
    const t = m[1].trim(); return t.charAt(0).toUpperCase() + t.slice(1);
  }
  /* Date d'arrêté : « Dernière disponible », « Choisir » (date précise ou relative à aujourd'hui) ou « Série »
     (plusieurs arrêtés : début, fin, pas, ou une liste de dates). */
  function asofMode() { return state.arretes ? 'serie' : (state.as_of !== 'latest' || pickMode) ? 'pick' : 'latest'; }
  function syncAsof() {
    const mode = asofMode();
    document.querySelectorAll('#asof-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.asof === mode));
    const box = document.getElementById('asof-field'); box.hidden = mode !== 'pick';
    if (!(box.dataset.v === state.as_of && box.firstChild)) {      // champ déjà à jour : on ne le reconstruit pas sous les doigts
      box.dataset.v = state.as_of; box.replaceChildren();
      box.append(QueryUI.dateField(state.as_of === 'latest' ? '' : state.as_of, v => { state.as_of = v || 'latest'; box.dataset.v = state.as_of; changed(); }, resolvedDates, "Date d'arrêté"));
    }
    syncSerie(mode === 'serie');
  }
  const PAS = [['mois', 'Fins de mois'], ['trimestre', 'Fins de trimestre'], ['semaine', 'Fins de semaine'], ['dates', 'Dates choisies']];
  function syncSerie(on) {
    const box = document.getElementById('asof-serie'); box.hidden = !on;
    const key = JSON.stringify(state.arretes);
    if (!on) { box.dataset.v = ''; box.replaceChildren(); return; }
    if (box.dataset.v === key && box.firstChild) return;
    box.dataset.v = key; box.replaceChildren();
    const a = state.arretes, list = Array.isArray(a.dates) && a.dates.length > 0 || a.pas == null;
    const keep = () => { box.dataset.v = JSON.stringify(state.arretes); changed(); };
    const pas = document.createElement('select'); pas.setAttribute('aria-label', 'Pas de la série');
    for (const [v, lab] of PAS) pas.append(new Option(lab, v));
    pas.value = list ? 'dates' : a.pas;
    pas.addEventListener('change', () => {
      state.arretes = pas.value === 'dates' ? { dates: (serieDates || []).slice() } : { debut: a.debut || 'debut_annee', ...(a.fin ? { fin: a.fin } : {}), pas: pas.value };
      syncAsof(); changed();
    });
    box.append(pas);
    if (list) {
      const inp = document.createElement('input'); inp.type = 'text'; inp.className = 'input serie-dates'; inp.setAttribute('aria-label', 'Dates de la série');
      inp.placeholder = '2026-06-30, 2026-09-30'; inp.value = (a.dates || []).join(', ');
      inp.addEventListener('change', () => { a.dates = inp.value.split(/[,;]/).map(s => s.trim()).filter(Boolean); keep(); });
      box.append(inp);
    } else {
      box.append(el('span', 'asof-label', 'du'), QueryUI.dateField(a.debut || '', v => { a.debut = v; keep(); }, resolvedDates, 'Début de la série'),
                 el('span', 'asof-label', 'au'), QueryUI.dateField(a.fin || '', v => { if (v) a.fin = v; else delete a.fin; keep(); }, resolvedDates, 'Fin de la série'));
      box.lastChild.title = "Vide = aujourd'hui";
    }
    box.append(el('span', 'date-res serie-n')); syncSerieHint();
  }
  /* « = 11 arrêtés » à droite de la série, d'après la validation. */
  function syncSerieHint() {
    const n = document.querySelector('#asof-serie .serie-n'); if (!n) return;
    n.textContent = state.arretes && serieDates && serieDates.length
      ? `= ${QueryUI.plural(serieDates.length, 'arrêté')}${serieDates.length > 1 ? `, du ${QueryUI.dateLongue(serieDates[0])} au ${QueryUI.dateLongue(serieDates[serieDates.length - 1])}` : ''}` : '';
  }
  /* Périmètre de fonds : le bouton dit le périmètre courant, la liste à cocher le modifie. */
  function syncScope() {
    const b = document.getElementById('scope-btn'); if (!b) return;
    b.textContent = QueryScope.label(state.fonds); b.classList.toggle('set', !!state.fonds);
    b.title = state.fonds ? `Périmètre de la requête : ${QueryScope.full(state.fonds)}` : 'Aucun périmètre : le fonds se choisit dans chaque bloc source';
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('query-name').addEventListener('change', e => { state.name = e.target.value || 'Sans nom'; changed(); });
    document.getElementById('scope-btn').addEventListener('click', e => QueryScope.open(e.currentTarget, () => state.fonds, v => { state.fonds = v; render(); }));
    document.querySelectorAll('#asof-seg .seg-btn').forEach(b => b.addEventListener('click', () => {
      const was = asofMode(), to = b.dataset.asof; if (was === to) return;
      // la série ajoute ou retire la colonne « arrete » des sources photo : rendu complet à l'entrée et à la sortie
      if (to === 'serie') { pickMode = false; state.as_of = 'latest'; state.arretes = { debut: 'debut_annee', pas: 'mois' }; render(); return; }
      state.arretes = null;
      if (to === 'latest') { pickMode = false; state.as_of = 'latest'; render(); return; }
      pickMode = true;
      if (was === 'serie') render(); else syncAsof();
      const d = document.querySelector('#asof-field input[type=date]'); d.focus(); try { d.showPicker(); } catch (e) {}
    }));
    document.querySelectorAll('.add-step [data-add]').forEach(b => b.addEventListener('click', () => addStep(b.dataset.add)));
    // Session MANDATES ouverte : la liste des comptes remplace le bouton ; fermée : listes et suggestions lues sont oubliées.
    if (window.GsmSession) GsmSession.surChangement(j => {
      if (!j) {
        distinctMemo.clear(); QueryCatalog.oublierComptes();
        if (QueryResult.last && (QueryResult.last.protection || []).length) { QueryResult.clear(); sessionStorage.removeItem('query.ask'); }
      }
      if (state.steps.length) refreshColumnSelects();
    });
    document.getElementById('btn-json-apply').addEventListener('click', () => toggleJson(true));
    document.getElementById('btn-json-close').addEventListener('click', () => toggleJson(false));
  });

  /* JSON de la requête, modifiable : ouvert depuis le menu de la page ; « Appliquer » recharge l'éditeur, « Fermer » l'abandonne. */
  const jsonOpen = () => !document.getElementById('query-json').hidden;
  function toggleJson(apply = false) {
    const pre = document.getElementById('query-json'), open = !jsonOpen();
    if (!open && apply) { try { load(JSON.parse(pre.textContent)); } catch (e) { toast('JSON invalide : ' + e.message, 'err'); return; } }
    if (open) { setCompact(false); pre.textContent = JSON.stringify(get(), null, 2); }
    pre.hidden = !open; pre.contentEditable = String(open);
    document.getElementById('json-actions').hidden = !open;
    if (open) { QueryUI.enter(pre); pre.scrollIntoView({ behavior: QueryUI.reduced() ? 'auto' : 'smooth', block: 'center' }); pre.focus(); }
  }

  /* Raccourci du catalogue : coche ou décoche une colonne dans le bloc Colonnes final (créé au besoin, retiré s'il se vide).
     Source absente de la requête (ou requête vide) : la colonne choisit la source, comme un clic sur son nom.
     Renvoie { action: 'new' | 'added' | 'removed' | 'unavailable', name }. */
  function pickColumn(sourceId, col) {
    const uses = state.steps.some(s => (s.type === 'source' && s.source === sourceId) || (s.type === 'join' && s.right.steps[0].source === sourceId));
    if (!uses) {
      const label = (QueryCatalog.source(sourceId) || {}).label || sourceId;
      if (window.QuerySaved) { QuerySaved.currentId = null; QuerySaved.draw(); }
      load({ name: label, as_of: 'latest', steps: [{ type: 'source', source: sourceId, params: {} }, { type: 'select', cols: [col], rename: {} }] });
      return { action: 'new', name: col };
    }
    const n = finUtile(), last = state.steps[n - 1], hasSelect = last.type === 'select';
    // Colonnes disponibles avant le bloc Colonnes final (ou en fin de requête) ; inconnues tant que la validation n'a pas répondu.
    const avail = (hasSelect ? colsBefore(n - 1) : colsBefore(n)).map(c => c.name);
    let name = col;
    if (avail.length && !avail.includes(col)) {
      if (avail.includes(col + '_droite')) name = col + '_droite'; else return { action: 'unavailable', name: col };
    }
    if (hasSelect) {
      if (last.cols.includes(name)) {
        last.cols = last.cols.filter(c => c !== name); delete last.rename[name];
        if (!last.cols.length && !Object.keys(last.rename).length) { state.steps.splice(n - 1, 1); structure(); }
        render(); return { action: 'removed', name };
      }
      last.cols = [...last.cols, name]; render(); return { action: 'added', name };
    }
    state.steps.splice(n, 0, { type: 'select', cols: [name], rename: {} }); enterIdx = n; structure(); render();
    return { action: 'added', name };
  }

  function setCompact(on) {
    document.getElementById('pane-editor').classList.toggle('compact', on);
    const sw = document.getElementById('sw-blocks'); if (sw) sw.setAttribute('aria-checked', String(!on));
    try { localStorage.setItem('query.blocs', on ? '0' : '1'); } catch (e) {}
  }
  function focusStep(i) {
    setCompact(false);
    const li = document.querySelectorAll('#steps .step')[i]; if (!li) return;
    li.scrollIntoView({ behavior: 'smooth', block: 'center' });
    QueryUI.pulse(li);
  }

  window.QueryEditor = { state, get, load, addStep, insertStep, removeStep, moveTo, duplicateStep, appendStep, finUtile, pickColumn, render, renderStep, applyStates, markStates, focusStep, setCompact, toggleJson, jsonOpen, LABELS, colsBefore: i => colsBefore(i) };
})();
