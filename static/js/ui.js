/* Briques d'interface de la v2 : toast, modale ancrée sur son déclencheur, pulsation, libellés français, formats. */
(function () {
  /* Création d'un élément : balise, classes, texte. Partagée par toutes les pages (ui.js est chargé en premier). */
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  window.el = el;
  const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const EXIT_MS = 160;

  /* Coque commune aux pages Requêtes et Graphiques : bouton de thème (fondu croisé, choix mémorisé) et bouton de menu.
     onTheme() est appelé une fois le thème appliqué (un graphique lit ses couleurs au moment du dessin). */
  function shell({ onTheme } = {}) {
    document.getElementById('theme-toggle').addEventListener('click', () => {
      const h = document.documentElement; const dark = h.getAttribute('data-theme') !== 'dark';
      const apply = () => { if (dark) h.setAttribute('data-theme', 'dark'); else h.removeAttribute('data-theme'); if (onTheme) onTheme(); };
      if (document.startViewTransition && !reduced()) document.startViewTransition(apply); else apply();
      try { localStorage.setItem('query-theme', dark ? 'dark' : 'light'); } catch (e) {}
    });
    const sidebar = document.getElementById('sidebar');
    document.getElementById('menu-toggle').addEventListener('click', () => sidebar.classList.toggle('open'));
  }

  /* Toast : glisse depuis le bas, repart plus vite ; un seul à la fois. */
  window.toast = function (msg, kind = 'info') {
    const root = document.getElementById('toast-root'); if (!root) return;
    for (const old of root.children) dismiss(old);
    const t = el('div', 'toast ' + kind); t.setAttribute('role', 'status');
    t.append(el('span', 'dot'), el('span', '', msg));
    root.append(t);
    t._h = setTimeout(() => dismiss(t), kind === 'err' ? 6000 : 3500);
  };
  function dismiss(t) {
    if (t.classList.contains('out')) return;
    clearTimeout(t._h); t.classList.add('out');
    setTimeout(() => t.remove(), reduced() ? 0 : EXIT_MS);
  }

  /* Modale : échelle 0,95 → 1 depuis le bouton déclencheur, sortie plus courte vers lui, retirée du DOM ensuite.
     fields : [{name, label, value, multiline, options, placeholder, type}] ; résout avec les valeurs, ou null si annulée.
     type 'select' : liste fermée, options [{value, label}]. type 'swatches' : pastilles de couleur exclusives,
     options [{value, label, tone}] (tone = rang --cat-N ; sans tone, pastille « automatique » hachurée). */
  function modal({ title, text, fields = [], confirm = 'Valider', danger = false }, trigger) {
    return new Promise(resolve => {
      const back = el('div', 'modal'); back.setAttribute('role', 'dialog'); back.setAttribute('aria-modal', 'true');
      const box = el('form', 'modal-box'); box.noValidate = true;
      box.append(el('h3', '', title));
      if (text) box.append(el('p', 'modal-text', text));
      const inputs = {}, getters = {};
      for (const f of fields) {
        if (f.type === 'swatches') {
          const fs = el('fieldset', 'modal-swatches'); fs.append(el('legend', '', f.label));
          const row = el('div', 'swatch-row');
          for (const o of f.options) {
            const lab = el('label', 'swatch'); lab.title = o.label;
            const r = document.createElement('input'); r.type = 'radio'; r.name = 'modal-' + f.name; r.value = String(o.value);
            r.checked = String(f.value ?? '') === String(o.value); r.setAttribute('aria-label', o.label);
            const dot = el('span', 'swatch-dot' + (o.tone == null ? ' auto' : '')); if (o.tone != null) dot.dataset.cat = o.tone;
            lab.append(r, dot); row.append(lab);
          }
          if (!row.querySelector('input:checked')) row.querySelector('input').checked = true;
          fs.append(row); box.append(fs);
          inputs[f.name] = row.querySelector('input:checked');
          getters[f.name] = () => row.querySelector('input:checked').value;
          continue;
        }
        const lab = el('label', '', f.label);
        let inp;
        if (f.type === 'select') {
          inp = document.createElement('select');
          for (const o of f.options) { const opt = document.createElement('option'); opt.value = o.value; opt.textContent = o.label; inp.append(opt); }
          inp.value = f.value ?? '';
        } else {
          inp = document.createElement(f.multiline ? 'textarea' : 'input');
          if (!f.multiline) inp.type = 'text';
          inp.value = f.value || ''; if (f.placeholder) inp.placeholder = f.placeholder;
        }
        inp.name = f.name;
        lab.append(inp);
        // options : suggestions proposées à la saisie (datalist), la valeur reste libre
        if (f.type !== 'select' && f.options && f.options.length && !f.multiline) {
          const dl = document.createElement('datalist'); dl.id = 'modal-dl-' + f.name;
          for (const o of f.options) { const opt = document.createElement('option'); opt.value = o; dl.append(opt); }
          inp.setAttribute('list', dl.id); inp.autocomplete = 'off'; lab.append(dl);
        }
        box.append(lab); inputs[f.name] = inp; getters[f.name] = () => inp.value.trim();
      }
      const actions = el('div', 'modal-actions');
      const cancel = el('button', 'btn btn-secondary btn-sm', 'Annuler'); cancel.type = 'button';
      const ok = el('button', 'btn btn-sm ' + (danger ? 'btn-danger' : 'btn-primary'), confirm); ok.type = 'submit';
      actions.append(cancel, ok); box.append(actions); back.append(box);
      document.body.append(back);
      if (trigger && trigger.getBoundingClientRect) {
        const t = trigger.getBoundingClientRect(), b = box.getBoundingClientRect();
        box.style.transformOrigin = `${Math.round(t.left + t.width / 2 - b.left)}px ${Math.round(t.top + t.height / 2 - b.top)}px`;
      }
      requestAnimationFrame(() => requestAnimationFrame(() => back.classList.add('open')));
      const first = Object.values(inputs)[0] || ok; setTimeout(() => { first.focus(); if (first.select && first.tagName !== 'SELECT') first.select(); }, 30);
      let done = false;
      function close(value) {
        if (done) return; done = true;
        back.classList.remove('open'); back.classList.add('closing');
        document.removeEventListener('keydown', onKey, true);
        setTimeout(() => { back.remove(); if (trigger && trigger.focus) trigger.focus({ preventScroll: true }); }, reduced() ? 0 : EXIT_MS);
        resolve(value);
      }
      function onKey(e) { if (e.key === 'Escape') { e.preventDefault(); close(null); } }
      document.addEventListener('keydown', onKey, true);
      cancel.addEventListener('click', () => close(null));
      back.addEventListener('mousedown', e => { if (e.target === back) close(null); });
      box.addEventListener('submit', e => {
        e.preventDefault();
        const vals = {}; for (const [k, get] of Object.entries(getters)) vals[k] = get();
        close(vals);
      });
    });
  }

  /* Pulsation unique : relancée même si la classe est déjà posée. */
  function pulse(node) {
    if (!node) return;
    node.classList.remove('pulse'); void node.offsetWidth; node.classList.add('pulse');
    node.addEventListener('animationend', () => node.classList.remove('pulse'), { once: true });
  }
  /* Entrée : un fondu, sans décalage entre les éléments d'une liste (le rang i n'est plus employé). */
  function enter(node, i = 0) {
    node.classList.add('enter');
    node.addEventListener('animationend', () => { node.classList.remove('enter'); }, { once: true });
    return node;
  }

  /* Contrôle segmenté : options [{value, label}] ; onChange(value). */
  function seg(options, value, onChange, small = true) {
    const s = el('div', 'seg' + (small ? ' seg-sm' : ''));
    for (const o of options) {
      const b = el('button', 'seg-btn' + (o.value === value ? ' active' : ''), o.label); b.type = 'button';
      if (o.title) b.title = o.title;
      b.addEventListener('click', () => {
        if (b.classList.contains('active')) return;
        s.querySelectorAll('.seg-btn').forEach(x => x.classList.toggle('active', x === b));
        onChange(o.value);
      });
      s.append(b);
    }
    return s;
  }

  const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
  /* « 2026-11-04 » → « 4 nov. 2026 » */
  function dateLongue(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); if (!m) return iso || '';
    return `${parseInt(m[3], 10)} ${MOIS[parseInt(m[2], 10) - 1]} ${m[1]}`;
  }
  /* « 2026-11-04 » → « 04/11/2026 » (cellules de tableau) */
  function dateCourte(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || ''); return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
  }
  /* Dates relatives : jetons servis par le catalogue (« fin_mois_precedent ») et décalages « -30j », « -3m », « -1a ». */
  const OFFSET = /^-(\d{1,4})([jma])$/;
  const UNITES = { j: ['jour', 'jours'], m: ['mois', 'mois'], a: ['an', 'ans'] };
  const jetons = () => (window.QueryCatalog && QueryCatalog.data && QueryCatalog.data.date_tokens) || {};
  function estRelative(v) { return typeof v === 'string' && (v in jetons() || v === 'origine' || OFFSET.test(v)); }
  /* « fin_mois_precedent » → « fin du mois précédent », « -30j » → « il y a 30 jours », une date → « 4 nov. 2026 » */
  function dateLabel(v) {
    if (v in jetons()) return jetons()[v];
    if (v === 'origine') return 'toute la période disponible';
    const m = OFFSET.exec(v || ''); if (!m) return dateLongue(v);
    const k = parseInt(m[1], 10); return `il y a ${k} ${UNITES[m[2]][k > 1 ? 1 : 0]}`;
  }
  const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
  /* Champ de date : une date précise, ou une date relative à la date d'arrêté (début d'année, il y a 30 jours…).
     onChange(valeur) reçoit la date ISO, le jeton, ou '' ; la date que vaut une date relative s'affiche à droite,
     tirée de « resolved » (rempli par la validation) et rafraîchie sur place par majDates(). */
  /* opts.origine : début d'historique, propose « Toute la période disponible » (jeton « origine »). */
  const ORIGINE = 'origine';
  function dateField(value, onChange, resolved, title, opts = {}) {
    const box = el('span', 'date-field');
    const mode = document.createElement('select'); mode.className = 'date-mode'; mode.setAttribute('aria-label', (title || 'Date') + ' : type de date');
    if (opts.origine) mode.append(new Option('Toute la période disponible', ORIGINE));
    mode.append(new Option('Date précise', ''));
    for (const [k, lab] of Object.entries(jetons())) mode.append(new Option(cap(lab), k));
    mode.append(new Option('Il y a…', 'offset'));
    const date = document.createElement('input'); date.type = 'date'; date.className = 'input'; date.setAttribute('aria-label', title || 'Date');
    const nb = document.createElement('input'); nb.type = 'number'; nb.min = '1'; nb.max = '9999'; nb.className = 'input date-n'; nb.setAttribute('aria-label', 'Nombre');
    const unit = document.createElement('select'); unit.className = 'date-unit'; unit.setAttribute('aria-label', 'Unité');
    unit.append(new Option('jours', 'j'), new Option('mois', 'm'), new Option('ans', 'a'));
    const res = el('span', 'date-res');
    const off = OFFSET.exec(value || '');
    const estJeton = v => v in jetons() || (opts.origine && v === ORIGINE);
    mode.value = off ? 'offset' : estJeton(value) ? value : '';
    if (off) { nb.value = off[1]; unit.value = off[2]; } else { nb.value = '30'; if (!estJeton(value)) date.value = value || ''; }
    function show() {
      date.hidden = mode.value !== ''; nb.hidden = unit.hidden = mode.value !== 'offset';
      const cur = current(); res.dataset.expr = estRelative(cur) ? cur : ''; majDates(resolved, box);
    }
    function current() {
      if (mode.value === '') return date.value;
      if (mode.value === 'offset') { const k = parseInt(nb.value, 10); return k > 0 ? `-${k}${unit.value}` : ''; }
      return mode.value;
    }
    const fire = () => { show(); onChange(current()); };
    for (const c of [mode, date, nb, unit]) c.addEventListener('change', fire);
    box.append(mode, date, nb, unit, res); show();
    return box;
  }
  /* Écrit, à côté de chaque date relative affichée, la date qu'elle vaut (« = 31 oct. 2026 »). */
  function majDates(resolved, root = document) {
    root.querySelectorAll('.date-res').forEach(n => {
      const iso = n.dataset.expr && resolved && resolved[n.dataset.expr];
      n.textContent = iso ? `= ${dateLongue(iso)}` : '';
    });
  }
  function heure(isoDateTime) { const m = /T(\d{2}:\d{2})/.exec(isoDateTime || ''); return m ? m[1] : ''; }
  const nf = new Intl.NumberFormat('fr-FR');
  function n(x) { return nf.format(x); }
  function plural(k, one, many) { return `${n(k)} ${k > 1 ? (many || one + 's') : one}`; }
  /* Même chose, le nombre en chiffres mono */
  function pluralNode(k, one, many) {
    const f = document.createDocumentFragment();
    f.append(el('span', 'num', n(k)), document.createTextNode(' ' + (k > 1 ? (many || one + 's') : one)));
    return f;
  }

  /* Code couleur d'un groupe de requêtes ou de graphiques : rang de teinte 1 à 8 (jetons --cat-N de la feuille de
     style), 0 = gris pour « Autres » et les éléments sans groupe. La couleur suit le nom du groupe, pas son rang dans
     la liste : les cinq groupes métier ont une teinte fixe, un groupe libre en reçoit une d'après son nom, sauf si une
     couleur a été choisie pour le dossier (rang 0 à 8). */
  const GROUPES = ['Gestion', 'Middle office', 'Back office', 'Réglementaire & ESG', 'Commercial'];
  function groupTone(name, couleur) {
    if (couleur != null && couleur !== '') return Number(couleur);       // couleur choisie pour le dossier
    const g = String(name || '').trim(); if (!g || g === 'Autres') return 0;
    const i = GROUPES.indexOf(g); if (i >= 0) return i + 1;
    let h = 0; for (const ch of g) h = (h * 31 + ch.codePointAt(0)) >>> 0;
    return 6 + h % 3;
  }
  /* Pictogramme d'un type de graphique (16 px, au trait, couleur du texte courant). */
  const ICONS = {
    bar: '<path d="M3.5 13.5V9M8 13.5V3M12.5 13.5v-7" stroke-width="2.4"/>',
    line: '<path d="M2 11.5l3.5-4 3 2.5L14 4"/>',
    pie: '<circle cx="8" cy="8" r="5.8"/><path d="M8 2.2V8l4.4 3.8"/>',
    scatter: '<g fill="currentColor" stroke="none"><circle cx="3.6" cy="11.6" r="1.4"/><circle cx="6.8" cy="7.2" r="1.4"/><circle cx="10.4" cy="10" r="1.4"/><circle cx="12.4" cy="4.2" r="1.4"/></g>',
    histogram: '<path d="M1.8 13.5v-3h3.1v-4H8V3h3.1v5h3.1v5.5z"/>',
  };
  function chartIcon(type) {
    const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('class', 'chart-ico'); s.setAttribute('aria-hidden', 'true');
    s.innerHTML = ICONS[type] || ICONS.bar;
    return s;
  }

  /* Pictogrammes des menus (16 × 16, au trait, couleur du texte courant) : tracés de la charte, plus ceux de
     Query (exécuter, filtrer, colonnes, regrouper, image, graphique). */
  const PATHS = {
    check: 'M3 8.5 6.5 12 13 4.5', plus: 'M8 3v10M3 8h10', x: 'M4 4l8 8M12 4l-8 8',
    trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5', history: 'M2.5 8a5.5 5.5 0 1 0 1.6-3.9M2.5 2.5V5H5M8 5v3l2 1.5',
    undo: 'M5.5 3.5 2.5 6.5l3 3M2.5 6.5H10a3.5 3.5 0 0 1 0 7H7',
    link: 'M7 9a2.5 2.5 0 0 0 3.5 0l2-2a2.5 2.5 0 0 0-3.5-3.5L8 4.5M9 7a2.5 2.5 0 0 0-3.5 0l-2 2A2.5 2.5 0 0 0 7 12.5l1-1',
    list: 'M5.5 4h8M5.5 8h8M5.5 12h8M2.5 4h.01M2.5 8h.01M2.5 12h.01', info: 'M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12ZM8 7.5V11M8 5h.01',
    chevron: 'M6 4l4 4-4 4', left: 'M10 4 6 8l4 4', right: 'M6 4l4 4-4 4', up: 'M4 10l4-4 4 4', down: 'M4 6l4 4 4-4',
    palette: 'M8 14a6 6 0 1 1 6-6c0 1.7-1.3 2.5-2.5 2.5H10a1.2 1.2 0 0 0-.8 2.1c.4.5 0 1.4-1.2 1.4ZM5 7.5h.01M7.5 5h.01M10.5 6h.01',
    copy: 'M5.5 5.5h7v8h-7zM3.5 10.5v-8h7', folder: 'M2 4h4.5l1.5 1.5H14v7.5H2z', arrowup: 'M8 13V3M4 7l4-4 4 4',
    download: 'M8 2.5v8M4.5 7 8 10.5 11.5 7M3 13.5h10', edit: 'M10.5 2.5l3 3L6 13H3v-3z', play: 'M5 3.5v9l7-4.5z',
    filter: 'M2.5 3.5h11l-4.3 5v4l-2.4 1.2V8.5z', minus: 'M3.5 8h9', columns: 'M2.5 3h11v10h-11zM6.5 3v10M9.5 3v10',
    group: 'M2.5 2.5h4.5v4.5H2.5zM9 2.5h4.5v4.5H9zM2.5 9h4.5v4.5H2.5zM9 9h4.5v4.5H9z', image: 'M2.5 3.5h11v9h-11zM2.5 10.5l3-3 3 3 2-2 3 3M10.5 6.5h.01',
    chart: 'M3.5 13.5V9M8 13.5V3M12.5 13.5v-7', expand: 'M4 6l4 4 4-4M4 2.5h8', collapse: 'M4 10l4-4 4 4M4 13.5h8',
    table: 'M2.5 3h11v10h-11zM2.5 6.5h11M2.5 10h11M6.5 3v10', lock: 'M4 7.5h8v6H4zM5.5 7.5V5.5a2.5 2.5 0 0 1 5 0v2',
  };
  function icon(name, size = 14) {
    const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('width', size); s.setAttribute('height', size);
    s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor'); s.setAttribute('stroke-width', '1.6');
    s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round'); s.setAttribute('aria-hidden', 'true');
    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', PATHS[name] || ''); s.append(p);
    return s;
  }
  /* Cadenas des données sous mot de passe (source, requête ou graphique), dit aussi en toutes lettres. */
  function verrou(protection) {
    if (!protection || !protection.length) return '';
    const s = el('span', 'verrou'); s.title = 'Données MANDATES : mot de passe demandé'; s.setAttribute('role', 'img'); s.setAttribute('aria-label', s.title);
    s.append(icon('lock', 12));
    return s;
  }

  const PARAMS = {
    fonds: 'Fonds', start: 'Début', end: 'Fin', debut: 'Début', fin: 'Fin', millesime: 'Millésime', univers: 'Univers',
    champ: 'Champ', layer: 'Couche', tickers: 'Tickers', type: "Type d'opération", statut: 'Statut', commercial: 'Commercial',
    profil: 'Profil client', periode: 'Période', annee: 'Année', metrique: 'Métrique', isins: 'ISIN', cap: 'Capitalisation',
    em: 'Marchés émergents', programme: 'Programme', numero: 'Compte',
  };
  const DTYPES = { str: 'texte', float: 'nombre', int: 'entier', date: 'date', bool: 'oui/non' };
  const OPS = {
    '==': 'égal à', '!=': 'différent de', '>': 'supérieur à', '>=': 'supérieur ou égal à', '<': 'inférieur à', '<=': 'inférieur ou égal à',
    in: 'dans la liste', not_in: 'hors de la liste', contains: 'contient', is_null: 'est vide', not_null: "n'est pas vide",
  };
  const AGGS = { sum: 'somme', mean: 'moyenne', min: 'minimum', max: 'maximum', count: 'nombre', nunique: 'nombre distinct', first: 'premier', last: 'dernier' };
  const paramLabel = name => PARAMS[name] || (name.charAt(0).toUpperCase() + name.slice(1).replace(/_/g, ' '));
  /* Message du moteur rendu lisible : « esg_positions : … au 2026-11-04 » → « ESG des positions : … au 4 nov. 2026 ». */
  function lisible(msg) {
    let m = String(msg || '');
    const head = /^([a-z_]+) : /.exec(m);
    const src = head && window.QueryCatalog && QueryCatalog.source(head[1]);
    if (src) m = src.label + m.slice(head[1].length);
    return m.replace(/\b(\d{4}-\d{2}-\d{2})\b/g, d => dateLongue(d));
  }

  window.QueryUI = { shell, groupTone, chartIcon, icon, verrou, modal, pulse, enter, seg, dateLongue, dateCourte, dateLabel, dateField, majDates, estRelative, heure, n, plural, pluralNode, paramLabel, lisible, DTYPES, OPS, AGGS, reduced };
})();
