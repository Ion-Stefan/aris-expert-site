#!/usr/bin/env python3
"""Builds the Aris Expert site from the files in continut/.

    python3 build.py                   local preview in site/ (drafts included, hidden from Google)
    python3 build.py --previzualizare  the GitHub Pages preview (drafts included, always hidden from Google)
    python3 build.py --productie       the public site for the VPS (no drafts; needs "domeniu"; when
                                       "indexare" is on, it refuses to build while placeholders remain)
    python3 build.py --iesire DIR      write somewhere other than site/
    python3 build.py --continut DIR    read the texts from another folder (the admin panel's copy)
    python3 build.py --raport FILE     also write the pages, placeholders and broken links as JSON

The texts are edited in the admin panel (cms/server.py, at /admin on the server) or directly in
continut/. Photos uploaded in the panel live in <continut>/foto, next to the texts.
Text fields accept **bold**, [links](/slug/) and [DE CONFIRMAT: ...] placeholders; everything else
is escaped. The build stops with a message in Romanian if a required field is missing, so a bad
edit never replaces the live site.
"""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'continut'   # --continut changes it
STATIC = ROOT / 'static'
ISTORIC = None            # git repository for the sitemap dates; --istoric, default: the one holding SRC

# The only inline script. Its hash is allowed by the Content-Security-Policy in deploy/Caddyfile;
# if you change this text, update the hash there (build.py prints it with --csp).
INLINE_JS = 'document.documentElement.className+=" js"'
INLINE_JS_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(INLINE_JS.encode()).digest()).decode() + "'"

ZILE = [('luni', 'Luni', 'Monday'), ('marti', 'Marți', 'Tuesday'), ('miercuri', 'Miercuri', 'Wednesday'),
        ('joi', 'Joi', 'Thursday'), ('vineri', 'Vineri', 'Friday'), ('sambata', 'Sâmbătă', 'Saturday'),
        ('duminica', 'Duminică', 'Sunday')]
LUNI = ['ianuarie', 'februarie', 'martie', 'aprilie', 'mai', 'iunie', 'iulie', 'august', 'septembrie',
        'octombrie', 'noiembrie', 'decembrie']

CFG = {}  # set by build(): mode, base url, published articles, asset versions, ...


class Eroare(Exception):
    pass


# ---------------------------------------------------------------- small helpers

def load(path):
    try:
        return json.loads(path.read_text('utf8'))
    except json.JSONDecodeError as e:
        raise Eroare(f'{path.relative_to(SRC)} nu este un fișier JSON valid: {e}')


def need(obj, where, *keys):
    for k in keys:
        if not str(obj.get(k) or '').strip():
            raise Eroare(f'{where}: câmpul „{k}” este gol.')


def esc(s):
    return html.escape(str(s or ''), quote=True)


def nb(s):
    """Escapes a heading and keeps hyphenated words (s-a, Spuneți-ne) on one line."""
    return re.sub(r'(\S*\w-\w\S*)', r'<span class="nw">\1</span>', esc(s))


