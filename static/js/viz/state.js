/* État du graphique en cours : l'objet envoyé à l'API (requêtes, jointures, préparation, graphique), les colonnes
   que le serveur en déduit sans rien exécuter, et les événements que les cartes écoutent.

   viz:columns  colonnes relues (carte Données, listes de la carte Graphique)
   viz:changed  une partie a changé ({ part: 'data' | 'chart' }) ; pour 'data', émis après la relecture des colonnes
   viz:loaded   un autre graphique a remplacé l'état */
(function () {
  const blank = () => ({ name: 'Sans nom', data: { query: null, joins: [], steps: [] }, chart: null });
  const S = { viz: blank(), id: null, meta: { groupe: '', description: '' }, cols: null, queries: [], suggested: false };
  const emit = (name, detail) => document.dispatchEvent(new CustomEvent(name, { detail }));
  const NO_VALUE = ['is_null', 'not_null'];

  const refOk = q => !!(q && (q.id || q.name));
  const joinOk = j => refOk(j.query) && (j.on || []).some(k => k.left && k.right);
  function stepOk(s) {
    if (s.type === 'compute') return !!(String(s.as || '').trim() && String(s.expr || '').trim());
    return (s.where || []).some(c => c.col);
  }

  /* ── Graphique : valeurs par défaut du schéma, copie pour l'API, champs qui manquent ── */
  const DEFAULTS = {
    bar: { x: '', y: [{ col: '', fn: 'sum' }], series: null, bucket: null, stack: 'none', horizontal: false, sort: 'value_desc', top: 20, others: true },
    line: { x: '', y: [{ col: '', fn: 'sum' }], series: null, bucket: null, area: false, base100: false, order: 'x', trend: null },
    pie: { x: '', y: { col: '', fn: 'sum' }, donut: true, top: 8, others: true },
    scatter: { x: '', y: '', series: null, size: null, label: null, log_x: false, log_y: false, trend: null },
    histogram: { x: '', bins: null, series: null, percent: false },
  };
  /* Graphique complété par les valeurs par défaut du service : la carte montre ce qui sera réellement appliqué. */
  function normalizeChart(c) {
    if (!c || !DEFAULTS[c.type]) return null;
    return { type: c.type, ...JSON.parse(JSON.stringify(DEFAULTS[c.type])), ...JSON.parse(JSON.stringify(c)) };
  }
  const colType = name => { const c = S.cols && (S.cols.columns || []).find(x => x.name === name); return c ? c.dtype : null; };
  /* Une mesure est complète avec une colonne, ou sans colonne du tout pour le nombre de lignes (col absent, pas vide). */
  const measureOk = m => !!m && (m.col ? true : (m.fn === 'count' && m.col == null));
  const int = (v, lo, hi) => { const n = parseInt(v, 10); return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : null; };
  function cleanMeasure(m) {
    const o = { fn: m.fn || 'sum' }; if (m.col) o.col = m.col;
    if (m.label && String(m.label).trim()) o.label = String(m.label).trim();
    return o;
  }
  function cleanChart(c) {
    if (!c || !c.type) return null;
    const opt = v => v || null, out = { type: c.type };
    if (c.title) out.title = c.title;
    if (c.type === 'bar' || c.type === 'line') {
      const y = (c.y || []).filter(measureOk).map(cleanMeasure), t = colType(c.x);
      Object.assign(out, { x: c.x || '', y, series: y.length > 1 ? null : opt(c.series), bucket: t && t !== 'date' ? null : opt(c.bucket) });
      if (c.type === 'bar') return Object.assign(out, { stack: c.stack || 'none', horizontal: !!c.horizontal, sort: c.sort || 'value_desc', top: int(c.top, 1, 200), others: c.others !== false });
      const k = c.trend && c.trend.kind;
      return Object.assign(out, { area: !!c.area, base100: !!c.base100, ...(c.order === 'data' ? { order: 'data' } : {}),
        trend: k === 'moving_average' ? { kind: k, window: int(c.trend.window, 2, 250) || 3 } : k === 'linear' ? { kind: k } : null });
    }
    if (c.type === 'pie') return Object.assign(out, { x: c.x || '', y: cleanMeasure(c.y || {}), donut: c.donut !== false, top: int(c.top, 1, 30) || 8, others: c.others !== false });
    if (c.type === 'scatter') return Object.assign(out, { x: c.x || '', y: c.y || '', series: opt(c.series), size: opt(c.size), label: opt(c.label),
      log_x: !!c.log_x, log_y: !!c.log_y, trend: c.trend ? { kind: 'linear' } : null });
    return Object.assign(out, { x: c.x || '', bins: int(c.bins, 2, 100), series: opt(c.series), percent: !!c.percent });
  }
  /* Ce qu'il reste à choisir avant de pouvoir tracer (libellés de la carte Graphique) ; vide = prêt, ou pas de graphique. */
  function missing() {
    const c = S.viz.chart, m = [];
    if (!c || !c.type) return m;
    if (c.type === 'bar' || c.type === 'line') {
      if (!c.x) m.push('abscisse');
      if (!(c.y || []).length || (c.y || []).some(y => !measureOk(y))) m.push('colonne de chaque mesure');
    } else if (c.type === 'pie') {
      if (!c.x) m.push('catégorie');
      if (!measureOk(c.y)) m.push('colonne de la mesure');
    } else if (c.type === 'scatter') {
      if (!c.x) m.push('abscisse');
      if (!c.y) m.push('ordonnée');
    } else if (!c.x) m.push('colonne');
    return m;
  }

  /* Copie prête pour l'API. Une jointure sans requête ou sans clé complète et un bloc de préparation incomplet
     n'y figurent pas (la carte Données le dit sur le bloc) ; joinIdx et stepIdx donnent, pour chaque bloc de la
     page, son rang dans la copie (-1 s'il n'y est pas). */
  function clean() {
    const v = JSON.parse(JSON.stringify(S.viz)), d = v.data || {};
    const joins = [], steps = [], joinIdx = [], stepIdx = [];
    for (const j of d.joins || []) {
      if (!joinOk(j)) { joinIdx.push(-1); continue; }
      joinIdx.push(joins.length);
      joins.push({ query: j.query, on: j.on.filter(k => k.left && k.right), how: j.how || 'inner' });
    }
    for (const s of d.steps || []) {
      if (!stepOk(s)) { stepIdx.push(-1); continue; }
      stepIdx.push(steps.length);
      if (s.type === 'compute') steps.push({ type: 'compute', as: String(s.as).trim(), expr: String(s.expr).trim() });
      else steps.push({ type: 'filter', where: s.where.filter(c => c.col).map(c => NO_VALUE.includes(c.op) ? { col: c.col, op: c.op } : { col: c.col, op: c.op, value: c.value }) });
    }
    v.name = String(v.name || '').trim() || 'Sans nom';
    v.data = { query: d.query || null, joins, steps };
    v.chart = cleanChart(S.viz.chart);
    return { viz: v, joinIdx, stepIdx };
  }
  const get = () => clean().viz;

  /* Colonnes d'une requête sauvegardée seule (pour proposer les clés d'une jointure pas encore complète). */
  const memo = new Map();
  function queryColumns(id) {
    if (!id) return Promise.resolve([]);
    if (!memo.has(id)) memo.set(id, QueryApi.post('/api/viz/columns', { query: { id }, joins: [], steps: [] })
      .then(r => r.base || []).catch(() => { memo.delete(id); return []; }));
    return memo.get(id);
  }

  /* Colonnes disponibles à gauche de la jointure k, à droite, et avant le bloc de préparation i (rangs de la page). */
  function afterJoins() { const c = S.cols; return !c ? [] : (c.before_steps && c.before_steps.length ? c.before_steps[0] : c.columns) || []; }
  function leftCols(k) {
    const c = S.cols; if (!c) return [];
    for (let j = k; j < S.joinIdx.length; j++) if (S.joinIdx[j] >= 0 && c.joins[S.joinIdx[j]]) return c.joins[S.joinIdx[j]].left;
    return afterJoins();
  }
  function rightCols(k) {
    const c = S.cols, i = S.joinIdx[k];
    return c && i >= 0 && c.joins[i] ? c.joins[i].right : null;      // null : jointure absente de la copie, voir queryColumns
  }
  function stepCols(i) {
    const c = S.cols; if (!c) return [];
    for (let j = i; j < S.stepIdx.length; j++) if (S.stepIdx[j] >= 0 && c.before_steps[S.stepIdx[j]]) return c.before_steps[S.stepIdx[j]];
    return c.columns || [];
  }

  let seq = 0, timer = null;
  /* Relit les colonnes (rien n'est exécuté). Seule la dernière demande compte ; une erreur de réseau s'affiche avec
     les erreurs de la carte Données, les colonnes déjà connues restent proposées. */
  async function refreshColumns() {
    const mine = ++seq, c = clean();
    S.joinIdx = c.joinIdx; S.stepIdx = c.stepIdx;
    if (!refOk(c.viz.data.query)) { S.cols = null; emit('viz:columns'); return; }
    try {
      const r = await QueryApi.post('/api/viz/columns', c.viz.data);
      if (mine !== seq) return;
      S.cols = r;
    } catch (e) {
      if (mine !== seq) return;
      S.cols = { ...(S.cols || { columns: [], base: [], joins: [], before_steps: [] }), ok: false, errors: ['Colonnes non relues : ' + e.message] };
    }
    emit('viz:columns');
  }

  function changed(part) {
    if (part !== 'data') { emit('viz:changed', { part }); return; }
    const c = clean(); S.joinIdx = c.joinIdx; S.stepIdx = c.stepIdx;
    clearTimeout(timer);
    timer = setTimeout(async () => { await refreshColumns(); emit('viz:changed', { part }); }, 300);
  }

  async function load(viz, meta) {
    clearTimeout(timer);
    const v = JSON.parse(JSON.stringify(viz || blank())), d = v.data || {};
    S.viz = { name: v.name || 'Sans nom', chart: normalizeChart(v.chart),
      data: { query: d.query || null, steps: d.steps || [],
              joins: (d.joins || []).map(j => ({ query: j.query || null, on: j.on && j.on.length ? j.on : [{ left: '', right: '' }], how: j.how || 'inner' })) } };
    S.id = null; S.meta = { groupe: (meta && meta.groupe) || '', description: (meta && meta.description) || '' }; S.suggested = false;
    await refreshColumns();
    emit('viz:loaded');
  }
  const reset = () => load(blank(), {});

  S.joinIdx = []; S.stepIdx = [];
  window.VizState = Object.assign(S, { get, clean, load, reset, changed, refreshColumns, queryColumns, leftCols, rightCols, stepCols, joinOk, stepOk, normalizeChart, missing, colType, DEFAULTS });
})();
