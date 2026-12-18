/* Ask sur la page Graphiques : un message libre devient un graphique composé par le moteur choisi en tête du
   panneau (IA locale ou Claude, sélecteur de static/js/ask.js) ; « Commenter le graphique » lit les données tracées. */
(function () {
  const S = window.VizState;
  const esc = (s) => QueryAsk.esc(s);

  async function compose(typed) {
    const cur = S.get();
    const r = await QueryApi.post('/api/ask/viz', { question: typed, current_viz: cur.data && cur.data.query ? cur : null, moteur: QueryAsk.moteur() });
    const id = 'pask-v-' + Date.now();
    window.__paskViz = window.__paskViz || {}; window.__paskViz[id] = r.viz;
    const text = `Graphique composé : ${r.summary}`;
    const html = `<p>${esc(text)}</p><p><button type="button" class="pask-viz-load" data-vid="${id}">Charger et tracer</button> ` +
                 `<button type="button" class="pask-viz-load" data-vid="${id}" data-run="0">Charger seulement</button></p>` +
                 QueryAsk.par(r.moteur);
    return { html, text };
  }

  /* Données tracées, en texte pour le commentaire : tableau du graphique, notes, avertissements et provenance. */
  function asText(n = 50) {
    const job = window.VizPreview && VizPreview.last;
    if (!job || !job.chart || !job.chart.table) return '';
    const t = job.chart.table;
    const head = t.columns.map(c => c.name).join(' | ');
    const fmt = (v) => v == null ? '' : typeof v === 'number' ? String(Math.round(v * 1e4) / 1e4) : String(v);   // sans le bruit des flottants
    const body = t.rows.slice(0, n).map(r => r.map(fmt).join(' | ')).join('\n');
    const prov = (job.provenance || []).flatMap(g => g.items.map(p => `${g.query} : ${p.source}${p.scope ? ' ' + p.scope : ''}, ${p.service}, date servie ${p.served_date}`)).join(' ; ');
    const title = (document.getElementById('viz-title') || {}).textContent || job.name || '';
    return `Graphique : ${title} (${job.chart.type || ''})\n${head}\n${body}` + (t.rows.length > n ? `\n(${t.rows.length - n} lignes de plus)` : '') +
           `\n\nNotes : ${(job.chart.notes || []).join(' ; ') || 'aucune'}\nProvenance : ${prov}\nAvertissements : ${(job.warnings || []).join(' ; ') || 'aucun'}`;
  }

  const comment = (typed, ctx) => QueryAsk.comment(typed, ctx, 'commenter_graphique', 'graphique', "Aucun graphique à commenter : tracez-en d'abord un.");

  document.addEventListener('click', async (e) => {
    const b = e.target.closest('.pask-viz-load'); if (!b) return;
    const v = (window.__paskViz || {})[b.dataset.vid]; if (!v) return;
    await S.load(v, {});
    if (b.dataset.run !== '0') VizPreview.run();
  });
  window.VizAsk = { compose, comment, asText };
})();
