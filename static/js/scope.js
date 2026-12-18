/* Périmètre de fonds de la requête : null (choisi dans chaque bloc), 'tous', ou une liste de codes.
   Le bouton de la barre d'éditeur ouvre une liste à cocher ; chaque case modifie la requête tout de suite. */
(function () {
  const TOUS = 'tous';
  let pop = null;   // { box, anchor, close }

  /* Libellé court du périmètre ; « bloc » = libellé quand la requête n'en a pas. */
  function label(fonds, none = 'Choisi dans chaque bloc') {
    if (!fonds || (Array.isArray(fonds) && !fonds.length)) return none;
    if (fonds === TOUS) return 'Tous les fonds';
    return fonds.length > 3 ? `${fonds.slice(0, 3).join(', ')} +${fonds.length - 3}` : fonds.join(', ');
  }
  function full(fonds) { return Array.isArray(fonds) ? fonds.join(', ') : label(fonds); }

  function place() {
    if (!pop) return;
    const r = pop.anchor.getBoundingClientRect(), b = pop.box;
    const up = innerHeight - r.bottom < 240 && r.top > innerHeight - r.bottom;
    b.style.maxHeight = Math.min(480, (up ? r.top : innerHeight - r.bottom) - 16) + "px";
    b.style.left = Math.max(12, Math.min(r.left, innerWidth - b.offsetWidth - 12)) + 'px';
    b.style.top = (up ? r.top - 4 - b.offsetHeight : r.bottom + 4) + 'px';
  }

  function close(refocus = true) {
    if (!pop) return;
    const { box, anchor, off } = pop; pop = null; off();
    anchor.setAttribute('aria-expanded', 'false');
    if (QueryUI.reduced()) box.remove(); else { box.classList.remove('open'); setTimeout(() => box.remove(), 150); }
    if (refocus) anchor.focus({ preventScroll: true });
  }

  /* Ouvre la liste sous « anchor ». get() rend le périmètre courant, set(valeur) le modifie. */
  function open(anchor, get, set) {
    if (pop) { const same = pop.anchor === anchor; close(); if (same) return; }
    const box = el('div', 'scope-pop'); box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Périmètre de fonds');
    box.append(el('div', 'scope-title', 'Périmètre de fonds'),
               el('div', 'scope-note', 'Vaut pour les sources dont le fonds n’est pas saisi.'));
    const list = el('div', 'scope-list'); list.append(el('div', 'scope-note', 'Chargement des fonds…'));
    const foot = el('div', 'scope-foot');
    const none = el('button', 'link-btn', 'Retirer le périmètre'); none.type = 'button';
    const done = el('button', 'btn btn-secondary btn-sm', 'Fermer'); done.type = 'button';
    none.addEventListener('click', () => { set(null); draw(); });
    done.addEventListener('click', () => close());
    foot.append(none, done); box.append(list, foot);
    let codes = null;

    function item(text, checked, disabled, onToggle) {
      const lab = el('label', 'scope-item'); const cb = document.createElement('input'); cb.type = 'checkbox';
      cb.checked = checked; cb.disabled = disabled; cb.addEventListener('change', () => { onToggle(cb.checked); draw(); });
      lab.append(cb, el('span', '', text)); return lab;
    }
    function draw() {
      if (codes === null) return;
      const cur = get(), all = cur === TOUS, chosen = Array.isArray(cur) ? cur : [];
      const focused = document.activeElement && box.contains(document.activeElement) ? document.activeElement.parentElement.textContent : null;
      // un fonds du périmètre absent de la liste du service reste affiché, pour pouvoir le décocher
      const shown = [...codes, ...chosen.filter(c => !codes.includes(c))];
      list.replaceChildren(item('Tous les fonds', all, false, on => set(on ? TOUS : null)));
      if (!codes.length) list.append(el('div', 'scope-note', 'Liste des fonds indisponible : « Tous les fonds » reste utilisable.'));
      for (const c of shown) {
        list.append(item(c, all || chosen.includes(c), all, on => {
          const next = shown.filter(x => x === c ? on : chosen.includes(x));
          set(next.length ? next : null);
        }));
      }
      none.disabled = !cur || (Array.isArray(cur) && !cur.length);
      if (focused) { const again = [...list.querySelectorAll('.scope-item')].find(l => l.textContent === focused); if (again) again.querySelector('input').focus({ preventScroll: true }); }
      place();
    }

    document.body.append(box);
    const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
    const onDown = e => { if (!box.contains(e.target) && !anchor.contains(e.target)) close(false); };
    const onMove = () => place();
    document.addEventListener('keydown', onKey, true); document.addEventListener('mousedown', onDown, true);
    addEventListener('resize', onMove); addEventListener('scroll', onMove, true);
    pop = { box, anchor, off() {
      document.removeEventListener('keydown', onKey, true); document.removeEventListener('mousedown', onDown, true);
      removeEventListener('resize', onMove); removeEventListener('scroll', onMove, true);
    } };
    anchor.setAttribute('aria-expanded', 'true');
    place();
    requestAnimationFrame(() => requestAnimationFrame(() => box.classList.add('open')));
    QueryCatalog.values('fonds').then(vals => {
      if (!pop || pop.box !== box) return;
      codes = (vals || []).map(String); draw();
      const first = list.querySelector('input'); if (first) first.focus({ preventScroll: true });
    });
  }

  window.QueryScope = { TOUS, label, full, open, close };
})();
