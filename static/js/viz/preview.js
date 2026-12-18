/* Aperçu de la page Graphiques : exécution (job + suivi), dessin, avertissements, notes, phrases de lecture,
   tableaux et provenance. Rien n'est calculé ici : tout vient du job (query/viz/run.py). */
(function () {
  const S = VizState;
  const P = { last: null, sent: null, entities: null, traced: false, pending: false };
  const TYPE_LABEL = { bar: 'barres', line: 'courbe', pie: 'circulaire', scatter: 'nuage de points', histogram: 'histogramme' };
  const MAX_TABLE = 500;         // lignes affichées dans « Données du graphique » ; l'export les contient toutes
  const fmt = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 4 });
  const byId = id => document.getElementById(id);
  let seq = 0, timer = null, skelTimer = null, fonds = null;

  /* Codes de fonds triés : référence des couleurs quand la série est « fonds » (même fonds, même couleur partout). */
  function fundCodes() {
    if (!fonds) fonds = QueryApi.get('/api/values/fonds').then(v => [...v].sort()).catch(() => { fonds = null; return null; });
    return fonds;
  }
  /* Libellés des sources pour les avertissements et la provenance (la page ne charge pas catalog.js). */
  async function loadCatalog() {
    if (window.QueryCatalog) return;
    try { const data = await QueryApi.get('/api/catalog'); window.QueryCatalog = { data, source: id => data.sources.find(s => s.id === id) }; } catch (e) { /* libellés bruts */ }
  }
  /* Message du service rendu lisible ; un avertissement de requête garde son nom en tête. */
  function lisible(msg, queries) {
    const q = (queries || []).find(x => String(msg).startsWith(x.name + ' : '));
    return q ? `${q.name} : ${QueryUI.lisible(String(msg).slice(q.name.length + 3))}` : QueryUI.lisible(msg);
  }

  function setStatus(content, kind) { const s = byId('viz-status'); s.replaceChildren(content); s.className = 'result-status ' + kind; }
  function setExports(on) { document.querySelectorAll('#viz-png, #viz-copy, [data-viz-export]').forEach(b => { b.disabled = !on; }); }
  function dropChart() { const c = byId('viz-canvas'), old = window.Chart && Chart.getChart(c); if (old) old.destroy(); c.hidden = true; }
  function hideParts() {
    for (const id of ['viz-notes', 'viz-stats', 'viz-table', 'viz-rows', 'viz-provenance']) byId(id).hidden = true;
  }
  /* Attente : l'état le dit tout de suite ; le squelette n'apparaît qu'après 300 ms (une relecture en mémoire n'en
     montre pas) et occupe la place du graphique, la hauteur ne bouge pas. */
  function busy(on) {
    P.pending = on;
    const wrap = byId('viz-canvas-wrap'); clearTimeout(skelTimer);
    byId('viz-run').setAttribute('aria-busy', String(on));
    if (on) { setStatus('Lecture des données…', 'running'); byId('viz-empty').hidden = true; skelTimer = setTimeout(() => wrap.classList.add('loading'), 300); }
    else wrap.classList.remove('loading');
  }

  async function run({ noCache = false, reprise = false } = {}) {
    clearTimeout(timer);
    const viz = S.get();
    if (!viz.data.query) { toast('Choisissez d’abord la requête de départ', 'warn'); return; }
    const miss = S.missing();
    if (miss.length) { toast(`Graphique à compléter : ${miss.join(', ')}`, 'warn'); QueryUI.pulse(document.querySelector('#viz-encodings .viz-hint')); return; }
    const mine = ++seq; busy(true);
    try {
      const { job_id } = await QueryApi.post('/api/viz/run', viz, { query: noCache ? { no_cache: 'true' } : {} });
      const t0 = performance.now(); let job;
      for (;;) {
        job = await QueryApi.get('/api/jobs/' + job_id);
        if (mine !== seq) return;                                       // une demande plus récente est partie
        if (['done', 'partial', 'error'].includes(job.status)) break;
        await new Promise(r => setTimeout(r, performance.now() - t0 < 1000 ? 150 : 400));
      }
      if (job.error_code === 'gsm_verrouille' && !reprise && window.GsmSession && await GsmSession.demander()) {
        return mine === seq ? await run({ noCache, reprise: true }) : undefined;      // session MANDATES expirée pendant le tracé
      }
      if (mine !== seq) return;
      if (job.status === 'error') { busy(false); fail(job.error, job.queries); return; }
      const chart = job.suggested ? S.normalizeChart(job.suggested) : S.viz.chart;
      const entities = chart && chart.series === 'fonds' ? await fundCodes() : null;
      if (mine !== seq) return;
      busy(false); show(job, viz, entities);
    } catch (e) {
      if (mine !== seq) return;
      busy(false); fail(e.message);
    }
  }

  function fail(message, queries) {
    P.last = null; dropChart(); hideParts(); setExports(false);
    byId('viz-empty').hidden = true;
    setStatus('Le tracé a échoué', 'err');
    const w = byId('viz-warnings'); w.hidden = false; w.replaceChildren(el('div', 'banner err', lisible(message, queries)));
  }

  function statusOf(job) {
    const f = document.createDocumentFragment();
    f.append(QueryUI.pluralNode(job.n_rows, 'ligne'));
    const served = [...new Set((job.provenance || []).flatMap(g => g.items.map(p => p.served_date)).filter(Boolean))].sort();
    if (served.length === 1) f.append(` · données au ${QueryUI.dateLongue(served[0])}`);
    else if (served.length > 3) f.append(` · ${served.length} dates servies, du ${QueryUI.dateLongue(served[0])} au ${QueryUI.dateLongue(served[served.length - 1])}`);
    else if (served.length > 1) f.append(` · dates servies : ${served.map(QueryUI.dateLongue).join(', ')}`);
    f.append(' · ', el('span', 'num', String(job.elapsed_s).replace('.', ',')), ' s');
    if (job.data_from_cache) f.append(' · données lues il y a moins de 5 min');
    return f;
  }

  function show(job, viz, entities) {
    if (job.suggested) {
      S.viz.chart = S.normalizeChart(job.suggested); S.suggested = true; VizChartPanel.render();
      toast(`Graphique proposé : ${TYPE_LABEL[job.suggested.type] || job.suggested.type}, modifiable dans Graphique`);
    }
    P.last = job; P.sent = viz; P.entities = entities; P.traced = true;
    title();
    setStatus(statusOf(job), job.status === 'partial' ? 'warn' : 'ok');
    const w = byId('viz-warnings'), warns = job.warnings || [];
    w.hidden = !warns.length; w.replaceChildren(...warns.map(x => el('div', 'banner warn', lisible(x, job.queries))));
    const notes = byId('viz-notes'), list = job.chart.notes || [];
    notes.hidden = !list.length; notes.replaceChildren(...list.map(n => el('div', '', n)));
    draw(false);
    const stats = byId('viz-stats'), st = job.chart.stats || [];
    stats.hidden = !st.length; stats.replaceChildren(...st.map(s => el('div', '', VizRender.statLine(s))));
    tables(job); provenance(job);
    setExports(true);
  }
  function title() {
    const name = (S.viz.chart && S.viz.chart.title) || String(S.viz.name || '').trim() || 'Sans nom';
    if (P.last) { byId('viz-title').textContent = name; byId('viz-canvas').setAttribute('aria-label', `Graphique : ${name}`); }
  }
  function draw(still) {
    if (!P.last) return;
    const canvas = byId('viz-canvas'); canvas.hidden = false; byId('viz-empty').hidden = true;
    VizRender.draw(canvas, P.last.chart, { entities: P.entities || undefined, still });
  }

  /* ── Tableaux : dates en JJ/MM/AAAA, nombres au format français, « — » pour le vide ── */
  function table(columns, rows, cell) {
    const t = el('table', 'result-table'), head = el('tr');
    for (const c of columns) { const th = el('th', 'th-' + c.dtype, c.name); th.title = QueryUI.DTYPES[c.dtype] || c.dtype; head.append(th); }
    const thead = el('thead'), tbody = el('tbody'); thead.append(head);
    for (const r of rows) {
      const tr = el('tr');
      r.forEach((v, i) => tr.append(el('td', 'td-' + columns[i].dtype + (v == null ? ' td-null' : ''), cell(v, i))));
      tbody.append(tr);
    }
    t.append(thead, tbody);
    const wrap = el('div', 'table-wrap'); wrap.append(t); return wrap;
  }
  const plain = v => v == null ? '—' : typeof v === 'number' ? fmt.format(v) : QueryUI.dateCourte(String(v));
  /* Un tableau replié n'est construit qu'à son ouverture. */
  function lazy(id, summary, build) {
    const det = byId(id), body = det.querySelector('.viz-details-body');
    det.hidden = false; det.open = false; body.replaceChildren();
    det.querySelector('summary').replaceChildren(...summary);
    det.ontoggle = () => { if (det.open && !body.childNodes.length) body.append(build()); };
  }
  function tables(job) {
    const t = job.chart.table, x = job.chart.x || {}, n = t.rows.length;
    const first = v => x.kind === 'date' && v != null ? VizRender.dateLabel(String(v), x.bucket) : plain(v);
    lazy('viz-table', [el('b', '', 'Données du graphique'), ' · ' + QueryUI.plural(n, 'ligne') + (n > MAX_TABLE ? `, ${QueryUI.n(MAX_TABLE)} premières affichées` : '')],
      () => table(t.columns, t.rows.slice(0, MAX_TABLE), (v, i) => i === 0 ? first(v) : plain(v)));
    const shown = job.rows.length;
    lazy('viz-rows', [el('b', '', 'Tableau complet'), ` : ${QueryUI.plural(job.n_rows, 'ligne')}` + (job.n_rows > shown ? `, ${QueryUI.n(shown)} premières affichées` : '')],
      () => table(job.columns, job.rows, plain));
  }
  /* Provenance : un sous-titre par requête du graphique, puis ses sources comme sur la page Requêtes. */
  function provenance(job) {
    const det = byId('viz-provenance'), body = det.querySelector('.viz-details-body'), groups = job.provenance || [];
    det.hidden = !groups.length; det.open = false; body.replaceChildren();
    det.querySelector('summary').replaceChildren(el('b', '', 'Provenance'), ' · ' + QueryUI.plural(groups.length, 'requête'));
    groups.forEach((g, k) => {
      const sec = el('div', 'viz-prov-q'), head = el('div', 'viz-prov-name', g.query), sum = el('div', 'viz-prov-sum'), list = el('div');
      const q = (job.queries || [])[k];
      if (q && q.id) {
        const a = el('a', 'viz-link', 'Ouvrir la requête'); a.href = (window.QUERY_BASE || '') + '/?saved=' + encodeURIComponent(q.id); a.target = '_blank'; a.rel = 'noopener';
        head.append(' ', a);
      }
      sec.append(head, sum, list); body.append(sec);
      QueryProv.render(g.items || [], { details: sec, summary: sum, body: list });
    });
  }

  /* ── Exports : image PNG, copie tabulée, CSV et XLSX (ces deux derniers faits par le service) ── */
  const fileName = () => (String(S.viz.name || '').trim() || 'graphique').replace(/[\\/:*?"<>|]+/g, ' ').trim();
  function servedText(job) {
    const served = [...new Set((job.provenance || []).flatMap(g => g.items.map(p => p.served_date)).filter(Boolean))].sort();
    if (!served.length) return '';
    return served.length === 1 ? `données au ${QueryUI.dateLongue(served[0])}`
      : `données du ${QueryUI.dateLongue(served[0])} au ${QueryUI.dateLongue(served[served.length - 1])}`;
  }
  function saveBlob(blob, name) {
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  /* Image 1600 × 900 : le titre, la source (dates servies, requêtes employées) et les notes du graphique. */
  async function png() {
    if (!P.last) return;
    const job = P.last, name = byId('viz-title').textContent;
    const source = ['Query', servedText(job), [...new Set((job.queries || []).map(q => q.name))].join(', ')].filter(Boolean).join(' · ');
    try {
      const blob = await VizRender.toPng(job.chart, { title: name, subtitle: [source, (job.chart.notes || []).join(' · ')], entities: P.entities || undefined });
      saveBlob(blob, fileName() + '.png');
    } catch (e) { toast('Image non produite : ' + e.message, 'err'); }
  }
  /* Copie des données du graphique en texte tabulé : collable dans Excel, virgule décimale, sans séparateur de milliers. */
  async function copyTsv() {
    if (!P.last) return;
    const t = P.last.chart.table;
    const cell = v => v == null ? '' : typeof v === 'number' ? String(v).replace('.', ',') : String(v).replace(/[\t\n\r]+/g, ' ');
    const text = [t.columns.map(c => c.name).join('\t'), ...t.rows.map(r => r.map(cell).join('\t'))].join('\n');
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else { const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.append(ta); ta.select(); document.execCommand('copy'); ta.remove(); }
      toast(QueryUI.plural(t.rows.length, 'ligne copiée', 'lignes copiées'), 'ok');
    } catch (e) { toast('Copie impossible : ' + e.message, 'err'); }
  }
  async function exportFile(btn) {
    const miss = S.missing();
    if (miss.length) return toast(`Graphique à compléter : ${miss.join(', ')}`, 'warn');
    const f = btn.dataset.vizExport;
    btn.setAttribute('aria-busy', 'true');
    try { await QueryApi.download('/api/viz/export?format=' + f, S.get(), fileName() + '.' + f); }
    catch (e) { toast('Export impossible : ' + e.message, 'err'); }
    finally { btn.removeAttribute('aria-busy'); }
  }

  /* Retour à l'état de départ (nouveau graphique). */
  function clear() {
    ++seq; clearTimeout(timer); busy(false);
    P.last = null; P.traced = false; dropChart(); hideParts(); setExports(false);
    byId('viz-warnings').hidden = true; byId('viz-empty').hidden = false;
    byId('viz-title').textContent = 'Aperçu'; setStatus('', '');
  }

  /* Après un premier tracé, toute modification valide retrace seule, 400 ms après la dernière. */
  function auto() {
    clearTimeout(timer);
    if (!(P.traced || P.pending) || !S.viz.data.query || S.missing().length) return;
    if (S.cols && S.cols.errors && S.cols.errors.length) return;
    timer = setTimeout(() => run(), 400);
  }

  document.addEventListener('DOMContentLoaded', () => {
    const sk = el('div', 'viz-skel'); sk.append(el('div', 'skel')); byId('viz-canvas-wrap').append(sk);
    byId('viz-canvas').hidden = true;
    if (window.GsmSession) GsmSession.surChangement(j => {      // session MANDATES fermée : le tracé protégé quitte l'écran
      if (!j && P.last && (P.last.protection || []).length) { clear(); sessionStorage.removeItem('query.viz.ask'); }
    });
    byId('viz-run').addEventListener('click', () => run());
    byId('viz-refresh').addEventListener('click', () => run({ noCache: true }));
    byId('viz-png').addEventListener('click', png);
    byId('viz-copy').addEventListener('click', copyTsv);
    document.querySelectorAll('[data-viz-export]').forEach(b => b.addEventListener('click', () => exportFile(b)));
    document.addEventListener('viz:changed', auto);
    document.addEventListener('viz:name', title);
    loadCatalog();
  });

  window.VizPreview = Object.assign(P, { run, redraw: () => draw(true), clear });
})();