def inline(s, up=''):
    """Escapes text, then allows **bold**, [text](/link/) and [DE CONFIRMAT: ...] placeholders."""
    s = esc(s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    # [DE CONFIRMAT ...], [DE COMPLETAT ...], [DE ACTUALIZAT ...], [NUME ...] → amber placeholder
    s = re.sub(r'\[((?:DE [A-ZĂÂÎȘȚ]+|NUME)[^\]]*)\](?!\()', r'<span data-todo="\1">\1</span>', s)

    def link(m):
        text, url = m.group(1), m.group(2)
        if url.startswith('/'):
            g = re.match(r'/ghid/([a-z0-9-]+)/', url)
            if g and g.group(1) not in CFG.get('ghid_vizibil', set()):
                return text  # the article is a draft here: keep the words, drop the link
            url = up + url.lstrip('/')
        elif not re.match(r'(https?:|mailto:|tel:|#)', url):
            return m.group(0)
        ext = ' rel="noopener"' if url.startswith('http') else ''
        return f'<a href="{url}"{ext}>{text}</a>'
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


def data_ro(iso):
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return esc(iso)
    return f'{d.day} {LUNI[d.month - 1]} {d.year}'


def slugify(s):
    return re.sub(r'[^a-z0-9-]', '', str(s or '').lower())


def program(b):
    """Opening hours as text, plus the schema.org form when the days are filled in."""
    keys = [z[0] for z in ZILE]
    days = [d for d in keys if d in (b.get('program_zile') or [])]
    o, c = (b.get('ora_deschidere') or '').strip(), (b.get('ora_inchidere') or '').strip()
    hours = f'{o} – {c}' if o and c else ''
    if not days:
        return hours, None
    idx = [keys.index(d) for d in days]
    names = [ZILE[i][1] for i in idx]
    if len(idx) >= 3 and idx == list(range(idx[0], idx[-1] + 1)):
        label = f'{names[0]} – {names[-1]}'
    else:
        label = ', '.join(names)
    spec = None
    if o and c:
        spec = {'@type': 'OpeningHoursSpecification', 'dayOfWeek': [ZILE[i][2] for i in idx], 'opens': o, 'closes': c}
    return (f'{label}, {hours}' if hours else label), spec


def jpeg_size(path):
    data = path.read_bytes()
    i = 2
    while i < len(data) and data[i] == 0xFF:
        marker, length = data[i + 1], struct.unpack('>H', data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack('>HH', data[i + 5:i + 9])
            return w, h
        i += 2 + length
    return None


def foto_dirs():
    """Photos uploaded in the admin panel first, then the ones that ship with the code."""
    return [SRC / 'foto', STATIC / 'foto']


def pic(up, name, alt, sizes, lazy=True, priority=False):
    """<picture> with the WebP copies (made by the admin panel or unelte/optimizeaza-foto.sh), or a plain <img>."""
    stem = Path(name).stem
    for folder in foto_dirs():
        webp = sorted(((int(m.group(1)), p.name) for p in folder.glob(f'{glob_escape(stem)}-*.webp')
                       if (m := re.fullmatch(rf'{re.escape(stem)}-(\d+)\.webp', p.name))))
        jpgs = sorted(((int(m.group(1)), p.name) for p in folder.glob(f'{glob_escape(stem)}-*.jpg')
                       if (m := re.fullmatch(rf'{re.escape(stem)}-(\d+)\.jpg', p.name))))
        if webp or jpgs or (folder / name).is_file():
            break
    else:
        raise Eroare(f'Fotografia „{name}” nu există.')
    fallback = jpgs[-1][1] if jpgs else name
    size = jpeg_size(folder / fallback) if fallback.lower().endswith(('.jpg', '.jpeg')) else None
    wh = f' width="{size[0]}" height="{size[1]}"' if size else ''
    attrs = (' loading="lazy"' if lazy else '') + ' decoding="async"' + (' fetchpriority="high"' if priority else '')
    img = f'<img src="{up}static/foto/{fallback}"{wh} alt="{esc(alt)}"{attrs}>'
    if not webp:
        return img
    srcset = ', '.join(f'{up}static/foto/{n} {w}w' for w, n in webp)
    return f'<picture><source type="image/webp" srcset="{srcset}" sizes="{sizes}">{img}</picture>'


def glob_escape(s):
    return re.sub(r'([*?\[])', r'[\1]', s)


def foto(obj, where, default_alt=''):
    """A photo field: {"fisier": "nume.jpg", "alt": "...", "legenda": "..."}."""
    f = obj or {}
    if not str(f.get('fisier') or '').strip():
        raise Eroare(f'{where}: alegeți o fotografie.')
    if not str(f.get('alt') or default_alt).strip():
        raise Eroare(f'{where}: descrieți fotografia (textul pentru cei care nu o văd).')
    return f['fisier'], f.get('alt') or default_alt, f.get('legenda') or ''


def git_date(*paths):
    """Date of the last commit that touched these files (for the sitemap); '' when unknown."""
    try:
        rel = [os.path.relpath(p, SRC) for p in paths]
        out = subprocess.run(['git', 'log', '-1', '--format=%cs', '--', *rel], cwd=ISTORIC or SRC,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ''
    except (OSError, subprocess.SubprocessError):
        return ''


def ld_json(obj):
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if v not in (None, '', [])}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x
    obj = clean(obj)
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c') + '</script>'


# ---------------------------------------------------------------- shared parts

def head(b, title, desc, up, path, ld=None, og_type='website', preload=''):
    base = CFG['base']
    robots = '' if CFG['index'] else '<meta name="robots" content="noindex, nofollow">\n'
    meta = ''
    if base:
        meta += f'<link rel="canonical" href="{base}{path}">\n'
        meta += f'<meta property="og:url" content="{base}{path}">\n<meta property="og:image" content="{base}static/og.jpg">\n'
        meta += '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">\n'
        meta += f'<meta property="og:image:alt" content="{esc(b["nume"])}, {esc(b["adresa"])}, {esc(b["oras"])}">\n'
    if b.get('google_verificare'):
        meta += f'<meta name="google-site-verification" content="{esc(b["google_verificare"])}">\n'
    ga = f' data-ga="{esc(b["ga4_id"])}"' if b.get('ga4_id') else ''
    v = CFG['v']
    return f'''<!DOCTYPE html>
<html lang="ro"{ga}>
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
{robots}{meta}<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{esc(b["nume"])}"><meta property="og:locale" content="ro_RO">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#ffffff">
<link rel="icon" href="{up}favicon.ico" sizes="48x48">
<link rel="icon" href="{up}static/favicon-192.png" type="image/png" sizes="192x192">
<link rel="apple-touch-icon" href="{up}static/apple-touch-icon.png">
<link rel="preload" href="{up}static/fonts/gelasio-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="{up}static/fonts/libre-franklin-latin.woff2" as="font" type="font/woff2" crossorigin>
{preload}<link rel="stylesheet" href="{up}static/site.css?v={v["css"]}">
<script>{INLINE_JS}</script>
{ld_json(ld) if ld and base else ""}
</head>
'''


def header(b, up, current):
    def a(href, label, key):
        cur = ' aria-current="page"' if key == current else ''
        return f'<a href="{href}"{cur}>{label}</a>'
    ghid = a(up + 'ghid/', 'Ghid', 'ghid') if CFG['ghid_vizibil'] else ''
    return f'''<body>
<a class="skip" href="#continut">Mergeți la conținut</a>
{CFG["banner"]}<header class="site"><div class="w"><a class="name" href="{up or './'}">{esc(b["nume"])}</a>
<nav aria-label="Principal">{a(up + '#servicii', 'Servicii', 'servicii')}{ghid}{a(up + 'despre/', 'Despre birou', 'despre')}{a(up + '#contact', 'Contact', 'contact')}</nav>
<a class="tel" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a></div></header>
'''


def footer(b, up):
    reg = (f'Nr. Reg. Com. {esc(b["nr_reg_com"])}' if b.get('nr_reg_com') else todo('Nr. Reg. Com.: de completat', 'span'))
    cap = (f'Capital social {esc(b["capital_social"])}' if b.get('capital_social') else todo('Capital social: de completat', 'span'))
    cookie = '<p><button type="button" class="lnk" data-ck-open>Setări cookie</button></p>' if b.get('ga4_id') else ''
    banner = ''
    if b.get('ga4_id'):
        banner = f'''<div class="ck" role="region" aria-label="Cookie-uri" hidden>
<p>Folosim Google Analytics ca să vedem ce pagini sunt citite. Pornește numai dacă acceptați; puteți schimba oricând alegerea din subsolul paginii. <a href="{up}politica-de-confidentialitate/#cookie">Detalii</a></p>
<p><button type="button" class="go" data-ck="da">Accept</button> <button type="button" class="go" data-ck="nu">Refuz</button></p></div>
'''
    return f'''<footer class="site"><div class="w rv">
<div><p><strong>{esc(b["firma"])}</strong></p><p>CUI {esc(b["cui"])} · {reg}</p><p>{cap}</p><p>Sediu social: {esc(b["sediu_social"])}</p><p>Biroul: {esc(b["adresa"])}, {esc(b["oras"])}</p></div>
<div><p><a href="{up}informatii-legale/">Informații legale, autorizații și tarife</a></p><p><a href="{up}politica-de-confidentialitate/">Politica de confidențialitate</a></p>{cookie}<p>{esc(b["nume"])} este un birou privat, fără legătură cu instituțiile vecine.</p>
<p><a class="sal" href="https://reclamatiisal.anpc.ro/" target="_blank" rel="noopener"><img src="{up}static/anpc-sal.png" width="201" height="50" alt="ANPC: soluționarea alternativă a litigiilor" loading="lazy"></a></p></div>
<div><p><a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a></p><p><a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a></p><p>{esc(CFG["program"])}</p></div>
</div></footer>
{banner}<script src="{up}static/site.js?v={CFG["v"]["js"]}"></script>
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
<p class="note f">Formularul pregătește un mesaj pe WhatsApp sau pe e-mail; nu trimite nimic singur și nu păstrăm nimic pe site. Nu trimiteți documente prin el.</p>
<div class="f out" hidden></div>
</form>'''


def block_body(sec, up, where):
    rows = [r for r in sec.get('randuri') or [] if str(r).strip()]
    tip = sec.get('tip') or 'paragrafe'
    if not rows:
        return ''
    if tip == 'lista':
        return '<ul class="ticks">' + ''.join(f'<li>{inline(r, up)}</li>' for r in rows) + '</ul>'
    if tip == 'pasi':
        return '<ol class="steps">' + ''.join(f'<li>{inline(r, up)}</li>' for r in rows) + '</ol>'
    if tip == 'tabel':
        cells = [[c.strip() for c in str(r).split('|')] for r in rows]
        head_row = ''.join(f'<th scope="col">{inline(c, up)}</th>' for c in cells[0])
        body = ''.join('<tr>' + ''.join(f'<td>{inline(c, up)}</td>' for c in r) + '</tr>' for r in cells[1:])
        return f'<div class="tbl"><table><thead><tr>{head_row}</tr></thead><tbody>{body}</tbody></table></div>'
    return ''.join(f'<p>{inline(r, up)}</p>' for r in rows)


def write_section(sec, up, where):
    """A service-page section: title on the left, content on the right."""
    need(sec, where, 'titlu')
    body = block_body(sec, up, where)
    if not body:
        raise Eroare(f'{where}, secțiunea „{sec["titlu"]}”: nu are niciun rând.')
    anchor = slugify(sec.get('ancora'))
    ida = f' id="{anchor}"' if anchor else ''
    cls = 'part hi rv' if sec.get('evidentiat') else 'part rv'
    return f'<section class="{cls}"{ida}><h2>{esc(sec["titlu"])}</h2><div>{body}</div></section>'


# ---------------------------------------------------------------- structured data (schema.org)

def org_ld(b):
    base = CFG['base']
    addr = {'@type': 'PostalAddress', 'streetAddress': b['adresa'], 'addressLocality': b['oras'],
            'addressRegion': b.get('judet') or b['oras'], 'addressCountry': 'RO'}
    if b.get('cod_postal'):
        addr['postalCode'] = b['cod_postal']
    o = {'@type': ['AccountingService', 'ProfessionalService'], '@id': base + '#birou', 'name': b['nume'],
         'legalName': b['firma'], 'taxID': b['cui'], 'url': base, 'telephone': tel_href(b['telefon']),
         'email': b['email'], 'image': base + 'static/og.jpg', 'address': addr, 'hasMap': b['harta_google'],
         'areaServed': {'@type': 'AdministrativeArea', 'name': 'Județul Constanța'}, 'knowsLanguage': 'ro'}
    if b.get('lat') and b.get('lng'):
        o['geo'] = {'@type': 'GeoCoordinates', 'latitude': float(b['lat']), 'longitude': float(b['lng'])}
    if CFG['program_ld']:
        o['openingHoursSpecification'] = [CFG['program_ld']]
    links = [u for u in b.get('profiluri') or [] if str(u).startswith('http')]
    if links:
        o['sameAs'] = links
    return o


def crumbs_ld(items):
    return {'@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': i, 'name': n, 'item': CFG['base'] + p} for i, (n, p) in enumerate(items, 1)]}


