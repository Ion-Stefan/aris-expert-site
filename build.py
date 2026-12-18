#!/usr/bin/env python3
"""Builds the Aris Expert site from the files in continut/.

    python3 build.py            writes the site to site/

The texts are edited in Pages CMS (see .pages.yml) or directly in continut/.
Text fields accept **bold** and [links](/slug/); everything else is escaped.
The build stops with a message in Romanian if a required field is missing,
so a bad edit never replaces the live site.
"""
import os
import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'continut'
OUT = ROOT / 'site'
FONTS = 'https://fonts.googleapis.com/css2?family=Gelasio:wght@400;500&family=Libre+Franklin:wght@400;500;600&display=swap'


class Eroare(Exception):
    pass


def load(path):
    try:
        return json.loads(path.read_text('utf8'))
    except json.JSONDecodeError as e:
        raise Eroare(f'{path.relative_to(ROOT)} nu este un fișier JSON valid: {e}')


def need(obj, where, *keys):
    for k in keys:
        if not str(obj.get(k) or '').strip():
            raise Eroare(f'{where}: câmpul „{k}” este gol.')


def esc(s):
    return html.escape(str(s or ''), quote=True)


def inline(s, up=''):
    """Escapes text, then allows **bold** and [text](/link/)."""
    s = esc(s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)

    def link(m):
        url = m.group(2)
        if url.startswith('/'):
            url = up + url.lstrip('/')
        elif not re.match(r'(https?:|mailto:|tel:|#)', url):
            return m.group(0)
        return f'<a href="{url}">{m.group(1)}</a>'
    return re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', link, s)


def tel_href(t):
    digits = re.sub(r'\D', '', t)
    return '+40' + digits[1:] if digits.startswith('0') else '+' + digits


def todo(text, tag='p', cls=''):
    """A placeholder the office must still fill in. Shown with an amber underline."""
    if not str(text or '').strip():
        return ''
    c = f' class="{cls}"' if cls else ''
    return f'<{tag}{c} data-todo="{esc(text)}">{esc(text)}</{tag}>'


# ---------------------------------------------------------------- shared parts

def head(b, title, desc, up, path):
    robots = '' if b.get('indexare') else '<meta name="robots" content="noindex, nofollow">'
    canon = ''
    if b.get('domeniu'):
        canon = f'<link rel="canonical" href="https://{esc(b["domeniu"])}/{path}">'
    return f'''<!DOCTYPE html>
<html lang="ro">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">{robots}{canon}
<link rel="icon" href="data:,">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="{FONTS}" rel="stylesheet">
<link rel="stylesheet" href="{up}static/site.css">
<script>document.documentElement.className+=" js"</script>
</head>
'''


def header(b, up, current):
    def a(href, label, key):
        cur = ' aria-current="page"' if key == current else ''
        return f'<a href="{href}"{cur}>{label}</a>'
    return f'''<body>
<a class="skip" href="#continut">Mergeți la conținut</a>
<header class="site"><div class="w"><a class="name" href="{up or './'}">{esc(b["nume"])}</a>
<nav aria-label="Principal">{a(up + '#servicii', 'Servicii', 'servicii')}{a(up + 'despre/', 'Despre birou', 'despre')}{a(up + '#contact', 'Contact', 'contact')}</nav>
<a class="tel" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a></div></header>
'''


def footer(b, up):
    return f'''<footer class="site"><div class="w rv">
<div><p>{esc(b["firma"])}, CUI {esc(b["cui"])}</p><p>Sediu social: {esc(b["sediu_social"])}</p><p>Biroul: {esc(b["adresa"])}, {esc(b["oras"])}</p></div>
<div><p>{esc(b["credite_foto"])}</p><p>{esc(b["nume"])} este un birou privat, fără legătură cu instituțiile vecine.</p></div>
<div><p><a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a></p><p><a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a></p>{todo("Politica de confidențialitate: de adăugat înainte de lansare")}</div>
</div></footer>
<script src="{up}static/site.js"></script>
</body></html>
'''


