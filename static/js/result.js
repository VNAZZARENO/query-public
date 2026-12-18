/* Exécution (job + polling), tableau, avertissements, provenance, états des blocs. */
(function () {
  const R = { last: null, columns: [], rows: [], sort: null };
  const fmt = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 4 });

  async function run({ noCache = false, reprise = false } = {}) {
    const q = QueryEditor.get();
    if (!q.steps.length) return toast('Choisissez d’abord une source', 'warn');
    if (R.running) return;
    R.running = true;
    const runBtn = document.getElementById('btn-run'); runBtn.disabled = true; runBtn.textContent = 'Exécution…';
    setStatus('Exécution en cours…', 'running');
    document.getElementById('result-title').textContent = q.name || 'Résultat';
    showSkeleton();
    QueryEditor.markStates({});
    QueryFlow.reset(); QueryFlow.render(q);
    try {
      const { job_id } = await QueryApi.post('/api/run', q, { query: noCache ? { no_cache: 'true' } : {} });
      let job;
      for (;;) {
        job = await QueryApi.get('/api/jobs/' + job_id);
        if (['done', 'partial', 'error'].includes(job.status)) break;
        await new Promise(r => setTimeout(r, 400));
      }
      if (job.error_code === 'gsm_verrouille' && !reprise && window.GsmSession && await GsmSession.demander()) {
        R.running = false; return await run({ noCache, reprise: true });      // session MANDATES expirée pendant l'exécution
      }
      R.last = job;
      renderJob(job, q);
    } catch (e) {
      setStatus("L'exécution a échoué", 'err');
      renderError(e.message, q);
    } finally {
      R.running = false; runBtn.disabled = false; runBtn.textContent = 'Exécuter';
      document.getElementById('result-wrap').style.minHeight = '';
    }
  }

  /* Squelette pendant l'exécution : garde au moins la hauteur actuelle du tableau pour que le bas de page ne saute pas. */
  function showSkeleton() {
    const wrap = document.getElementById('result-wrap');
    wrap.style.minHeight = wrap.offsetHeight + 'px';
    document.getElementById('result-empty').hidden = true;
    const t = document.getElementById('result-table');
    const nCols = Math.max(R.columns.length, 4), nRows = R.rows.length ? Math.min(R.rows.length, 20) : 8;   // même nombre de lignes qu'à la dernière exécution
    t.querySelector('thead').replaceChildren();
    t.querySelector('tbody').replaceChildren(...Array.from({ length: nRows }, () => {
      const tr = el('tr', 'skel-line');
      for (let k = 0; k < nCols; k++) { const td = el('td'); td.append(el('div', 'skel')); tr.append(td); }
      return tr;
    }));
  }

  function renderJob(job, q) {
    const warn = document.getElementById('result-warnings');
    if (job.status === 'error') { setStatus("L'exécution a échoué", 'err'); renderError(job.error, q); return; }
    // En-tête : nom de la requête, puis une seule fois la date servie, le nombre de lignes et la durée.
    document.getElementById('result-title').textContent = job.name || q.name || 'Résultat';
    const st = document.createDocumentFragment();
    const served = [...new Set((job.provenance || []).map(p => p.served_date).filter(Boolean))].sort();
    if (served.length === 1) st.append(`${q.as_of === 'latest' ? 'Dernière date disponible, le ' : 'Au '}${QueryUI.dateLongue(served[0])} · `);
    else if (served.length > 3) st.append(`${served.length} dates servies, du ${QueryUI.dateLongue(served[0])} au ${QueryUI.dateLongue(served[served.length - 1])} · `);
    else if (served.length > 1) st.append(`Dates servies : ${served.map(QueryUI.dateLongue).join(', ')} · `);
    else if (q.as_of !== 'latest') st.append(`${QueryUI.estRelative(q.as_of) ? 'Arrêté ' + QueryUI.dateLabel(q.as_of) : 'Au ' + QueryUI.dateLongue(q.as_of)} · `);
    st.append(QueryUI.pluralNode(job.n_rows, 'ligne'));
    if (job.n_rows > job.rows.length) { st.append(', dont '); st.append(QueryUI.pluralNode(job.rows.length, 'affichée', 'affichées')); }
    st.append(' · '); st.append(el('span', 'num', String(job.elapsed_s).replace('.', ',')), ' s');
    setStatus(st, job.status === 'partial' ? 'warn' : 'ok');
    warn.hidden = !job.warnings.length; warn.replaceChildren(...job.warnings.map(w => el('div', 'banner warn', QueryUI.lisible(w))));
    renderTable(job.columns, job.rows);
    renderProvenance(job.provenance);
    const states = {}; q.steps.forEach((s, i) => { states[i] = { kind: 'ok' }; });
    // Le moteur dit quel bloc chaque avertissement concerne (une source jointe = son bloc Joindre) : une même source
    // employée deux fois ne marque que le bon bloc. Plusieurs avertissements sur un bloc s'ajoutent.
    job.warnings.forEach((w, k) => {
      const b = (job.warning_blocks || [])[k]; if (!b || !q.steps[b - 1]) return;
      const msg = QueryUI.lisible(w), cur = states[b - 1];
      states[b - 1] = { kind: 'warn', message: cur.kind === 'warn' ? `${cur.message} · ${msg}` : msg };
    });
    QueryEditor.markStates(states);
    QueryFlow.setRun(job); QueryFlow.setStates(states);
    scrollToResult();
  }

  function scrollToResult() {
    const pane = document.getElementById('pane-result');
    if (pane) pane.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function renderError(message, q) {
    document.getElementById('result-warnings').hidden = false;
    document.getElementById('result-warnings').replaceChildren(el('div', 'banner err', message));
    renderTable([], []); renderProvenance([]);
    document.getElementById('result-empty').hidden = true;
    const states = {};
    const m = /bloc (\d+)/.exec(message);
    if (m) states[parseInt(m[1], 10) - 1] = { kind: 'err', message };
    else q.steps.forEach((s, i) => {
      const src = s.type === 'source' ? s.source : s.type === 'join' ? s.right.steps[0].source : null;
      if (src && message.includes(QueryCatalog.source(src)?.service || '§')) states[i] = { kind: 'err', message };
    });
    QueryEditor.markStates(states);
    QueryFlow.setStates(states);
    scrollToResult();
  }

  function renderTable(columns, rows) {
    const t = document.getElementById('result-table');
    const thead = t.querySelector('thead');
    thead.replaceChildren();
    const tr = document.createElement('tr');
    columns.forEach((c, i) => {
      const th = el('th', 'th-' + c.dtype); th.title = QueryUI.DTYPES[c.dtype] || c.dtype; th.dataset.index = i;
      th.append(el('span', 'th-name', c.name), el('span', 'sort-ind'));
      const x = el('button', 'icon-btn danger th-drop', '✕'); x.type = 'button'; x.title = 'Retirer cette colonne (bloc Colonnes)';
      x.addEventListener('click', (e) => { e.stopPropagation(); removeColumn(c.name); });
      th.append(x);
      th.addEventListener('click', () => sortBy(i));
      tr.append(th);
    });
    thead.append(tr);
    R.columns = columns; R.rows = rows; R.sort = null;
    document.getElementById('result-empty').hidden = columns.length > 0;
    R.animate = true; drawRows();
  }

  function drawRows() {
    const tbody = document.querySelector('#result-table tbody'); tbody.replaceChildren();
    let rows = R.rows;
    if (R.sort) { const { i, desc } = R.sort; rows = [...rows].sort((a, b) => (a[i] == null) - (b[i] == null) || (a[i] > b[i] ? 1 : a[i] < b[i] ? -1 : 0) * (desc ? -1 : 1)); }
    document.querySelectorAll('#result-table th').forEach((th, i) => {
      th.querySelector('.sort-ind').textContent = R.sort && R.sort.i === i ? (R.sort.desc ? '↓' : '↑') : '';
      th.setAttribute('aria-sort', R.sort && R.sort.i === i ? (R.sort.desc ? 'descending' : 'ascending') : 'none');
    });
    const frag = document.createDocumentFragment();
    rows.forEach((r, k) => {
      const tr = document.createElement('tr');
      r.forEach((v, i) => {
        const dt = R.columns[i].dtype;
        const txt = v == null ? '—' : typeof v === 'number' ? fmt.format(v) : QueryUI.dateCourte(String(v));
        tr.append(el('td', 'td-' + dt + (v == null ? ' td-null' : ''), txt));
      });
      if (R.animate) QueryUI.enter(tr);
      frag.append(tr);
    });
    R.animate = false;
    tbody.append(frag);
  }

  /* Retirer une colonne du résultat = un bloc Colonnes en fin de requête (créé ou mis à jour), puis réexécution :
     le tableau reste le reflet exact des blocs, rien n'est masqué côté page. */
  function removeColumn(name) {
    const q = QueryEditor.get();
    const current = R.columns.map(c => c.name);
    if (current.length <= 1) return toast('Impossible de retirer la dernière colonne', 'warn');
    const fin = q.steps.length - (q.steps[q.steps.length - 1]?.type === 'total' ? 1 : 0), last = q.steps[fin - 1];
    if (fin < q.steps.length) {                       // bloc Total : il reste en dernier et ne cite plus la colonne
      const t = q.steps[fin];
      t.cols = t.cols.filter(c => c !== name); if (t.labels) delete t.labels[name];
      if (!t.cols.length) q.steps.pop();
    }
    if (last && last.type === 'select') {
      last.cols = (last.cols.length ? last.cols : current).filter(c => c !== name);
      // la colonne retirée peut être un nom renommé : on retire aussi la source du renommage
      for (const [src, dst] of Object.entries(last.rename || {})) if (dst === name || src === name) { delete last.rename[src]; last.cols = last.cols.filter(c => c !== src); }
    } else {
      q.steps.splice(fin, 0, { type: 'select', cols: current.filter(c => c !== name), rename: {} });
    }
    QueryEditor.load(q);
    run();
  }

  function sortBy(i) { R.sort = R.sort && R.sort.i === i ? { i, desc: !R.sort.desc } : { i, desc: true }; drawRows(); }
  /* Tri imposé (menu du clic droit) : null = ordre servi. */
  function setSort(i, desc) { R.sort = i == null ? null : { i, desc }; drawRows(); }

  /* Provenance : rendu partagé avec la page Graphiques (prov.js). */
  function renderProvenance(prov) {
    QueryProv.render(prov, { details: document.getElementById('provenance'), summary: document.getElementById('provenance-summary'),
                             body: document.getElementById('provenance-body') });
  }

  /* Retour à l'état de départ (nouvelle requête). */
  function clear() {
    R.last = null;
    renderTable([], []); renderProvenance([]);
    document.getElementById('result-warnings').hidden = true;
    document.getElementById('result-empty').hidden = false;
    document.getElementById('result-title').textContent = 'Résultat';
    setStatus('', '');
    QueryEditor.markStates({}); QueryFlow.reset();
  }

  function setStatus(content, kind) {
    const s = document.getElementById('result-status'); s.replaceChildren(content); s.className = 'result-status ' + kind;
  }

  /* Copie du tableau affiché (tri courant, aperçu de 500 lignes au plus) en texte tabulé : collable tel quel dans
     Excel ; les nombres gardent la virgule décimale, sans séparateur de milliers. */
  function sortedRows() {
    let rows = R.rows;
    if (R.sort) { const { i, desc } = R.sort; rows = [...rows].sort((a, b) => (a[i] == null) - (b[i] == null) || (a[i] > b[i] ? 1 : a[i] < b[i] ? -1 : 0) * (desc ? -1 : 1)); }
    return rows;
  }
  async function copyTsv() {
    if (!R.last || !R.columns.length) return toast('Aucun résultat à copier', 'warn');
    const cell = v => v == null ? '' : typeof v === 'number' ? String(v).replace('.', ',') : String(v).replace(/[\t\n\r]+/g, ' ');
    const text = [R.columns.map(c => c.name).join('\t'), ...sortedRows().map(r => r.map(cell).join('\t'))].join('\n');
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else { const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.append(ta); ta.select(); document.execCommand('copy'); ta.remove(); }
      const total = R.last.n_rows || R.rows.length;
      toast(R.rows.length < total ? `${QueryUI.n(R.rows.length)} premières lignes copiées sur ${QueryUI.n(total)}` : QueryUI.plural(R.rows.length, 'ligne copiée', 'lignes copiées'), 'ok');
    } catch (e) { toast('Copie impossible : ' + e.message, 'err'); }
  }

  function asText(n = 50) {
    if (!R.last || !R.columns.length) return '';
    const head = R.columns.map(c => c.name).join(' | ');
    const body = R.rows.slice(0, n).map(r => r.map(v => v == null ? '' : String(v)).join(' | ')).join('\n');
    const prov = (R.last.provenance || []).map(p => `${p.source}${p.scope ? ' ' + p.scope : ''}${p.arrete ? ' arrêté ' + p.arrete : ''} : ${p.service}, date servie ${p.served_date}`).join(' ; ');
    return `Requête : ${R.last.name} (arrêté ${R.last.as_of})\n${head}\n${body}\n\nProvenance : ${prov}\nAvertissements : ${(R.last.warnings || []).join(' ; ') || 'aucun'}`;
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('btn-run').addEventListener('click', () => run());
    document.getElementById('btn-refresh').addEventListener('click', () => run({ noCache: true }));
    document.getElementById('btn-copy').addEventListener('click', copyTsv);
    // Passerelle vers la page Graphiques : un graphique part toujours d'une requête sauvegardée.
    document.getElementById('btn-viz').addEventListener('click', async () => {
      const go = () => { location.href = (window.QUERY_BASE || '') + '/visualize?requete=' + encodeURIComponent(QuerySaved.currentId); };
      if (QuerySaved.isClean()) return go();
      if (!QueryEditor.get().steps.length) return toast('Choisissez d’abord une source', 'warn');
      toast('Sauvegardez d’abord la requête', 'warn');
      if (await QuerySaved.save()) go();
    });
    document.querySelectorAll('[data-export]').forEach(b => b.addEventListener('click', async () => {
      const q = QueryEditor.get(); if (!q.steps.length) return toast('Choisissez d’abord une source', 'warn');
      try { await QueryApi.download('/api/export?format=' + b.dataset.export, q, (q.name || 'requete') + '.' + b.dataset.export); }
      catch (e) { toast(e.message, 'err'); }
    }));
  });

  window.QueryResult = Object.assign(R, { run, asText, copyTsv, clear, setSort, removeColumn, sortedRows });
})();