def graph(*nodes):
    return {'@context': 'https://schema.org', '@graph': [n for n in nodes if n]}


# ---------------------------------------------------------------- pages

def page_home(b, a, services, articles, map_svg):
    up = ''
    by_slug = {x['slug']: x for x in services}
    sit_rows = ''
    for i, x in enumerate(a.get('situatii') or [], 1):
        where = f'Prima pagină, situația {i}'
        need(x, where, 'text', 'serviciu')
        svc = by_slug.get(x['serviciu'])
        if not svc:
            raise Eroare(f'{where}: lucrarea „{x["serviciu"]}” nu există.')
        anc = slugify(x.get('ancora'))
        href = svc['slug'] + '/' + (f'#{anc}' if anc else '')
        acte = [t for t in (x.get('acte') or []) if str(t).strip()] or [t for t in svc.get('documente') or [] if str(t).strip()][:4]
        tag = x.get('eticheta') or svc['nume']
        cls = ' class="due"' if x.get('eticheta') else ''
        sit_rows += (f'<li{cls}><a href="{href}" data-acte="{esc("|".join(acte))}"><b>{esc(x["text"])}</b>'
                     f'<small>{esc(tag)}</small><i aria-hidden="true">→</i></a></li>')
    rows = ''.join(
        f'<li data-k="{esc(s["nume"] + " " + s["pentru"] + " " + s.get("cuvinte", ""))}">'
        f'<a href="{s["slug"]}/"><b>{esc(s["nume"])}</b><span>{esc(s["pentru"])}</span><i aria-hidden="true">→</i></a></li>'
        for s in services)
    examples = ' · '.join(f'<button type="button">{esc(e)}</button>' for e in a.get('exemple') or [])
    lucru = ''.join(f'<p>{inline(p, up)}</p>' for p in a.get('lucru') or [])
    ghid = ''
    if articles:
        ghid = ('<div class="gh rv"><h3>Din ghid</h3><ul>' + ''.join(
            f'<li><a href="ghid/{g["slug"]}/">{esc(g["h1"])}</a></li>' for g in articles[:6]) + '</ul></div>')
    near = [('h-ca', 'Palatul de Justiție, Curtea de Apel', 'Str. Traian nr. 35C'),
            ('h-cn', 'Camera Notarilor', 'Str. Traian nr. 35'),
            ('h-ba', 'Baroul Constanța', 'Str. Traian nr. 24B'),
            ('', 'Judecătoria', 'Str. Traian nr. 33'),
            ('h-tr', 'Tribunalul', 'Str. Traian nr. 31')]
    near_html = ''.join(f'<li{f" data-h={chr(34)}{h}{chr(34)}" if h else ""}><b>{n}</b> {adr}</li>' for h, n, adr in near)
    tel2 = f'<br><a href="tel:{tel_href(b["telefon_2"])}">{esc(b["telefon_2"])}</a>' if b.get('telefon_2') else ''
    mail2 = f'<br><a href="mailto:{esc(b["email_2"])}">{esc(b["email_2"])}</a>' if b.get('email_2') else ''
    prog_todo = '' if CFG['program_ld'] else todo('Zilele de lucru: de completat în „Datele biroului”', 'span', 'small')
    ld = graph(org_ld(b), {'@type': 'WebSite', '@id': CFG['base'] + '#site', 'url': CFG['base'], 'name': b['nume'],
                           'inLanguage': 'ro', 'publisher': {'@id': CFG['base'] + '#birou'}})
    h_file, h_alt, h_cap = foto(a.get('foto_deschidere'), 'Prima pagină, fotografia din deschidere')
    hero_img = pic(up, h_file, h_alt, '(max-width: 900px) 100vw, 34vw', lazy=False, priority=True)
    l_file, l_alt, l_cap = foto(a.get('foto_lucru'), 'Prima pagină, fotografia din „Cum lucrăm”')
    return head(b, a['titlu'], a['descriere'], up, '', ld) + header(b, up, '') + f'''<main id="continut">
<section class="hero"><div class="w hg">
<div class="ht">
<h1><span class="k">{esc(a.get("h1_sus"))}</span> {nb(a["h1"])}</h1>
<p class="hi">{inline(a["intro"], up)}</p>
<ul class="sit" aria-label="Situații frecvente">{sit_rows}<li class="alt"><a href="#servicii"><b>{esc(a.get("situatii_alt") or "Vedeți toate lucrările")}</b><i aria-hidden="true">↓</i></a></li></ul>
</div>
<aside class="hs" aria-label="Adresa și telefonul">
<figure>{hero_img}{f'<figcaption>{esc(h_cap)}</figcaption>' if h_cap else ''}
<div class="prep" aria-hidden="true"><p>Ce pregătiți</p><ul></ul><small>Lista completă e pe pagina lucrării.</small></div></figure>
<div class="hc"><p><b>{esc(b["nume"])}</b>{esc(b["adresa"])}, {esc(b["oras"])}<br>{esc(b.get("reper"))}</p>
<p><a class="big" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a><span>{esc(CFG["program"])} · <a href="https://wa.me/{esc(b["whatsapp"])}">WhatsApp</a></span></p></div>
</aside>
</div>
</section>
<section class="w finder" id="servicii">
<div class="fhead rv"><div><h2>{esc(a["cautare_titlu"])}</h2><p>{inline(a.get("cautare_intro", ""), up)}</p></div>
<form class="search" role="search" action="#servicii"><label for="q">Căutați lucrarea</label>
<input id="q" type="search" autocomplete="off" placeholder="de exemplu: impozit pe clădire" aria-controls="lista">
<p class="ex">De exemplu: {examples}</p></form></div>
<ul class="list rv-s" id="lista">{rows}</ul>
<p class="none" hidden aria-live="polite">Nu am găsit o lucrare potrivită. Sunați la <a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a> sau scrieți-ne mai jos ce s-a întâmplat; vă spunem ce vi se potrivește.</p>
{ghid}
</section>
<section class="lucru rv" id="lucru"><figure>{pic(up, l_file, l_alt, "(max-width: 900px) 100vw, 45vw")}{f'<figcaption>{esc(l_cap)}</figcaption>' if l_cap else ""}</figure><div><h2>{esc(a["lucru_titlu"])}</h2>{lucru}<p><a href="despre/">Citiți prezentarea biroului</a></p></div></section>
<section class="w contact" id="contact">
<div class="cdet rv"><h2>Contact</h2>
<dl class="rv-s"><div><dt>Telefon</dt><dd><a class="big" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a>{tel2}</dd></div>
<div><dt>E-mail</dt><dd><a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a>{mail2}</dd></div>
<div><dt>Adresa</dt><dd>{esc(b["adresa"])}, {esc(b["oras"])}<br>{esc(b.get("reper"))}</dd></div>
<div><dt>Program</dt><dd>{esc(CFG["program"])}{prog_todo}</dd></div></dl>
<p class="links"><a href="https://wa.me/{esc(b["whatsapp"])}">Scrieți pe WhatsApp</a><a href="{esc(b["harta_google"])}" target="_blank" rel="noopener">Deschideți în Google Maps</a></p></div>
<div class="cmap rv"><div class="map">{map_svg}</div><ul class="near">{near_html}</ul></div>
</section>
<section class="w scrie rv" id="scrieti"><div><h2>Scrieți-ne</h2><p>Spuneți-ne pe scurt despre ce este vorba. Vă răspundem în timpul programului și vă spunem ce documente să pregătiți.</p></div>{form(b, services)}</section>
</main>
''' + footer(b, up)