def form(b, services, chosen=''):
    opts = ''.join(
        f'<option{" selected" if s["nume"] == chosen else ""}>{esc(s["nume"])}</option>' for s in services)
    return f'''<form class="msg" data-wa="{esc(b["whatsapp"])}" data-mail="{esc(b["email"])}">
<label>Nume<input name="Nume" autocomplete="name" required></label>
<label>Telefon<input name="Telefon" type="tel" autocomplete="tel" required></label>
<label class="f">De ce aveți nevoie<select name="Lucrarea">{opts}<option{" selected" if not chosen else ""}>Nu știu încă</option></select></label>
<label class="f">Pe scurt, situația<textarea name="Situația" rows="4"></textarea></label>
<button class="go">Pregătiți mesajul</button>
<p class="note f">Formularul pregătește un mesaj pe WhatsApp sau pe e-mail; nu trimite nimic singur. Nu trimiteți documente prin el.</p>
<div class="f out" hidden></div>
</form>'''


def write_section(sec, up, where):
    need(sec, where, 'titlu')
    rows = [r for r in sec.get('randuri') or [] if str(r).strip()]
    if not rows:
        raise Eroare(f'{where}, secțiunea „{sec["titlu"]}”: nu are niciun rând.')
    tip = sec.get('tip') or 'paragrafe'
    if tip == 'lista':
        body = '<ul class="ticks">' + ''.join(f'<li>{inline(r, up)}</li>' for r in rows) + '</ul>'
    elif tip == 'pasi':
        body = '<ol class="steps">' + ''.join(f'<li>{inline(r, up)}</li>' for r in rows) + '</ol>'
    else:
        body = ''.join(f'<p>{inline(r, up)}</p>' for r in rows)
    anchor = re.sub(r'[^a-z0-9-]', '', (sec.get('ancora') or '').lower())
    ida = f' id="{anchor}"' if anchor else ''
    cls = 'part hi rv' if sec.get('evidentiat') else 'part rv'
    return f'<section class="{cls}"{ida}><h2>{esc(sec["titlu"])}</h2><div>{body}</div></section>'


# ---------------------------------------------------------------- pages

