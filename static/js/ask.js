/* Ask dans Query : tout message libre devient une composition de blocs (jamais la boucle MCP).
   Moteur « IA locale » (LLM du lab) ou « Claude » (claude -p sur le serveur Query), choisi dans le sélecteur du widget partagé. */
(function () {
  // Choix du moteur : sélecteur du widget partagé (choix commun à tous les outils d'analyse).
  const moteur = () => (window.Ask && Ask.engine) ? Ask.engine() : 'locale';

  function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
  const par = (m) => m === 'claude' ? '<p class="pask-note">par Claude</p>' : '';

  async function compose(typed) {
    const cur = QueryEditor.get();
    const r = await QueryApi.post('/api/ask/compose', { question: typed, current_query: cur.steps.length ? cur : null, moteur: moteur() });
    const id = 'pask-q-' + Date.now();
    window.__paskQueries = window.__paskQueries || {}; window.__paskQueries[id] = r.query;
    const text = `Requête composée : ${r.summary}`;
    const html = `<p>${esc(text)}</p><p><button type="button" class="pask-load" data-qid="${id}">Charger et exécuter</button> ` +
                 `<button type="button" class="pask-load" data-qid="${id}" data-run="0">Charger seulement</button></p>` +
                 ((r.fixed || []).length ? `<p class="pask-note">Valeurs alignées sur les données : ${esc(r.fixed.join(' ; '))}</p>` : '') +
                 ((r.unresolved || []).length ? `<p class="pask-note">À vérifier : ${esc(r.unresolved.join(' ; '))}</p>` : '') +
                 par(r.moteur);
    return { html, text };
  }

  /* Presets « Commenter le résultat » (Requêtes) et « Commenter le graphique » (Graphiques) : les données affichées
     (ctx.data[dataKey]) partent avec la question vers le moteur choisi. */
  async function comment(typed, ctx, key = 'commenter', dataKey = 'resultat', empty = "Aucun résultat à commenter : exécutez d'abord une requête.") {
    const p = (window.PASK_PRESETS || {})[key] || {};
    const data = (ctx && ctx.data && ctx.data[dataKey]) || '';
    if (!data.trim()) return { text: empty };
    const job = (dataKey === 'graphique' ? window.VizPreview : window.QueryResult) || {};
    const protection = (job.last && job.last.protection) || [];      // données MANDATES : le serveur refuse Claude
    const r = await QueryApi.post('/api/ask/comment', { question: typed.trim() || p.question, system: p.system || '', data, protection, moteur: moteur() });
    return { text: r.text + (r.moteur === 'claude' ? '\n\n*par Claude*' : '') };
  }

  document.addEventListener('click', (e) => {
    const b = e.target.closest('.pask-load'); if (!b) return;
    const q = (window.__paskQueries || {})[b.dataset.qid]; if (!q) return;
    QuerySaved.currentId = null; QueryEditor.load(q);
    if (b.dataset.run !== '0') QueryResult.run();
  });
  window.QueryAsk = { compose, comment, esc, par, moteur };
})();