def page_service(b, s, services, by_slug, articles):
    up = '../'
    where = f'Serviciul „{s.get("nume") or s.get("slug")}”'
    need(s, where, 'nume', 'h1', 'intro', 'onorariu', 'primiti')
    parts = [write_section(sec, up, where) for sec in s.get('sectiuni') or []]
    docs = [d for d in s.get('documente') or [] if str(d).strip()]
    if docs:
        parts.append(write_section({'titlu': 'Ce documente pregătiți', 'tip': 'lista', 'randuri': docs, 'ancora': 'acte'}, up, where))
    parts.append(f'<section class="part rv"><h2>Ce primiți</h2><div><p>{inline(s["primiti"], up)}</p></div></section>')
    parts.append(write_section({'titlu': 'Cum lucrăm', 'tip': 'pasi', 'randuri': b.get('pasi') or []}, up, where))
    qa = [q for q in s.get('intrebari') or [] if str(q.get('intrebare') or '').strip()]
    if qa:
        items = ''.join(f'<details><summary>{esc(q["intrebare"])}</summary><p>{inline(q.get("raspuns"), up)}</p></details>' for q in qa)
        parts.append(f'<section class="part rv"><h2>Întrebări frecvente</h2><div class="faq">{items}</div></section>')
    mine = [g for g in articles if g.get('serviciu') == s['slug']]
    if mine:
        parts.append('<section class="part rv"><h2>Din ghid</h2><div><ul class="ticks">' + ''.join(
            f'<li><a href="../ghid/{g["slug"]}/">{esc(g["h1"])}</a></li>' for g in mine) + '</ul></div></section>')
    related = [by_slug[x] for x in s.get('legate') or [] if x in by_slug and x != s['slug']]
    hi = next((x for x in s.get('sectiuni') or [] if x.get('evidentiat') and x.get('ancora')), None)
    hi_link = f'<p class="jump"><a href="#{slugify(hi["ancora"])}">{esc(hi["titlu"])}</a></p>' if hi else ''
    facts = (f'<dl class="facts"><div><dt>Pentru</dt><dd>{esc(s["pentru"])}</dd></div>'
             f'<div><dt>Primiți</dt><dd>{inline(s["primiti"], up)}</dd></div>'
             + (f'<div><dt>Pregătiți</dt><dd><a href="#acte">{len(docs)} documente</a>, lista e mai jos</dd></div>' if docs else '')
             + '</dl>' + hi_link)
    rel = ''
    if related:
        rel = '<section class="w rel"><h2>Alte lucrări</h2><ul class="list small rv-s">' + ''.join(
            f'<li><a href="../{r["slug"]}/"><b>{esc(r["nume"])}</b><span>{esc(r["pentru"])}</span><i aria-hidden="true">→</i></a></li>'
            for r in related) + '</ul></section>'
    base = CFG['base']
    path = s['slug'] + '/'
    ld = graph({'@type': 'Service', '@id': base + path + '#serviciu', 'name': s['nume'], 'serviceType': s['nume'],
                'description': s.get('descriere') or s['intro'], 'url': base + path,
                'provider': {'@id': base + '#birou'}, 'areaServed': {'@type': 'AdministrativeArea', 'name': 'Județul Constanța'}},
               crumbs_ld([(b['nume'], ''), (s['nume'], path)]))
    return head(b, s.get('titlu') or s['nume'], s.get('descriere') or s['intro'], up, path, ld) + header(b, up, 'servicii') + f'''<main id="continut">
<nav class="w crumb" aria-label="Unde vă aflați"><a href="../#servicii">Servicii</a> <span aria-hidden="true">/</span> {esc(s["nume"])}</nav>
<div class="w svc-top"><div><h1>{nb(s["h1"])}</h1><p class="lead">{inline(s["intro"], up)}</p>{todo(s.get("de_completat"))}{facts}</div>
<aside class="box"><h2>Onorariu</h2><p>{inline(s["onorariu"], up)}</p>{todo(s.get("onorariu_de_completat"))}
<p class="call"><a class="big" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a><a href="https://wa.me/{esc(b["whatsapp"])}">WhatsApp</a> · <a href="mailto:{esc(b["email"])}">E-mail</a></p></aside></div>
<div class="w parts">{"".join(parts)}</div>
<section class="w scrie rv" id="scrieti"><div><h2>Spuneți-ne despre ce este vorba</h2><p>Vă răspundem în timpul programului, {esc(CFG["program"])}, și vă spunem ce documente să pregătiți.</p></div>{form(b, services, s["nume"])}</section>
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
    ld = graph({'@type': 'AboutPage', 'url': CFG['base'] + 'despre/', 'name': d.get('titlu') or d['h1'],
                'about': {'@id': CFG['base'] + '#birou'}}, crumbs_ld([(b['nume'], ''), ('Despre birou', 'despre/')]))
    return head(b, d.get('titlu') or 'Despre birou', d.get('descriere') or d['intro'], up, 'despre/', ld) + header(b, up, 'despre') + f'''<main id="continut" class="doc">
