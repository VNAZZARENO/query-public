/* Du résultat d'un job Visualize (job.chart) à un graphique Chart.js. Aucun calcul ici : agrégats, classes, parts et
   tendances viennent du serveur (query/viz/shape.py). Ce fichier ne choisit que la forme, les couleurs et les formats. */
(function () {
  /* Palette de catégories : huit teintes dans un ordre fixe, vérifié pour les daltoniens sur les deux fonds de carte
     (clair #ffffff, sombre #1a1622). De la 9e à la 12e série, la teinte revient avec un second signe : tirets, hachures,
     marqueur creux. « Autres » et « (vide) » sont toujours gris. */
  const SLOTS = {
    light: ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948'],
    dark: ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#008300', '#9085e9', '#e66767'],
  };
  const NEUTRAL = { light: '#9a96a3', dark: '#6f6a7c' };
  const GREY_NAMES = new Set(['Autres', '(vide)']);
  const SHAPES = ['circle', 'triangle', 'rect', 'rectRot', 'crossRot', 'star'];
  const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
  const nf = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 });
  const nfAxis = new Intl.NumberFormat('fr-FR', { notation: 'compact', maximumFractionDigits: 1 });
  const num = v => v == null ? '—' : nf.format(v);
  const nfLog = new Intl.NumberFormat('fr-FR', { notation: 'compact', maximumSignificantDigits: 2 });   // 0,01 et non 0 sur un axe logarithmique

  const mode = () => document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const alpha = (hex, a) => hex + Math.round(a * 255).toString(16).padStart(2, '0');

  /* Date d'abscisse lisible selon le regroupement : « oct. 2026 », « T4 2026 », « 2026 », sinon « 09/11/2026 ». */
  function dateLabel(iso, bucket) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); if (!m) return String(iso);
    if (bucket === 'year') return m[1];
    if (bucket === 'quarter') return `T${Math.floor((+m[2] - 1) / 3) + 1} ${m[1]}`;
    if (bucket === 'month') return `${MOIS[+m[2] - 1]} ${m[1]}`;
    return `${m[3]}/${m[2]}/${m[1]}`;
  }
  const ms = iso => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
  const isoOf = t => new Date(t).toISOString().slice(0, 10);
  /* Graduations d'un axe de dates (valeurs en ms) : les points eux-mêmes s'il y en a peu, sinon des débuts de mois
     (un mois sur k pour en garder neuf au plus) ou d'année. Rend aussi le format des libellés. */
  function dateTicks(xs, bucket) {
    const DAY = 86400000, span = (xs[xs.length - 1] - xs[0]) / DAY;
    const gaps = xs.slice(1).map((v, i) => (v - xs[i]) / DAY), monthly = gaps.length > 0 && Math.min(...gaps) >= 25;
    if (xs.length <= 14) return { values: xs, fmt: bucket || (monthly ? 'month' : null) };
    const values = [], d0 = new Date(xs[0]), end = xs[xs.length - 1];
    if (span > 1100) {
      const step = Math.ceil(span / 365 / 9);
      for (let y = d0.getUTCFullYear() + 1; Date.UTC(y, 0, 1) <= end; y += step) values.push(Date.UTC(y, 0, 1));
      return { values, fmt: 'year' };
    }
    const step = Math.max(1, Math.ceil(span / 30.4 / 9));
    for (let y = d0.getUTCFullYear(), m = d0.getUTCMonth() + 1; Date.UTC(y, m, 1) <= end; m += step) values.push(Date.UTC(y, m, 1));
    return { values, fmt: 'month' };
  }

  /* Couleur d'une série : la teinte suit le nom, pas le rang. `entities` = noms classés une fois pour toutes
     (liste des fonds quand la série est « fonds », sinon noms du graphique par ordre alphabétique). */
  function styleOf(name, entities) {
    const m = mode();
    if (GREY_NAMES.has(name)) return { color: NEUTRAL[m], second: false, k: 0 };
    const k = Math.max(0, entities.indexOf(name));
    return { color: SLOTS[m][k % 8], second: k >= 8, k };
  }
  function hatch(color) {
    const c = document.createElement('canvas'); c.width = c.height = 8;
    const g = c.getContext('2d'); g.fillStyle = alpha(color, 0.35); g.fillRect(0, 0, 8, 8);
    g.strokeStyle = color; g.lineWidth = 2; g.beginPath(); g.moveTo(-2, 10); g.lineTo(10, -2); g.stroke();
    return g.createPattern(c, 'repeat');
  }
  function entitiesOf(payload, opts) {
    const names = payload.series.filter(s => s.role === 'measure').map(s => s.name).filter(n => !GREY_NAMES.has(n));
    if (opts.entities && names.every(n => opts.entities.includes(n))) return opts.entities;
    return [...names].sort((a, b) => a.localeCompare(b, 'fr'));
  }

  function base(payload, opts) {
    const ink = css('--encre-2') || '#45404f', soft = css('--encre-3') || '#837e8c', rule = css('--filet') || 'rgba(0,0,0,.09)';
    const measures = payload.series.filter(s => s.role === 'measure').length;
    Chart.defaults.font.family = css('--sans') || 'sans-serif'; Chart.defaults.font.size = 12; Chart.defaults.color = ink;
    const grid = { color: rule, drawTicks: false }, border = { display: false };
    return {
      ink, soft, grid, border,
      options: {
        responsive: true, maintainAspectRatio: false, animation: reduced() || opts.still ? false : { duration: 250 },
        layout: { padding: { top: 4, right: 12 } },
        plugins: {
          legend: { display: measures > 1, position: 'bottom', labels: { usePointStyle: true, boxWidth: 8, boxHeight: 8, padding: 14, color: ink,
            filter: (item, data) => !data.datasets[item.datasetIndex]._trend } },
          tooltip: { backgroundColor: css('--encre') || '#17131f', titleColor: css('--carte') || '#fff', bodyColor: css('--carte') || '#fff',
            padding: 10, cornerRadius: 6, boxPadding: 4, usePointStyle: true },
        },
      },
    };
  }
  const yAxis = (b, extra = {}) => ({ grid: b.grid, border: b.border, ticks: { color: b.soft, padding: 8, callback: v => nfAxis.format(v) }, ...extra });
  const xAxis = (b, extra = {}) => ({ grid: { display: false }, border: { color: b.grid.color }, ticks: { color: b.soft, maxRotation: 0, autoSkipPadding: 16 }, ...extra });

  function bar(payload, opts) {
    const b = base(payload, opts), ent = entitiesOf(payload, opts), isDate = payload.x.kind === 'date';
    const stacked = payload.stack !== 'none', pct = payload.stack === 'percent', surface = css('--carte') || '#fff';
    const labels = payload.categories.map(c => isDate ? dateLabel(c, payload.x.bucket) : String(c));
    const datasets = payload.series.map(s => {
      const st = styleOf(s.name, ent);
      return { label: s.name, data: s.values, _raw: s.raw, backgroundColor: st.second ? hatch(st.color) : st.color, borderColor: surface,
        borderWidth: stacked ? 1 : 0, borderRadius: stacked ? 2 : 4, maxBarThickness: 36, categoryPercentage: 0.78, barPercentage: 0.9 };
    });
    const value = yAxis(b, { stacked, beginAtZero: true, ...(pct ? { max: 100, ticks: { color: b.soft, padding: 8, callback: v => v + ' %' } } : {}) });
    const cat = xAxis(b, { stacked, ticks: { color: b.soft, maxRotation: payload.horizontal || isDate ? 0 : 40, autoSkip: isDate, autoSkipPadding: 12 } });
    b.options.indexAxis = payload.horizontal ? 'y' : 'x';
    b.options.scales = payload.horizontal ? { x: value, y: { ...cat, grid: { display: false } } } : { x: cat, y: value };
    b.options.interaction = { mode: 'index', intersect: false, axis: payload.horizontal ? 'y' : 'x' };
    b.options.plugins.tooltip.callbacks = { label: c => {
      const raw = c.dataset._raw ? ` (${num(c.dataset._raw[c.dataIndex])})` : '';
      return ` ${c.dataset.label} : ${num(c.raw)}${pct ? ' %' : ''}${raw}`; } };
    return { type: 'bar', data: { labels, datasets }, options: b.options };
  }

  function line(payload, opts) {
    const b = base(payload, opts), ent = entitiesOf(payload, opts), isDate = payload.x.kind === 'date';
    const dense = payload.categories.length > 40;
    const xs = payload.categories.map(c => isDate ? ms(c) : c);
    const colorOf = {}; payload.series.forEach(s => { if (s.role === 'measure') colorOf[s.name] = styleOf(s.name, ent); });
    const datasets = payload.series.map(s => {
      const trend = s.role === 'trend', st = trend ? colorOf[s.of] : colorOf[s.name];
      const data = isDate || payload.x.kind === 'number' ? s.values.map((v, i) => ({ x: xs[i], y: v })) : s.values;
      return { label: s.name, data, _trend: trend, _raw: s.raw, borderColor: st.color, backgroundColor: payload.area && !trend ? alpha(st.color, 0.14) : st.color,
        fill: payload.area && !trend ? 'origin' : false, borderWidth: trend ? 1.5 : 2, borderDash: trend ? [6, 4] : st.second ? [2, 3] : [],
        pointRadius: trend || dense ? 0 : 3, pointHoverRadius: trend ? 0 : 5, pointStyle: st.second ? 'rectRot' : 'circle', tension: 0, spanGaps: false };
    });
    const dt = isDate ? dateTicks(xs, payload.x.bucket) : null;
    const x = isDate
      ? xAxis(b, { type: 'linear', min: xs[0], max: xs[xs.length - 1], afterBuildTicks: axis => { axis.ticks = dt.values.map(value => ({ value })); },
          ticks: { color: b.soft, maxRotation: 0, autoSkip: true, autoSkipPadding: 18, callback: v => dateLabel(isoOf(v), dt.fmt) } })
      : xAxis(b, payload.x.kind === 'number' ? { type: 'linear' } : {});
    b.options.scales = { x, y: yAxis(b, payload.base100 ? { grid: { ...b.grid, color: c => c.tick.value === 100 ? b.soft : b.grid.color } } : {}) };
    b.options.interaction = { mode: isDate || payload.x.kind === 'number' ? 'x' : 'index', intersect: false, axis: 'x' };
    b.options.plugins.tooltip.callbacks = {
      title: items => isDate ? dateLabel(isoOf(items[0].parsed.x), payload.x.bucket) : String(items[0].label),
      label: c => ` ${c.dataset.label} : ${num(c.parsed.y)}${c.dataset._raw ? ` (${num(c.dataset._raw[c.dataIndex])})` : ''}` };
    b.options.plugins.tooltip.filter = c => !c.dataset._trend;
    const type = 'line';
    return { type, data: isDate || payload.x.kind === 'number' ? { datasets } : { labels: payload.categories.map(String), datasets }, options: b.options };
  }

  function pie(payload, opts) {
    const b = base(payload, opts), s = payload.series[0], ent = [...payload.categories].filter(c => !GREY_NAMES.has(c));
    const colors = payload.categories.map(c => { const st = styleOf(c, ent); return st.second ? hatch(st.color) : st.color; });
    b.options.cutout = payload.donut ? '62%' : 0;
    b.options.plugins.legend = { display: true, position: 'right', labels: { usePointStyle: true, boxWidth: 8, padding: 12, color: b.ink,
      generateLabels: chart => chart.data.labels.map((l, i) => ({ text: `${l} · ${nf.format(Math.round(s.shares[i] * 10) / 10)} %`, fillStyle: colors[i], strokeStyle: colors[i], fontColor: b.ink, pointStyle: 'circle', index: i })) } };
    b.options.plugins.tooltip.callbacks = { label: c => ` ${c.label} : ${num(c.raw)} (${num(Math.round(s.shares[c.dataIndex] * 10) / 10)} %)` };
    return { type: 'doughnut', data: { labels: payload.categories, datasets: [{ data: s.values, backgroundColor: colors, borderColor: css('--carte') || '#fff', borderWidth: 2 }] }, options: b.options };
  }

  function scatter(payload, opts) {
    const b = base(payload, opts), ent = entitiesOf(payload, opts), surface = css('--carte') || '#fff';
    const sizes = payload.series.flatMap(s => s.role === 'measure' ? s.points.map(p => p[2]).filter(v => v != null && v > 0) : []);
    const top = sizes.length ? Math.max(...sizes) : 0;
    const radius = v => top && v > 0 ? 4 + 14 * Math.sqrt(v / top) : 4.5;
    const measures = payload.series.filter(s => s.role === 'measure');
    const datasets = payload.series.map(s => {
      if (s.role === 'trend') return { type: 'line', label: s.name, _trend: true, data: s.points.map(p => ({ x: p[0], y: p[1] })), borderColor: b.ink,
        borderWidth: 1.5, borderDash: [6, 4], pointRadius: 0, pointHoverRadius: 0, fill: false, order: 0 };
      const st = styleOf(s.name, ent);
      return { label: s.name, data: s.points.map(p => ({ x: p[0], y: p[1], r: radius(p[2]), _size: p[2], _label: p[3] })), order: 1,
        backgroundColor: alpha(st.color, st.second ? 0.15 : 0.72), borderColor: measures.length > 1 || st.second ? st.color : surface, borderWidth: 1,
        pointStyle: measures.length > 3 ? SHAPES[st.k % SHAPES.length] : 'circle', hoverRadius: 2 };
    });
    const axis = (col, log) => ({ grid: b.grid, border: b.border, type: log ? 'logarithmic' : 'linear', title: { display: true, text: col + (log ? ' (échelle logarithmique)' : ''), color: b.soft },
      ticks: { color: b.soft, padding: 8, maxTicksLimit: 9, callback: v => (log ? nfLog : nfAxis).format(v) } });
    b.options.scales = { x: axis(payload.x.col, payload.log_x), y: axis(payload.y.col, payload.log_y) };
    b.options.interaction = { mode: 'nearest', intersect: true };
    b.options.plugins.tooltip.filter = c => !c.dataset._trend;
    b.options.plugins.tooltip.callbacks = {
      title: items => items[0].raw._label != null ? String(items[0].raw._label).trim() : items[0].dataset.label,
      label: c => [` ${payload.x.col} : ${num(c.raw.x)}`, ` ${payload.y.col} : ${num(c.raw.y)}`]
        .concat(payload.size ? [` ${payload.size} : ${num(c.raw._size)}`] : []).concat(measures.length > 1 ? [` ${c.dataset.label}`] : []) };
    return { type: 'bubble', data: { datasets }, options: b.options };
  }

  function histogram(payload, opts) {
    const b = base(payload, opts), ent = entitiesOf(payload, opts), e = payload.edges, many = payload.series.length > 1;
    const span = e[e.length - 1] - e[0], digits = span >= 100 ? 0 : span >= 10 ? 1 : 2;
    const f = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: digits });
    const labels = e.slice(0, -1).map((lo, i) => `${f.format(lo)} à ${f.format(e[i + 1])}`);
    /* Une série : des barres jointives. Plusieurs : des contours en escalier, qui restent lisibles superposés. */
    const datasets = payload.series.map(s => {
      const st = styleOf(s.name, ent);
      return many
        ? { label: s.name, data: s.values, _raw: s.raw, borderColor: st.color, backgroundColor: st.color, borderWidth: 2, stepped: 'middle', pointRadius: 0,
            pointHoverRadius: 4, borderDash: st.second ? [2, 3] : [], fill: false }
        : { label: s.name, data: s.values, _raw: s.raw, backgroundColor: alpha(st.color, 0.85), categoryPercentage: 1, barPercentage: 0.96, borderRadius: 2 };
    });
    b.options.scales = { x: xAxis(b, { title: { display: true, text: payload.x.col, color: b.soft }, ticks: { color: b.soft, maxRotation: 0, autoSkipPadding: 14, callback: function (v) { return f.format(e[v]); } } }),
      y: yAxis(b, { beginAtZero: true, title: { display: true, text: payload.percent ? '% des lignes' : 'nombre de lignes', color: b.soft } }) };
    b.options.interaction = { mode: 'index', intersect: false };
    b.options.plugins.tooltip.callbacks = { title: items => `${payload.x.col} : ${labels[items[0].dataIndex]}`,
      label: c => ` ${c.dataset.label} : ${num(c.raw)}${payload.percent ? ` % (${num(c.dataset._raw[c.dataIndex])})` : ''}` };
    return { type: many ? 'line' : 'bar', data: { labels, datasets }, options: b.options };
  }

  const BUILD = { bar, line, pie, scatter, histogram };
  /* Nuage de 15 points au plus avec une colonne d'étiquette : le nom s'écrit à côté du point. */
  const pointLabels = { id: 'pointLabels', afterDatasetsDraw(chart) {
    const sets = chart.data.datasets.filter(d => !d._trend);
    if (chart.config.type !== 'bubble' || sets.reduce((n, d) => n + d.data.length, 0) > 15) return;
    const g = chart.ctx; g.save(); g.font = `11px ${css('--sans') || 'sans-serif'}`; g.fillStyle = css('--encre-2') || '#45404f'; g.textBaseline = 'middle';
    chart.data.datasets.forEach((d, i) => { if (d._trend) return; chart.getDatasetMeta(i).data.forEach((pt, k) => {
      const lab = d.data[k]._label; if (lab != null) g.fillText(String(lab).trim(), pt.x + (d.data[k].r || 4) + 4, pt.y); }); });
    g.restore(); } };
  /* Fond de carte peint dans le canevas : l'export PNG n'est pas transparent. */
  const paper = { id: 'paper', beforeDraw(chart) { const g = chart.ctx; g.save(); g.globalCompositeOperation = 'destination-over'; g.fillStyle = css('--carte') || '#fff'; g.fillRect(0, 0, chart.width, chart.height); g.restore(); } };

  /* draw(canvas, payload, { entities, still }) : détruit le graphique précédent du canevas, rend le nouveau. */
  function config(payload, opts) { const cfg = BUILD[payload.type](payload, opts); cfg.plugins = [paper, pointLabels]; return cfg; }
  function draw(canvas, payload, opts = {}) {
    const old = Chart.getChart(canvas); if (old) old.destroy();
    return new Chart(canvas, config(payload, opts));
  }
  /* Image PNG du graphique, hors écran : 1600 × 900 par défaut, sans animation, avec le titre (18 px, à gauche) et le
     sous-titre (12 px, une ligne par élément : la source, puis les notes). Le fond est peint par le greffon « paper ». */
  function toPng(payload, { title = '', subtitle = '', width = 1600, height = 900, entities } = {}) {
    const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height;
    const cfg = config(payload, { entities, still: true }), lines = [].concat(subtitle).filter(Boolean);
    Object.assign(cfg.options, { responsive: false, devicePixelRatio: 1, events: [] });
    cfg.options.layout = { padding: { top: 20, right: 32, bottom: 20, left: 24 } };
    cfg.options.plugins.title = { display: !!title, text: title, align: 'start', color: css('--encre') || '#17131f',
      font: { size: 18, weight: '600' }, padding: { top: 0, bottom: lines.length ? 4 : 16 } };
    cfg.options.plugins.subtitle = { display: lines.length > 0, text: lines, align: 'start', color: css('--encre-3') || '#837e8c',
      font: { size: 12 }, padding: { top: 0, bottom: 16 } };
    const chart = new Chart(canvas, cfg);
    return new Promise((resolve, reject) => requestAnimationFrame(() => canvas.toBlob(blob => {
      chart.destroy();
      if (blob) resolve(blob); else reject(new Error('image non produite'));
    }, 'image/png')));
  }
  /* Phrase de lecture d'une tendance ou d'une distribution, sous le graphique. */
  function statLine(st) {
    if (st.kind === 'distribution') return `${st.series} : ${nf.format(st.n)} valeurs, moyenne ${num(st.mean)}, médiane ${num(st.median)}, de ${num(st.min)} à ${num(st.max)}`;
    const f4 = new Intl.NumberFormat('fr-FR', { maximumSignificantDigits: 3 });
    const xs = st.x === 'log10' ? 'log10(x)' : 'x', ys = st.y === 'log10' ? 'log10(y)' : 'y';
    const per = st.per ? ` par ${st.per}` : '';
    return `${st.series} : ${ys} = ${f4.format(st.slope)} × ${xs} ${st.intercept < 0 ? '−' : '+'} ${f4.format(Math.abs(st.intercept))}${per} · R² = ${nf.format(Math.round(st.r2 * 100) / 100)} · ${nf.format(st.n)} points`;
  }
  window.VizRender = { draw, toPng, statLine, dateLabel, SLOTS, NEUTRAL };
})();
