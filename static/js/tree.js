/* Arbre de dossiers de la barre latérale, partagé par la liste des requêtes (saved.js) et celle des graphiques
   (viz/charts-list.js). Un dossier a un nom, un parent, une couleur (rang --cat-N, ou automatique : elle suit le nom)
   et une description ; un élément désigne son dossier par son nom (`groupe`), « Autres » = hors dossier (racine).
   Création, modification, suppression et déplacement passent par /api/dossiers ; un élément se déplace par la route
   `moveItem` fournie par la liste. Glisser-déposer sur un en-tête de dossier, ou menu (clic droit ou « ⋯ ») ›
   « Déplacer vers ». Les menus passent par QueryMenu (ctxmenu.js) : clic droit et bouton « ⋯ » ouvrent le même.
   L'état ouvert/fermé est mémorisé par navigateur (par nom de dossier) ; la recherche déplie ce qui a un résultat. */
(function () {
  const ORDER = ['Gestion', 'Middle office', 'Back office', 'Réglementaire & ESG', 'Commercial'];
  const AUTRES = 'Autres';
  const COULEURS = ['Gris', 'Bleu', 'Orange', 'Vert', 'Jaune', 'Rose', 'Vert foncé', 'Violet', 'Rouge'];
  const HOVER_OPEN_MS = 650;

  /* Groupes connus dans leur ordre métier, puis les autres par ordre alphabétique, « Autres » en dernier. */
  function sortNames(names) {
    const rank = g => { const i = ORDER.indexOf(g); return i >= 0 ? i : g === AUTRES ? 1e9 : 1e6; };
    return [...names].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, 'fr'));
  }

  function menuButton(label) {
    const b = el('button', 'icon-btn tree-more'); b.type = 'button'; b.title = label; b.setAttribute('aria-label', label);
    b.setAttribute('aria-haspopup', 'menu'); b.setAttribute('aria-expanded', 'false');
    b.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="3.5" cy="8" r="1.3"/><circle cx="8" cy="8" r="1.3"/><circle cx="12.5" cy="8" r="1.3"/></svg>';
    return b;
  }

  /* cfg : espace ('requetes' | 'graphiques'), root() (conteneur), keyOpen, keyShape, idPrefix,
     items() (éléments avec id, groupe), currentId(), row(it) (ligne d'un élément, avec data-id), match(it, f),
     moveItem(id, groupe) (appel d'API), reload() (relit éléments et dossiers puis redessine),
     newHere(groupe, trigger), word {un, des, une, nouveau, nouveauHors}, emptyText(f, typed),
     rootSelector ('#saved-list'), itemMenu(it) → { title, subtitle, items } (entrées propres à l'élément ; « Déplacer
     vers » est fourni par moveSub(it)). */
  function create(cfg) {
    const T = { folders: [], loaded: false, error: null };
    const byName = () => new Map(T.folders.map(f => [f.nom, f]));
    const byId = () => new Map(T.folders.map(f => [f.id, f]));

    function openSet() {
      try { const v = JSON.parse(localStorage.getItem(cfg.keyOpen) || 'null'); if (Array.isArray(v)) return new Set(v); } catch (e) {}
      return new Set();
    }
    function storeOpen(set) { try { localStorage.setItem(cfg.keyOpen, JSON.stringify([...set])); } catch (e) {} }
    const groupOf = it => (it.groupe || '').trim() || AUTRES;

    async function load() {
      try { T.folders = await QueryApi.get('/api/dossiers?espace=' + cfg.espace); T.error = null; }
      catch (e) { T.error = e.message; T.folders = []; }
      T.loaded = true;
    }

    /* Arbre : nœud = {f (dossier ou null pour « Autres »), nom, children, items, total}. Un groupe employé par un
       élément sans dossier connu (liste des dossiers pas encore relue) devient un dossier racine provisoire. */
    function build(items) {
      const names = byName(), nodes = new Map();
      const node = (nom, f) => { if (!nodes.has(nom)) nodes.set(nom, { f, nom, children: [], items: [], total: 0 }); return nodes.get(nom); };
      for (const f of T.folders) node(f.nom, f);
      const autres = node(AUTRES, null);
      for (const it of items) { const g = groupOf(it); (names.has(g) || g === AUTRES ? nodes.get(g) : node(g, null)).items.push(it); }
      const ids = byId(), roots = [];
      for (const n of nodes.values()) {
        if (n === autres) continue;
        const p = n.f && n.f.parent_id && ids.get(n.f.parent_id);
        if (p) nodes.get(p.nom).children.push(n); else roots.push(n);
      }
      const finish = (n) => {
        const order = sortNames(n.children.map(c => c.nom));
        n.children.sort((a, b) => order.indexOf(a.nom) - order.indexOf(b.nom));
        n.total = n.items.length + n.children.reduce((s, c) => s + finish(c), 0);
        return n.total;
      };
      const order = sortNames(roots.map(r => r.nom));
      roots.sort((a, b) => order.indexOf(a.nom) - order.indexOf(b.nom));
      roots.forEach(finish); finish(autres);
      return { roots, autres };
    }
    /* Descendants d'un dossier (lui compris) : cibles interdites quand on le déplace. */
    function descendants(id) {
      const out = new Set([id]); let grew = true;
      while (grew) { grew = false; for (const f of T.folders) if (f.parent_id && out.has(f.parent_id) && !out.has(f.id)) { out.add(f.id); grew = true; } }
      return out;
    }
    function depth(f) { let d = 0, cur = f; const ids = byId(); while (cur && cur.parent_id && d < 20) { cur = ids.get(cur.parent_id); d++; } return d; }
    /* Dossiers dans l'ordre de l'arbre, pour les listes déroulantes (« Dans », « Déplacer vers… »). */
    function flat(exclude = new Set()) {
      const out = [];
      const walk = (n, d) => { if (n.f && exclude.has(n.f.id)) return; if (n.f) out.push({ f: n.f, d }); n.children.forEach(c => walk(c, d + 1)); };
      build([]).roots.forEach(r => walk(r, 0));
      return out;
    }
    const indent = d => ' '.repeat(d);
    function names() { return sortNames(new Set([...ORDER, ...T.folders.map(f => f.nom)])); }
    function folderOf(nom) { return byName().get(nom) || null; }
    function tone(nom) { const f = folderOf(nom); return QueryUI.groupTone(nom, f ? f.couleur : null); }

    /* ── Rendu ── */
    function draw(animate = false) {
      const box = cfg.root(); box.replaceChildren();
      const typed = (document.getElementById('side-search')?.value || '').trim(), f = typed.toLowerCase();
      const all = cfg.items(), cur = all.find(x => x.id === cfg.currentId());
      const shownItems = f ? all.filter(it => cfg.match(it, f)) : all;
      const tree = build(shownItems), open = openSet();
      // Ouverts : choix mémorisé, recherche en cours, ou chemin du dossier de l'élément chargé.
      const curPath = new Set(); if (cur) { let n = folderOf(groupOf(cur)); curPath.add(groupOf(cur)); const ids = byId(); while (n && n.parent_id) { n = ids.get(n.parent_id); if (n) curPath.add(n.nom); } }
      const keep = (n) => !f || n.total > 0 || n.nom.toLowerCase().includes(f) || ((n.f && n.f.description) || '').toLowerCase().includes(f);
      let k = 0, shown = 0;
      T.nodes = new Map();
      const render = (n, lvl) => {
        T.nodes.set(n.nom, n);
        const isOpen = !!f || open.has(n.nom) || curPath.has(n.nom);
        const sec = el('section', 'saved-group' + (isOpen ? ' open' : '') + (n.f ? '' : n.nom === AUTRES ? ' autres' : ''));
        sec.dataset.groupe = n.nom; if (n.f) sec.dataset.id = n.f.id;
        sec.dataset.cat = QueryUI.groupTone(n.nom, n.f ? n.f.couleur : null);
        if (n.nom === AUTRES && !n.total) sec.classList.add('vide');
        const headRow = el('div', 'saved-group-headrow');
        const head = el('button', 'saved-group-head'); head.type = 'button';
        head.setAttribute('aria-expanded', String(isOpen));
        const bodyId = cfg.idPrefix + (k++); head.setAttribute('aria-controls', bodyId);
        head.append(el('span', 'chev', '▸'), el('span', 'grp-chip'), el('span', 'saved-group-name', n.nom), el('span', 'saved-group-n num', String(n.total)));
        head.title = n.f && n.f.description ? n.f.description : '';
        headRow.append(head);
        if (n.f) {
          const more = menuButton(`Actions du dossier « ${n.nom} »`);
          more.addEventListener('click', (e) => { e.stopPropagation(); QueryMenu.open(more, folderSpec(n.nom), { button: true }); });
          headRow.append(more);
          head.draggable = true;
          head.addEventListener('dragstart', e => startDrag(e, { kind: 'folder', id: n.f.id, nom: n.nom }, sec));
          head.addEventListener('dragend', endDrag);
        }
        dropTarget(headRow, n, sec);
        const body = el('div', 'saved-group-body'); body.id = bodyId;
        const inner = el('div', 'saved-group-inner');
        if (n.f && n.f.description) inner.append(el('p', 'grp-desc', n.f.description));
        for (const c of n.children) if (keep(c)) inner.append(render(c, lvl + 1));
        n.items.forEach(it => inner.append(itemRow(it)));
        if (!n.items.length && !n.children.some(keep)) inner.append(el('div', 'grp-empty', f ? 'Aucun résultat dans ce dossier.' : `Vide · glissez ${cfg.word.une} ici`));
        body.append(inner);
        if (!isOpen) inner.inert = true;
        head.addEventListener('click', () => toggle(sec, head, inner, n.nom, !!f));
        sec.append(headRow, body);
        if (isOpen) shown += n.items.length;
        return sec;
      };
      let r = 0;
      for (const n of tree.roots) if (keep(n)) { const s = render(n, 0); box.append(animate ? QueryUI.enter(s, r) : s); r++; }
      if (tree.autres.total || !f) { const s = render(tree.autres, 0); box.append(animate && tree.autres.total ? QueryUI.enter(s, r) : s); if (tree.autres.total) r++; }
      if (!f) { try { localStorage.setItem(cfg.keyShape, JSON.stringify({ g: r, r: shown })); } catch (e) {} }
      if (!r) box.append(el('div', 'hint viz-list-empty', cfg.emptyText(f, typed)));
      if (T.error) box.prepend(el('div', 'banner warn', 'Dossiers non lus : ' + T.error));
    }
    function itemRow(it) {
      const r = cfg.row(it);
      const more = menuButton(`Actions de « ${it.name} »`);
      more.addEventListener('click', (e) => { e.stopPropagation(); const spec = cfg.itemMenu(it); if (spec) QueryMenu.open(more, spec, { button: true }); });
      r.append(more);
      r.draggable = true;
      r.addEventListener('dragstart', e => startDrag(e, { kind: 'item', id: it.id, groupe: groupOf(it) }, r));
      r.addEventListener('dragend', endDrag);
      return r;
    }
    /* Bascule sans redessiner la liste (transition de hauteur) ; hors recherche, le choix est mémorisé. */
    function toggle(sec, head, inner, g, searching, force) {
      const now = force ?? !sec.classList.contains('open');
      sec.classList.toggle('open', now); head.setAttribute('aria-expanded', String(now)); inner.inert = !now;
      if (searching) return;
      const set = openSet(); if (now) set.add(g); else set.delete(g); storeOpen(set);
    }
    function setAll(open) { storeOpen(open ? new Set([AUTRES, ...T.folders.map(f => f.nom)]) : new Set()); draw(); }
    function reveal(nom) { const set = openSet(); let f = folderOf(nom); set.add(nom); const ids = byId(); while (f && f.parent_id) { f = ids.get(f.parent_id); if (f) set.add(f.nom); } storeOpen(set); }

    /* ── Glisser-déposer : une ligne ou un en-tête de dossier, déposé sur l'en-tête d'un dossier (« Autres » = racine) ── */
    let drag = null, hoverTimer = null;
    function startDrag(e, what, node) {
      drag = what; QueryMenu.close(false);
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', what.kind === 'folder' ? what.nom : what.id); } catch (err) {}
      requestAnimationFrame(() => { node.classList.add('dragging'); cfg.root().classList.add('dragging'); });
    }
    function endDrag() {
      drag = null; clearTimeout(hoverTimer);
      const box = cfg.root(); box.classList.remove('dragging');
      box.querySelectorAll('.dragging, .drop-ok, .drop-no').forEach(x => x.classList.remove('dragging', 'drop-ok', 'drop-no'));
    }
    function canDrop(n) {
      if (!drag) return false;
      if (drag.kind === 'item') return drag.groupe !== n.nom;
      if (!n.f) return n.nom === AUTRES && !!(byId().get(drag.id) || {}).parent_id;     // vers la racine
      if (descendants(drag.id).has(n.f.id)) return false;
      return (byId().get(drag.id) || {}).parent_id !== n.f.id;
    }
    function dropTarget(headRow, n, sec) {
      headRow.addEventListener('dragover', e => {
        if (!drag) return;
        const ok = canDrop(n);
        headRow.classList.toggle('drop-ok', ok); headRow.classList.toggle('drop-no', !ok);
        if (ok) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; }
        // Survol prolongé d'un dossier fermé : il s'ouvre, pour atteindre ses sous-dossiers.
        if (!sec.classList.contains('open') && !hoverTimer) hoverTimer = setTimeout(() => {
          hoverTimer = null;
          if (drag) toggle(sec, sec.querySelector('.saved-group-head'), sec.querySelector('.saved-group-inner'), n.nom, false, true);
        }, HOVER_OPEN_MS);
      });
      headRow.addEventListener('dragleave', e => {
        if (headRow.contains(e.relatedTarget)) return;
        headRow.classList.remove('drop-ok', 'drop-no'); clearTimeout(hoverTimer); hoverTimer = null;
      });
      headRow.addEventListener('drop', async e => {
        e.preventDefault();
        const what = drag, ok = canDrop(n); endDrag();
        if (!what || !ok) return;
        if (what.kind === 'item') await moveItemTo(what.id, n.nom === AUTRES ? '' : n.nom);
        else await moveFolderTo(what.id, n.f ? n.f.id : null);
      });
    }

    /* ── Actions ── */
    async function moveItemTo(id, groupe) {
      try {
        await cfg.moveItem(id, groupe);
        if (groupe) reveal(groupe);
        await cfg.reload();
        const r = cfg.root().querySelector(`.saved-row[data-id="${CSS.escape(id)}"]`);
        if (r) { r.scrollIntoView({ block: 'nearest' }); QueryUI.pulse(r); }
        toast(groupe ? `Déplacé dans « ${groupe} »` : 'Sorti du dossier', 'ok');
      } catch (e) { toast(e.message, 'err'); }
    }
    async function moveFolderTo(id, parentId) {
      try {
        const f = await QueryApi.post('/api/dossiers/' + id, { parent_id: parentId || '' }, { method: 'PUT' });
        const p = parentId && byId().get(parentId);
        if (p) reveal(p.nom);
        await cfg.reload(); pulseFolder(f.nom);
        toast(p ? `« ${f.nom} » rangé dans « ${p.nom} »` : `« ${f.nom} » remis dans « ${AUTRES} »`, 'ok');
      } catch (e) { toast(e.message, 'err'); }
    }
    function pulseFolder(nom) {
      const s = [...cfg.root().querySelectorAll('.saved-group')].find(x => x.dataset.groupe === nom);
      if (s) { const h = s.querySelector('.saved-group-headrow'); h.scrollIntoView({ block: 'nearest' }); QueryUI.pulse(h); }
    }

    function colorField(value, nom) {
      const auto = QueryUI.groupTone(nom || '', null);
      return { name: 'couleur', type: 'swatches', label: 'Couleur', value: value == null ? '' : String(value),
        options: [{ value: '', label: `Automatique (${COULEURS[auto].toLowerCase()}, suit le nom)` },
                  ...COULEURS.map((c, i) => ({ value: String(i), label: c, tone: i }))] };
    }
    function parentField(value, exclude) {
      return { name: 'parent_id', type: 'select', label: 'Dans', value: value || '',
        options: [{ value: '', label: AUTRES }, ...flat(exclude).map(({ f, d }) => ({ value: f.id, label: indent(d) + f.nom }))] };
    }
    /* Création (parentId : dossier où le ranger d'emblée) ; renvoie le dossier créé. */
    async function newFolder(trigger, parentId = null) {
      const r = await QueryUI.modal({ title: parentId ? 'Nouveau sous-dossier' : 'Nouveau dossier',
        text: `Range des ${cfg.word.des} ; visible par tous les utilisateurs de Query.`,
        fields: [{ name: 'nom', label: 'Nom', value: '' }, parentField(parentId), colorField(null, ''),
                 { name: 'description', label: 'Description · optionnelle', value: '', multiline: true }],
        confirm: 'Créer le dossier' }, trigger);
      if (!r) return null;
      if (!r.nom) { toast('Nom du dossier requis', 'warn'); return null; }
      try {
        const f = await QueryApi.post('/api/dossiers', { espace: cfg.espace, nom: r.nom, parent_id: r.parent_id || null,
          couleur: r.couleur === '' ? null : Number(r.couleur), description: r.description });
        const p = f.parent_id && byId().get(f.parent_id);
        reveal(f.nom); if (p) reveal(p.nom);
        await cfg.reload(); pulseFolder(f.nom);
        toast(`Dossier « ${f.nom} » créé`, 'ok');
        return f;
      } catch (e) { toast(e.message, 'err'); return null; }
    }
    async function editFolder(f, trigger) {
      const r = await QueryUI.modal({ title: 'Modifier le dossier',
        text: 'Renommer le dossier renomme aussi le dossier de ses éléments.',
        fields: [{ name: 'nom', label: 'Nom', value: f.nom }, parentField(f.parent_id, descendants(f.id)), colorField(f.couleur, f.nom),
                 { name: 'description', label: 'Description · optionnelle', value: f.description || '', multiline: true }],
        confirm: 'Enregistrer' }, trigger);
      if (!r) return;
      if (!r.nom) { toast('Nom du dossier requis', 'warn'); return; }
      try {
        const u = await QueryApi.post('/api/dossiers/' + f.id, { nom: r.nom, parent_id: r.parent_id || '',
          couleur: r.couleur === '' ? null : Number(r.couleur), description: r.description }, { method: 'PUT' });
        if (u.nom !== f.nom) { const set = openSet(); if (set.delete(f.nom)) set.add(u.nom); storeOpen(set); }
        const p = u.parent_id && byId().get(u.parent_id); if (p) reveal(p.nom);
        await cfg.reload(); pulseFolder(u.nom);
        toast('Dossier enregistré', 'ok');
      } catch (e) { toast(e.message, 'err'); }
    }
    async function deleteFolder(f, trigger) {
      const n = build(cfg.items()), find = (list) => { for (const x of list) { if (x.f && x.f.id === f.id) return x; const y = find(x.children); if (y) return y; } return null; };
      const node = find(n.roots), p = f.parent_id && byId().get(f.parent_id);
      const dest = p ? `remonte dans « ${p.nom} »` : `remonte dans « ${AUTRES} »`;
      const what = node && (node.total || node.children.length)
        ? ` Son contenu (${QueryUI.plural(node.total, cfg.word.un, cfg.word.des)}${node.children.length ? ', ' + QueryUI.plural(node.children.length, 'sous-dossier') : ''}) ${dest} ; rien n'est supprimé avec lui.` : '';
      const ok = await QueryUI.modal({ title: 'Supprimer le dossier', text: `Le dossier « ${f.nom} » sera supprimé pour tout le monde.${what}`,
        confirm: 'Supprimer le dossier', danger: true }, trigger);
      if (ok) await doDeleteFolder(f);
    }
    async function doDeleteFolder(f) {
      const p = f.parent_id && byId().get(f.parent_id);
      try { await QueryApi.del('/api/dossiers/' + f.id); if (p) reveal(p.nom); await cfg.reload(); toast('Dossier supprimé'); }
      catch (e) { toast(e.message, 'err'); }
    }
    /* Champ « Dossier » d'une modale d'élément (liste fermée des dossiers, « Autres » = hors dossier). */
    function itemFolderField(groupe) {
      const cur = (groupe || '').trim();
      const opts = [{ value: '', label: AUTRES }, ...flat().map(({ f, d }) => ({ value: f.nom, label: indent(d) + f.nom }))];
      if (cur && !opts.some(o => o.value === cur)) opts.push({ value: cur, label: cur });
      return { name: 'groupe', type: 'select', label: 'Dossier', value: cur, options: opts };
    }
    async function moveItemDialog(it, trigger) {
      const r = await QueryUI.modal({ title: `Déplacer « ${it.name} »`, fields: [itemFolderField(it.groupe)], confirm: 'Déplacer' }, trigger);
      if (!r || r.groupe === (it.groupe || '').trim()) return;
      await moveItemTo(it.id, r.groupe);
    }
    /* ── Menus ── */
    const plural = k => QueryUI.plural(k, cfg.word.un, cfg.word.des);
    function setOpen(names, open) { const set = openSet(); names.forEach(n => open ? set.add(n) : set.delete(n)); storeOpen(set); draw(); }
    function subtree(id) { const ids = descendants(id); return T.folders.filter(f => ids.has(f.id)).map(f => f.nom); }
    async function setColor(f, couleur) {
      try { await QueryApi.post('/api/dossiers/' + f.id, { couleur }, { method: 'PUT' }); await cfg.reload(); pulseFolder(f.nom); toast('Couleur du dossier changée', 'ok'); }
      catch (e) { toast(e.message, 'err'); }
    }
    function colorSub(f) {
      const auto = QueryUI.groupTone(f.nom, null);
      return [{ label: `Automatique (${COULEURS[auto].toLowerCase()})`, dot: 'auto', checked: f.couleur == null, run: () => setColor(f, null) }, '-',
        ...COULEURS.map((c, i) => ({ label: c, dot: i, checked: f.couleur === i, run: () => setColor(f, i) }))];
    }
    /* Sous-menu « Déplacer vers » d'un élément : hors dossier, puis l'arbre (indenté), coche sur le dossier actuel. */
    function moveSub(it) {
      const cur = (it.groupe || '').trim();
      return [{ label: AUTRES, dot: 0, checked: !cur, run: () => cur && moveItemTo(it.id, '') }, '-',
        ...flat().map(({ f, d }) => ({ label: indent(d) + f.nom, dot: QueryUI.groupTone(f.nom, f.couleur), checked: cur === f.nom,
          run: () => cur !== f.nom && moveItemTo(it.id, f.nom) }))];
    }
    function folderMoveSub(f) {
      return [{ label: AUTRES, icon: 'list', checked: !f.parent_id, run: () => f.parent_id && moveFolderTo(f.id, null) }, '-',
        ...flat(descendants(f.id)).map(({ f: g, d }) => ({ label: indent(d) + g.nom, dot: QueryUI.groupTone(g.nom, g.couleur), checked: f.parent_id === g.id,
          run: () => f.parent_id !== g.id && moveFolderTo(f.id, g.id) }))];
    }
    function folderSpec(nom) {
      const n = T.nodes && T.nodes.get(nom); if (!n) return null;
      const sec = [...cfg.root().querySelectorAll('.saved-group')].find(x => x.dataset.groupe === nom);
      const isOpen = !!sec && sec.classList.contains('open');
      const toggleItem = { label: isOpen ? 'Replier' : 'Déplier', icon: isOpen ? 'collapse' : 'expand', run: () => setOpen([nom], !isOpen) };
      if (!n.f) {
        if (nom !== AUTRES) return null;
        return { title: AUTRES, subtitle: plural(n.total), items: [
          { label: cfg.word.nouveauHors, icon: 'plus', run: (t) => cfg.newHere('', t) },
          { label: 'Nouveau dossier', icon: 'folder', run: (t) => newFolder(t) }, '-', toggleItem] };
      }
      const f = n.f, empty = !n.total && !n.children.length;
      return { title: f.nom, subtitle: plural(n.total), items: [
        { label: cfg.word.nouveau, icon: 'plus', run: (t) => cfg.newHere(f.nom, t) },
        { label: 'Nouveau sous-dossier', icon: 'folder', run: (t) => newFolder(t, f.id) },
        '-',
        { label: 'Modifier…', icon: 'edit', run: (t) => editFolder(f, t) },
        { label: 'Couleur', icon: 'palette', sub: colorSub(f) },
        { label: 'Déplacer vers', icon: 'folder', sub: folderMoveSub(f) },
        '-',
        toggleItem,
        n.children.length ? { label: 'Tout déplier dedans', icon: 'expand', run: () => setOpen(subtree(f.id), true) } : null,
        '-',
        empty ? { label: 'Supprimer le dossier…', icon: 'trash', danger: true, confirm: 'Confirmer la suppression', run: () => doDeleteFolder(f) }
              : { label: 'Supprimer le dossier…', icon: 'trash', danger: true, run: (t) => deleteFolder(f, t) },
      ] };
    }
    function listSpec() {
      return { items: [
        { label: cfg.word.nouvelle, icon: 'plus', run: (t) => cfg.newHere('', t) },
        { label: 'Nouveau dossier', icon: 'folder', run: (t) => newFolder(t) },
        '-',
        { label: 'Déplier tout', icon: 'expand', run: () => setAll(true) },
        { label: 'Replier tout', icon: 'collapse', run: () => setAll(false) },
        '-',
        { label: 'Relire la liste', icon: 'history', run: async () => { await cfg.reload(); toast('Liste relue'); } },
      ] };
    }
    // Clic droit : ligne, en-tête de dossier, fond de la liste (le plus proche de la cible gagne).
    QueryMenu.register(`${cfg.rootSelector} .saved-row`, (node) => { const it = cfg.items().find(x => x.id === node.dataset.id); return it ? cfg.itemMenu(it) : null; });
    QueryMenu.register(`${cfg.rootSelector} .saved-group-headrow`, (node) => folderSpec(node.closest('.saved-group').dataset.groupe));
    QueryMenu.register(cfg.rootSelector, () => listSpec());
    QueryMenu.register('.saved-tools', () => listSpec());

    return Object.assign(T, { load, draw, setAll, reveal, names, tone, folderOf, newFolder, editFolder, moveItemDialog,
      itemFolderField, moveSub, menuButton, groupOf, AUTRES });
  }

  window.QueryTree = { create, menuButton, sortNames, AUTRES };
})();