<section class="cover"><p class="meta">Prezentarea biroului · {esc(b["nume"])}, {esc(b["oras"])}</p><h1>{nb(d["h1"])}</h1><p>{inline(d["intro"], up)}</p></section>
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


def prose(blocks, up, where):
    """Article and policy body: headings and blocks in one reading column."""
    out = ''
    for i, sec in enumerate(blocks or [], 1):
        t = (sec.get('titlu') or '').strip()
        anchor = slugify(sec.get('ancora'))
        ida = f' id="{anchor}"' if anchor else ''
        if t:
            out += f'<h3{ida}>{esc(t)}</h3>' if sec.get('mic') else f'<h2{ida}>{esc(t)}</h2>'
        elif anchor:
            out += f'<span{ida}></span>'
        out += block_body(sec, up, f'{where}, blocul {i}')
    return out


def page_article(b, g, services, by_slug):
    up = '../../'
    where = f'Articolul „{g.get("h1") or g.get("slug")}”'
    need(g, where, 'h1', 'intro', 'titlu', 'descriere')
    path = f'ghid/{g["slug"]}/'
    svc = by_slug.get(g.get('serviciu'))
    faq = [q for q in g.get('intrebari') or [] if str(q.get('intrebare') or '').strip()]
    faq_html = ''
    if faq:
        faq_html = '<h2>Întrebări frecvente</h2><div class="faq">' + ''.join(
            f'<details><summary>{esc(q["intrebare"])}</summary><p>{inline(q.get("raspuns"), up)}</p></details>' for q in faq) + '</div>'
    author = esc(g['autor']) if g.get('autor') else todo('Autorul: de completat', 'span')
    surse = f'<p class="src">{inline(g["surse"], up)}</p>' if g.get('surse') else ''
    draft = '<p class="draft">Ciornă: apare numai în previzualizare, nu pe site-ul public.</p>' if g.get('stare') != 'publicat' else ''
    cta_svc = f'<p><a href="../../{svc["slug"]}/">{esc(svc["nume"])}: ce cuprinde și ce acte pregătiți</a></p>' if svc else ''
    base = CFG['base']
    ld = graph({'@type': 'Article', 'headline': g['h1'], 'description': g['descriere'], 'url': base + path,
                'mainEntityOfPage': base + path, 'image': base + 'static/og.jpg', 'inLanguage': 'ro',
                'dateModified': g.get('verificat') or None, 'datePublished': g.get('publicat_la') or g.get('verificat') or None,
                'author': ({'@type': 'Person', 'name': g['autor']} if g.get('autor') else {'@id': base + '#birou'}),
                'publisher': {'@id': base + '#birou'}},
               crumbs_ld([(b['nume'], ''), ('Ghid', 'ghid/'), (g['h1'], path)]))
    return head(b, g['titlu'], g['descriere'], up, path, ld, og_type='article') + header(b, up, 'ghid') + f'''<main id="continut">
<nav class="w crumb" aria-label="Unde vă aflați"><a href="../">Ghid</a> <span aria-hidden="true">/</span> {esc(g["h1"])}</nav>
<article class="w art">
<div class="ah">{draft}<h1>{nb(g["h1"])}</h1><p class="lead">{inline(g["intro"], up)}</p>{todo(g.get("de_completat"))}
<p class="by">Verificat la {data_ro(g.get("verificat"))} · {author}</p></div>
<div class="ab">{prose(g.get("sectiuni"), up, where)}{faq_html}{surse}</div>
<aside class="box ac"><h2>Aveți o situație asemănătoare?</h2><p>Spuneți-ne pe scurt ce s-a întâmplat. Vă spunem ce lucrare vă trebuie și ce acte să aduceți.</p>
<p class="call"><a class="big" href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a><a href="https://wa.me/{esc(b["whatsapp"])}">WhatsApp</a> · <a href="mailto:{esc(b["email"])}">E-mail</a></p>{cta_svc}</aside>
</article>
<section class="w scrie rv" id="scrieti"><div><h2>Scrieți-ne</h2><p>Vă răspundem în timpul programului, {esc(CFG["program"])}.</p></div>{form(b, services, svc["nume"] if svc else "")}</section>
</main>
''' + footer(b, up)