def page_home(b, a, services, map_svg):
    up = ''
    rows = ''.join(
        f'<li data-k="{esc(s["nume"] + " " + s["pentru"] + " " + s.get("cuvinte", ""))}">'
        f'<a href="{s["slug"]}/"><b>{esc(s["nume"])}</b><span>{esc(s["pentru"])}</span><i aria-hidden="true">→</i></a></li>'
        for s in services)
    examples = ' · '.join(f'<button type="button">{esc(e)}</button>' for e in a.get('exemple') or [])
    lucru = ''.join(f'<p>{inline(p, up)}</p>' for p in a.get('lucru') or [])
    near = [('h-ca', 'Palatul de Justiție, Curtea de Apel', 'Str. Traian nr. 35C'),
            ('h-cn', 'Camera Notarilor', 'Str. Traian nr. 35'),
            ('h-ba', 'Baroul Constanța', 'Str. Traian nr. 24B'),
            ('', 'Judecătoria', 'Str. Traian nr. 33'),
            ('h-tr', 'Tribunalul', 'Str. Traian nr. 31')]
    near_html = ''.join(f'<li{f" data-h={chr(34)}{h}{chr(34)}" if h else ""}><b>{n}</b> {adr}</li>' for h, n, adr in near)
    tel2 = f'<br><a href="tel:{tel_href(b["telefon_2"])}">{esc(b["telefon_2"])}</a>' if b.get('telefon_2') else ''
    mail2 = f'<br><a href="mailto:{esc(b["email_2"])}">{esc(b["email_2"])}</a>' if b.get('email_2') else ''
    return head(b, a['titlu'], a['descriere'], up, '') + header(b, up, '') + f'''<main id="continut">
<section class="hero"><div class="t">
<h1>{esc(a["h1"])}</h1>
<p>{inline(a["intro"], up)}</p>
<p class="cta"><a class="go" href="#servicii">Alegeți lucrarea</a> <a class="go alt" href="tel:{tel_href(b["telefon"])}">Sunați</a></p>
<dl><div><dt>Telefon</dt><dd><a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a></dd></div><div><dt>Program</dt><dd>{esc(b["program"])}</dd></div><div><dt>Lucrări</dt><dd><a href="#servicii">{len(services)} tipuri, fiecare cu pagina ei</a></dd></div></dl>
</div><figure><img src="static/foto/marchiza.jpg" width="1500" height="1333" alt="Marchiză din fier forjat și sticlă deasupra unei uși de pe Strada Traian" fetchpriority="high"><figcaption class="card"><b>{esc(b["adresa"])}</b>{esc(b["oras"])}, {esc(b.get("reper"))}</figcaption></figure>
</section>
<section class="w finder" id="servicii">
<div class="fhead rv"><div><h2>{esc(a["cautare_titlu"])}</h2><p>{inline(a.get("cautare_intro", ""), up)}</p></div>
<form class="search" role="search" action="#servicii"><label for="q">Căutați lucrarea</label>
<input id="q" type="search" autocomplete="off" placeholder="de exemplu: impozit pe clădire" aria-controls="lista">
<p class="ex">De exemplu: {examples}</p></form></div>
<ul class="list rv-s" id="lista">{rows}</ul>
<p class="none" hidden aria-live="polite">Nu am găsit o lucrare potrivită. Sunați la <a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a> sau scrieți-ne mai jos ce s-a întâmplat; vă spunem ce vi se potrivește.</p>
</section>
<section class="lucru rv" id="lucru"><figure><img src="static/foto/fatade-lat.jpg" loading="lazy" width="1842" height="1035" alt="Trei clădiri istorice alăturate în Piața Ovidiu, Constanța">{f'<figcaption>{esc(a["foto_legenda"])}</figcaption>' if a.get("foto_legenda") else ""}</figure><div><h2>{esc(a["lucru_titlu"])}</h2>{lucru}<p><a href="despre/">Citiți prezentarea biroului</a></p></div></section>
<section class="w contact" id="contact">
<div class="cdet rv"><h2>Contact</h2>
<dl class="rv-s"><div><dt>Telefon</dt><dd><a class="big" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a>{tel2}</dd></div>
<div><dt>E-mail</dt><dd><a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a>{mail2}</dd></div>
<div><dt>Adresa</dt><dd>{esc(b["adresa"])}, {esc(b["oras"])}<br>{esc(b.get("reper"))}</dd></div>
<div><dt>Program</dt><dd>{esc(b["program"])}{todo(b.get("program_todo"), "span", "small")}</dd></div></dl>
<p class="links"><a href="https://wa.me/{esc(b["whatsapp"])}">Scrieți pe WhatsApp</a><a href="{esc(b["harta_google"])}" target="_blank" rel="noopener">Deschideți în Google Maps</a></p></div>
<div class="cmap rv"><div class="map">{map_svg}</div><ul class="near">{near_html}</ul></div>
</section>
<section class="w scrie rv" id="scrieti"><div><h2>Scrieți-ne</h2><p>Spuneți-ne pe scurt despre ce este vorba. Vă răspundem în timpul programului și vă spunem ce documente să pregătiți.</p></div>{form(b, services)}</section>
</main>
''' + footer(b, up)


