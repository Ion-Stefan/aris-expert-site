/* Panoul de administrare Aris Expert. Fără biblioteci; formularele vin din cms/schema.json.
   Tot textul introdus de oameni ajunge în pagină prin textContent (el()), niciodată ca HTML. */
'use strict';
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const MARCAJ = /\[(?:DE [A-ZĂÂÎȘȚ]+|NUME)[^\]]*\](?!\()/;
  const FARA_UNELTE = new Set(['descriere', 'cuvinte']);
  const S = { u: null, csrf: '', schema: [], servicii: [], stare: null, murdar: false, foto: null, salveaza: null };

  // ------------------------------------------------------------ helpers
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (['value', 'checked', 'disabled', 'selected', 'type', 'name', 'placeholder', 'rows', 'min', 'step', 'multiple', 'accept', 'required', 'autocomplete', 'open', 'title', 'id', 'maxLength'].includes(k)) e[k] = v;
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat(Infinity)) if (k != null && k !== false) e.append(k instanceof Node ? k : String(k));
    return e;
  }
  const curat = kids => kids.flat(Infinity).filter(k => k != null && k !== false);
  const pune = (n, ...kids) => n.append(...curat(kids));
  const inlocuieste = (n, ...kids) => n.replaceChildren(...curat(kids));
  const btn = (text, onclick, cls = '', attrs = {}) => el('button', { type: 'button', class: 'b ' + cls, onclick, ...attrs }, text);
  const gol = v => v == null || (typeof v === 'string' && !v.trim()) || (Array.isArray(v) && !v.length);
  const clone = o => JSON.parse(JSON.stringify(o));
  const dataRo = iso => {
    if (!iso) return '';
    const d = new Date(iso);
    return d.toLocaleString('ro-RO', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  };
  const ora = () => new Date().toLocaleTimeString('ro-RO', { hour: '2-digit', minute: '2-digit' });
  const slugify = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60).replace(/-+$/, '');
  const plural = (n, unu, multe) => n === 1 ? `1 ${unu}` : `${n} ${n >= 20 ? 'de ' : ''}${multe}`;

  async function api(metoda, url, corp, antete = {}) {
    const h = { ...antete };
    if (metoda === 'POST') h['X-CSRF'] = S.csrf;
    let body;
    if (corp instanceof Blob) { body = corp; h['Content-Type'] = 'application/octet-stream'; }
    else if (corp !== undefined) { body = JSON.stringify(corp); h['Content-Type'] = 'application/json'; }
    let r;
    try { r = await fetch('/admin/api/' + url, { method: metoda, headers: h, body, credentials: 'same-origin' }); }
    catch { throw Object.assign(new Error('Nu se poate ajunge la server. Verificați conexiunea la internet.'), { status: 0, erori: [] }); }
    let d = null;
    try { d = await r.json(); } catch { /* fără corp */ }
    if (r.status === 401 && !['sesiune', 'autentificare', 'parola'].includes(url)) {
      S.murdar = false;
      ecranLogin('Sesiunea a expirat. Intrați din nou în cont.');
      throw Object.assign(new Error('Intrați din nou în cont.'), { status: 401, erori: [] });
    }
    if (!r.ok) throw Object.assign(new Error((d && d.eroare) || 'A apărut o eroare.'), { status: r.status, erori: (d && d.erori) || [] });
    return d;
  }

  let toastT;
  function toast(msg, eroare = false) {
    const t = $('#toast');
    t.textContent = msg;
    t.className = 'on' + (eroare ? ' err' : '');
    clearTimeout(toastT);
    toastT = setTimeout(() => { t.className = ''; }, eroare ? 7000 : 3500);
  }

  function dialog({ titlu, continut, butoane = [{ text: 'Închide', val: null }], lat = false }) {
    return new Promise(rezolva => {
      const dc = el('div', { class: 'dc' }, el('h2', {}, titlu), continut);
      const dj = el('div', { class: 'dj' });
      const d = el('dialog', { class: lat ? 'lat' : '' }, dc, dj);
      let terminat = false;
      const gata = v => { if (terminat) return; terminat = true; d.close(); d.remove(); rezolva(v); };
      for (const b of butoane) {
        const e = btn(b.text, async () => {
          if (!b.actiune) return gata(b.val);
          e.disabled = true;
          try { const r = await b.actiune(dc); if (r !== false) gata(r === undefined ? b.val : r); }
          finally { e.disabled = false; }
        }, b.cls || '');
        dj.append(e);
      }
      d.addEventListener('cancel', e => { e.preventDefault(); gata(null); });
      document.body.append(d);
      d.showModal();
      const f = $('input,textarea,select', dc);
      if (f) f.focus();
    });
  }
  const confirma = (titlu, text, da = 'Da', cls = 'p') => dialog({
    titlu, continut: el('p', {}, text), butoane: [{ text: 'Anulează', val: false }, { text: da, val: true, cls }]
  });

  // ------------------------------------------------------------ login and password
  function ecranLogin(mesaj) {
    window.removeEventListener('hashchange', navigare);
    const err = el('p', { class: 'msg mut' }, mesaj || '');
    const email = el('input', { type: 'email', id: 'em', autocomplete: 'username', required: true });
    const parola = el('input', { type: 'password', id: 'pw', autocomplete: 'current-password', required: true });
    const trimite = el('button', { type: 'submit', class: 'b p' }, 'Intrați');
    const form = el('form', {
      onsubmit: async e => {
        e.preventDefault();
        trimite.disabled = true;
        err.textContent = '';
        try {
          const r = await api('POST', 'autentificare', { email: email.value, parola: parola.value });
          S.u = r.utilizator; S.csrf = r.csrf;
          if (S.u.schimba_parola) ecranParolaNoua(parola.value); else porneste();
        } catch (x) { err.textContent = x.message; err.className = 'msg'; trimite.disabled = false; parola.select(); }
      }
    },
    el('div', { class: 'marca' }, 'Aris Expert'), el('h1', {}, 'Administrarea site-ului'),
    el('label', { for: 'em' }, 'E-mail'), email, el('label', { for: 'pw' }, 'Parola'), parola, trimite,
    el('div', { class: 'camp' }, err),
    el('p', { class: 'mic mut' }, 'Ați uitat parola? Cereți administratorului o parolă temporară nouă.'));
    $('#app').replaceChildren(el('div', { class: 'login' }, form));
    email.focus();
  }

  function campuriParola(cuVeche) {
    const veche = el('input', { type: 'password', id: 'pv', autocomplete: 'current-password' });
    const noua = el('input', { type: 'password', id: 'pn', autocomplete: 'new-password' });
    const rep = el('input', { type: 'password', id: 'pr', autocomplete: 'new-password' });
    const parti = [
      cuVeche ? [el('label', { for: 'pv' }, 'Parola actuală'), veche] : [],
      el('label', { for: 'pn' }, 'Parola nouă'), el('p', { class: 'mic mut' }, 'Cel puțin 10 caractere. O frază de câteva cuvinte e ușor de ținut minte și greu de ghicit.'), noua,
      el('label', { for: 'pr' }, 'Repetați parola nouă'), rep];
    const valori = () => {
      if (noua.value !== rep.value) throw new Error('Cele două parole noi nu sunt la fel.');
      return { veche: veche.value, noua: noua.value };
    };
    return { parti, valori, veche };
  }

  function ecranParolaNoua(temporara) {
    const f = campuriParola(!temporara);
    const err = el('p', { class: 'msg' });
    const ok = el('button', { type: 'submit', class: 'b p' }, 'Salvează parola');
    $('#app').replaceChildren(el('div', { class: 'login' }, el('form', {
      onsubmit: async e => {
        e.preventDefault(); err.textContent = ''; ok.disabled = true;
        try {
          const v = f.valori();
          await api('POST', 'parola', { veche: temporara || v.veche, noua: v.noua });
          S.u.schimba_parola = false;
          toast('Parola a fost schimbată.');
          porneste();
        } catch (x) { err.textContent = x.message; ok.disabled = false; }
      }
    }, el('div', { class: 'marca' }, 'Aris Expert'), el('h1', {}, 'Alegeți o parolă'),
    el('p', { class: 'mut' }, 'Ați intrat cu o parolă temporară. Alegeți acum parola dumneavoastră.'),
    f.parti, ok, el('div', { class: 'camp' }, err))));
    $('#pn').focus();
  }

  // ------------------------------------------------------------ frame
  function cadru() {
    const nav = el('nav', { 'aria-label': 'Meniu' },
      el('a', { href: '#/', 'data-r': '' }, 'Panou'),
      el('div', { class: 'grup' }, 'Conținut'),
      S.schema.map(s => el('a', { href: `#/s/${s.id}`, 'data-r': `s/${s.id}` }, el('span', {}, s.eticheta), el('span', { class: 'cnt', hidden: true, 'data-cnt': s.id }))),
      el('div', { class: 'grup' }, 'Site'),
      el('a', { href: '#/fotografii', 'data-r': 'fotografii' }, 'Fotografii'),
      el('a', { href: '#/istoric', 'data-r': 'istoric' }, 'Istoric'),
      S.u.rol === 'admin' ? el('a', { href: '#/utilizatori', 'data-r': 'utilizatori' }, 'Utilizatori') : null);
    const side = el('aside', { class: 'side' },
      el('div', { class: 'marca' }, 'Aris Expert'), el('div', { class: 'sub' }, 'Administrarea site-ului'), nav,
      el('div', { class: 'jos' }, el('b', {}, S.u.nume), el('span', { class: 'mut' }, S.u.rol === 'admin' ? 'administrator' : 'editor'), el('br'),
        el('a', { href: '#/cont' }, 'Contul meu'),
        el('button', { type: 'button', onclick: iesire }, 'Ieșire')));
    const top = el('header', { class: 'top' },
      btn('☰ Meniu', () => $('.app').classList.toggle('meniu-on'), 'mic meniu'),
      el('div', { class: 'fir', id: 'fir' }),
      el('span', { class: 'st', id: 'st' }),
      el('a', { class: 'b', id: 'lnk-prev', href: '/admin/previzualizare/', target: '_blank', rel: 'noopener' }, 'Previzualizare ↗'),
      el('button', { type: 'button', class: 'b p', id: 'btn-pub', onclick: publica }, 'Publică'));
    $('#app').replaceChildren(el('div', { class: 'app' }, side, el('div', { class: 'main' }, top, el('main', { class: 'cont', id: 'cont' }))));
    side.addEventListener('click', e => { if (e.target.closest('a')) $('.app').classList.remove('meniu-on'); });
  }

  function fir(...parti) {
    const f = $('#fir');
    if (!f) return;
    f.replaceChildren(...parti.flatMap((p, i) => [i ? ' › ' : '', Array.isArray(p) ? el('a', { href: p[1] }, p[0]) : p]));
    document.title = (typeof parti.at(-1) === 'string' ? parti.at(-1) : 'Administrare') + ' · Aris Expert';
  }

  function seteazaPrev(pagina) {
    const a = $('#lnk-prev');
    if (a) a.href = '/admin/previzualizare/' + (pagina || '');
  }

  async function reimprospateaza() {
    try { S.stare = await api('GET', 'stare'); } catch { return; }
    const n = S.stare.nepublicate.length;
    const st = $('#st');
    if (st) {
      st.textContent = n ? `${plural(n, 'modificare nepublicată', 'modificări nepublicate')}` : 'Totul este publicat';
      st.className = 'st' + (n ? ' amber' : '');
    }
    const b = $('#btn-pub');
    if (b) {
      b.replaceChildren('Publică', n ? el('span', { class: 'n' }, n) : '');
      b.disabled = !n;
    }
    const pe = {};
    for (const g of S.stare.note) if (!g.ciorna) pe[g.sectiune] = (pe[g.sectiune] || 0) + g.note.length;
    for (const c of $$('[data-cnt]')) {
      const k = pe[c.dataset.cnt] || 0;
      c.hidden = !k;
      c.textContent = k;
      c.title = k ? `${k} de completat` : '';
    }
  }

  async function iesire() {
    if (S.murdar && !confirm('Aveți modificări nesalvate. Ieșiți fără să le salvați?')) return;
    S.murdar = false;
    try { await api('POST', 'iesire', {}); } catch { /* oricum */ }
    S.u = null;
    ecranLogin('Ați ieșit din cont.');
  }

  // ------------------------------------------------------------ routing
  let hashAnterior = location.hash;
  function navigare() {
    if (S.murdar && location.hash !== hashAnterior) {
      if (!confirm('Aveți modificări nesalvate. Plecați fără să le salvați?')) {
        history.replaceState(null, '', hashAnterior || '#/');
        return;
      }
      S.murdar = false;
    }
    hashAnterior = location.hash;
    arata();
  }
  window.addEventListener('beforeunload', e => { if (S.murdar) { e.preventDefault(); e.returnValue = ''; } });
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && S.salveaza) { e.preventDefault(); S.salveaza(); }
  });

  async function arata() {
    const [cale, q] = location.hash.replace(/^#\/?/, '').split('?');
    const p = cale.split('/').filter(Boolean);
    const params = new URLSearchParams(q || '');
    for (const a of $$('.side nav a')) {
      const r = a.dataset.r;
      a.classList.toggle('on', r === '' ? p.length === 0 : (cale === r || cale.startsWith(r + '/')));
    }
    S.salveaza = null;
    seteazaPrev('');
    const cont = $('#cont');
    cont.className = 'cont';
    inlocuieste(cont, el('p', { class: 'incarca' }, 'Se încarcă…'));
    window.scrollTo(0, 0);
    try {
      if (!p.length) await panou();
      else if (p[0] === 's' && p[1]) {
        const s = S.schema.find(x => x.id === p[1]);
        if (!s) throw new Error('Secțiunea nu există.');
        if (s.tip === 'fisier') await editor(s, null, params.get('camp'));
        else if (p[2]) await editor(s, p[2], params.get('camp'));
        else await colectie(s);
      }
      else if (p[0] === 'fotografii') await fotografii();
      else if (p[0] === 'istoric' && p[1]) await versiune(p[1]);
      else if (p[0] === 'istoric') await istoric();
      else if (p[0] === 'utilizatori') await utilizatori();
      else if (p[0] === 'cont') contulMeu();
      else throw new Error('Pagina nu există.');
    } catch (x) {
      if (x.status === 401) return;
      inlocuieste(cont, el('div', { class: 'card err' }, el('h2', {}, 'Nu s-a putut deschide pagina'), el('p', {}, x.message), el('a', { href: '#/' }, 'Înapoi la panou')));
    }
  }

  // ------------------------------------------------------------ dashboard
  async function panou() {
    fir('Panou');
    await reimprospateaza();
    const st = S.stare;
    const cont = $('#cont');
    const parti = [el('div', { class: 'cap' }, el('h1', {}, `Bună ziua, ${S.u.nume.split(' ')[0]}`))];

    const prev = st.previzualizare || {};
    if (prev.ok === false) {
      parti.push(el('div', { class: 'card err' }, el('h2', {}, 'Ultima modificare are o problemă'),
        el('p', {}, 'Previzualizarea nu s-a putut genera, iar publicarea nu va merge până nu rezolvați problema:'),
        el('pre', { class: 'eroare' }, prev.eroare || '')));
    }
    if (st.public && st.public.ok === false) {
      parti.push(el('div', { class: 'card err' }, el('h2', {}, 'Site-ul public nu s-a putut genera'),
        el('p', {}, 'Vizitatorii văd în continuare ultima versiune bună. Mesajul pentru administrator:'),
        el('pre', { class: 'eroare' }, st.public.eroare || '')));
    }

    // unpublished changes
    const n = st.nepublicate.length;
    const ch = el('div', { class: 'card' + (n ? ' amb' : '') });
    if (!n) {
      ch.append(el('h2', {}, 'Totul este publicat'),
        el('p', { class: 'mut' }, st.ultima ? `Ultima publicare: ${dataRo(st.ultima.data)}, de ${st.ultima.autor}.` : ''));
    } else {
      ch.append(el('h2', {}, plural(n, 'modificare nepublicată', 'modificări nepublicate')),
        el('p', {}, 'Le vedeți în previzualizare. Vizitatorii le văd după ce apăsați „Publică”.'),
        el('ul', { class: 'lst' }, st.nepublicate.map(x => el('li', {},
          el('div', { class: 't' }, x.sectiune && x.sectiune !== 'fotografii'
            ? el('a', { href: x.id ? `#/s/${x.sectiune}/${x.id}` : `#/s/${x.sectiune}` }, x.eticheta)
            : el('a', { href: '#/fotografii' }, x.eticheta)),
          el('span', { class: 'tag ' + (x.tip === 'sters' ? 'err' : x.tip === 'nou' ? 'ok' : 'amb') }, { nou: 'nou', sters: 'șters', modificat: 'modificat' }[x.tip]),
          btn('Renunță', () => renunta(x.fisier, x.eticheta), 'mic l')))),
        el('div', { class: 'rand' }, btn('Ce s-a schimbat?', arataDiferente), btn('Publică', publica, 'p'),
          btn('Renunță la toate', () => renunta(null), 'd')));
    }

    // google
    const g = st.google;
    const gc = el('div', { class: 'card' }, el('h2', {}, 'Google'));
    if (g.indexare) gc.append(el('p', {}, el('span', { class: 'tag ok' }, 'Site-ul apare în Google'), ' '),
      el('p', { class: 'mut' }, 'Publicarea se oprește dacă apare o notă galbenă pe o pagină publică.'));
    else {
      gc.append(el('p', {}, el('span', { class: 'tag' }, 'Ascuns de Google'), ' ', el('span', { class: 'mut' }, 'până la lansare')));
      if (!g.domeniu) gc.append(el('p', { class: 'mut' }, 'Domeniul site-ului nu este completat încă.'));
      const rest = st.note.filter(x => !x.ciorna).reduce((a, x) => a + x.note.length, 0);
      if (rest) gc.append(el('p', {}, `Mai sunt ${plural(rest, 'loc de completat', 'locuri de completat')} (lista „De completat”). După aceea, administratorul poate bifa „Site-ul apare în Google”.`));
      else if (g.note_site) gc.append(el('p', {}, `Pe paginile publice mai apar ${plural(g.note_site, 'notă galbenă', 'note galbene')}. Deschideți previzualizarea și căutați textul subliniat cu galben.`));
      else gc.append(el('p', {}, 'Nu mai sunt note galbene pe paginile publice. ',
        S.u.rol === 'admin' ? el('a', { href: '#/s/birou?camp=indexare' }, 'Bifați „Site-ul apare în Google”') : 'Administratorul poate porni apariția în Google.', '.'));
    }
    if (g.domeniu) gc.append(el('p', { class: 'mic' }, 'Site-ul public: ', el('a', { href: `https://${g.domeniu}/`, target: '_blank', rel: 'noopener' }, g.domeniu + ' ↗')));

    // checklist
    const publice = st.note.filter(x => !x.ciorna);
    const ciorne = st.note.filter(x => x.ciorna);
    const total = publice.reduce((a, x) => a + x.note.length, 0);
    const nc = el('div', { class: 'card note' }, el('h2', {}, 'De completat'));
    if (!total) nc.append(el('p', {}, 'Nu mai este nimic de completat pe paginile publice.'));
    else nc.append(el('p', { class: 'mut' }, `${plural(total, 'loc marcat', 'locuri marcate')} cu galben pe site. Apăsați pe un rând ca să ajungeți direct la câmp.`));
    const grup = (x, deschis) => el('details', { open: deschis },
      el('summary', {}, el('span', {}, x.titlu), el('span', { class: 'tag amb' }, x.note.length)),
      el('ul', {}, x.note.map(nt => el('li', {}, el('a', { href: `#/s/${x.sectiune}${x.id ? '/' + x.id : ''}?camp=${encodeURIComponent(nt.cale)}` },
        el('b', {}, nt.text), el('small', {}, nt.unde.join(' › ')))))));
    publice.forEach((x, i) => nc.append(grup(x, i < 2)));
    if (ciorne.length) {
      const k = ciorne.reduce((a, x) => a + x.note.length, 0);
      nc.append(el('h3', { class: 'mut mic' }, `În articolele ciornă (nu apar pe site): ${k}`));
      ciorne.forEach(x => nc.append(grup(x, false)));
    }

    const lateral = [gc];
    if (prev.avertismente && prev.avertismente.length) {
      lateral.push(el('div', { class: 'card' }, el('h2', {}, 'Linkuri de verificat'),
        el('p', { class: 'mut mic' }, 'Aceste linkuri duc la pagini care nu există:'),
        el('ul', { class: 'mic' }, prev.avertismente.map(a => el('li', {}, a)))));
    }
    if (st.oglinda && st.oglinda.activa && st.oglinda.ok === false) {
      lateral.push(el('div', { class: 'card err' }, el('h2', {}, 'Copia de siguranță'), el('p', {}, 'Ultima copie a istoricului nu a reușit. Anunțați administratorul.')));
    }
    parti.push(ch, el('div', { class: 'grid2' }, nc, el('div', {}, lateral)));
    inlocuieste(cont, ...parti);
  }

  async function renunta(fisier, eticheta) {
    const ok = await confirma(fisier ? 'Renunțați la modificare?' : 'Renunțați la toate modificările?',
      fisier ? `„${eticheta}” revine la versiunea publicată.` : 'Toate modificările nepublicate se pierd. Site-ul public nu se schimbă.',
      'Renunță', 'd');
    if (!ok) return;
    try { await api('POST', 'renunta', fisier ? { fisier } : {}); toast('Gata.'); }
    catch (x) { toast(x.message, true); }
    S.foto = null;
    arata();
    reimprospateaza();
  }

  // ------------------------------------------------------------ diffs and publishing
  function randDif(f) {
    const titlu = f.sectiune && f.sectiune !== 'fotografii'
      ? el('a', { href: f.id ? `#/s/${f.sectiune}/${f.id}` : `#/s/${f.sectiune}` }, f.eticheta) : f.eticheta;
    return el('div', { class: 'dif' },
      el('h3', {}, titlu, el('span', { class: 'tag ' + (f.tip === 'sters' ? 'err' : f.tip === 'nou' ? 'ok' : 'amb') }, { nou: 'nou', sters: 'șters', modificat: 'modificat' }[f.tip])),
      f.campuri.length ? el('table', {}, el('tbody', {}, f.campuri.map(c => el('tr', {},
        el('td', {}, c.unde.join(' › ')),
        el('td', {}, c.vechi ? el('del', {}, c.vechi) : '', c.nou ? el('ins', {}, c.nou) : ''))))) : null);
  }

  async function arataDiferente() {
    let dif;
    try { dif = await api('GET', 'diferente'); } catch (x) { return toast(x.message, true); }
    await dialog({ titlu: 'Ce s-a schimbat față de site-ul public', lat: true, continut: dif.length ? dif.map(randDif) : el('p', {}, 'Nimic.') });
  }

  async function publica() {
    if (S.murdar) {
      toast('Salvați întâi modificările din pagina deschisă.', true);
      return;
    }
    let dif;
    try { dif = await api('GET', 'diferente'); } catch (x) { return toast(x.message, true); }
    if (!dif.length) return toast('Nu există modificări de publicat.');
    const mesaj = el('input', { type: 'text', id: 'pmsg', placeholder: 'De exemplu: prețuri noi la evaluări (opțional)', maxLength: 200 });
    const err = el('div');
    const ok = await dialog({
      titlu: 'Publicați modificările?', lat: true,
      continut: [el('p', {}, 'După publicare, vizitatorii văd imediat paginile noi. Orice versiune se poate readuce din Istoric.'),
        el('div', { class: 'camp' }, el('label', { for: 'pmsg' }, 'Ce ați schimbat (opțional, apare în Istoric)'), mesaj),
        err, el('h3', { class: 'sect' }, 'Modificările'), dif.map(randDif)],
      butoane: [{ text: 'Anulează', val: false }, {
        text: 'Publică', cls: 'p', actiune: async dc => {
          err.replaceChildren();
          try {
            const r = await api('POST', 'publica', { mesaj: mesaj.value });
            return r;
          } catch (x) {
            err.replaceChildren(el('div', { class: 'card err' }, el('h2', {}, 'Nu s-a publicat'), el('pre', { class: 'eroare' }, x.message)));
            dc.scrollTop = 0;
            return false;
          }
        }
      }]
    });
    if (ok) {
      toast('Publicat. Site-ul s-a actualizat.');
      await reimprospateaza();
      arata();
    }
  }

  // ------------------------------------------------------------ collections
  async function colectie(s) {
    fir([s.eticheta, `#/s/${s.id}`]);
    const { elemente } = await api('GET', `continut/${s.id}`);
    const cont = $('#cont');
    const rand = e => el('tr', { class: 'clic', onclick: ev => { if (!ev.target.closest('a')) location.hash = `#/s/${s.id}/${e.id}`; } },
      el('td', {}, el('a', { class: 'titlu', href: `#/s/${s.id}/${e.id}` }, e.titlu), e.nepublicat ? el('span', { class: 'punct', title: 'modificări nepublicate' }) : '',
        el('div', { class: 'mic mut' }, s.stare ? `/ghid/${e.slug}/` : e.sub)),
      s.stare ? el('td', {}, el('span', { class: 'tag ' + (e.stare === 'publicat' ? 'ok' : '') }, e.stare === 'publicat' ? 'publicat' : 'ciornă')) : null,
      el('td', { class: 'mut mic ascuns-mobil' }, s.stare ? (e.sub ? `verificat ${e.sub}` : '') : `/${e.slug}/`));
    inlocuieste(cont, 
      el('div', { class: 'cap' }, el('h1', {}, s.eticheta), el('a', { class: 'b p', href: `#/s/${s.id}/nou` }, '+ ' + s.nou)),
      s.id === 'ghid' ? el('p', { class: 'mut' }, 'Articolele „ciornă” se văd numai în previzualizare. Schimbați starea în „Publicat” și apăsați „Publică” ca să apară pe site.') : null,
      s.id === 'servicii' ? el('p', { class: 'mut' }, 'Ordinea din listă se schimbă din câmpul „Poziția în listă” al fiecărui serviciu.') : null,
      el('table', { class: 'tabel' }, el('thead', {}, el('tr', {}, el('th', {}, s.id === 'ghid' ? 'Articol' : 'Serviciu'), s.stare ? el('th', {}, 'Stare') : null, el('th', { class: 'ascuns-mobil' }, s.stare ? 'Verificat' : 'Adresa'))),
        el('tbody', {}, elemente.map(rand))));
  }

  function implicite(s, existente) {
    const d = {};
    for (const c of s.campuri) {
      if (c.tip === 'titlu') continue;
      if (c.implicit !== undefined) d[c.nume] = c.implicit;
      else if (['lista', 'obiecte', 'alegeri'].includes(c.tip)) d[c.nume] = [];
    }
    if (s.id === 'servicii') d.ordine = Math.max(0, ...existente.map(e => Number(e.ordine) || 0)) + 1;
    if (s.id === 'ghid') d.verificat = new Date().toISOString().slice(0, 10);
    return d;
  }

  // ------------------------------------------------------------ editor
  async function editor(s, eid, campTinta) {
    const nou = eid === 'nou';
    let date, versiune = null, publicat = true;
    if (s.tip === 'fisier') ({ date, versiune } = await api('GET', `continut/${s.id}`));
    else if (nou) { const { elemente } = await api('GET', `continut/${s.id}`); date = implicite(s, elemente); publicat = false; }
    else ({ date, versiune, publicat } = await api('GET', `continut/${s.id}/${eid}`));
    if (s.campuri.some(c => c.tip === 'foto') && !S.foto) S.foto = await api('GET', 'fotografii');

    const model = clone(date);
    const titluEl = () => (s.tip === 'colectie' ? (model[s.titlu] || (nou ? s.nou : eid)) : s.eticheta);
    fir([s.eticheta, `#/s/${s.id}`], ...(s.tip === 'colectie' ? [nou ? s.nou : String(model[s.titlu] || eid)] : []));
    const pagina = () => s.pagina.replace('{slug}', model.slug || eid || '');
    seteazaPrev(nou ? '' : pagina());

    const stare = el('div', { class: 's' }, nou ? 'Pagină nouă, nesalvată.' : publicat ? 'Nicio modificare.' : 'Nepublicat încă.');
    const marcheaza = () => {
      if (!S.murdar) { S.murdar = true; stare.textContent = 'Modificări nesalvate'; stare.className = 's murdar'; }
    };
    const ctx = { marcheaza, nou, model, slugAtins: !nou };
    const form = el('div', { class: 'form' });
    campuri(s.campuri, model, '', form, ctx);

    // new items: fill the address from the title until the address is edited by hand
    if (nou) {
      form.addEventListener('input', e => {
        const camp = e.target.closest('.camp');
        if (!camp) return;
        if (camp.dataset.cale === 'slug') ctx.slugAtins = true;
        if (camp.dataset.cale === s.titlu && !ctx.slugAtins) {
          model.slug = slugify(e.target.value);
          const i = $('[data-cale="slug"] input', form);
          if (i) i.value = model.slug;
        }
      });
    }

    const avertizare = el('div');
    const salvare = el('button', { type: 'button', class: 'b p', onclick: () => salveaza() }, 'Salvează');
    let ocupat = false;
    async function salveaza() {
      if (ocupat) return;
      ocupat = true; salvare.disabled = true;
      stare.textContent = 'Se salvează…'; stare.className = 's';
      $$('.gresit', form).forEach(x => { x.classList.remove('gresit'); $('.msg', x)?.remove(); });
      try {
        const url = s.tip === 'fisier' ? `continut/${s.id}` : nou ? `continut/${s.id}/nou` : `continut/${s.id}/${eid}`;
        const r = await api('POST', url, { date: model, versiune });
        versiune = r.versiune;
        S.murdar = false;
        stare.textContent = `Salvat la ${ora()} · se vede pe site după „Publică”`;
        if (r.previzualizare && r.previzualizare.ok === false) {
          avertizare.replaceChildren(el('div', { class: 'card err' }, el('h2', {}, 'Salvat, dar previzualizarea are o problemă'),
            el('p', {}, 'Rezolvați problema înainte de publicare:'), el('pre', { class: 'eroare' }, r.previzualizare.eroare)));
        } else avertizare.replaceChildren();
        if (s.id === 'servicii') { const sc = await api('GET', 'schema'); S.servicii = sc.servicii; }
        toast('Salvat. Vizitatorii îl văd după ce apăsați „Publică”.');
        reimprospateaza();
        if (nou) { location.hash = `#/s/${s.id}/${r.id}`; return; }
        reincarcaPrev();
      } catch (x) {
        stare.textContent = 'Nesalvat: ' + x.message; stare.className = 's murdar';
        if (x.erori && x.erori.length) arataErori(form, x.erori);
        toast(x.message, true);
      } finally { ocupat = false; salvare.disabled = false; }
    }
    S.salveaza = salveaza;

    const unelte = [salvare];
    if (!nou) unelte.push(btn('Anulează', async () => {
      if (!S.murdar || await confirma('Anulați modificările?', 'Pagina revine la ultima salvare.', 'Anulează modificările', 'd')) { S.murdar = false; arata(); }
    }, 'l'));
    if (s.tip === 'colectie' && !nou) unelte.push(btn('Șterge', async () => {
      if (!await confirma('Ștergeți pagina?', `„${titluEl()}” dispare din site după „Publică”. O puteți readuce din Istoric.`, 'Șterge', 'd')) return;
      try { await api('POST', `sterge/${s.id}/${eid}`, {}); S.murdar = false; toast('Pagina a fost ștearsă din ciornă.'); reimprospateaza(); location.hash = `#/s/${s.id}`; }
      catch (x) { toast(x.message, true); }
    }, 'd'));

    // side preview
    const cuPrev = localStorage.getItem('aris-prev') === '1' && !nou;
    const iframe = el('iframe', { title: 'Previzualizare', src: 'about:blank' });
    const prev = el('div', { class: 'prev' + (localStorage.getItem('aris-prev-mobil') === '1' ? ' mobil' : '') },
      el('div', { class: 'pbar' }, el('span', {}, 'Previzualizare (ciorna salvată)'),
        btn('Telefon / ecran mare', () => { prev.classList.toggle('mobil'); localStorage.setItem('aris-prev-mobil', prev.classList.contains('mobil') ? '1' : '0'); }, 'mic l'),
        el('a', { class: 'b mic l', href: '/admin/previzualizare/' + pagina(), target: '_blank', rel: 'noopener' }, 'Tab nou ↗')),
      iframe);
    function reincarcaPrev() {
      if (!prev.isConnected) return;
      let y = 0;
      try { y = iframe.contentWindow.scrollY; } catch { /* */ }
      const url = '/admin/previzualizare/' + pagina();
      iframe.addEventListener('load', () => { try { iframe.contentWindow.scrollTo(0, y); } catch { /* */ } }, { once: true });
      if (iframe.getAttribute('src') === url) iframe.contentWindow.location.reload(); else iframe.src = url;
    }
    const ed = el('div', { class: 'ed' + (cuPrev ? ' cu-prev' : '') }, el('div', {}, avertizare, form, el('div', { class: 'salvare' }, stare, unelte, el('kbd', { class: 'ascuns-mobil', title: 'Ctrl+S salvează' }, 'Ctrl+S'))));
    const comutaPrev = btn(cuPrev ? 'Ascunde previzualizarea' : 'Previzualizare alături', () => {
      const on = !ed.classList.contains('cu-prev');
      ed.classList.toggle('cu-prev', on);
      localStorage.setItem('aris-prev', on ? '1' : '0');
      comutaPrev.textContent = on ? 'Ascunde previzualizarea' : 'Previzualizare alături';
      if (on) { ed.append(prev); reincarcaPrev(); } else prev.remove();
    }, '', { disabled: nou });
    if (cuPrev) ed.append(prev);

    const cont = $('#cont');
    cont.className = 'cont' + (cuPrev ? ' lat' : '');
    comutaPrev.addEventListener('click', () => cont.classList.toggle('lat', ed.classList.contains('cu-prev')));
    const sub = s.tip === 'colectie' && !nou ? el('p', { class: 'mut' }, 'Adresa: ', el('a', { href: '/admin/previzualizare/' + pagina(), target: '_blank', rel: 'noopener' }, '/' + pagina()), publicat ? '' : ' · nepublicată încă') : null;
    inlocuieste(cont, el('div', { class: 'cap' }, el('div', {}, el('h1', {}, titluEl()), sub), el('div', { class: 'rand' }, comutaPrev)), ed);
    if (cuPrev) reincarcaPrev();
    if (campTinta) mergiLaCamp(form, campTinta);
  }

  function arataErori(form, erori) {
    let primul = null;
    for (const e of erori) {
      let c = $(`[data-cale="${CSS.escape(e.cale)}"]`, form);
      let cale = e.cale;
      while (!c && cale.includes('.')) { cale = cale.slice(0, cale.lastIndexOf('.')); c = $(`[data-cale="${CSS.escape(cale)}"]`, form); }
      if (!c) continue;
      c.classList.add('gresit');
      if (!$('.msg', c)) c.append(el('div', { class: 'msg' }, e.mesaj));
      deschideParinti(c);
      primul = primul || c;
    }
    if (primul) primul.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  function deschideParinti(n) {
    for (let p = n.parentElement; p; p = p.parentElement) if (p.classList && p.classList.contains('ob')) p.classList.add('deschis');
  }

  function mergiLaCamp(form, cale) {
    let c = $(`[data-cale="${CSS.escape(cale)}"]`, form);
    let x = cale;
    while (!c && x.includes('.')) { x = x.slice(0, x.lastIndexOf('.')); c = $(`[data-cale="${CSS.escape(x)}"]`, form); }
    if (!c) return;
    deschideParinti(c);
    if (c.classList.contains('ob')) c.classList.add('deschis');
    requestAnimationFrame(() => {
      c.scrollIntoView({ behavior: 'smooth', block: 'center' });
      const i = $('input:not([type=checkbox]),textarea,select', c) || $('input', c);
      if (i) setTimeout(() => i.focus({ preventScroll: true }), 400);
      c.classList.add('clipeste');
      setTimeout(() => c.classList.remove('clipeste'), 1800);
    });
  }

  // ------------------------------------------------------------ fields
  function areNota(c, v) {
    if (c.nota) return !gol(v);
    if ('gol' in c && gol(v)) return true;
    if (typeof v === 'string') return MARCAJ.test(v);
    return false;
  }

  function campuri(lista, obj, cale, parinte, ctx) {
    for (const c of lista) {
      if (c.tip === 'titlu') { parinte.append(el('h3', { class: 'sect' }, c.eticheta)); continue; }
      parinte.append(camp(c, obj, cale, ctx));
    }
  }

  let idN = 0;
  function camp(c, obj, cale, ctx) {
    const k = c.nume;
    const id = 'c' + (++idN);
    const w = el('div', { class: 'camp', 'data-cale': cale + k });
    const blocat = c.doar_admin && S.u.rol !== 'admin';
    const cnt = c.max_recomandat ? el('span', { class: 'cnt' }) : null;
    const actualizeaza = () => {
      w.classList.toggle('todo', areNota(c, obj[k]));
      if (cnt) {
        const n = String(obj[k] || '').length;
        cnt.textContent = `${n} / ${c.max_recomandat}`;
        cnt.classList.toggle('peste', n > c.max_recomandat);
      }
    };
    const schimba = v => { obj[k] = v; actualizeaza(); ctx.marcheaza(); };
    const eticheta = (tag = 'label') => el(tag, tag === 'label' ? { for: id, class: '' } : { class: 'et' },
      el('span', {}, c.eticheta, c.obligatoriu ? el('span', { class: 'obl', title: 'obligatoriu' }, ' *') : '', el('span', { class: 'semn' }, 'de completat'),
        blocat ? el('span', { class: 'blocat' }, ' · doar administratorul') : ''), cnt);
    const desc = c.descriere ? el('p', { class: 'desc' }, c.descriere) : null;

    switch (c.tip) {
      case 'text': {
        pune(w, eticheta(), desc, el('input', { type: 'text', id, value: obj[k] ?? '', disabled: blocat, oninput: e => schimba(e.target.value) }));
        break;
      }
      case 'paragraf': {
        const ta = el('textarea', { id, rows: 3, value: obj[k] ?? '', disabled: blocat, oninput: e => schimba(e.target.value) });
        pune(w, eticheta(), desc, FARA_UNELTE.has(k) ? null : unelteText(ta), ta);
        break;
      }
      case 'numar':
        pune(w, eticheta(), desc, el('input', { type: 'number', id, step: 'any', value: obj[k] ?? '', disabled: blocat, oninput: e => schimba(e.target.value === '' ? null : Number(e.target.value)) }));
        break;
      case 'data':
        pune(w, eticheta(), desc, el('input', { type: 'date', id, value: obj[k] ?? '', disabled: blocat, oninput: e => schimba(e.target.value) }));
        break;
      case 'bifa':
        pune(w, el('label', { class: 'bifa' }, el('input', { type: 'checkbox', id, checked: !!obj[k], disabled: blocat, onchange: e => schimba(e.target.checked) }),
          el('span', {}, c.eticheta, blocat ? el('span', { class: 'blocat' }, ' · doar administratorul') : '')), desc);
        break;
      case 'alegere': {
        const opt = c.optiuni ? c.optiuni : S.servicii;
        const sel = el('select', { id, disabled: blocat, onchange: e => schimba(e.target.value) },
          el('option', { value: '' }, c.obligatoriu ? '— alegeți —' : '— nimic —'),
          opt.map(o => el('option', { value: o.v, selected: obj[k] === o.v }, o.e)));
        if (obj[k] && !opt.some(o => o.v === obj[k])) sel.append(el('option', { value: obj[k], selected: true }, `${obj[k]} (nu mai există)`));
        pune(w, eticheta(), desc, sel);
        break;
      }
      case 'alegeri': {
        const opt = c.optiuni ? c.optiuni : S.servicii;
        const val = new Set(Array.isArray(obj[k]) ? obj[k] : []);
        const box = el('div', { class: 'bife', role: 'group' });
        const limiteaza = () => { if (c.max) for (const i of $$('input', box)) i.disabled = blocat || (!i.checked && val.size >= c.max); };
        for (const o of opt) {
          box.append(el('label', {}, el('input', {
            type: 'checkbox', checked: val.has(o.v), disabled: blocat, onchange: e => {
              if (e.target.checked) val.add(o.v); else val.delete(o.v);
              schimba(opt.map(x => x.v).filter(x => val.has(x)));
              limiteaza();
            }
          }), o.e));
        }
        limiteaza();
        pune(w, eticheta('div'), desc, c.max ? el('p', { class: 'desc' }, `Cel mult ${c.max}.`) : null, box);
        break;
      }
      case 'lista':
        if (!Array.isArray(obj[k])) obj[k] = [];
        pune(w, eticheta('div'), desc, lista(c, obj[k], cale + k, ctx, actualizeaza, blocat));
        break;
      case 'obiecte':
        if (!Array.isArray(obj[k])) obj[k] = [];
        pune(w, eticheta('div'), desc, obiecte(c, obj[k], cale + k, ctx));
        break;
      case 'foto':
        if (!obj[k] || typeof obj[k] !== 'object') obj[k] = { fisier: '', alt: '', legenda: '' };
        pune(w, eticheta('div'), desc, campFoto(obj[k], ctx));
        break;
      default:
        pune(w, eticheta(), el('p', { class: 'desc' }, `(câmp de tipul „${c.tip}”)`));
    }
    actualizeaza();
    return w;
  }

  function unelteText(ta) {
    const inlocuieste = (fn) => {
      const a = ta.selectionStart, b = ta.selectionEnd;
      const sel = ta.value.slice(a, b);
      const r = fn(sel);
      if (r == null) return;
      ta.setRangeText(r, a, b, 'end');
      ta.dispatchEvent(new Event('input', { bubbles: true }));
      ta.focus();
    };
    return el('div', { class: 'unelte' },
      el('button', { type: 'button', title: 'Îngroșat: **text**', onclick: () => inlocuieste(s => `**${s || 'text'}**`) }, el('b', {}, 'B')),
      el('button', {
        type: 'button', title: 'Link: [text](/adresa/)', onclick: () => inlocuieste(s => {
          const u = prompt('Adresa linkului. Pentru o pagină de pe site: /evaluare-imobiliara/ . Pentru alt site: https://…', '/');
          return u ? `[${s || 'text'}](${u.trim()})` : null;
        })
      }, 'Link'),
      el('span', { class: 'aj' }, '**îngroșat** · [text](/adresa/)'));
  }

  function actiuni(arr, i, refa, eticheta) {
    const muta = (d) => { const j = i + d; [arr[i], arr[j]] = [arr[j], arr[i]]; refa(j); };
    return el('div', { class: 'act' },
      el('button', { type: 'button', title: 'Mută mai sus', 'aria-label': `${eticheta}: mută mai sus`, disabled: i === 0, onclick: e => { e.stopPropagation(); muta(-1); } }, '↑'),
      el('button', { type: 'button', title: 'Mută mai jos', 'aria-label': `${eticheta}: mută mai jos`, disabled: i === arr.length - 1, onclick: e => { e.stopPropagation(); muta(1); } }, '↓'),
      el('button', {
        type: 'button', class: 'x', title: 'Șterge', 'aria-label': `${eticheta}: șterge`, onclick: async e => {
          e.stopPropagation();
          const v = arr[i];
          const plin = typeof v === 'string' ? v.trim() : Object.values(v || {}).some(x => !gol(x) && x !== false);
          if (plin && !await confirma('Ștergeți rândul?', 'Textul dispare după ce salvați.', 'Șterge', 'd')) return;
          arr.splice(i, 1); refa(null);
        }
      }, '×'));
  }

  function lista(c, arr, cale, ctx, actualizeazaParinte, blocat) {
    const box = el('div');
    const lung = c.rand === 'paragraf';
    function refa(focus) {
      box.replaceChildren();
      arr.forEach((v, i) => {
        const inp = el(lung ? 'textarea' : 'input', {
          ...(lung ? { rows: 2 } : { type: 'text' }), value: v, disabled: blocat, 'aria-label': `${c.eticheta}, rândul ${i + 1}`,
          oninput: e => { arr[i] = e.target.value; r.classList.toggle('todo', MARCAJ.test(e.target.value)); ctx.marcheaza(); actualizeazaParinte(); }
        });
        const r = el('div', { class: 'rnd' + (MARCAJ.test(v) ? ' todo' : ''), 'data-cale': `${cale}.${i}` }, el('span', { class: 'mut' }, i + 1), inp, blocat ? null : actiuni(arr, i, j => { ctx.marcheaza(); refa(j); }, `Rândul ${i + 1}`));
        box.append(r);
        if (focus === i) setTimeout(() => inp.focus());
      });
      if (!blocat) box.append(btn('+ Adaugă rând', () => { arr.push(''); ctx.marcheaza(); refa(arr.length - 1); }, 'mic adauga'));
      actualizeazaParinte();
    }
    refa(null);
    return box;
  }

  function rezumat(c, item, i) {
    const k = c.rezumat || c.campuri.find(x => x.tip === 'text')?.nume;
    const v = String((item && item[k]) || '').replace(/\*\*/g, '').trim();
    return v ? (v.length > 90 ? v.slice(0, 90) + '…' : v) : '';
  }

  function areNotaObiect(campuri, item) {
    for (const c of campuri) {
      if (c.tip === 'titlu') continue;
      const v = item?.[c.nume];
      if (areNota(c, v)) return true;
      if (c.tip === 'lista' && (v || []).some(x => MARCAJ.test(x))) return true;
      if (c.tip === 'obiecte' && (v || []).some(x => areNotaObiect(c.campuri, x))) return true;
    }
    return false;
  }

  function obiecte(c, arr, cale, ctx) {
    const box = el('div');
    const deschise = new Set();
    function refa(focus) {
      box.replaceChildren();
      arr.forEach((item, i) => {
        const rz = el('span', { class: 'rz' });
        const corp = el('div', { class: 'ob-c' });
        const card = el('div', { class: 'ob' + (deschise.has(item) || focus === i ? ' deschis' : ''), 'data-cale': `${cale}.${i}` });
        const actual = () => {
          const t = rezumat(c, item, i);
          rz.textContent = t || '(gol)';
          rz.classList.toggle('gol', !t);
          card.classList.toggle('todo', areNotaObiect(c.campuri, item));
        };
        const cap = el('div', {
          class: 'oh', role: 'button', tabindex: '0', 'aria-expanded': String(card.classList.contains('deschis')),
          onclick: () => { card.classList.toggle('deschis'); const d = card.classList.contains('deschis'); cap.setAttribute('aria-expanded', String(d)); if (d) deschise.add(item); else deschise.delete(item); },
          onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); cap.click(); } }
        }, el('span', { class: 'nr' }, i + 1), rz, actiuni(arr, i, j => { ctx.marcheaza(); refa(j); }, `${c.eticheta} ${i + 1}`));
        campuri(c.campuri, item, `${cale}.${i}.`, corp, ctx);
        corp.addEventListener('input', actual);
        corp.addEventListener('change', actual);
        card.append(cap, corp);
        box.append(card);
        actual();
        if (focus === i) { deschise.add(item); setTimeout(() => $('input,textarea,select', corp)?.focus()); }
      });
      box.append(btn('+ Adaugă', () => {
        const nou = {};
        for (const x of c.campuri) if (['lista', 'alegeri'].includes(x.tip)) nou[x.nume] = [];
        arr.push(nou); ctx.marcheaza(); refa(arr.length - 1);
      }, 'mic adauga'));
    }
    refa(null);
    return box;
  }

  function miniatura(fisier) {
    if (!fisier) return '';
    const stem = fisier.replace(/\.[a-z]+$/, '');
    const f = (S.foto || []).find(x => x.stem === stem);
    return f ? f.miniatura : `/admin/api/foto/${fisier}`;
  }

  function campFoto(o, ctx) {
    const mini = el('div', { class: 'mini', role: 'img', 'aria-label': o.alt || 'fotografia aleasă' });
    const arataMini = () => { const u = miniatura(o.fisier); mini.style.backgroundImage = u ? `url("${u}")` : ''; };
    arataMini();
    const alt = el('input', { type: 'text', value: o.alt || '', oninput: e => { o.alt = e.target.value; ctx.marcheaza(); } });
    const leg = el('input', { type: 'text', value: o.legenda || '', oninput: e => { o.legenda = e.target.value; ctx.marcheaza(); } });
    return el('div', { class: 'foto' }, mini, el('div', { class: 'fc' },
      el('div', {}, btn('Alegeți altă fotografie', async () => {
        const f = await alegeFoto(o.fisier);
        if (f) { o.fisier = f; ctx.marcheaza(); arataMini(); }
      }, 'mic')),
      el('div', {}, el('label', {}, 'Ce se vede în fotografie (pentru cei care nu o văd și pentru Google)'), alt),
      el('div', {}, el('label', {}, 'Text sub fotografie (opțional)'), leg)));
  }

  // ------------------------------------------------------------ photos
  async function incarcaFisier(file) {
    let blob = file, nume = file.name || 'foto.jpg';
    const heic = /\.(heic|heif)$/i.test(nume) || /heic|heif/i.test(file.type);
    if (heic || file.size > 12e6) {
      try {
        const bmp = await createImageBitmap(file);
        const sc = Math.min(1, 2400 / Math.max(bmp.width, bmp.height));
        const cv = el('canvas');
        cv.width = Math.round(bmp.width * sc); cv.height = Math.round(bmp.height * sc);
        cv.getContext('2d').drawImage(bmp, 0, 0, cv.width, cv.height);
        blob = await new Promise(r => cv.toBlob(r, 'image/jpeg', 0.9));
        nume = nume.replace(/\.[^.]+$/, '') + '.jpg';
      } catch {
        if (heic) throw new Error('Fotografia este în formatul HEIC (iPhone) și acest browser nu o poate deschide. Trimiteți-o ca JPG sau încărcați-o din Safari.');
      }
    }
    if (blob.size > 25e6) throw new Error('Fotografia este prea mare (peste 25 MB).');
    return api('POST', 'fotografii', blob, { 'X-Nume-Fisier': encodeURIComponent(nume) });
  }

  function zonaIncarcare(dupa) {
    const input = el('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif', multiple: true });
    const text = el('p', {}, 'Trageți fotografiile aici sau ', el('button', { type: 'button', class: 'b mic', onclick: () => input.click() }, 'alegeți din calculator'));
    const z = el('div', { class: 'incarcare' }, text, el('p', { class: 'mic mut' }, 'JPG, PNG sau WebP, cel puțin 1000 de pixeli lățime. Se micșorează singure pentru site.'), input);
    const trimite = async files => {
      for (const f of files) {
        text.firstChild.textContent = `Se încarcă ${f.name}… `;
        try { const r = await incarcaFisier(f); toast('Fotografia a fost încărcată.'); S.foto = null; await dupa(r.fisier); }
        catch (x) { toast(x.message, true); }
      }
      text.firstChild.textContent = 'Trageți fotografiile aici sau ';
    };
    input.addEventListener('change', () => { trimite([...input.files]); input.value = ''; });
    z.addEventListener('dragover', e => { e.preventDefault(); z.classList.add('peste'); });
    z.addEventListener('dragleave', () => z.classList.remove('peste'));
    z.addEventListener('drop', e => { e.preventDefault(); z.classList.remove('peste'); trimite([...e.dataTransfer.files].filter(f => /^image\//.test(f.type) || /\.hei[cf]$/i.test(f.name))); });
    return z;
  }

  async function alegeFoto(curent) {
    let ales = curent;
    const grila = el('div', { class: 'galerie' });
    async function refa() {
      S.foto = await api('GET', 'fotografii');
      grila.replaceChildren(...S.foto.map(f => {
        const b = el('button', {
          type: 'button', class: 'poza' + (f.fisier === ales ? ' ales' : ''), onclick: () => {
            ales = f.fisier; $$('.poza', grila).forEach(x => x.classList.remove('ales')); b.classList.add('ales');
          }
        }, el('div', { class: 'img' }), el('div', { class: 'pi' }, el('b', {}, f.stem), el('span', { class: 'mut' }, `${f.latime} px`)));
        $('.img', b).style.backgroundImage = `url("${f.miniatura}")`;
        return b;
      }));
    }
    await refa();
    const r = await dialog({
      titlu: 'Alegeți fotografia', lat: true,
      continut: [zonaIncarcare(async f => { ales = f; await refa(); }), grila],
      butoane: [{ text: 'Anulează', val: null }, { text: 'Folosește fotografia aleasă', cls: 'p', actiune: () => ales || false }]
    });
    return r && r !== curent ? r : null;
  }

  async function fotografii() {
    fir('Fotografii');
    const grila = el('div', { class: 'galerie' });
    async function refa() {
      S.foto = await api('GET', 'fotografii');
      grila.replaceChildren(...S.foto.map(f => {
        const img = el('div', { class: 'img' });
        img.style.backgroundImage = `url("${f.miniatura}")`;
        return el('div', { class: 'poza' }, img, el('div', { class: 'pi' },
          el('b', {}, f.stem), el('span', { class: 'mut' }, `${f.latime} px lățime`),
          f.folosita.length ? el('span', {}, 'Folosită la: ', f.folosita.join('; ')) : el('span', { class: 'mut' }, 'Nefolosită'),
          f.sursa === 'inclusa' ? el('span', {}, el('span', { class: 'tag' }, 'inclusă în site')) : null,
          f.sursa === 'incarcata' && !f.folosita.length ? el('div', { class: 'rand' }, btn('Șterge', async () => {
            if (!await confirma('Ștergeți fotografia?', 'Fotografia dispare din bibliotecă.', 'Șterge', 'd')) return;
            try { await api('POST', 'fotografii/sterge', { fisier: f.fisier }); toast('Ștearsă.'); refa(); reimprospateaza(); }
            catch (x) { toast(x.message, true); }
          }, 'mic d')) : null));
      }));
    }
    await refa();
    inlocuieste($('#cont'), el('div', { class: 'cap' }, el('h1', {}, 'Fotografii')),
      el('p', { class: 'mut' }, 'Încărcați fotografiile aici, apoi alegeți-le în pagina unde apar (de exemplu Prima pagină › Fotografia din deschidere). Folosiți numai fotografii făcute de dumneavoastră sau pentru care aveți dreptul de folosire.'),
      zonaIncarcare(async () => { await refa(); reimprospateaza(); }), grila);
  }

  // ------------------------------------------------------------ history
  async function istoric() {
    fir('Istoric');
    const lst = await api('GET', 'istoric');
    inlocuieste($('#cont'), el('div', { class: 'cap' }, el('h1', {}, 'Istoric')),
      el('p', { class: 'mut' }, 'Fiecare publicare rămâne aici. Puteți vedea ce s-a schimbat și puteți readuce o versiune mai veche.'),
      el('table', { class: 'tabel' }, el('thead', {}, el('tr', {}, el('th', {}, 'Ce s-a publicat'), el('th', { class: 'ascuns-mobil' }, 'Cine'), el('th', {}, 'Când'))),
        el('tbody', {}, lst.map(v => el('tr', { class: 'clic', onclick: () => { location.hash = `#/istoric/${v.sha}`; } },
          el('td', {}, el('a', { class: 'titlu', href: `#/istoric/${v.sha}` }, v.mesaj), v.actuala ? el('span', {}, ' ', el('span', { class: 'tag ok' }, 'pe site acum')) : ''),
          el('td', { class: 'ascuns-mobil' }, v.autor), el('td', { class: 'mut' }, dataRo(v.data)))))));
  }

  async function versiune(sha) {
    fir(['Istoric', '#/istoric'], 'Versiune');
    const [v, lst] = await Promise.all([api('GET', `istoric/${sha}`), api('GET', 'istoric')]);
    const actuala = lst[0] && lst[0].sha === sha;
    inlocuieste($('#cont'), 
      el('div', { class: 'cap' }, el('div', {}, el('h1', {}, v.mesaj), el('p', { class: 'mut' }, `${v.autor}, ${dataRo(v.data)}`)),
        actuala ? el('span', { class: 'tag ok' }, 'pe site acum') : btn('Readu această versiune', async () => {
          if (!await confirma('Readuceți această versiune?', 'Textele de atunci intră în ciornă, în locul celor de acum. Modificările nepublicate se pierd. Verificați previzualizarea, apoi apăsați „Publică”.', 'Readu versiunea')) return;
          try { await api('POST', `istoric/${sha}/readu`, {}); toast('Versiunea este în ciornă. Verificați și publicați.'); await reimprospateaza(); location.hash = '#/'; }
          catch (x) { toast(x.message, true); }
        }, 'p')),
      el('div', { class: 'card' }, el('h2', {}, 'Ce s-a schimbat în această publicare'), v.fisiere.length ? v.fisiere.map(randDif) : el('p', {}, 'Nimic.')));
  }

  // ------------------------------------------------------------ users
  function arataParola(titlu, email, parola) {
    return dialog({
      titlu, continut: [el('p', {}, `Parola temporară pentru ${email}:`), el('div', { class: 'parola' }, parola),
        el('p', {}, 'Copiați-o acum: nu se mai afișează. La prima intrare, panoul cere o parolă nouă.'),
        el('p', { class: 'mut mic' }, 'Trimiteți adresa panoului și parola pe canale diferite (de exemplu adresa pe e-mail, parola prin telefon sau WhatsApp).')],
      butoane: [{ text: 'Copiază parola', actiune: async () => { try { await navigator.clipboard.writeText(parola); toast('Copiată.'); } catch { toast('Selectați parola și copiați-o.', true); } return false; } },
        { text: 'Am copiat-o', cls: 'p', val: true }]
    });
  }

  async function utilizatori() {
    fir('Utilizatori');
    const lst = await api('GET', 'utilizatori');
    const email = el('input', { type: 'email', id: 'ue', autocomplete: 'off' });
    const nume = el('input', { type: 'text', id: 'un', autocomplete: 'off' });
    const rol = el('select', { id: 'ur' }, el('option', { value: 'editor' }, 'Editor: textele, fotografiile, publicarea'), el('option', { value: 'admin' }, 'Administrator: și conturile, domeniul, Google'));
    inlocuieste($('#cont'), el('div', { class: 'cap' }, el('h1', {}, 'Utilizatori')),
      el('table', { class: 'tabel' }, el('thead', {}, el('tr', {}, el('th', {}, 'Cine'), el('th', {}, 'Rol'), el('th', { class: 'ascuns-mobil' }, 'Ultima intrare'), el('th', {}, ''))),
        el('tbody', {}, lst.map(u => el('tr', {},
          el('td', {}, el('b', {}, u.nume), el('div', { class: 'mic mut' }, u.email), u.schimba_parola ? el('span', { class: 'tag amb' }, 'parolă temporară') : ''),
          el('td', {}, el('select', {
            disabled: u.id === S.u.id, 'aria-label': `Rolul lui ${u.nume}`, onchange: async e => {
              try { await api('POST', `utilizatori/${u.id}`, { actiune: 'rol', rol: e.target.value }); toast('Rol schimbat.'); }
              catch (x) { toast(x.message, true); utilizatori(); }
            }
          }, el('option', { value: 'editor', selected: u.rol === 'editor' }, 'editor'), el('option', { value: 'admin', selected: u.rol === 'admin' }, 'administrator'))),
          el('td', { class: 'mut mic ascuns-mobil' }, u.ultima_intrare ? dataRo(u.ultima_intrare) : 'niciodată'),
          el('td', {}, el('div', { class: 'rand' },
            btn('Parolă nouă', async () => {
              if (!await confirma('Parolă temporară nouă?', `${u.nume} va trebui să intre cu parola nouă și să o schimbe.`, 'Generează')) return;
              try { const r = await api('POST', `utilizatori/${u.id}`, { actiune: 'reseteaza' }); await arataParola('Parolă nouă', u.email, r.parola); utilizatori(); }
              catch (x) { toast(x.message, true); }
            }, 'mic'),
            u.id === S.u.id ? null : btn('Șterge', async () => {
              if (!await confirma('Ștergeți contul?', `${u.nume} nu va mai putea intra în panou. Istoricul modificărilor rămâne.`, 'Șterge', 'd')) return;
              try { await api('POST', `utilizatori/${u.id}`, { actiune: 'sterge' }); toast('Cont șters.'); utilizatori(); }
              catch (x) { toast(x.message, true); }
            }, 'mic d'))))))),
      el('div', { class: 'card' }, el('h2', {}, 'Adăugați un cont'),
        el('form', {
          class: 'form0', onsubmit: async e => {
            e.preventDefault();
            try { const r = await api('POST', 'utilizatori', { email: email.value, nume: nume.value, rol: rol.value }); await arataParola('Cont creat', r.utilizator.email, r.parola); utilizatori(); }
            catch (x) { toast(x.message, true); }
          }
        },
        el('div', { class: 'grid2' }, el('div', { class: 'camp' }, el('label', { for: 'un' }, 'Numele'), nume), el('div', { class: 'camp' }, el('label', { for: 'ue' }, 'E-mail'), email)),
        el('div', { class: 'camp' }, el('label', { for: 'ur' }, 'Rolul'), rol),
        el('p', {}, el('button', { type: 'submit', class: 'b p' }, 'Creează contul')))));
  }

  function contulMeu() {
    fir('Contul meu');
    const f = campuriParola(true);
    const err = el('p', { class: 'msg' });
    inlocuieste($('#cont'), el('div', { class: 'cap' }, el('h1', {}, 'Contul meu')),
      el('div', { class: 'card' }, el('p', {}, el('b', {}, S.u.nume), el('br'), S.u.email, el('br'), el('span', { class: 'mut' }, S.u.rol === 'admin' ? 'administrator' : 'editor'))),
      el('div', { class: 'card login0' }, el('h2', {}, 'Schimbați parola'), el('form', {
        onsubmit: async e => {
          e.preventDefault(); err.textContent = '';
          try { await api('POST', 'parola', f.valori()); toast('Parola a fost schimbată. Celelalte sesiuni au fost închise.'); contulMeu(); }
          catch (x) { err.textContent = x.message; }
        }
      }, f.parti.map(p => Array.isArray(p) ? p : [p]).flat().map(x => x.tagName === 'INPUT' ? el('div', { class: 'camp' }, x) : x),
      el('p', {}, el('button', { type: 'submit', class: 'b p' }, 'Schimbă parola')), el('div', { class: 'camp' }, err))));
  }

  // ------------------------------------------------------------ start
  async function porneste() {
    const sc = await api('GET', 'schema');
    S.schema = sc.sectiuni; S.servicii = sc.servicii;
    cadru();
    window.removeEventListener('hashchange', navigare);
    window.addEventListener('hashchange', navigare);
    hashAnterior = location.hash;
    await arata();
    reimprospateaza();
  }

  (async () => {
    try {
      const s = await api('GET', 'sesiune');
      S.u = s.utilizator; S.csrf = s.csrf;
    } catch { return ecranLogin(); }
    if (S.u.schimba_parola) return ecranParolaNoua(null);
    porneste();
  })();
})();