def page_ghid(b, articles):
    up = '../'
    rows = ''.join(
        f'<li><a href="{g["slug"]}/"><b>{esc(g["h1"])}</b><span>{esc(g["descriere"])}</span><i aria-hidden="true">→</i></a></li>'
        for g in articles)
    ld = graph({'@type': 'CollectionPage', 'url': CFG['base'] + 'ghid/', 'name': 'Ghid', 'publisher': {'@id': CFG['base'] + '#birou'}},
               crumbs_ld([(b['nume'], ''), ('Ghid', 'ghid/')]))
    return head(b, f'Ghid: expertize, evaluări și fiscalitate | {b["nume"]}', 'Răspunsuri scurte la întrebările pe care ni le pun clienții: costuri, acte, termene.', up, 'ghid/', ld) + header(b, up, 'ghid') + f'''<main id="continut">
<div class="w svc-top"><div><h1>Ghid</h1><p class="lead">Răspunsuri scurte la întrebările pe care ni le pun clienții: cât costă, ce acte trebuie și ce termene contează.</p></div></div>
<section class="w finder top0"><ul class="list rv-s">{rows}</ul></section>
</main>
''' + footer(b, up)


def page_privacy(b, p):
    up = '../'
    where = 'Politica de confidențialitate'
    need(p, where, 'h1')
    ga = bool(b.get('ga4_id'))
    blocks = [x for x in p.get('sectiuni') or [] if not (x.get('doar_cu_ga') and not ga) and not (x.get('doar_fara_ga') and ga)]
    body = prose(blocks, up, where)
    body = (body.replace('{firma}', esc(b['firma'])).replace('{cui}', esc(b['cui']))
            .replace('{sediu_social}', esc(b['sediu_social'])).replace('{email}', f'<a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a>')
            .replace('{telefon}', esc(b['telefon'])).replace('{adresa}', esc(f'{b["adresa"]}, {b["oras"]}')))
    return head(b, f'{p["h1"]} | {b["nume"]}', p.get('descriere') or p['h1'], up, 'politica-de-confidentialitate/') + header(b, up, '') + f'''<main id="continut">
<article class="w art pol">
<div class="ah"><h1>{nb(p["h1"])}</h1><p class="by">Actualizată la {data_ro(p.get("actualizat"))}</p>{todo(p.get("de_completat"))}</div>
<div class="ab">{body}</div>
</article>
</main>
''' + footer(b, up)


def page_legal(b):
    up = '../'
    def row(label, value):
        return f'<tr><th scope="row">{label}</th><td>{value}</td></tr>'
    ident = ''.join([
        row('Denumirea', esc(b['firma'])),
        row('Sediul social', esc(b['sediu_social'])),
        row('Nr. de ordine în Registrul Comerțului', esc(b['nr_reg_com']) if b.get('nr_reg_com') else todo('de completat', 'span')),
        row('Cod unic de înregistrare (CUI)', esc(b['cui'])),
        row('Capital social', esc(b['capital_social']) if b.get('capital_social') else todo('de completat', 'span')),
        row('TVA', esc(b['tva']) if b.get('tva') else todo('de completat: plătitor sau neplătitor de TVA', 'span')),
        row('Biroul', f'{esc(b["adresa"])}, {esc(b["oras"])}'),
        row('Telefon', f'<a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a>'),
        row('E-mail', f'<a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a>')])
    org = (f'<p>{inline(b["organizatii"], up)}</p>' if b.get('organizatii') else
           todo('De completat: pentru fiecare profesie, titlul profesional, statul în care a fost acordat (România), organismul '
                'profesional (de exemplu CECCAR, ANEVAR, ASPAAS, CCF, UNPIR) și unde se găsesc regulile profesiei '
                '(Legea nr. 365/2002, art. 5 lit. f și g). Fără numerele legitimațiilor.'))
    auth = [x for x in b.get('autorizatii') or [] if str(x).strip()]
    # Optional: the office chose not to show credentials (see the launch guide, chapter 12).
    auth_html = ('<h2>Autorizații</h2><ul class="ticks">' + ''.join(f'<li>{inline(x, up)}</li>' for x in auth) + '</ul>') if auth else ''
    asig = f'<p>{inline(b["asigurare"], up)}</p>' if b.get('asigurare') else todo(
        'De completat: asigurătorul de răspundere profesională și acoperirea teritorială (OUG nr. 49/2009, art. 26).')
    tva = f' {esc(b["tva"])}.' if b.get('tva') else ''
    credits = f'{inline(b["credite_foto"], up)} ' if b.get('credite_foto') else ''
    return head(b, f'Informații legale | {b["nume"]}', f'Datele de identificare ale {b["firma"]}, autorizații, tarife și soluționarea reclamațiilor.', up, 'informatii-legale/') + header(b, up, '') + f'''<main id="continut">
<article class="w art pol">
<div class="ah"><h1>Informații legale</h1><p class="lead">Datele pe care legea ne cere să le publicăm, într-un singur loc.</p></div>
<div class="ab">
<h2>Datele firmei</h2><div class="tbl"><table class="kv"><tbody>{ident}</tbody></table></div>
<h2>Profesii și organisme profesionale</h2>{org}
{auth_html}
<h2>Asigurarea de răspundere profesională</h2>{asig}
<h2>Tarife</h2><p>Onorariile se stabilesc printr-o ofertă scrisă, înainte de începerea lucrării, în funcție de tipul lucrării, de volumul documentelor și de termen.{tva} La lucrările dispuse de instanță, onorariul îl stabilește instanța.</p>
<h2>Reclamații</h2><p>Dacă nu sunteți mulțumit de o lucrare, scrieți-ne întâi la <a href="mailto:{esc(b["email"])}">{esc(b["email"])}</a>. Consumatorii pot apela și la soluționarea alternativă a litigiilor (SAL) a Autorității Naționale pentru Protecția Consumatorilor:</p>
<p><a class="sal" href="https://reclamatiisal.anpc.ro/" target="_blank" rel="noopener"><img src="../static/anpc-sal.png" width="201" height="50" alt="ANPC: soluționarea alternativă a litigiilor" loading="lazy"></a></p>
<h2>Fotografii și hartă</h2><p>{credits}Harta este desenată din datele OpenStreetMap (© contribuitorii OpenStreetMap), disponibile sub licența <a href="https://www.openstreetmap.org/copyright" rel="noopener">ODbL</a>.</p>
</div>
</article>
</main>
''' + footer(b, up)