def page_service(b, s, services, by_slug):
    up = '../'
    where = f'Serviciul „{s.get("nume") or s.get("slug")}”'
    need(s, where, 'nume', 'h1', 'intro', 'onorariu', 'primiti')
    parts = [write_section(sec, up, where) for sec in s.get('sectiuni') or []]
    docs = [d for d in s.get('documente') or [] if str(d).strip()]
    if docs:
        parts.append(write_section({'titlu': 'Ce documente pregătiți', 'tip': 'lista', 'randuri': docs}, up, where))
    parts.append(f'<section class="part rv"><h2>Ce primiți</h2><div><p>{inline(s["primiti"], up)}</p></div></section>')
    parts.append(write_section({'titlu': 'Cum lucrăm', 'tip': 'pasi', 'randuri': b.get('pasi') or []}, up, where))
    qa = [q for q in s.get('intrebari') or [] if str(q.get('intrebare') or '').strip()]
    if qa:
        items = ''.join(f'<details><summary>{esc(q["intrebare"])}</summary><p>{inline(q.get("raspuns"), up)}</p></details>' for q in qa)
        parts.append(f'<section class="part rv"><h2>Întrebări frecvente</h2><div class="faq">{items}</div></section>')
    related = [by_slug[x] for x in s.get('legate') or [] if x in by_slug and x != s['slug']]
    rel = ''
    if related:
        rel = '<section class="w rel"><h2>Alte lucrări</h2><ul class="list small rv-s">' + ''.join(
            f'<li><a href="../{r["slug"]}/"><b>{esc(r["nume"])}</b><span>{esc(r["pentru"])}</span><i aria-hidden="true">→</i></a></li>'
            for r in related) + '</ul></section>'
    return head(b, s.get('titlu') or s['nume'], s.get('descriere') or s['intro'], up, s['slug'] + '/') + header(b, up, 'servicii') + f'''<main id="continut">
<div class="w crumb"><a href="../#servicii">Servicii</a> <span aria-hidden="true">/</span> {esc(s["nume"])}</div>
<div class="w svc-top"><div><h1>{esc(s["h1"])}</h1><p class="lead">{inline(s["intro"], up)}</p>{todo(s.get("de_completat"))}</div>
<aside class="box"><h2>Onorariu</h2><p>{inline(s["onorariu"], up)}</p>{todo(s.get("onorariu_de_completat"))}
<p class="call"><a class="big" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a><a href="https://wa.me/{esc(b["whatsapp"])}">WhatsApp</a> · <a href="mailto:{esc(b["email"])}">E-mail</a></p></aside></div>
<div class="w parts">{"".join(parts)}</div>
<section class="w scrie rv" id="scrieti"><div><h2>Spuneți-ne despre ce este vorba</h2><p>Vă răspundem în timpul programului, {esc(b["program"])}, și vă spunem ce documente să pregătiți.</p></div>{form(b, services, s["nume"])}</section>
{rel}
</main>
''' + footer(b, up)


def page_about(b, d, services):
    up = '../'
    need(d, 'Pagina „Despre birou”', 'h1', 'intro')

    def num(sec, i, text, note=''):
        n = f'<p class="m">{inline(note, up)}</p>' if str(note or '').strip() else ''
        return f'<p class="p"><i>{sec}.{i}</i>{inline(text, up)}</p>{n}'
    intro = ''.join(num(1, i, x.get('text'), x.get('nota')) for i, x in enumerate(d.get('introducere') or [], 1))
    table = ''.join(
        f'<tr><th><a href="../{s["slug"]}/">{esc(s["nume"])}</a></th><td data-l="Pentru">{esc(s["pentru"])}</td><td data-l="Primiți">{inline(s["primiti"], up)}</td></tr>'
        for s in services)
    obs = ''
    for i, o in enumerate(d.get('obiective') or [], 1):
        note = f'<p class="m">{inline(o["nota"], up)}</p>' if str(o.get('nota') or '').strip() else ''
        obs += f'<div class="ob"><h3>Întrebarea {i}. {esc(o.get("intrebare"))}</h3><p><strong>Răspuns.</strong> {inline(o.get("raspuns"), up)}</p></div>{note}'
    steps = ''.join(num(4, i, t) for i, t in enumerate(b.get('pasi') or [], 1))
    concl = ''.join(num(5, i, t) for i, t in enumerate(d.get('concluzii') or [], 1))
    toc = [('introducere', '1. Introducere'), ('lucrari', '2. Lucrări'), ('intrebari', '3. Întrebări și răspunsuri'),
           ('cum', '4. Cum lucrăm'), ('concluzii', '5. Concluzii'), ('anexa', 'Anexă: solicitare')]
    toc_html = ''.join(f'<li><a href="#{k}">{v}</a></li>' for k, v in toc)
    return head(b, d.get('titlu') or 'Despre birou', d.get('descriere') or d['intro'], up, 'despre/') + header(b, up, 'despre') + f'''<main id="continut" class="doc">
<section class="cover"><h1>{esc(d["h1"])}</h1><p>{inline(d["intro"], up)}</p></section>
<nav class="toc" aria-label="Cuprins"><ol>{toc_html}</ol><a class="t" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a><a href="mailto:{esc(b["email"])}">E-mail</a></nav>
<div class="body">
<section id="introducere" class="rv"><h2>1. Introducere</h2>{intro}</section>
<section id="lucrari" class="rv"><h2>2. Lucrări</h2><table><caption>Tabelul 1. Lucrările biroului. Fiecare are o pagină cu documentele necesare și onorariul.</caption><thead><tr><th>Lucrarea</th><th>Pentru</th><th>Ce primiți</th></tr></thead><tbody>{table}</tbody></table></section>
<section id="intrebari" class="rv"><h2>3. Întrebări și răspunsuri</h2>{obs}</section>
<section id="cum" class="rv"><h2>4. Cum lucrăm</h2>{steps}</section>
<section id="concluzii" class="rv"><h2>5. Concluzii</h2>{concl}</section>
<section id="anexa" class="rv"><h2>Anexă. Solicitare de lucrare</h2>{form(b, services)}</section>
</div>
</main>
''' + footer(b, up)


