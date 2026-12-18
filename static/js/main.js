/* Démarrage : coque commune (QueryUI.shell : thème, menu), panneau latéral segmenté, interrupteur des blocs, squelettes puis chargements. */
(function () {
  function setSide(which, persist = true) {
    document.querySelectorAll('#side-seg .seg-btn').forEach(b => b.classList.toggle('active', b.dataset.side === which));
    document.getElementById('pane-saved').hidden = which !== 'saved';
    document.getElementById('pane-catalog').hidden = which !== 'catalog';
    const s = document.getElementById('side-search');
    s.placeholder = which === 'saved' ? 'Chercher une requête' : 'Chercher une source ou une colonne';
    s.value = s.dataset[which] || '';
    const pane = document.getElementById(which === 'saved' ? 'pane-saved' : 'pane-catalog');
    [...pane.querySelector('.saved-list, .catalog-list').children].slice(0, 14).forEach((c, k) => { if (!c.classList.contains('skel-row')) QueryUI.enter(c, k); });
    if (persist) { try { localStorage.setItem('query.side', which); } catch (e) {} }
  }
  const activeSide = () => document.getElementById('pane-saved').hidden ? 'catalog' : 'saved';

  document.addEventListener('DOMContentLoaded', async () => {
    QueryUI.shell({});
    let side = 'saved'; try { side = localStorage.getItem('query.side') || 'saved'; } catch (e) {}
    setSide(side === 'catalog' ? 'catalog' : 'saved', false);
    document.querySelectorAll('#side-seg .seg-btn').forEach(b => b.addEventListener('click', () => setSide(b.dataset.side)));
    // Nouvelle requête : la barre latérale montre les sources, pour choisir la première.
    document.addEventListener('query:new', () => setSide('catalog'));
    let blocs = '1'; try { blocs = localStorage.getItem('query.blocs') || '1'; } catch (e) {}
    QueryEditor.setCompact(blocs === '0');
    QuerySaved.skeleton(); QueryCatalog.skeleton();
    const sidebar = document.getElementById('sidebar');
    document.querySelectorAll('.nav-item[data-nav]').forEach(a => a.addEventListener('click', (e) => {
      e.preventDefault(); const t = document.getElementById(a.dataset.nav); if (!t) return;
      if (a.dataset.nav === 'pane-editor') QueryEditor.setCompact(false);
      if (a.dataset.side) setSide(a.dataset.side);
      sidebar.classList.remove('open');
      t.scrollIntoView({ behavior: 'smooth', block: 'start' });
      document.querySelectorAll('.nav-item[data-nav]').forEach(x => x.classList.toggle('active', x === a));
    }));
    // Petit écran : la barre latérale se referme une fois la requête ou la source choisie.
    document.getElementById('pane-side').addEventListener('click', e => {
      if (e.target.closest('.saved-main, .src-name') && innerWidth <= 900) sidebar.classList.remove('open');
    });
    document.getElementById('sw-blocks').addEventListener('click', () => QueryEditor.setCompact(!document.getElementById('pane-editor').classList.contains('compact')));
    document.getElementById('side-search').addEventListener('input', e => {
      const which = activeSide(); e.target.dataset[which] = e.target.value;
      if (which === 'saved') QuerySaved.draw(); else QueryCatalog.renderList(e.target.value);
    });
    // La liste des requêtes se charge sans attendre le catalogue ; un catalogue en échec remplace ses squelettes par une bannière.
    if (window.QuerySaved) QuerySaved.refresh();
    try { await QueryCatalog.load(); }
    catch (e) {
      const msg = 'Sources indisponibles : ' + e.message;
      document.getElementById('catalog-list').replaceChildren(el('div', 'banner err', msg));
      document.getElementById('flow').replaceChildren(el('div', 'banner err', msg));
      return;
    }
    QueryEditor.render();
    // Lien profond : ?saved=<id> charge la requête sauvegardée et l'exécute.
    const savedId = new URLSearchParams(location.search).get('saved');
    if (savedId) {
      try { const s = await QueryApi.get('/api/saved/' + savedId); if (window.QuerySaved) { QuerySaved.currentId = s.id; QuerySaved.draw(); } QueryEditor.load(s.query); if (window.QuerySaved) QuerySaved.mark(); QueryResult.run(); }
      catch (e) { toast(e.message, 'err'); }
    }
  });
})();
