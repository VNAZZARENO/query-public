/* Vue d'ensemble : la requête comme un fil de nœuds reliés, branche de jointure au-dessus du nœud « Joindre »,
   nombre de lignes après chaque bloc (renvoyé par le moteur), état du bloc après exécution. */
(function () {
  const F = { rows: [], branch: {}, states: {}, animate: false };
  const OPS = { '==': '=', '!=': '≠', '>=': '≥', '<=': '≤', in: 'dans', not_in: 'hors de', contains: 'contient', is_null: 'vide', not_null: 'non vide' };
  const LABEL = { source: 'Source', filter: 'Filtrer', select: 'Colonnes', compute: 'Calculer', sort: 'Trier', limit: 'Limiter', group: 'Regrouper', window: 'Part et rang', total: 'Total', join: 'Joindre' };

  function short(step, asOf) {
    switch (step.type) {
      case 'source': {
        const src = QueryCatalog.source(step.source) || {};
        const vals = Object.values(step.params || {}).filter(v => v !== '' && v != null)
          .map(v => v === QueryScope.TOUS ? 'tous les fonds' : QueryUI.estRelative(v) ? QueryUI.dateLabel(v) : Array.isArray(v) ? v.join(', ') : v);
        // fonds non saisi dans le bloc : le périmètre de la requête s'applique, on le montre
        const fp = (src.params || []).find(x => x.dimension === 'fonds');
        if (fp && F.fonds && (step.params || {})[fp.name] == null) vals.unshift(QueryScope.label(F.fonds).replace(/^Tous/, 'tous'));
        const p = vals.join(' ');
        // arrêté propre au bloc, sinon série de la requête (sources photo), sinon arrêté de la requête
        const photo = src.snapshot && !(src.snapshot_unless && (step.params || {})[src.snapshot_unless]);
        const d = step.as_of || (F.arretes && photo ? null : asOf);
        const quand = !step.as_of && F.arretes && photo ? ' · série d’arrêtés'
          : !d || d === 'latest' ? '' : QueryUI.estRelative(d) ? ` · arrêté ${QueryUI.dateLabel(d)}` : ` au ${QueryUI.dateLongue(d)}`;
        return `${src.label || step.source}${p ? ' ' + p : ''}${quand}`;
      }
      case 'filter': return step.where.map(c => `${c.col || '?'} ${OPS[c.op] || c.op}${['is_null', 'not_null'].includes(c.op) ? '' : ' ' + (Array.isArray(c.value) ? c.value.join(', ') : c.value)}`).join(' et ');
      case 'select': return step.cols.length ? `${step.cols.length} colonne${step.cols.length > 1 ? 's' : ''}` : 'toutes les colonnes';
      case 'compute': return `${step.as} = ${step.expr || '…'}`;
      case 'sort': return step.by.map(k => `${k.col || '?'} ${k.desc ? '↓' : '↑'}`).join(', ');
      case 'limit': return `${step.n} ligne${step.n > 1 ? 's' : ''}`;
      case 'group': return (step.by.length ? `par ${step.by.join(', ')} · ` : 'total · ') + step.aggs.map(a => `${QueryUI.AGGS[a.fn] || a.fn} de ${a.col || '?'}`).join(', ');
      case 'window': return `${step.as} = ${step.fn === 'part' ? 'part' : 'rang'} de ${step.col || '?'}${step.by.length ? ' par ' + step.by.join(', ') : ''}`;
      case 'total': return step.cols.length ? `somme de ${step.cols.join(', ')}` : 'colonnes à choisir';
      case 'join': return `${step.how === 'left' ? 'toutes à gauche' : step.how === 'outer' ? 'toutes les lignes' : 'lignes communes'} sur ${step.on.map(k => k.left === k.right ? k.left : `${k.left} = ${k.right}`).join(', ')}`;
    }
    return '';
  }

  function node(step, i, asOf, sub = false) {
    const n = el('div', `flow-node type-${step.type}${sub ? ' sub' : ''}`); n.dataset.index = i; n.tabIndex = 0; n.setAttribute('role', 'button');
    const st = F.states[i]; if (st && !sub && st.kind !== 'ok') n.classList.add('state-' + st.kind);
    const type = el('span', 'flow-type'); if (!sub) type.append(el('span', 'n', String(i + 1)));
    type.append(sub ? 'Source jointe' : LABEL[step.type]);
    n.append(type, el('span', 'flow-text', short(step, sub && !step.as_of && !(F.arretes) ? null : asOf)));
    n.title = st && st.message ? st.message : `Modifier le bloc ${i + 1} : ${LABEL[step.type]}${!sub && i > 0 && step.type !== 'total' ? ' · glisser pour déplacer' : ''}`;
    if (!sub && pop && pop.kind === 'edit' && pop.index === i) n.classList.add('editing');
    n.addEventListener('click', () => openEditor(i));
    n.addEventListener('keydown', e => { if (e.target === n && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openEditor(i); } });
    if (!sub && i > 0) {
      const del = el('button', 'icon-btn danger node-del', '✕'); del.type = 'button'; del.title = 'Supprimer le bloc'; del.setAttribute('aria-label', 'Supprimer le bloc');
      del.addEventListener('click', e => { e.stopPropagation(); QueryEditor.removeStep(i); });
      n.append(del); if (step.type !== 'total') dragSource(n, i);
    }
    if (!sub) dropTarget(n, i);
    return n;
  }

  function arrow(count, insertAt) {
    const a = el('span', 'flow-arrow');
    a.append(countNode(count), el('span', 'flow-line', ''));
    const add = el('button', 'flow-add', '+'); add.type = 'button'; add.title = 'Insérer un bloc ici'; add.setAttribute('aria-label', 'Insérer un bloc ici');
    add.addEventListener('click', e => { e.stopPropagation(); openAddMenu(insertAt, add); });
    a.append(add);
    return a;
  }

  function render(q) {
    const root = document.getElementById('flow'); if (!root) return;
    F.fonds = q.fonds || null; F.arretes = q.arretes || null;
    root.replaceChildren();
    if (!q.steps.length) {
      // Ask n'existe que derrière le portail (widget partagé chargé avec base_url) : il n'est proposé que s'il est là.
      root.append(el('div', 'flow-empty', 'Chargez une requête sauvegardée ou partez d’une source (panneau de gauche)' + (window.PASK_OPTIONS ? ', ou décrivez la requête à Ask.' : '.')));
      return;
    }
    q.steps.forEach((step, i) => {
      if (i > 0) root.append(arrow(F.rows[i - 1], i));
      if (step.type === 'join') {
        const col = el('div', 'flow-join');
        const branch = el('div', 'flow-branch');
        const rs = step.right.steps;
        rs.forEach((s, k) => { if (k > 0) branch.append(el('span', 'flow-mini-arrow', '→')); branch.append(node(s, i, q.as_of, true)); });
        col.append(branch);
        const down = el('div', 'flow-down'); down.append(countNode(F.branch[String(i + 1)]));
        col.append(down, node(step, i, q.as_of));
        root.append(col);
      } else {
        root.append(node(step, i, q.as_of));
      }
    });
    root.append(arrow(F.rows[q.steps.length - 1], q.steps.length));
    const end = el('div', 'flow-node flow-end'); const endText = el('span', 'flow-text');
    if (F.rows.length) endText.append(QueryUI.pluralNode(F.rows[F.rows.length - 1], 'ligne'));
    end.append(el('span', 'flow-type', 'Résultat'), endText);
    root.append(end);
    if (F.animate) { [...root.children].forEach((c, k) => QueryUI.enter(c, k)); F.animate = false; }
    if (F.animateCounts) { root.querySelectorAll('.flow-count:not(:empty)').forEach((c, k) => QueryUI.enter(c, k)); F.animateCounts = false; }
    positionPop();
  }

  /* ── Bulle d'édition : le bloc rendu par l'éditeur, accroché à son nœud ; part du nœud et y revient ── */
  let pop = null;   // { kind: 'edit' | 'add', index, anchor, box }
  const nodeAt = i => document.querySelector(`#flow .flow-node[data-index="${i}"]:not(.sub)`);
  function positionPop() {
    if (!pop) return;
    const a = pop.kind === 'edit' ? nodeAt(pop.index) : pop.anchor;
    if (!a || !a.isConnected) { if (pop.kind === 'add') closePop(true); return; }
    const r = a.getBoundingClientRect(), b = pop.box;
    const left = Math.min(Math.max(16, r.left), innerWidth - b.offsetWidth - 16);
    const below = innerHeight - r.bottom - 24, above = r.top - 24;
    const up = b.scrollHeight > below && above > below;
    b.style.maxHeight = Math.max(160, up ? above : below) + 'px';
    const top = up ? r.top - 8 - Math.min(b.scrollHeight, above) : r.bottom + 8;
    b.style.left = left + 'px'; b.style.top = top + 'px';
    b.style.transformOrigin = `${Math.round(r.left + r.width / 2 - left)}px ${up ? '100%' : '0'}`;
  }
  function markEditing() {
    document.querySelectorAll('#flow .flow-node:not(.sub)').forEach(n =>
      n.classList.toggle('editing', !!pop && pop.kind === 'edit' && Number(n.dataset.index) === pop.index));
  }
  function openPop(kind, index, anchor, content) {
    closePop(true);
    const box = el('div', 'flow-pop' + (kind === 'add' ? ' add-menu' : '')); box.setAttribute('role', 'dialog');
    box.append(content); document.body.append(box);
    pop = { kind, index, anchor, box };
    if (kind === 'edit') QueryEditor.applyStates();
    positionPop(); markEditing();
    requestAnimationFrame(() => requestAnimationFrame(() => box.classList.add('open')));
    const first = box.querySelector(kind === 'add' ? 'button' : 'select, input'); if (first) first.focus({ preventScroll: true });
  }
  function closePop(instant = false) {
    if (!pop) return;
    const { box, kind } = pop; pop = null; markEditing();
    if (instant || QueryUI.reduced()) box.remove();
    else { box.classList.remove('open'); box.classList.add('closing'); setTimeout(() => box.remove(), 160); }
    if (kind === 'edit') QueryEditor.render(false);   // l'éditeur de blocs reprend les valeurs saisies dans la bulle
  }
  function editContent(i) {
    const f = document.createDocumentFragment();
    f.append(QueryEditor.renderStep(QueryEditor.state.steps[i], i));
    const foot = el('div', 'pop-foot'); const close = el('button', 'btn btn-secondary btn-sm', 'Fermer'); close.type = 'button';
    close.addEventListener('click', () => closePop()); foot.append(close); f.append(foot);
    return f;
  }
  function openEditor(i) {
    if (pop && pop.kind === 'edit' && pop.index === i) return closePop();
    openPop('edit', i, null, editContent(i));
  }
  function openAddMenu(at, anchor) {
    if (pop && pop.kind === 'add' && pop.index === at) return closePop();
    const steps = QueryEditor.state.steps, prev = steps[at - 1];
    const f = document.createDocumentFragment();
    f.append(el('div', 'add-title', prev ? `Insérer après « ${LABEL[prev.type]} »` : 'Insérer un bloc'));
    for (const t of ['filter', 'select', 'compute', 'sort', 'limit', 'group', 'window', 'total', 'join']) {
      const b = el('button', '', LABEL[t]); b.type = 'button';
      b.addEventListener('click', () => {
        closePop(true);
        const k = QueryEditor.insertStep(t, at); if (k < 0) return;
        const n = nodeAt(k); if (n) QueryUI.pulse(n);
        openEditor(k);
      });
      f.append(b);
    }
    openPop('add', at, anchor, f);
  }
  document.addEventListener('query:rendered', () => {
    if (!pop || pop.kind !== 'edit') return;
    if (pop.index >= QueryEditor.state.steps.length) return closePop(true);
    pop.box.replaceChildren(editContent(pop.index)); QueryEditor.applyStates(); positionPop();
  });
  document.addEventListener('query:structure', () => closePop(true));
  document.addEventListener('mousedown', e => {
    if (pop && !pop.box.contains(e.target) && !e.target.closest('.flow-node, .flow-add, .modal')) closePop();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && pop && !e.defaultPrevented && !document.querySelector('.modal')) closePop(); });
  addEventListener('scroll', positionPop, { passive: true });
  addEventListener('resize', positionPop);

  /* ── Glisser pour réordonner (la source reste en tête) ── */
  let dragFrom = null;
  function dropIndex(j, before) {
    let to = before ? j : j + 1;
    if (dragFrom < to) to -= 1;
    return to < 1 || to === dragFrom ? null : to;
  }
  function dragSource(n, i) {
    n.draggable = true;
    n.addEventListener('dragstart', e => {
      dragFrom = i; closePop(true); n.classList.add('dragging');
      e.dataTransfer.effectAllowed = 'move'; try { e.dataTransfer.setData('text/plain', String(i)); } catch (x) { /* navigateur sans setData */ }
    });
    n.addEventListener('dragend', () => {
      dragFrom = null;
      document.querySelectorAll('#flow .flow-node').forEach(x => x.classList.remove('dragging', 'drop-before', 'drop-after'));
    });
  }
  function dropTarget(n, j) {
    const before = e => { const r = n.getBoundingClientRect(); return e.clientX < r.left + r.width / 2; };
    n.addEventListener('dragover', e => {
      if (dragFrom == null || dropIndex(j, before(e)) == null) return;
      e.preventDefault(); e.dataTransfer.dropEffect = 'move';
      n.classList.toggle('drop-before', before(e)); n.classList.toggle('drop-after', !before(e));
    });
    n.addEventListener('dragleave', () => n.classList.remove('drop-before', 'drop-after'));
    n.addEventListener('drop', e => {
      e.preventDefault();
      const to = dragFrom == null ? null : dropIndex(j, before(e)); const from = dragFrom; dragFrom = null;
      if (to == null) return;
      QueryEditor.moveTo(from, to);
      const m = nodeAt(to); if (m) QueryUI.pulse(m);
    });
  }

  function setRun(job) {
    F.rows = (job && job.rows_after) || []; F.branch = (job && job.branch_rows) || {}; F.animateCounts = true;
  }
  function setStates(states) { F.states = states || {}; render(QueryEditor.get()); }
  function reset() { F.rows = []; F.branch = {}; F.states = {}; }
  function countNode(count) {
    const c = el('span', 'flow-count');
    if (count != null) c.append(QueryUI.pluralNode(count, 'ligne'));
    return c;
  }

  document.addEventListener('query:changed', () => render(QueryEditor.get()));
  window.QueryFlow = Object.assign(F, { render, setRun, setStates, reset, openEditor, openAddMenu, closePop });
})();