def page_404(b):
    # The 404 page is served at whatever depth the missing address had, so its links are absolute:
    # "/" on the VPS, the project path on GitHub Pages (passed by the workflow in BAZA_SITE).
    base = os.environ.get('BAZA_SITE')
    up = '/' if CFG['mode'] == 'productie' else ('' if base is None else base.rstrip('/') + '/')
    return head(b, 'Pagina nu există', 'Pagina căutată nu există.', up, '404.html') + header(b, up, '') + f'''<main id="continut" class="w lost"><h1>Pagina nu mai există.</h1>
<p>Poate a fost mutată. Mergeți la <a href="{up or './'}">prima pagină</a> și alegeți lucrarea din listă, sau sunați la <a href="tel:{tel_href(b["telefon"])}">{esc(b["telefon"])}</a>.</p></main>
''' + footer(b, up)


# ---------------------------------------------------------------- checks

def check_links(pages, out):
    """Warns about links to pages, files or anchors that the build did not produce."""
    files = {str(p.relative_to(out)).replace(os.sep, '/') for p in out.rglob('*') if p.is_file()}
    known = set(pages) | files
    ids = {name: set(re.findall(r'\sid="([^"]+)"', text)) for name, text in pages.items()}
    problems = []
    for name, text in pages.items():
        if name == '404.html':
            continue
        folder = os.path.dirname(name)
        for url in re.findall(r'(?:href|src|srcset)="([^"]+)"', text):
            for u in url.split(', ') if ' ' in url and not url.startswith('http') else [url]:
                u = u.split(' ')[0]
                if re.match(r'(https?:|mailto:|tel:|data:|//)', u) or u.startswith('/'):
                    continue
                path, _, frag = u.partition('#')
                path = path.split('?')[0]
                if not path:
                    target = name
                else:
                    joined = os.path.normpath(os.path.join(folder, path)).replace(os.sep, '/')
                    if joined.startswith('..'):
                        problems.append(f'{name}: {u} iese din site')
                        continue
                    target = 'index.html' if joined == '.' else (joined + '/index.html' if path.endswith('/') else joined)
                if target not in known:
                    problems.append(f'{name}: {u} nu există')
                elif frag and target in ids and frag not in ids[target]:
                    problems.append(f'{name}: ancora #{frag} nu există în {target}')
    for p in sorted(set(problems)):
        print(f'Atenție: link stricat în {p}', file=sys.stderr)
    return problems


def find_todos(pages):
    found = []
    for name, text in pages.items():
        for t in re.findall(r'data-todo="([^"]+)"', text):
            found.append((name, html.unescape(t)))
    return found


# ---------------------------------------------------------------- main

