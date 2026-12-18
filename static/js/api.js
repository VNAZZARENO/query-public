/* Appels à l'API Query. Derrière le portail : /query-api/api/... ; en direct : /api/...
   Données MANDATES : chaque appel porte le jeton de la session partagée (GetGSMData/static/js/session.js) ; un refus ouvre la
   fenêtre de mot de passe, puis l'appel est rejoué une fois. */
(function () {
  const base = window.QUERY_API || '';
  const G = () => window.GsmSession;
  async function refus(r) {
    let corps = {};
    try { corps = await r.json(); } catch (e) { /* corps non JSON */ }
    const e = new Error(corps.detail || r.statusText);
    if (corps.code) e.code = corps.code;
    return e;
  }
  async function handle(r) {
    if (r.ok) return r.status === 204 ? null : r.json();
    throw await refus(r);
  }
  /* Panne réseau (service arrêté, proxy coupé) : une phrase, le détail en console. */
  function appel(path, init = {}) {
    const envoi = async (lire) => {
      const jeton = G() && G().jeton();
      const headers = { ...init.headers, ...(jeton ? { 'X-MANDATES-Token': jeton } : {}) };
      const r = await fetch(base + path, { ...init, headers }).catch(e => { console.error(path, e); throw new Error('Service injoignable.'); });
      return lire(r);
    };
    return (lire = handle) => G() ? G().avecJeton(() => envoi(lire)) : envoi(lire);
  }
  const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  window.QueryApi = {
    get: (path) => appel(path, { headers: { Accept: 'application/json' } })(),
    post: (path, body, opts = {}) => appel(path + (opts.query ? '?' + new URLSearchParams(opts.query) : ''), json(opts.method || 'POST', body))(),
    del: (path) => appel(path, { method: 'DELETE' })(),
    async download(path, body, filename) {
      const blob = await appel(path, json('POST', body))(async r => { if (!r.ok) throw await refus(r); return r.blob(); });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    },
  };
})();
