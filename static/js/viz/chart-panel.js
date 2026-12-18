/* Carte Graphique de la page Graphiques : le type (cinq choix) et, selon le type, les colonnes et les options.
   La carte ne fait que remplir VizState.viz.chart ; le serveur agrège et met en forme. Chaque modification passe
   par VizState.changed('chart'). */
(function () {
  const S = VizState, F = VizForm;
  const TYPES = [{ value: 'bar', label: 'Barres' }, { value: 'line', label: 'Courbe' }, { value: 'pie', label: 'Circulaire' },
                 { value: 'scatter', label: 'Nuage de points' }, { value: 'histogram', label: 'Histogramme' }];
  /* Agrégats d'une mesure ; « rows » = nombre de lignes, sans colonne. */
  const FNS = [['rows', 'Nombre de lignes'], ['sum', 'Somme'], ['mean', 'Moyenne'], ['median', 'Médiane'], ['min', 'Minimum'], ['max', 'Maximum'],
               ['count', 'Nombre'], ['nunique', 'Nombre distinct'], ['first', 'Premier'], ['last', 'Dernier']];
  const NUMERIC_FNS = ['sum', 'mean', 'median', 'min', 'max'];
  const BUCKETS = [['', 'Aucun'], ['day', 'Jour'], ['week', 'Semaine'], ['month', 'Mois'], ['quarter', 'Trimestre'], ['year', 'Année']];
  const SORTS = [['value_desc', 'Valeur décroissante'], ['value_asc', 'Valeur croissante'], ['x', 'Ordre de l’abscisse']];
  const ORDERS = [['x', 'Alphabétique'], ['data', 'Ordre de la requête']];
  const TRENDS = [['', 'Aucune'], ['linear', 'Droite de tendance'], ['moving_average', 'Moyenne mobile']];
  const STACKS = [{ value: 'none', label: 'Côte à côte' }, { value: 'stacked', label: 'Empilées' }, { value: 'percent', label: '100 %' }];
  const ORIENT = [{ value: 'v', label: 'Verticales' }, { value: 'h', label: 'Horizontales' }];
  let dirty = false;

  const byId = id => document.getElementById(id);
  const card = () => byId('viz-chart');
  const isNum = name => F.NUM.includes(S.colType(name));

  /* Une modification : le graphique n'est plus celui que le service a proposé ; `rerender` quand la forme de la carte change. */
  function commit(rerender, key) { S.suggested = false; if (rerender) render(key); else hint(); S.changed('chart'); }

  /* ── Briques ── */
  function field(label, control, wide) { const f = F.labelled(label, control); if (wide) f.classList.add('wide'); return f; }
  function choice(options, value, label, key, onChange) {
    const s = document.createElement('select'); s.setAttribute('aria-label', label);
    for (const [v, text] of options) s.append(new Option(text, v));
    s.value = value; s.addEventListener('change', () => onChange(s.value));
    return F.keyed(s, key);
  }
  function number(value, label, key, onChange, { min, max, placeholder, note }) {
    const i = document.createElement('input'); i.type = 'number'; i.className = 'input viz-num'; i.min = min; i.max = max; i.step = 1;
    i.value = value ?? ''; i.setAttribute('aria-label', label); if (placeholder) i.placeholder = placeholder;
    i.addEventListener('change', () => onChange(i.value === '' ? null : i.value));
    const row = el('div', 'row'); row.append(F.keyed(i, key)); if (note) row.append(el('span', 'hint', note));
    return row;
  }
  function toggle(text, on, key, onChange, title) {
    const b = el('button', 'switch'); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(!!on));
    b.append(el('span', 'trk'), text); if (title) b.title = title;
    b.addEventListener('click', () => { const now = b.getAttribute('aria-checked') !== 'true'; b.setAttribute('aria-checked', String(now)); onChange(now); });
    return F.keyed(b, key);
  }
  function options(...toggles) { const r = el('div', 'row viz-options'); r.append(...toggles); return r; }
  const outLabel = m => m.col == null ? 'nombre de lignes' : m.col ? `${(FNS.find(f => f[0] === m.fn) || ['', m.fn])[1].toLowerCase()} de ${m.col}` : 'poids (%)';

  /* Une mesure : agrégat, colonne (numérique pour somme, moyenne, médiane, minimum, maximum), libellé facultatif. */
  function measureRow(m, key, cols, onRemove) {
    const row = el('div', 'row viz-measure');
    row.append(choice(FNS, m.col == null && m.fn === 'count' ? 'rows' : m.fn, 'Agrégat de la mesure', key + '-fn', v => {
      if (v === 'rows') { m.fn = 'count'; m.col = null; }
      else { m.fn = v; if (m.col == null || (NUMERIC_FNS.includes(v) && m.col && S.colType(m.col) && !isNum(m.col))) m.col = ''; }
      commit(true, key + '-fn');
    }));
    if (m.col != null) row.append(F.colSelect(m.col, cols, 'Colonne de la mesure', key + '-col', v => { m.col = v; commit(true, key + '-col'); }, { numeric: NUMERIC_FNS.includes(m.fn) }));
    const lab = F.textInput(m.label, 'Libellé de la mesure', key + '-label', v => { m.label = v; commit(); });
    lab.placeholder = outLabel(m); lab.title = 'Libellé dans la légende et les tableaux ; vide = libellé par défaut';
    row.append(lab);
    if (onRemove) row.append(F.iconBtn('✕', 'Retirer la mesure', onRemove, key + '-del', 'danger'));
    return row;
  }
  function measures(c, cols) {
    const box = el('div', 'viz-stack');
    c.y.forEach((m, k) => box.append(measureRow(m, 'y' + k, cols, c.y.length > 1 ? () => { c.y.splice(k, 1); commit(true, 'add-measure'); } : null)));
    const add = F.addBtn('Ajouter une mesure', () => { c.y.push({ col: '', fn: 'sum' }); c.series = null; commit(true, `y${c.y.length - 1}-col`); }, 'add-measure');
    add.disabled = c.y.length >= 8; if (add.disabled) add.title = 'Huit mesures au plus';
    box.append(add);
    return box;
  }
  function seriesField(c, cols, locked) {
    const s = F.colSelect(c.series, cols, 'Couleur (série)', 'series', v => { c.series = v || null; commit(); }, { none: 'Aucune' });
    if (locked) { s.disabled = true; s.title = 'Une colonne de couleur se combine avec une seule mesure'; }
    return field('Couleur (série)', s);
  }

  /* ── Champs par type ── */
  function xAndBucket(box, c, cols) {
    box.append(field('Abscisse', F.colSelect(c.x, cols, 'Abscisse', 'x', v => { c.x = v; if (S.colType(v) !== 'date') c.bucket = null; commit(true, 'x'); })));
    if (S.colType(c.x) === 'date') box.append(field('Regrouper les dates par', choice(BUCKETS, c.bucket || '', 'Regrouper les dates par', 'bucket', v => { c.bucket = v || null; commit(); })));
  }
  const BUILD = {
    bar(box, c, cols) {
      const dates = S.colType(c.x) === 'date';
      xAndBucket(box, c, cols);
      box.append(field('Mesures', measures(c, cols), true), seriesField(c, cols, c.y.length > 1),
        field('Empilement', F.keyed(QueryUI.seg(STACKS, c.stack, v => { c.stack = v; commit(); }), 'stack')),
        field('Orientation', F.keyed(QueryUI.seg(ORIENT, c.horizontal ? 'h' : 'v', v => { c.horizontal = v === 'h'; commit(); }), 'orient')));
      if (dates) return;                 // une abscisse de dates reste dans l'ordre des dates, sans top N
      box.append(field('Tri', choice(SORTS, c.sort, 'Tri', 'sort', v => { c.sort = v; commit(); })),
        field('Premières catégories', number(c.top, 'Premières catégories', 'top', v => { c.top = v; commit(true, 'top'); }, { min: 1, max: 200, placeholder: '20', note: 'vide = toutes (200 au plus)' })));
      if (c.top != null) box.append(field('Reste', options(toggle('Regrouper dans « Autres »', c.others, 'others', v => { c.others = v; commit(); },
        'Les catégories au-delà des premières sont regroupées dans « Autres », recalculé sur les lignes ; sinon elles sortent du graphique'))));
    },
    line(box, c, cols) {
      xAndBucket(box, c, cols);
      const xt = S.colType(c.x);           // dates et nombres gardent leur ordre ; seul un texte a le choix
      if (xt && xt !== 'date' && !F.NUM.includes(xt)) box.append(field('Ordre de l’abscisse', choice(ORDERS, c.order || 'x', 'Ordre de l’abscisse', 'order', v => { c.order = v; commit(); })));
      const kind = (c.trend && c.trend.kind) || '';
      box.append(field('Mesures', measures(c, cols), true), seriesField(c, cols, c.y.length > 1),
        field('Tendance', choice(TRENDS, kind, 'Tendance', 'trend', v => { c.trend = v ? { kind: v, window: (c.trend && c.trend.window) || 3 } : null; commit(true, 'trend'); })));
      if (kind === 'moving_average') box.append(field('Points de la moyenne mobile', number(c.trend.window, 'Points de la moyenne mobile', 'window',
        v => { c.trend.window = v; commit(); }, { min: 2, max: 250, placeholder: '3' })));
      box.append(field('Options', options(toggle('Aire', c.area, 'area', v => { c.area = v; commit(); }),
        toggle('Base 100', c.base100, 'base100', v => { c.base100 = v; commit(); }, 'Chaque série est ramenée à 100 à sa première valeur'))));
    },
    pie(box, c, cols) {
      box.append(field('Catégorie', F.colSelect(c.x, cols, 'Catégorie', 'x', v => { c.x = v; commit(); })),
        field('Mesure', measureRow(c.y, 'y0', cols, null), true),
        field('Premières catégories', number(c.top, 'Premières catégories', 'top', v => { c.top = v; commit(); }, { min: 1, max: 30, placeholder: '8', note: 'vide = 8' })),
        field('Options', options(toggle('Anneau', c.donut, 'donut', v => { c.donut = v; commit(); }),
          toggle('Regrouper le reste dans « Autres »', c.others, 'others', v => { c.others = v; commit(); }))));
    },
    scatter(box, c, cols) {
      box.append(field('Abscisse', F.colSelect(c.x, cols, 'Abscisse', 'x', v => { c.x = v; commit(); }, { numeric: true })),
        field('Ordonnée', F.colSelect(c.y, cols, 'Ordonnée', 'y', v => { c.y = v; commit(); }, { numeric: true })),
        seriesField(c, cols, false),
        field('Taille', F.colSelect(c.size, cols, 'Taille', 'size', v => { c.size = v || null; commit(); }, { numeric: true, none: 'Aucune' })),
        field('Étiquette', F.colSelect(c.label, cols, 'Étiquette', 'label', v => { c.label = v || null; commit(); }, { none: 'Aucune' })),
        field('Droite de tendance', options(toggle('Tracer la droite', !!c.trend, 'trend', v => { c.trend = v ? { kind: 'linear' } : null; commit(); },
          'Droite des moindres carrés sur tous les points ; la pente, R² et le nombre de points s’affichent sous le graphique'))),
        field('Échelle logarithmique', options(toggle('En abscisse', c.log_x, 'log_x', v => { c.log_x = v; commit(); }),
          toggle('En ordonnée', c.log_y, 'log_y', v => { c.log_y = v; commit(); })), true));
    },
    histogram(box, c, cols) {
      box.append(field('Colonne', F.colSelect(c.x, cols, 'Colonne', 'x', v => { c.x = v; commit(); }, { numeric: true })),
        field('Nombre de classes', number(c.bins, 'Nombre de classes', 'bins', v => { c.bins = v; commit(); }, { min: 2, max: 100, placeholder: 'auto', note: 'vide = automatique' })),
        seriesField(c, cols, false),
        field('Options', options(toggle('En % des lignes', c.percent, 'percent', v => { c.percent = v; commit(); }))));
    },
  };

  /* Changer de type garde l'abscisse, la couleur et la première mesure quand le nouveau type les accepte. */
  function setType(type) {
    const old = S.viz.chart || {}, c = { type, ...JSON.parse(JSON.stringify(S.DEFAULTS[type])) };
    const m0 = old.type === 'pie' ? old.y : Array.isArray(old.y) ? old.y[0] : old.type === 'scatter' && old.y ? { col: old.y, fn: 'sum' } : null;
    const numericX = type === 'scatter' || type === 'histogram';
    if (old.title) c.title = old.title;
    if (old.x && (!numericX || isNum(old.x))) c.x = old.x;
    if ('series' in c && old.series) c.series = old.series;
    if ('bucket' in c && old.bucket) c.bucket = old.bucket;
    const m = m0 && (m0.col || m0.col == null) ? { ...m0 } : { fn: 'count', col: null };      // à défaut : le nombre de lignes
    if (type === 'bar' || type === 'line') c.y = [m];
    else if (type === 'pie') c.y = m;
    else if (type === 'scatter' && m.col && isNum(m.col) && m.col !== c.x) c.y = m.col;
    S.viz.chart = c;
    commit(true, 'type-' + TYPES.findIndex(t => t.value === type));
  }

  function hint() {
    const h = byId('viz-encodings').querySelector('.viz-hint'); if (!h) return;
    const miss = S.missing();
    h.textContent = miss.length ? `À choisir avant de tracer : ${miss.join(', ')}.` : ''; h.hidden = !miss.length;
  }

  function render(focusKey) {
    const active = document.activeElement, inside = active && card().contains(active);
    const key = focusKey || (inside && active.dataset.focus) || null;
    dirty = false;
    const c = S.viz.chart, cols = (S.cols && S.cols.columns) || [], box = byId('viz-encodings');
    const seg = F.keyed(QueryUI.seg(TYPES, c ? c.type : null, setType, false), 'type');
    seg.querySelectorAll('.seg-btn').forEach((b, k) => { b.classList.add('with-ico'); b.prepend(QueryUI.chartIcon(TYPES[k].value)); });
    byId('viz-type').replaceChildren(seg);
    box.replaceChildren();
    if (!c) {
      const t = S.viz.data.query ? 'Choisissez un type, ou tracez : un premier graphique sera proposé d’après les données.'
        : 'Choisissez d’abord la requête de départ dans Données.';
      const e = el('div', 'hint wide', t); box.append(e);
    } else {
      BUILD[c.type](box, c, cols);
      box.append(el('div', 'hint viz-hint wide')); hint();
    }
    if (key) { const n = card().querySelector(`[data-focus="${key}"]`); if (n && !n.disabled) n.focus({ preventScroll: true }); }
  }
  const typing = () => { const a = document.activeElement; return !!a && card().contains(a) && a.tagName === 'INPUT'; };
  function soft() { if (typing()) dirty = true; else render(); }

  document.addEventListener('DOMContentLoaded', () => {
    card().addEventListener('focusout', () => setTimeout(() => { if (dirty && !typing()) render(); }, 0));
    document.addEventListener('viz:columns', soft);
    document.addEventListener('viz:loaded', () => render());
  });

  window.VizChartPanel = { render, TYPES };
})();
