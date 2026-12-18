/* Aris Expert: service finder, contact forms, map and table of contents. No backend. */
(function () {
  'use strict';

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
