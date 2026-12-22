/* Aris Expert: service finder, contact forms, map and table of contents. No backend. */
(function () {
  'use strict';
  var root = document.documentElement;
  var still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  var EASE = 'cubic-bezier(.2,.7,.2,1)';

  /* ---------- scroll reveals: .rv blocks and the children of .rv-s, one after another ---------- */
  document.querySelectorAll('.rv-s').forEach(function (l) {
    [].forEach.call(l.children, function (c, i) { c.style.setProperty('--i', i); });
  });
  var reveal = document.querySelectorAll('.rv, .rv-s');
  if ('IntersectionObserver' in window && !still) {
    var ro = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (e.isIntersecting) { e.target.classList.add('in'); ro.unobserve(e.target); }
      });
    }, { rootMargin: '0px 0px -10% 0px' });
    reveal.forEach(function (el) { ro.observe(el); });
  } else {
    reveal.forEach(function (el) { el.classList.add('in'); });
  }
  root.classList.add('ok');

  /* ---------- opening: show the papers to bring for the situation under the pointer ---------- */
  var side = document.querySelector('.hs');
  if (side) {
    var prep = side.querySelector('.prep ul');
    var sit = document.querySelector('.sit');
    var shown = null;
    function show(a) {
      var list = (a.getAttribute('data-acte') || '').split('|').filter(Boolean);
      if (!list.length) { hide(); return; }
      if (shown !== a) {
        prep.innerHTML = '';
        list.forEach(function (t) { var li = document.createElement('li'); li.textContent = t; prep.appendChild(li); });
        shown = a;
      }
      side.classList.add('on');
    }
    function hide() { side.classList.remove('on'); }
    sit.querySelectorAll('a[data-acte]').forEach(function (a) {
      a.addEventListener('mouseenter', function () { show(a); });
      a.addEventListener('focus', function () { show(a); });
      a.addEventListener('blur', hide);
    });
    sit.addEventListener('mouseleave', hide);
  }

  /* ---------- service finder ---------- */
  var input = document.getElementById('q');
  if (input) {
    var list = document.getElementById('lista');
    var none = document.querySelector('.none');
    var rows = [].slice.call(list.children);
    var STOP = 'de la o un si cu in pe ce nu am al ale a mea meu mei mele vreau trebuie nevoie pentru din care sa ma imi am un o unei unui este sunt'.split(' ');
    function norm(s) { return s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9 ]/g, ' '); }
    rows.forEach(function (li, i) { li._words = norm(li.getAttribute('data-k')).split(/\s+/).filter(Boolean); li._i = i; });
    function hit(words, q) {
      for (var i = 0; i < words.length; i++) {
        var w = words[i];
        if (w.indexOf(q) === 0 || (w.length >= 4 && q.indexOf(w) === 0)) return true;
      }
      return false;
    }
    function run() {
      // remember where each row was, so rows can glide to their new place (FLIP)
      var move = !still && list.animate;
      if (move) rows.forEach(function (li) { li._top = li.hidden ? null : li.getBoundingClientRect().top; });
      var q = norm(input.value).split(/\s+/).filter(function (w) { return w.length > 1 && STOP.indexOf(w) < 0; });
      var shown = 0;
      rows.forEach(function (li) {
        li._score = q.length ? q.filter(function (w) { return hit(li._words, w); }).length : 1;
        li.hidden = li._score === 0;
        if (!li.hidden) shown++;
      });
      rows.slice().sort(function (a, b) { return (b._score - a._score) || (a._i - b._i); })
        .forEach(function (li) { list.appendChild(li); });
      none.hidden = shown > 0;
      if (move) rows.forEach(function (li) {
        if (li.hidden) return;
        var top = li.getBoundingClientRect().top;
        if (li._top === null) li.animate([{ opacity: 0, transform: 'translateY(14px)' }, { opacity: 1, transform: 'none' }], { duration: 380, easing: EASE });
        else if (li._top !== top) li.animate([{ transform: 'translateY(' + (li._top - top) + 'px)' }, { transform: 'none' }], { duration: 420, easing: EASE });
      });
    }
    input.addEventListener('input', run);
    input.form.addEventListener('submit', function (e) {
      e.preventDefault();
      var first = rows.filter(function (li) { return !li.hidden; }).sort(function (a, b) { return b._score - a._score; })[0];
      if (first && input.value.trim()) location.href = first.querySelector('a').href;
    });
    document.querySelectorAll('.ex button').forEach(function (b) {
      b.addEventListener('click', function () { input.value = b.textContent; run(); input.focus(); });
    });
  }

  /* ---------- forms: prepare a WhatsApp or e-mail message ---------- */
  document.querySelectorAll('form.msg').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var lines = [];
      new FormData(f).forEach(function (v, k) { if (String(v).trim()) lines.push(k + ': ' + String(v).trim()); });
      var text = 'Bună ziua,\n\n' + lines.join('\n');
      var out = f.querySelector('.out');
      out.hidden = false;
      out.innerHTML = '<p>Mesajul este pregătit. Alegeți cum îl trimiteți:</p><p>' +
        '<a href="https://wa.me/' + f.getAttribute('data-wa') + '?text=' + encodeURIComponent(text) + '" target="_blank" rel="noopener">Pe WhatsApp</a>' +
        '<a href="mailto:' + f.getAttribute('data-mail') + '?subject=' + encodeURIComponent('Solicitare de pe site') + '&body=' + encodeURIComponent(text) + '">Pe e-mail</a></p>';
      out.setAttribute('tabindex', '-1'); out.focus();
      if (typeof track === 'function') track('generate_lead');
    });
  });

  /* ---------- map: highlight a building from the list; closer view on phones ---------- */
  var svg = document.querySelector('.map svg');
  if (svg) {
    document.querySelectorAll('.near [data-h]').forEach(function (li) {
      var p = svg.querySelector('.' + li.getAttribute('data-h'));
      if (!p) return;
      li.addEventListener('mouseenter', function () { p.classList.add('on'); });
      li.addEventListener('mouseleave', function () { p.classList.remove('on'); });
    });
    var wide = svg.getAttribute('viewBox');
    var mq = matchMedia('(max-width: 900px)');
    function fit() { svg.setAttribute('viewBox', mq.matches ? '545 315 540 440' : wide); }
    fit();
    if (mq.addEventListener) mq.addEventListener('change', fit);
  }

  /* ---------- statistics: Google Analytics runs only after "Accept" ----------
     Only when <html data-ga="G-..."> is set (the "ga4_id" field in Datele biroului). The choice is kept in
     localStorage, and a one-line proof (random id, date, banner version, choice) is sent to /consimtamant,
     which the server writes to its consent log (deploy/Caddyfile). Legea 506/2004 as amended by Legea 219/2026. */
  var GA = root.getAttribute('data-ga');
  var KEY = 'aris-consimtamant', BANNER = '1';
  var ck = document.querySelector('.ck');
  function choice() { try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { return null; } }
  function remember(v) {
    var id = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now();
    var c = { alegere: v, id: id, data: new Date().toISOString(), v: BANNER };
    try { localStorage.setItem(KEY, JSON.stringify(c)); } catch (e) { /* private mode: ask again next time */ }
    try {
      fetch('/consimtamant?id=' + encodeURIComponent(id) + '&alegere=' + v + '&v=' + BANNER,
        { method: 'POST', keepalive: true, credentials: 'omit', cache: 'no-store' }).catch(function () {});
    } catch (e) { /* old browser: the choice still works */ }
  }
  function startGA() {
    if (window.gtag) { window.gtag('consent', 'update', { analytics_storage: 'granted' }); return; }
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    window.gtag('consent', 'default', { ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied', analytics_storage: 'granted' });
    window.gtag('js', new Date());
    window.gtag('config', GA);
    var s = document.createElement('script');
    s.async = true;
    s.src = 'https://www.googletagmanager.com/gtag/js?id=' + encodeURIComponent(GA);
    document.head.appendChild(s);
  }
  function stopGA() {
    if (window.gtag) window.gtag('consent', 'update', { analytics_storage: 'denied' });
    document.cookie.split(';').forEach(function (c) {
      var name = c.split('=')[0].trim();
      if (!/^_ga/.test(name)) return;
      var parts = location.hostname.split('.');
      for (var i = 0; i < parts.length - 1; i++) document.cookie = name + '=; Max-Age=0; path=/; domain=.' + parts.slice(i).join('.');
      document.cookie = name + '=; Max-Age=0; path=/';
    });
  }
  function track(name) { if (GA && window.gtag && (choice() || {}).alegere === 'da') window.gtag('event', name); }
  if (GA && ck) {
    var c0 = choice();
    if (!c0) ck.hidden = false; else if (c0.alegere === 'da') startGA();
    ck.querySelectorAll('[data-ck]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var v = btn.getAttribute('data-ck');
        remember(v);
        ck.hidden = true;
        if (v === 'da') startGA(); else stopGA();
      });
    });
    document.querySelectorAll('[data-ck-open]').forEach(function (btn) {
      btn.addEventListener('click', function () { ck.hidden = false; ck.querySelector('[data-ck]').focus(); });
    });
  }
  // what counts as a contact: calls, WhatsApp, e-mail, and a message prepared in the form
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a) return;
    var h = a.getAttribute('href');
    if (/^tel:/.test(h)) track('click_telefon');
    else if (/wa\.me\//.test(h)) track('click_whatsapp');
    else if (/^mailto:/.test(h)) track('click_email');
  });

  /* ---------- about page: mark the current section in the contents ---------- */
  var toc = [].slice.call(document.querySelectorAll('.toc ol a'));
  if (toc.length && 'IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (e.isIntersecting) toc.forEach(function (a) { a.classList.toggle('on', a.hash === '#' + e.target.id); });
      });
    }, { rootMargin: '-20% 0px -70% 0px' });
    document.querySelectorAll('.body > section').forEach(function (s) { io.observe(s); });
  }
})();