def build(mode='local', out=None, domeniu=None, raport=None):
    out = Path(out) if out else ROOT / 'site'
    b = load(SRC / 'birou.json')
    need(b, 'Datele biroului', 'nume', 'firma', 'cui', 'adresa', 'oras', 'telefon', 'whatsapp', 'email',
         'ora_deschidere', 'ora_inchidere', 'sediu_social', 'harta_google')
    if b.get('ga4_id') and not re.fullmatch(r'G-[A-Z0-9]{4,}', b['ga4_id']):
        raise Eroare('Datele biroului: codul Google Analytics trebuie să arate așa: G-ABC123XYZ.')
    dom = re.sub(r'^https?://|/.*$', '', (domeniu or b.get('domeniu') or '').strip().lower())
    if mode == 'productie' and not dom:
        raise Eroare('Pentru site-ul public completați „Domeniul site-ului” în „Datele biroului” (de exemplu arisexpert.ro).')
    a = load(SRC / 'acasa.json')
    need(a, 'Prima pagină', 'titlu', 'descriere', 'h1', 'intro', 'cautare_titlu', 'lucru_titlu')
    d = load(SRC / 'despre.json')
    pol = load(SRC / 'confidentialitate.json')

    services = []
    for f in sorted((SRC / 'servicii').glob('*.json')):
        s = load(f)
        need(s, f'Fișierul servicii/{f.name}', 'nume', 'pentru')
        slug = slugify(s.get('slug') or f.stem)
        if slug in ('despre', 'static', 'ghid', 'politica-de-confidentialitate', 'informatii-legale', 'fonts'):
            raise Eroare(f'servicii/{f.name}: adresa „{slug}” este rezervată.')
        s['slug'], s['_file'] = slug, f
        services.append(s)
    if not services:
        raise Eroare('Nu există niciun serviciu în continut/servicii.')
    slugs = [s['slug'] for s in services]
    dup = {x for x in slugs if slugs.count(x) > 1}
    if dup:
        raise Eroare(f'Două servicii au aceeași adresă: {", ".join(sorted(dup))}.')
    services.sort(key=lambda s: (float(s.get('ordine') or 999), s['nume']))
    by_slug = {s['slug']: s for s in services}

    drafts = mode != 'productie'
    articles = []
    for f in sorted((SRC / 'ghid').glob('*.json')) if (SRC / 'ghid').is_dir() else []:
        g = load(f)
        g['slug'], g['_file'] = slugify(g.get('slug') or f.stem), f
        if g.get('stare') == 'publicat' or drafts:
            articles.append(g)
    articles.sort(key=lambda g: (g.get('stare') != 'publicat', -int(re.sub(r'\D', '', g.get('verificat') or '0') or 0), g['h1']))

    prog_text, prog_ld = program(b)
    CFG.clear()
    CFG.update(mode=mode, base=f'https://{dom}/' if dom else '',
               index=bool(b.get('indexare')) and mode != 'previzualizare' and bool(dom),
               ghid_vizibil={g['slug'] for g in articles}, program=prog_text, program_ld=prog_ld,
               v={k: hashlib.sha256((STATIC / f'site.{k}').read_bytes()).hexdigest()[:10] for k in ('css', 'js')},
               banner='<p class="pv">Previzualizare: aici apar și ciornele. Site-ul public este la adresa din „Datele biroului”.</p>\n'
               if mode == 'previzualizare' and dom else '')

    map_svg = (ROOT / 'sabloane' / 'harta.svg').read_text('utf8').strip()
    pages = {'index.html': page_home(b, a, services, articles, map_svg),
             'despre/index.html': page_about(b, d, services),
             'politica-de-confidentialitate/index.html': page_privacy(b, pol),
             'informatii-legale/index.html': page_legal(b),
             '404.html': page_404(b)}
    sources = {'index.html': [SRC / 'acasa.json', SRC / 'servicii'], 'despre/index.html': [SRC / 'despre.json'],
               'politica-de-confidentialitate/index.html': [SRC / 'confidentialitate.json'],
               'informatii-legale/index.html': [SRC / 'birou.json']}
    for s in services:
        pages[f'{s["slug"]}/index.html'] = page_service(b, s, services, by_slug, articles)
        sources[f'{s["slug"]}/index.html'] = [s['_file']]
    if articles:
        pages['ghid/index.html'] = page_ghid(b, articles)
        sources['ghid/index.html'] = [SRC / 'ghid']
        for g in articles:
            pages[f'ghid/{g["slug"]}/index.html'] = page_article(b, g, services, by_slug)
            sources[f'ghid/{g["slug"]}/index.html'] = [g['_file']]

    todos = find_todos(pages)
    if mode == 'productie' and CFG['index'] and todos:
        lista = '\n'.join(f'  - {n}: {t}' for n, t in todos[:15])
        raise Eroare(f'Site-ul ar apărea în Google, dar mai sunt {len(todos)} note galbene de completat:\n{lista}\n'
                     'Completați-le (sau debifați „Site-ul apare în Google”) și salvați din nou.')

    tmp = out.with_name(out.name + '.tmp')
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(STATIC, tmp / 'static')
    if (SRC / 'foto').is_dir():
        for f in (SRC / 'foto').iterdir():
            if f.is_file() and not f.name.startswith('.'):
                shutil.copy(f, tmp / 'static' / 'foto' / f.name)
    shutil.copy(STATIC / 'favicon.ico', tmp / 'favicon.ico')
    for name, text in pages.items():
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp / name).write_text(text, 'utf8')
    if mode == 'previzualizare':
        (tmp / '.nojekyll').touch()
    if CFG['base']:
        entries = ''
        for name in sorted(pages):
            if name == '404.html':
                continue
            loc = CFG['base'] + name.replace('index.html', '')
            lastmod = git_date(*sources.get(name, []))
            entries += f'<url><loc>{esc(loc)}</loc>' + (f'<lastmod>{lastmod}</lastmod>' if lastmod else '') + '</url>\n'
        (tmp / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                         + entries + '</urlset>\n', 'utf8')
    robots = 'User-agent: *\nAllow: /\n'
    if CFG['base'] and CFG['index']:
        robots += f'\nSitemap: {CFG["base"]}sitemap.xml\n'
    (tmp / 'robots.txt').write_text(robots)

    problems = check_links(pages, tmp)
    # Swap with two renames, so the live folder is missing only for an instant.
    old = out.with_name(out.name + '.vechi')
    if old.exists():
        shutil.rmtree(old)
    if out.exists():
        out.rename(old)
    tmp.rename(out)
    if old.exists():
        shutil.rmtree(old)
    if raport:
        Path(raport).write_text(json.dumps({'mod': mode, 'pagini': sorted(pages), 'note': todos, 'linkuri': problems,
                                            'google': CFG['index'], 'domeniu': dom}, ensure_ascii=False), 'utf8')
    where = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    note = f', {len(todos)} note galbene de completat' if todos else ''
    google = 'apare în Google' if CFG['index'] else 'ascuns de Google'
    print(f'Site generat în {where}/ ({mode}, {google}): {len(pages)} pagini, {len(services)} servicii, {len(articles)} articole{note}.')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='Generează site-ul Aris Expert.')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--productie', action='store_true', help='site-ul public, pentru VPS')
    g.add_argument('--previzualizare', action='store_true', help='previzualizarea de pe GitHub Pages')
    ap.add_argument('--iesire', help='dosarul în care se scrie site-ul (implicit site/)')
    ap.add_argument('--domeniu', help='folosește alt domeniu decât cel din continut/birou.json (pentru teste)')
    ap.add_argument('--continut', help='dosarul cu textele (implicit continut/)')
    ap.add_argument('--istoric', help='depozitul git din care se iau datele pentru sitemap (implicit cel al textelor)')
    ap.add_argument('--raport', help='scrie aici, ca JSON, paginile, notele galbene și linkurile stricate')
    ap.add_argument('--csp', action='store_true', help='afișează hash-ul scriptului din <head> pentru Content-Security-Policy')
    args = ap.parse_args()
    if args.csp:
        print(INLINE_JS_HASH)
        sys.exit(0)
    if args.continut:
        SRC = Path(args.continut).resolve()
    if args.istoric:
        ISTORIC = Path(args.istoric).resolve()
    try:
        build('productie' if args.productie else 'previzualizare' if args.previzualizare else 'local', args.iesire, args.domeniu, args.raport)
    except Eroare as e:
        print(f'Eroare: {e}', file=sys.stderr)
        sys.exit(1)
