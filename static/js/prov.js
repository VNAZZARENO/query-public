/* Provenance d'un résultat, partagée par les pages Requêtes (result.js) et Graphiques (viz/preview.js).
   QueryProv.render(prov, { details, summary, body }) remplit les trois éléments donnés. */
(function () {
  /* Provenance repliée sous une ligne de résumé ; le détail donne, par source, le service, les lignes, la date servie
     (et la date demandée si elle diffère), l'heure de lecture et l'URL appelée. Une source lue pour plusieurs fonds
     tient en une ligne (fonds, lignes, dates servies), ses appels fonds par fonds repliés dessous. */
  function provDetail(p) {
    const d = el('div', 'prov-detail');
    d.append(QueryUI.pluralNode(p.rows, 'ligne'), `, servies au ${QueryUI.dateLongue(p.served_date) || '—'}`);
    if (p.requested_date && p.requested_date !== p.served_date) d.append(el('span', 'slip', ` (demandé : ${QueryUI.dateLongue(p.requested_date)})`));
    if (QueryUI.heure(p.fetched_at)) d.append(`, lues à ${QueryUI.heure(p.fetched_at)}`);
    d.append(el('div', 'prov-url', p.url));
    return d;
  }
  function render(prov, { details: det, summary: sum, body }) {
    body.replaceChildren(); det.hidden = !prov.length; det.open = false;
    if (!prov.length) return;
    // appels consécutifs d'une même source répétée sur un périmètre = un groupe
    const groups = [];
    for (const p of prov) {
      const last = groups[groups.length - 1];
      const rep = x => x.scope || x.arrete;      // source répétée sur des fonds ou des arrêtés
      if (rep(p) && last && rep(last[0]) && last[0].source === p.source) last.push(p); else groups.push([p]);
    }
    sum.replaceChildren();
    const heures = [...new Set(prov.map(p => QueryUI.heure(p.fetched_at)).filter(Boolean))];
    const slips = prov.filter(p => p.requested_date && p.served_date && p.requested_date !== p.served_date).length;
    sum.append(el('b', '', 'Provenance'), ` · ${QueryUI.plural(groups.length, 'source')}`);
    if (prov.length > groups.length) sum.append(` en ${QueryUI.plural(prov.length, 'lecture')}`);
    if (heures.length) sum.append(`, lue${groups.length > 1 ? 's' : ''} à ${heures.length > 2 ? heures[0] + ' – ' + heures[heures.length - 1] : heures.join(', ')}`);
    if (slips) { const s = el('span', 'slip', ` · ${QueryUI.plural(slips, 'date servie différente', 'dates servies différentes')} de la date demandée`); sum.append(s); }
    for (const g of groups) {
      const p = g[0];
      const line = el('div', 'prov');
      const label = ((window.QueryCatalog && QueryCatalog.source(p.source)) || {}).label || p.source;
      const name = el('div', 'prov-name', label); name.append(el('span', 'muted', p.service));
      if (g.length === 1) { line.append(name, provDetail(p)); body.append(line); continue; }
      const d = el('div', 'prov-detail');
      const served = [...new Set(g.map(x => x.served_date).filter(Boolean))].sort();
      const fonds = new Set(g.map(x => x.scope).filter(Boolean)), arretes = new Set(g.map(x => x.arrete).filter(Boolean));
      if (fonds.size) d.append(QueryUI.pluralNode(fonds.size, 'fonds', 'fonds'), ' · ');
      if (arretes.size) d.append(QueryUI.pluralNode(arretes.size, 'arrêté'), ' · ');
      d.append(QueryUI.pluralNode(g.reduce((a, x) => a + x.rows, 0), 'ligne'));
      if (served.length === 1) d.append(`, servies au ${QueryUI.dateLongue(served[0])}`);
      else if (arretes.size) d.append(`, servies du ${QueryUI.dateLongue(served[0])} au ${QueryUI.dateLongue(served[served.length - 1])}`);
      else if (served.length > 1) d.append(el('span', 'slip', `, ${served.length} dates servies : ${served.map(QueryUI.dateLongue).join(', ')}`));
      const calls = document.createElement('details'); calls.className = 'prov-calls' + (arretes.size ? ' serie' : '');
      calls.append(el('summary', '', arretes.size ? `Détail des ${g.length} lectures` : 'Détail par fonds'));
      for (const x of g) {
        const row = el('div', 'prov-call');
        row.append(el('span', 'prov-scope', [x.scope, QueryUI.dateCourte(x.arrete)].filter(Boolean).join(' · ')), provDetail(x)); calls.append(row);
      }
      d.append(calls);
      line.append(name, d);
      body.append(line);
    }
  }

  window.QueryProv = { render };
})();