def page_404(b):
    # GitHub Pages serves 404.html at whatever depth the missing address had,
    # so its links must be absolute. The workflow passes the site's base path
    # (e.g. /aris-expert-site, or empty on a custom domain) in BAZA_SITE.
    base = os.environ.get('BAZA_SITE')
    up = '' if base is None else base.rstrip('/') + '/'
    return head(b, 'Pagina nu există', 'Pagina căutată nu există.', up, '') + header(b, up, '') + f'''<main id="continut" class="w lost"><h1>Pagina nu mai există.</h1>
<p>Poate a fost mutată. Mergeți la <a href="{up or './'}">prima pagină</a> și alegeți lucrarea din listă, sau sunați la <a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a>.</p></main>
''' + footer(b, up)


# ---------------------------------------------------------------- main

def build():
    b = load(SRC / 'birou.json')
    need(b, 'Datele biroului', 'nume', 'firma', 'cui', 'adresa', 'oras', 'telefon', 'whatsapp', 'email', 'program', 'sediu_social', 'credite_foto', 'harta_google')
    a = load(SRC / 'acasa.json')
    need(a, 'Prima pagină', 'titlu', 'descriere', 'h1', 'intro', 'cautare_titlu', 'lucru_titlu')
    d = load(SRC / 'despre.json')

    services = []
    for f in sorted((SRC / 'servicii').glob('*.json')):
        s = load(f)
        need(s, f'Fișierul servicii/{f.name}', 'nume', 'pentru')
        slug = re.sub(r'[^a-z0-9-]', '', (s.get('slug') or f.stem).lower())
        if slug in ('despre', 'static'):
            raise Eroare(f'servicii/{f.name}: adresa „{slug}” este rezervată.')
        s['slug'] = slug
        services.append(s)
    if not services:
        raise Eroare('Nu există niciun serviciu în continut/servicii.')
    slugs = [s['slug'] for s in services]
    dup = {x for x in slugs if slugs.count(x) > 1}
    if dup:
        raise Eroare(f'Două servicii au aceeași adresă: {", ".join(sorted(dup))}.')
    services.sort(key=lambda s: (float(s.get('ordine') or 999), s['nume']))
    by_slug = {s['slug']: s for s in services}

    map_svg = (ROOT / 'sabloane' / 'harta.svg').read_text('utf8').strip()

    pages = {'index.html': page_home(b, a, services, map_svg),
             'despre/index.html': page_about(b, d, services),
             '404.html': page_404(b)}
    for s in services:
        pages[f'{s["slug"]}/index.html'] = page_service(b, s, services, by_slug)

    tmp = ROOT / 'site.tmp'
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(ROOT / 'static', tmp / 'static')
    for name, text in pages.items():
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp / name).write_text(text, 'utf8')
    (tmp / '.nojekyll').touch()
    if b.get('domeniu'):
        dom = b['domeniu'].strip().strip('/')
        (tmp / 'CNAME').write_text(dom + '\n')
        urls = [''] + ['despre/'] + [s['slug'] + '/' for s in services]
        (tmp / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + ''.join(
            f'<url><loc>https://{dom}/{u}</loc></url>\n' for u in urls) + '</urlset>\n')
        robots = f'User-agent: *\nAllow: /\nSitemap: https://{dom}/sitemap.xml\n' if b.get('indexare') else 'User-agent: *\nAllow: /\n'
        (tmp / 'robots.txt').write_text(robots)
    if OUT.exists():
        shutil.rmtree(OUT)
    tmp.rename(OUT)
    print(f'Site generat în {OUT.relative_to(ROOT)}/: {len(pages)} pagini, {len(services)} servicii.')


if __name__ == '__main__':
    try:
        build()
    except Eroare as e:
        print(f'Eroare: {e}', file=sys.stderr)
        sys.exit(1)
