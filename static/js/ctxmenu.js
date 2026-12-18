/* Menus contextuels de Query : le menu du navigateur n'apparaît plus, sauf Maj + clic droit.

   Chaque zone déclare son menu : QueryMenu.register(sélecteur, (élément, évènement) => ({ title, subtitle, items }))
   ou null pour laisser la main au fournisseur parent. Le fournisseur le plus proche de la cible gagne (ligne avant
   dossier avant liste). Ailleurs : champ de saisie (annuler, couper, copier, coller…), lien, sinon menu de la page
   (QueryMenu.page). Un texte sélectionné ajoute « Copier « … » » en tête. Les boutons « ⋯ » ouvrent le même menu,
   ancré sous eux : QueryMenu.open(bouton, spec).

   Élément : '-' (séparateur) ou { label, icon, hint, checked, dot (rang --cat-N), danger, disabled, run(trigger),
   sub: [...], confirm: 'Confirmer la suppression' }. Avec confirm, le premier clic change le libellé sur place, le
   second lance l'action. Placement au pointeur, retourné au bord de la fenêtre ; sous-menus au survol ou aux flèches ;
   touche Menu et Maj+F10 au clavier (ancré sous l'élément focalisé). */
(function () {
  const providers = [];
  let root = null;            // { levels: [{ box, items, parentBtn }], trigger, button, opened }
  const EXIT_MS = 120;

  /* Séparateurs en tête, en queue et en double retirés (sections vides). */
  function tidy(items) {
    const out = [];
    for (const it of items) {
      if (!it) continue;
      if (it === '-' && (!out.length || out[out.length - 1] === '-')) continue;
      out.push(it);
    }
    while (out[out.length - 1] === '-') out.pop();
    return out;
  }
  const short = (s, n = 32) => (s.length > n ? s.slice(0, n) + '…' : s);

  async function copy(text, ok = 'Copié') {
    try { await navigator.clipboard.writeText(text); toast(ok, 'ok'); return true; }
    catch (e) {
      // Repli hors contexte sécurisé : zone de texte temporaire.
      const t = document.createElement('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0';
      document.body.append(t); t.select();
      const done = document.execCommand('copy'); t.remove();
      toast(done ? ok : 'Copie impossible dans ce navigateur', done ? 'ok' : 'err');
      return done;
    }
  }

  /* ── Rendu d'un niveau ── */
  function level(items, title, subtitle, depth) {
    const box = el('div', 'ctx-menu' + (depth ? ' ctx-sub' : '')); box.setAttribute('role', 'menu');
    box.setAttribute('aria-label', title ? `Actions sur « ${title} »` : 'Actions');
    if (title && !depth) {
      const h = el('div', 'ctx-head'); h.append(el('span', 'ctx-title', title));
      if (subtitle) h.append(el('span', 'ctx-subtitle', subtitle));
      box.append(h);
    }
    const list = el('div', 'ctx-list');
    for (const it of tidy(items)) {
      if (it === '-') { const s = el('div', 'ctx-sep'); s.setAttribute('role', 'separator'); list.append(s); continue; }
      const b = el('button', it.danger ? 'danger' : ''); b.type = 'button';
      b.setAttribute('role', it.checked !== undefined ? 'menuitemradio' : 'menuitem');
      if (it.checked !== undefined) b.setAttribute('aria-checked', String(!!it.checked));
      if (it.sub) { b.setAttribute('aria-haspopup', 'menu'); b.setAttribute('aria-expanded', 'false'); }
      if (it.disabled) b.disabled = true;
      const ico = el('span', 'ctx-ico');
      if (it.checked) ico.append(QueryUI.icon('check'));
      else if (it.dot != null) { const d = el('i', 'ctx-dot' + (it.dot === 'auto' ? ' auto' : '')); if (it.dot !== 'auto') d.dataset.cat = it.dot; ico.append(d); }
      else if (it.icon) ico.append(typeof it.icon === 'string' ? QueryUI.icon(it.icon) : it.icon);
      const lab = el('span', 'ctx-label', it.label);
      b.append(ico, lab);
      if (it.hint) b.append(el('span', 'ctx-hint', it.hint));
      if (it.sub) { const c = QueryUI.icon('chevron', 12); c.classList.add('ctx-chev'); b.append(c); }
      b._item = it; b._lab = lab;
      list.append(b);
    }
    box.append(list);
    box.addEventListener('contextmenu', e => e.preventDefault());
    box.addEventListener('keydown', onKey);
    box.addEventListener('click', onClick);
    box.addEventListener('mouseover', onHover);
    return box;
  }
  const buttons = box => [...box.querySelectorAll(':scope > .ctx-list > button:not(:disabled)')];
  const depthOf = box => root ? root.levels.findIndex(l => l.box === box) : -1;

  function place(box, x, y, altX, isRoot) {
    // Taille hors animation (l'entrée part de 0,96 : getBoundingClientRect sous-estimerait le menu).
    const r = { width: box.offsetWidth, height: box.offsetHeight }, vw = innerWidth, vh = innerHeight, m = 8;
    let left = x, top = y, ox = 'left', oy = 'top';
    if (left + r.width > vw - m) { left = Math.max(m, (isRoot ? x : altX ?? x) - r.width); ox = 'right'; }
    if (top + r.height > vh - m) { top = isRoot ? Math.max(m, y - r.height) : Math.max(m, vh - m - r.height); oy = isRoot ? 'bottom' : 'top'; }
    box.style.left = left + 'px'; box.style.top = top + 'px'; box.style.transformOrigin = `${oy} ${ox}`;
  }

  /* ── Ouverture, fermeture ── */
  function open(at, spec, opts = {}) {
    close(false);
    const items = tidy(spec.items || []);
    if (!items.length) return;
    let x, y, button = null;
    if (at instanceof Element) {
      const r = at.getBoundingClientRect();
      if (opts.button) { button = at; x = r.right; y = r.bottom + 4; } else { x = r.left + Math.min(24, r.width / 2); y = r.bottom - 4; }
    } else ({ x, y } = at);
    const box = level(items, spec.title, spec.subtitle, 0);
    document.body.append(box);
    if (button) { x = Math.max(8, x - box.offsetWidth); button.setAttribute('aria-expanded', 'true'); button.classList.add('menu-open'); }
    place(box, x, y, null, true);
    root = { levels: [{ box, parentBtn: null }], trigger: opts.trigger || button || document.activeElement, button, opened: Date.now(), hover: null };
    document.addEventListener('mousedown', onDown, true);
    document.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onGone); window.addEventListener('blur', onGone);
    const first = buttons(box)[0]; if (first) first.focus({ preventScroll: true });
  }
  function close(focusBack = true) {
    if (!root) return;
    const r = root; root = null;
    clearTimeout(r.hover);
    document.removeEventListener('mousedown', onDown, true);
    document.removeEventListener('scroll', onScroll, true);
    window.removeEventListener('resize', onGone); window.removeEventListener('blur', onGone);
    if (r.button) { r.button.setAttribute('aria-expanded', 'false'); r.button.classList.remove('menu-open'); }
    for (const { box } of r.levels) {
      if (QueryUI.reduced()) box.remove();
      else { box.classList.add('closing'); setTimeout(() => box.remove(), EXIT_MS); }
    }
    if (focusBack && r.trigger && r.trigger.isConnected && r.trigger.focus) r.trigger.focus({ preventScroll: true });
  }
  const onDown = e => { if (!e.target.closest || !e.target.closest('.ctx-menu')) close(false); };
  const onScroll = e => { if (root && Date.now() - root.opened > 150 && !(e.target.closest && e.target.closest('.ctx-menu'))) close(false); };
  const onGone = () => close(false);

  /* ── Sous-menus ── */
  function closeFrom(d) {
    if (!root) return;
    while (root.levels.length > d) {
      const l = root.levels.pop();
      if (l.parentBtn) { l.parentBtn.setAttribute('aria-expanded', 'false'); l.parentBtn.classList.remove('open'); }
      l.box.remove();
    }
  }
  function openSub(btn, focus) {
    if (!root) return;
    const d = depthOf(btn.closest('.ctx-menu'));
    if (root.levels[d + 1] && root.levels[d + 1].parentBtn === btn) { if (focus) buttons(root.levels[d + 1].box)[0]?.focus(); return; }
    closeFrom(d + 1);
    const box = level(btn._item.sub, null, null, d + 1);
    document.body.append(box);
    const r = btn.getBoundingClientRect();
    place(box, r.right + 2, r.top - 5, r.left - 2, false);
    btn.setAttribute('aria-expanded', 'true'); btn.classList.add('open');
    root.levels.push({ box, parentBtn: btn });
    if (focus) requestAnimationFrame(() => buttons(box)[0]?.focus({ preventScroll: true }));
  }
  function onHover(e) {
    if (!root) return;
    const btn = e.target.closest('.ctx-list > button'); if (!btn || btn.disabled) return;
    const d = depthOf(btn.closest('.ctx-menu'));
    clearTimeout(root.hover);
    if (btn._item.sub) root.hover = setTimeout(() => openSub(btn, false), root.levels.length > d + 1 ? 120 : 90);
    else if (root.levels.length > d + 1) root.hover = setTimeout(() => closeFrom(d + 1), 180);
  }

  /* ── Actions ── */
  function onClick(e) {
    const btn = e.target.closest('.ctx-list > button'); if (!btn || btn.disabled || !root) return;
    const it = btn._item;
    if (it.sub) { openSub(btn, e.detail === 0); return; }
    if (it.confirm && !btn.classList.contains('armed')) {
      btn.classList.add('armed'); btn._lab.textContent = it.confirm; btn.focus(); return;
    }
    const trigger = root.trigger;
    close(false);
    if (it.run) Promise.resolve().then(() => it.run(trigger)).catch(err => toast(err.message || String(err), 'err'));
  }
  function onKey(e) {
    if (!root) return;
    const box = e.currentTarget, d = depthOf(box), list = buttons(box);
    const i = list.indexOf(document.activeElement), act = document.activeElement;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); e.stopPropagation();
      const n = list.length; list[(i + (e.key === 'ArrowDown' ? 1 : -1) + n) % n]?.focus();
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault(); list[e.key === 'Home' ? 0 : list.length - 1]?.focus();
    } else if ((e.key === 'ArrowRight' || e.key === 'Enter' || e.key === ' ') && act && act._item && act._item.sub) {
      e.preventDefault(); e.stopPropagation(); openSub(act, true);
    } else if ((e.key === 'ArrowLeft' || e.key === 'Escape') && d > 0) {
      e.preventDefault(); e.stopPropagation();
      const parent = root.levels[d].parentBtn; closeFrom(d); parent?.focus();
    } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === 'Tab') { e.preventDefault(); close(); }
  }

  /* ── Fournisseurs et replis ── */
  function register(selector, provider) { providers.push({ selector, provider }); }

  const TEXT_INPUTS = new Set(['text', 'search', 'email', 'url', 'tel', 'password', 'number', '']);
  function fieldMenu(field) {
    let start = null, end = null;
    try { start = field.selectionStart; end = field.selectionEnd; } catch (e) { /* type sans sélection */ }
    const ro = field.readOnly || field.disabled, hasSel = start !== null && end !== null && start !== end;
    const back = () => { field.focus({ preventScroll: true }); try { if (start !== null) field.setSelectionRange(start, end); } catch (e) {} };
    const cmd = name => () => { back(); document.execCommand(name); };
    return { items: [
      { label: 'Annuler', icon: 'undo', hint: 'Ctrl+Z', disabled: ro, run: cmd('undo') },
      { label: 'Rétablir', hint: 'Ctrl+Y', disabled: ro, run: cmd('redo') },
      '-',
      { label: 'Couper', hint: 'Ctrl+X', disabled: ro || !hasSel, run: cmd('cut') },
      { label: 'Copier', icon: 'copy', hint: 'Ctrl+C', disabled: !hasSel, run: cmd('copy') },
      { label: 'Coller', hint: 'Ctrl+V', disabled: ro || !(navigator.clipboard && navigator.clipboard.readText), run: async () => {
        try { const t = await navigator.clipboard.readText(); back(); document.execCommand('insertText', false, t); }
        catch (e) { back(); toast('Collage refusé par le navigateur : Ctrl+V', 'warn'); }
      } },
      '-',
      { label: 'Tout sélectionner', hint: 'Ctrl+A', run: () => { field.focus({ preventScroll: true }); field.select(); } },
    ] };
  }
  function linkItems(a) {
    return [
      { label: 'Ouvrir le lien', icon: 'right', run: () => { location.href = a.href; } },
      { label: 'Ouvrir dans un nouvel onglet', icon: 'arrowup', run: () => window.open(a.href, '_blank', 'noopener') },
      { label: "Copier l'adresse du lien", icon: 'link', run: () => copy(a.href, 'Adresse copiée') },
      '-',
    ];
  }
  /* Menu de la page : actions de la page (QueryMenu.page), puis navigation, thème et lien. */
  function pageItems() {
    const base = window.QUERY_BASE || '';
    const onViz = location.pathname.replace(/\/$/, '').endsWith('/visualize');
    const dark = document.documentElement.getAttribute('data-theme') === 'dark';
    return [
      ...((QueryMenu.page && QueryMenu.page()) || []),
      '-',
      { label: 'Requêtes', icon: 'list', checked: onViz ? undefined : true, disabled: !onViz, run: () => { location.href = base + '/'; } },
      { label: 'Graphiques', icon: 'chart', checked: onViz ? true : undefined, disabled: onViz, run: () => { location.href = base + '/visualize'; } },
      '-',
      { label: dark ? 'Thème clair' : 'Thème sombre', icon: 'palette', run: () => document.getElementById('theme-toggle')?.click() },
      { label: 'Copier le lien de la page', icon: 'link', run: () => copy(location.href, 'Lien copié') },
      { label: 'Retour à Acme AM Tools', icon: 'left', run: () => { location.href = '/'; } },
    ];
  }

  function onContext(e) {
    if (e.shiftKey) return;                                       // Maj + clic droit : menu du navigateur
    const target = e.target instanceof Element ? e.target : document.body;
    e.preventDefault();
    if (target.closest('.ctx-menu')) return;
    if (target.closest('.modal')) return;                         // pas de menu par-dessus une modale
    const at = (e.clientX || e.clientY) ? { x: e.clientX, y: e.clientY } : target;
    const field = target.closest('input, textarea');
    if (field && (field.tagName === 'TEXTAREA' || TEXT_INPUTS.has(field.type))) return open(at, fieldMenu(field), { trigger: field });
    const sel = (window.getSelection() || '').toString().trim();
    const selItems = sel ? [{ label: `Copier « ${short(sel)} »`, icon: 'copy', run: () => copy(sel, 'Texte copié') }, '-'] : [];
    for (let n = target; n && n !== document; n = n.parentElement) {
      for (const p of providers) {
        if (!n.matches(p.selector)) continue;
        const spec = p.provider(n, e);
        if (spec) return open(at, { ...spec, items: [...selItems, ...spec.items] }, { trigger: spec.trigger || n.closest('button, [tabindex]') || n });
      }
    }
    const a = target.closest('a[href]');
    open(at, { items: [...selItems, ...(a && !a.getAttribute('href').startsWith('#') ? linkItems(a) : []), ...pageItems()] }, { trigger: target });
  }
  document.addEventListener('contextmenu', onContext);

  window.QueryMenu = { open, close, register, copy, tidy, short, page: null, isOpen: () => !!root };
})();
