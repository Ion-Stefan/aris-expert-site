#!/usr/bin/env python3
"""Panoul de administrare al site-ului Aris Expert (/admin).

Rulează pe VPS lângă site, în spatele Caddy, numai pe 127.0.0.1. Biblioteca standard Python, plus
python3-pil (din Ubuntu) doar pentru fotografiile încărcate.

Cum funcționează:
  - Textele stau în <date>/continut, un depozit git. Ce se salvează în panou e o ciornă: se vede
    imediat în previzualizare (/admin/previzualizare/), dar nu pe site.
  - „Publică” face un commit (autorul este cine a apăsat) și generează site-ul public cu build.py.
    Dacă generarea eșuează, commit-ul se anulează și site-ul rămâne cum era.
  - Istoricul vine din git; „Readu această versiune” pune versiunea veche în ciornă.
  - Codul (build.py, static/, cms/) vine din GitHub prin rsync. Când se schimbă versiune.txt,
    panoul se oprește singur; systemd îl repornește, iar la pornire regenerează site-ul.

Comenzi:
  python3 cms/server.py --dev                       local: http://127.0.0.1:8090/admin/ (site-ul la /)
  python3 cms/server.py porneste --date DIR --public DIR [--domeniu X] [--port 8090]
  python3 cms/server.py utilizator --date DIR --email E --nume N --rol admin|editor
                                                     creează contul sau îi pune o parolă temporară nouă
  python3 cms/server.py utilizatori --date DIR       lista conturilor
"""
import argparse
import base64
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

AICI = Path(__file__).resolve().parent
COD = AICI.parent
ADMIN = AICI / 'admin'
SCHEMA = json.loads((AICI / 'schema.json').read_text('utf8'))
SECTIUNI = {s['id']: s for s in SCHEMA['sectiuni']}
MARCAJ = re.compile(r'\[((?:DE [A-ZĂÂÎȘȚ]+|NUME)[^\]]*)\](?!\()')
REZERVATE = {'despre', 'static', 'ghid', 'politica-de-confidentialitate', 'informatii-legale', 'fonts', 'admin'}
LATIMI = (600, 1000, 1400, 2000)
AUTOMATE = {'publicat_la': 'Data primei publicări (completată automat)'}

# Setate de porneste()
C = {}
LACAT = threading.RLock()          # o singură scriere / generare odată
STARE = {'previzualizare': {}, 'public': {}, 'oglinda': {}}


def jurnal(msg):
    print(f'{datetime.now().strftime("%Y-%m-%d %H:%M:%S")} {msg}', file=sys.stderr, flush=True)


class Greseala(Exception):
    """O eroare pe care o vede omul din panou."""

    def __init__(self, mesaj, status=400, erori=None):
        super().__init__(mesaj)
        self.mesaj, self.status, self.erori = mesaj, status, erori or []


def scrie_atomic(path, data, mode=0o640):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    with os.fdopen(fd, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode('utf8'))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode('utf8')


def amprenta(data):
    return hashlib.sha256(data).hexdigest()[:16]


# ---------------------------------------------------------------- git

def git(*args, cwd=None, env=None, binar=False, verifica=True):
    r = subprocess.run(['git', *args], cwd=cwd or C['continut'], capture_output=True, timeout=120,
                       env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C.UTF-8', **(env or {})})
    if verifica and r.returncode:
        raise RuntimeError(f'git {args[0]}: {r.stderr.decode("utf8", "replace").strip()}')
    return r.stdout if binar else r.stdout.decode('utf8', 'replace')


def autor_env(u):
    nume = u['nume'] if u else 'Panoul de administrare'
    mail = f'{u["id"]}@aris-expert.cms' if u else 'cms@aris-expert.cms'   # fără e-mailurile reale în istoric
    return {'GIT_AUTHOR_NAME': nume, 'GIT_AUTHOR_EMAIL': mail, 'GIT_COMMITTER_NAME': nume, 'GIT_COMMITTER_EMAIL': mail}


def initializeaza(domeniu=''):
    """Prima pornire: copiază textele din cod în depozitul de conținut."""
    dest = C['continut']
    if (dest / '.git').is_dir():
        return
    tmp = dest.with_name(dest.name + '.nou')
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(COD / 'continut', tmp)
    (tmp / 'foto').mkdir(exist_ok=True)
    (tmp / 'foto' / '.gitkeep').touch()
    if domeniu:
        p = tmp / 'birou.json'
        b = json.loads(p.read_text('utf8'))
        b['domeniu'] = domeniu
        p.write_bytes(json_bytes(b))
    git('init', '-q', '-b', 'main', cwd=tmp)
    git('config', 'core.quotepath', 'false', cwd=tmp)
    git('add', '-A', cwd=tmp)
    git('commit', '-q', '-m', 'Textele inițiale ale site-ului', cwd=tmp, env=autor_env(None))
    tmp.rename(dest)
    jurnal(f'conținut inițializat în {dest}')


def schimbari():
    """Fișierele din ciornă diferite de ce e publicat: [(cod, cale)]."""
    out = git('status', '--porcelain=v1', '-z', '--untracked-files=all')
    rez = []
    parts = out.split('\0')
    i = 0
    while i < len(parts):
        p = parts[i]
        i += 1
        if not p:
            continue
        cod, cale = p[:2], p[3:]
        if cod[0] in 'RC':
            i += 1  # numele vechi urmează separat
        tip = 'nou' if '?' in cod or 'A' in cod else 'sters' if 'D' in cod else 'modificat'
        rez.append((tip, cale))
    return rez


def git_arata(rev, cale):
    r = subprocess.run(['git', 'show', f'{rev}:{cale}'], cwd=C['continut'], capture_output=True, timeout=60)
    return r.stdout if r.returncode == 0 else None


# ---------------------------------------------------------------- content files

def sectiune(sid):
    s = SECTIUNI.get(sid)
    if not s:
        raise Greseala('Secțiunea nu există.', 404)
    return s


def cale_element(s, eid=None):
    if s['tip'] == 'fisier':
        return C['continut'] / s['fisier']
    if not re.fullmatch(r'[a-z0-9-]{1,80}', eid or ''):
        raise Greseala('Elementul nu există.', 404)
    return C['continut'] / s['dosar'] / f'{eid}.json'


def citeste(path):
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise Greseala('Elementul nu există.', 404)
    try:
        return json.loads(data), amprenta(data)
    except json.JSONDecodeError:
        raise Greseala(f'Fișierul {path.name} este stricat. Readuceți o versiune din Istoric.', 500)


def elemente(s):
    folder = C['continut'] / s['dosar']
    rez = []
    for f in sorted(folder.glob('*.json')) if folder.is_dir() else []:
        try:
            d = json.loads(f.read_text('utf8'))
        except (OSError, json.JSONDecodeError):
            d = {}
        rez.append({'id': f.stem, 'titlu': d.get(s['titlu']) or f.stem, 'sub': d.get(s.get('sub', '')) or '',
                    'stare': d.get(s['stare']) if s.get('stare') else None, 'slug': d.get('slug') or f.stem,
                    'ordine': d.get(s['ordonare'].lstrip('-')) if s.get('ordonare') else None})
    if s.get('ordonare'):
        k = s['ordonare'].lstrip('-')
        inv = s['ordonare'].startswith('-')
        if k == 'ordine':
            rez.sort(key=lambda e: (e['ordine'] in (None, ''), float(e['ordine'] or 999), str(e['titlu'])))
        else:
            rez.sort(key=lambda e: str(e['ordine'] or ''), reverse=inv)
    return rez


def servicii_slugs():
    folder = C['continut'] / 'servicii'
    rez = []
    for f in sorted(folder.glob('*.json')):
        try:
            d = json.loads(f.read_text('utf8'))
            rez.append((d.get('slug') or f.stem, d.get('nume') or f.stem))
        except (OSError, json.JSONDecodeError):
            pass
    return rez


def foto_exista(fisier):
    stem = Path(fisier).stem
    for folder in (C['continut'] / 'foto', COD / 'static' / 'foto'):
        if (folder / fisier).is_file() or any(folder.glob(f'{glob_escape(stem)}-*.webp')) or any(folder.glob(f'{glob_escape(stem)}-*.jpg')):
            return True
    return False


def glob_escape(s):
    return re.sub(r'([*?\[])', r'[\1]', s)


# ---------------------------------------------------------------- validation

def gol(v):
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, dict)) and not v)


def curata_obiect(campuri, nou, vechi, ctx, cale, erori):
    """Păstrează cheile necunoscute din vechi, ia din nou doar câmpurile din schemă, verificate."""
    nou = nou if isinstance(nou, dict) else {}
    vechi = vechi if isinstance(vechi, dict) else {}
    out = dict(vechi)
    for c in campuri:
        if c['tip'] == 'titlu':
            continue
        k = c['nume']
        if c.get('doar_admin') and ctx['rol'] != 'admin':
            continue  # rămâne valoarea veche
        v = curata_valoare(c, nou.get(k), vechi.get(k), ctx, f'{cale}{k}', erori)
        if v is None:
            out.pop(k, None)
        else:
            out[k] = v
    return out


def text_curat(v, un_rand):
    s = str(v if v is not None else '').replace('\r\n', '\n').replace('\r', '\n')
    if un_rand:
        s = ' '.join(s.split('\n'))
    return s.strip()[:20000]


def curata_valoare(c, v, vechi, ctx, cale, erori):
    t = c['tip']
    def err(m):
        erori.append({'cale': cale, 'mesaj': m})
    if t in ('text', 'paragraf'):
        s = text_curat(v, t == 'text')
        if c.get('obligatoriu') and not s:
            err('Câmpul este obligatoriu.')
        elif s and c.get('model') and not re.search(c['model'], s):
            err(c.get('mesaj') or 'Valoarea nu are forma cerută.')
        return s
    if t == 'numar':
        if v in (None, ''):
            return None
        try:
            n = float(str(v).replace(',', '.'))
        except ValueError:
            err('Scrieți un număr.')
            return vechi
        return int(n) if n == int(n) else n
    if t == 'bifa':
        return bool(v)
    if t == 'data':
        s = str(v or '').strip()
        if s:
            try:
                date.fromisoformat(s)
            except ValueError:
                err('Data nu este corectă.')
        return s
    if t == 'alegere':
        s = str(v or '').strip()
        valori = [o['v'] for o in c.get('optiuni', [])] if c.get('optiuni') else ctx['servicii']
        if not s and c.get('obligatoriu'):
            err('Alegeți o variantă.')
        elif s and s not in valori:
            err('Varianta aleasă nu există.')
        return s
    if t == 'alegeri':
        valori = [o['v'] for o in c.get('optiuni', [])] if c.get('optiuni') else ctx['servicii']
        lst = []
        for x in v if isinstance(v, list) else []:
            if x in valori and x not in lst:
                lst.append(x)
        if c.get('max') and len(lst) > c['max']:
            err(f'Alegeți cel mult {c["max"]}.')
        return lst
    if t == 'lista':
        return [s for s in (text_curat(x, c.get('rand') != 'paragraf') for x in (v if isinstance(v, list) else [])) if s]
    if t == 'obiecte':
        lst = []
        vechi_l = vechi if isinstance(vechi, list) else []
        for i, item in enumerate(v if isinstance(v, list) else []):
            prev = vechi_l[i] if i < len(vechi_l) else {}
            sub_erori = []
            o = curata_obiect(c['campuri'], item, prev, ctx, f'{cale}.{len(lst)}.', sub_erori)
            if all(gol(o.get(x['nume'])) or o.get(x['nume']) is False for x in c['campuri'] if x['tip'] != 'titlu'):
                continue  # rând gol: se ignoră
            erori.extend(sub_erori)
            lst.append(o)
        return lst
    if t == 'foto':
        o = v if isinstance(v, dict) else {}
        f = str(o.get('fisier') or '').strip()
        alt = text_curat(o.get('alt'), True)
        leg = text_curat(o.get('legenda'), True)
        if not f:
            err('Alegeți o fotografie.')
        elif not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,120}', f) or not foto_exista(f):
            err('Fotografia nu există. Alegeți alta.')
        if f and not alt:
            err('Descrieți pe scurt ce se vede în fotografie (pentru cei care nu o pot vedea și pentru Google).')
        return {'fisier': f, 'alt': alt, 'legenda': leg}
    return vechi


# ---------------------------------------------------------------- placeholders and diffs

def note_obiect(campuri, d, cale, unde, out):
    d = d if isinstance(d, dict) else {}
    for c in campuri:
        if c['tip'] == 'titlu':
            continue
        k, v = c['nume'], d.get(c['nume'])
        p, e = f'{cale}{k}', unde + [c['eticheta']]
        if c.get('nota'):
            if str(v or '').strip():
                out.append({'cale': p, 'unde': e, 'text': str(v)})
            continue
        if 'gol' in c and gol(v):
            out.append({'cale': p, 'unde': e, 'text': f'{c["gol"]}: de completat'})
        if c['tip'] in ('text', 'paragraf'):
            out.extend({'cale': p, 'unde': e, 'text': m.group(1)} for m in MARCAJ.finditer(str(v or '')))
        elif c['tip'] == 'lista':
            for i, r in enumerate(v or []):
                out.extend({'cale': f'{p}.{i}', 'unde': e + [f'rândul {i + 1}'], 'text': m.group(1)} for m in MARCAJ.finditer(str(r)))
        elif c['tip'] == 'obiecte':
            for i, item in enumerate(v or []):
                rez = str((item or {}).get(c.get('rezumat', ''), '') or '')[:50]
                note_obiect(c['campuri'], item, f'{p}.{i}.', e + [f'{i + 1}. {rez}'.strip()], out)


def toate_notele():
    rez = []
    for s in SCHEMA['sectiuni']:
        if s['tip'] == 'fisier':
            ids = [None]
        else:
            ids = [e['id'] for e in elemente(s)]
        for eid in ids:
            try:
                d, _ = citeste(cale_element(s, eid))
            except Greseala:
                continue
            note = []
            note_obiect(s['campuri'], d, '', [], note)
            if note:
                ciorna = bool(s.get('stare')) and d.get(s['stare']) != 'publicat'
                rez.append({'sectiune': s['id'], 'id': eid, 'titlu': s['eticheta'] if eid is None else f'{s["eticheta"]}: {d.get(s["titlu"]) or eid}',
                            'ciorna': ciorna, 'note': note})
    return rez


def scurt(v):
    if isinstance(v, bool):
        return 'da' if v else 'nu'
    if isinstance(v, list):
        v = '\n'.join(str(x if not isinstance(x, dict) else x.get('fisier', '')) for x in v)
    if isinstance(v, dict):
        v = ', '.join(f'{x}' for x in v.values() if x)
    s = str(v if v is not None else '')
    return s if len(s) <= 400 else s[:400] + '…'


def dif_obiect(campuri, a, b, unde, out):
    a = a if isinstance(a, dict) else {}
    b = b if isinstance(b, dict) else {}
    stiute = set()
    for c in campuri:
        if c['tip'] == 'titlu':
            continue
        k = c['nume']
        stiute.add(k)
        va, vb = a.get(k), b.get(k)
        e = unde + [c['eticheta']]
        if c['tip'] == 'obiecte':
            la, lb = va if isinstance(va, list) else [], vb if isinstance(vb, list) else []
            for i in range(max(len(la), len(lb))):
                rez = str(((lb[i] if i < len(lb) else la[i]) or {}).get(c.get('rezumat', ''), '') or '')[:50]
                ei = e + [f'{i + 1}. {rez}'.strip()]
                if i >= len(la):
                    out.append({'unde': ei, 'vechi': '', 'nou': '(adăugat)'})
                elif i >= len(lb):
                    out.append({'unde': ei, 'vechi': '(șters)', 'nou': ''})
                else:
                    dif_obiect(c['campuri'], la[i], lb[i], ei, out)
        elif (va if not gol(va) else None) != (vb if not gol(vb) else None):
            out.append({'unde': e, 'vechi': scurt(va), 'nou': scurt(vb)})
    alte = sorted(k for k in set(a) | set(b) if k not in stiute and a.get(k) != b.get(k))
    for k in [x for x in alte if x in AUTOMATE]:
        out.append({'unde': unde + [AUTOMATE[k]], 'vechi': scurt(a.get(k)), 'nou': scurt(b.get(k))})
    alte = [x for x in alte if x not in AUTOMATE]
    if alte:
        out.append({'unde': unde + ['Alte date'], 'vechi': ', '.join(alte), 'nou': '(modificate automat)'})


def sectiune_din_cale(cale):
    for s in SCHEMA['sectiuni']:
        if s['tip'] == 'fisier' and cale == s['fisier']:
            return s, None
        if s['tip'] == 'colectie' and cale.startswith(s['dosar'] + '/') and cale.endswith('.json'):
            return s, cale[len(s['dosar']) + 1:-5]
    return None, None


def eticheta_fisier(cale, d=None):
    s, eid = sectiune_din_cale(cale)
    if s is None:
        if cale.startswith('foto/'):
            return 'Fotografii', None, None
        return cale, None, None
    if eid is None:
        return s['eticheta'], s['id'], None
    titlu = (d or {}).get(s['titlu']) or eid
    return f'{s["eticheta"]}: {titlu}', s['id'], eid


def diferente_fisier(cale, vechi_b, nou_b):
    s, _ = sectiune_din_cale(cale)
    def js(b):
        if not b or not cale.endswith('.json'):
            return None
        try:
            return json.loads(b)
        except ValueError:
            return None
    a, b = js(vechi_b), js(nou_b)
    eticheta, sid, eid = eticheta_fisier(cale, b or a)
    rez = {'fisier': cale, 'eticheta': eticheta, 'sectiune': sid, 'id': eid, 'campuri': []}
    if s is None:
        rez['tip'] = 'nou' if vechi_b is None else 'sters' if nou_b is None else 'modificat'
        return rez
    if a is None:
        rez['tip'] = 'nou'
    elif b is None:
        rez['tip'] = 'sters'
    else:
        rez['tip'] = 'modificat'
        dif_obiect(s['campuri'], a, b, [], rez['campuri'])
    return rez


def grupeaza_foto(lista):
    """Fișierele de fotografii (variante -600.webp etc.) devin un singur rând."""
    out, foto = [], {}
    for x in lista:
        if x['fisier'].startswith('foto/'):
            nume = x['fisier'][5:]
            if nume == '.gitkeep':
                continue
            stem = re.sub(r'-\d+\.(webp|jpg)$', '', nume)
            foto.setdefault(stem, x['tip'])
        else:
            out.append(x)
    for stem, tip in sorted(foto.items()):
        out.append({'fisier': f'foto/{stem}', 'eticheta': f'Fotografie: {stem}', 'sectiune': 'fotografii', 'id': None,
                    'tip': tip, 'campuri': []})
    return out


# ---------------------------------------------------------------- building the site

def construieste(mod, src, iesire, baza=None, istoric=None):
    rap = Path(tempfile.mkstemp(prefix='raport-', suffix='.json')[1])
    cmd = [sys.executable, str(COD / 'build.py'), {'productie': '--productie', 'previzualizare': '--previzualizare'}[mod],
           '--continut', str(src), '--iesire', str(iesire), '--raport', str(rap)]
    if istoric:
        cmd += ['--istoric', str(istoric)]
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    if baza:
        env['BAZA_SITE'] = baza
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
        avert = [l.removeprefix('Atenție: ') for l in r.stderr.splitlines() if l.startswith('Atenție:')]
        if r.returncode:
            err = '\n'.join(l for l in r.stderr.splitlines() if not l.startswith('Atenție:')).strip()
            return {'ok': False, 'eroare': err.removeprefix('Eroare: ') or 'Generarea a eșuat.', 'avertismente': avert,
                    'la': acum()}
        raport = json.loads(rap.read_text('utf8'))
        return {'ok': True, 'eroare': None, 'avertismente': avert, 'note': raport['note'], 'google': raport['google'],
                'domeniu': raport['domeniu'], 'la': acum()}
    finally:
        rap.unlink(missing_ok=True)


def acum():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def previzualizeaza():
    STARE['previzualizare'] = construieste('previzualizare', C['continut'], C['previz'], baza='/admin/previzualizare/')
    return STARE['previzualizare']


def publica_din_head():
    """Site-ul public din ultima versiune publicată (fără ciornele de acum)."""
    with tempfile.TemporaryDirectory(prefix='aris-publicat-') as tmp:
        data = git('archive', '--format=tar', 'HEAD', binar=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            tf.extractall(tmp, filter='data')
        STARE['public'] = construieste('productie', tmp, C['public'], istoric=C['continut'])
    if STARE['public']['ok']:
        jurnal('site-ul public a fost generat')
    else:
        jurnal(f'site-ul public NU a fost generat: {STARE["public"]["eroare"]}')
    return STARE['public']


def oglinda():
    """Copie de siguranță a istoricului într-un depozit git (opțional, ARIS_OGLINDA)."""
    url = C.get('oglinda')
    if not url:
        return
    def ruleaza():
        cheie = C['cms'] / 'oglinda'
        ssh = (f'ssh -i {cheie} -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=accept-new '
               f'-o UserKnownHostsFile={C["cms"] / "known_hosts"}')
        r = subprocess.run(['git', 'push', '--force', '-q', url, 'HEAD:main'], cwd=C['continut'], capture_output=True,
                           text=True, timeout=120, env={**os.environ, 'GIT_SSH_COMMAND': ssh, 'GIT_TERMINAL_PROMPT': '0'})
        STARE['oglinda'] = {'ok': r.returncode == 0, 'eroare': r.stderr.strip()[-500:] or None, 'la': acum()}
        if r.returncode:
            jurnal(f'oglinda: {r.stderr.strip()}')
    threading.Thread(target=ruleaza, daemon=True).start()


# ---------------------------------------------------------------- users and sessions

SCRYPT = (2 ** 15, 8, 3)   # OWASP: N=2^15, r=8, p=3 (32 MiB)
SEMAFOR_SCRYPT = threading.BoundedSemaphore(2)


def hash_parola(parola, sare=None, n=SCRYPT[0], r=SCRYPT[1], p=SCRYPT[2]):
    sare = sare or secrets.token_bytes(16)
    with SEMAFOR_SCRYPT:
        h = hashlib.scrypt(parola.encode('utf8'), salt=sare, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    return f'scrypt${n}${r}${p}${base64.b64encode(sare).decode()}${base64.b64encode(h).decode()}'


def verifica_parola(parola, stocat):
    try:
        _, n, r, p, sare, h = stocat.split('$')
        calc = hash_parola(parola, base64.b64decode(sare), int(n), int(r), int(p))
        return hmac.compare_digest(calc.split('$')[-1], h)
    except (ValueError, TypeError):
        return False


HASH_FALS = None  # pentru conturi inexistente, ca timpul de răspuns să fie același


def parola_temporara():
    alfabet = 'abcdefghjkmnpqrstuvwxyz23456789'
    return '-'.join(''.join(secrets.choice(alfabet) for _ in range(4)) for _ in range(4))


def verifica_parola_noua(parola, email):
    if len(parola) < 10:
        raise Greseala('Parola trebuie să aibă cel puțin 10 caractere.')
    if len(parola) > 200:
        raise Greseala('Parola este prea lungă.')
    if parola.lower() in (email.lower(), email.split('@')[0].lower()) or len(set(parola)) < 4:
        raise Greseala('Alegeți o parolă mai greu de ghicit.')


class Conturi:
    def __init__(self, path):
        self.path = path
        self.lacat = threading.Lock()

    def toate(self):
        try:
            return json.loads(self.path.read_text('utf8'))
        except FileNotFoundError:
            return []

    def salveaza(self, lst):
        scrie_atomic(self.path, json_bytes(lst), 0o600)

    def dupa_email(self, email):
        email = email.strip().lower()
        return next((u for u in self.toate() if u['email'] == email), None)

    def dupa_id(self, uid):
        return next((u for u in self.toate() if u['id'] == uid), None)

    def modifica(self, uid, **kw):
        with self.lacat:
            lst = self.toate()
            for u in lst:
                if u['id'] == uid:
                    u.update(kw)
            self.salveaza(lst)

    def creeaza_sau_reseteaza(self, email, nume, rol):
        email = email.strip().lower()
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            raise Greseala('Adresa de e-mail nu pare corectă.')
        if rol not in ('admin', 'editor'):
            raise Greseala('Rolul trebuie să fie admin sau editor.')
        temp = parola_temporara()
        h = hash_parola(temp)
        with self.lacat:
            lst = self.toate()
            u = next((x for x in lst if x['email'] == email), None)
            if u:
                u.update(parola=h, schimba_parola=True, nume=nume or u['nume'], rol=rol)
            else:
                u = {'id': secrets.token_hex(6), 'email': email, 'nume': nume.strip() or email, 'rol': rol, 'parola': h,
                     'schimba_parola': True, 'creat': acum(), 'ultima_intrare': None}
                lst.append(u)
            self.salveaza(lst)
        return u, temp

    def sterge(self, uid):
        with self.lacat:
            self.salveaza([u for u in self.toate() if u['id'] != uid])


class Sesiuni:
    INACTIV = 24 * 3600
    MAXIM = 14 * 24 * 3600

    def __init__(self, path):
        self.path = path
        self.lacat = threading.Lock()
        try:
            self.d = json.loads(path.read_text('utf8'))
        except (FileNotFoundError, json.JSONDecodeError):
            self.d = {}

    def _salveaza(self):
        scrie_atomic(self.path, json.dumps(self.d).encode(), 0o600)

    @staticmethod
    def _cheie(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def creeaza(self, uid):
        token = secrets.token_urlsafe(32)
        t = time.time()
        with self.lacat:
            self.d = {k: v for k, v in self.d.items() if self._valida(v, t)}
            self.d[self._cheie(token)] = {'uid': uid, 'csrf': secrets.token_urlsafe(24), 'creat': t, 'activ': t}
            self._salveaza()
        return token

    def _valida(self, s, t):
        return t - s['activ'] < self.INACTIV and t - s['creat'] < self.MAXIM

    def gaseste(self, token):
        if not token:
            return None
        t = time.time()
        with self.lacat:
            s = self.d.get(self._cheie(token))
            if not s or not self._valida(s, t):
                return None
            if t - s['activ'] > 300:
                s['activ'] = t
                self._salveaza()
            return s

    def sterge(self, token=None, uid=None, pastreaza=None):
        with self.lacat:
            if token:
                self.d.pop(self._cheie(token), None)
            if uid:
                self.d = {k: v for k, v in self.d.items() if v['uid'] != uid or k == pastreaza}
            self._salveaza()


class Limitator:
    """Încercările greșite de autentificare: 10 pe IP și 5 pe cont, la 15 minute."""
    FEREASTRA = 15 * 60

    def __init__(self):
        self.d = {}
        self.lacat = threading.Lock()

    def _curata(self, k, t):
        self.d[k] = [x for x in self.d.get(k, []) if t - x < self.FEREASTRA]
        return self.d[k]

    def blocat(self, ip, email):
        t = time.time()
        with self.lacat:
            a, b = self._curata('ip:' + ip, t), self._curata('em:' + email, t)
            if len(a) >= 10 or len(b) >= 5:
                prima = min((a if len(a) >= 10 else b))
                return max(1, int((self.FEREASTRA - (t - prima)) / 60) + 1)
        return 0

    def greseala(self, ip, email):
        t = time.time()
        with self.lacat:
            self._curata('ip:' + ip, t).append(t)
            self._curata('em:' + email, t).append(t)

    def reuseste(self, email):
        with self.lacat:
            self.d.pop('em:' + email, None)


# ---------------------------------------------------------------- photos

def proceseaza_foto(data, nume_original):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise Greseala('Pe server lipsește pachetul python3-pil (sudo apt install python3-pil).', 500)
    Image.MAX_IMAGE_PIXELS = 60_000_000
    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in ('JPEG', 'PNG', 'WEBP', 'MPO'):
            raise Greseala('Încărcați o fotografie JPG, PNG sau WebP.')
        im.load()
    except Greseala:
        raise
    except Exception:
        raise Greseala('Fișierul nu este o fotografie pe care o putem citi. Salvați-o ca JPG și încercați din nou.')
    im = ImageOps.exif_transpose(im)
    if im.mode not in ('RGB',):
        fundal = Image.new('RGB', im.size, (255, 255, 255))
        im = im.convert('RGBA')
        fundal.paste(im, mask=im.split()[-1])
        im = fundal
    if im.width < 500:
        raise Greseala(f'Fotografia e prea mică ({im.width} pixeli lățime). Folosiți una de cel puțin 1000 de pixeli.')
    baza = re.sub(r'-+', '-', re.sub(r'[^a-z0-9]+', '-', strip_diacritice(Path(nume_original).stem.lower()))).strip('-')[:40] or 'foto'
    baza = re.sub(r'-\d+$', '', baza) or 'foto'
    stem = f'{baza}-{hashlib.sha256(data).hexdigest()[:6]}'
    folder = C['continut'] / 'foto'
    folder.mkdir(exist_ok=True)
    latimi = sorted({w for w in LATIMI if w < im.width} | {min(im.width, LATIMI[-1])})
    for w in latimi:
        h = round(im.height * w / im.width)
        r = im.resize((w, h), Image.LANCZOS) if w != im.width else im
        r.save(folder / f'{stem}-{w}.webp', 'WEBP', quality=80, method=6)
    w = latimi[-1]
    r = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS) if w != im.width else im
    r.save(folder / f'{stem}-{w}.jpg', 'JPEG', quality=82, optimize=True, progressive=True)
    return f'{stem}.jpg', im.width, im.height


def strip_diacritice(s):
    return s.translate(str.maketrans('ăâîșşțţ', 'aaisstt'))


def lista_foto():
    folosite = {}
    for s in SCHEMA['sectiuni']:
        ids = [None] if s['tip'] == 'fisier' else [e['id'] for e in elemente(s)]
        for eid in ids:
            try:
                d, _ = citeste(cale_element(s, eid))
            except Greseala:
                continue
            for c in s['campuri']:
                if c['tip'] == 'foto' and isinstance(d.get(c['nume']), dict):
                    f = d[c['nume']].get('fisier')
                    if f:
                        folosite.setdefault(Path(f).stem, []).append(f'{s["eticheta"]}: {c["eticheta"]}')
    rez = []
    for sursa, folder in (('incarcata', C['continut'] / 'foto'), ('inclusa', COD / 'static' / 'foto')):
        grupe = {}
        for f in sorted(folder.glob('*')) if folder.is_dir() else []:
            m = re.fullmatch(r'(.+)-(\d+)\.(webp|jpg)', f.name)
            if m:
                grupe.setdefault(m.group(1), []).append((int(m.group(2)), f.name))
        for stem, variante in grupe.items():
            if any(x['stem'] == stem for x in rez):
                continue
            variante.sort()
            mic = next((n for w, n in variante if n.endswith('.webp')), variante[0][1])
            rez.append({'stem': stem, 'fisier': f'{stem}.jpg', 'sursa': sursa, 'latime': variante[-1][0],
                        'miniatura': f'/admin/api/foto/{mic}', 'folosita': folosite.get(stem, [])})
    rez.sort(key=lambda x: (x['sursa'] != 'incarcata', x['stem']))
    return rez


# ---------------------------------------------------------------- HTTP

CSP_ADMIN = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; font-src 'self'; "
             "connect-src 'self'; frame-src 'self'; frame-ancestors 'self'; form-action 'self'; base-uri 'none'; object-src 'none'")


def csp_previzualizare():
    if 'csp_prev' not in C:
        h = subprocess.run([sys.executable, str(COD / 'build.py'), '--csp'], capture_output=True, text=True).stdout.strip()
        C['csp_prev'] = (f"default-src 'self'; script-src 'self' {h}; style-src 'self'; img-src 'self' data:; font-src 'self'; "
                         "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")
    return C['csp_prev']


RUTE = []


def ruta(metoda, model, autentificat=True, admin=False):
    def dec(f):
        RUTE.append((metoda, re.compile(model + r'$'), f, autentificat, admin))
        return f
    return dec


class Cerere(BaseHTTPRequestHandler):
    server_version = 'aris-cms'
    sys_version = ''
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def log_request(self, code='-', size='-'):
        if C.get('dev') or str(code)[0] in '45':
            jurnal(f'{self.command} {self.path.split("?")[0]} {code}')

    # -------- helpers
    def ip(self):
        if self.client_address[0] in ('127.0.0.1', '::1') and self.headers.get('X-Real-IP'):
            return self.headers['X-Real-IP'].strip()
        return self.client_address[0]

    def antete_securitate(self, csp=CSP_ADMIN):
        self.send_header('Content-Security-Policy', csp)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=(), usb=()')
        self.send_header('X-Robots-Tag', 'noindex, nofollow')
        if not C.get('dev'):
            self.send_header('Strict-Transport-Security', 'max-age=15552000')

    def trimite(self, status, corp, tip='application/json; charset=utf-8', antete=None, csp=CSP_ADMIN, cache='no-store'):
        if isinstance(corp, (dict, list)):
            corp = json.dumps(corp, ensure_ascii=False).encode('utf8')
        elif isinstance(corp, str):
            corp = corp.encode('utf8')
        self.send_response(status)
        self.send_header('Content-Type', tip)
        self.send_header('Content-Length', str(len(corp)))
        self.send_header('Cache-Control', cache)
        if csp:
            self.antete_securitate(csp)
        for k, v in (antete or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(corp)

    def fisier(self, path, csp=CSP_ADMIN, cache='no-store', status=200):
        tip = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if tip.startswith('text/') or tip in ('application/javascript', 'image/svg+xml', 'application/json'):
            tip += '; charset=utf-8'
        self.trimite(status, path.read_bytes(), tip, csp=csp, cache=cache)

    def corp(self, maxim=2 * 1024 * 1024):
        n = int(self.headers.get('Content-Length') or 0)
        if n > maxim:
            raise Greseala('Fișierul este prea mare.', 413)
        return self.rfile.read(n) if n else b''

    def json_corp(self):
        if not (self.headers.get('Content-Type') or '').startswith('application/json'):
            raise Greseala('Cerere greșită.', 415)
        try:
            return json.loads(self.corp() or b'{}')
        except json.JSONDecodeError:
            raise Greseala('Cerere greșită.', 400)

    def cookie(self):
        nume = C['cookie']
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == nume:
                return v
        return None

    def seteaza_cookie(self, token, max_age):
        attrs = f'{C["cookie"]}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}'
        if not C.get('dev'):
            attrs += '; Secure'
        return {'Set-Cookie': attrs}

    def origine_buna(self):
        o = self.headers.get('Origin')
        if not o:
            return True
        return urlsplit(o).netloc == self.headers.get('Host')

    # -------- dispatch
    def do_GET(self):
        self.ruleaza('GET')

    def do_HEAD(self):
        self.ruleaza('GET')

    def do_POST(self):
        self.ruleaza('POST')

    def ruleaza(self, metoda):
        cale = unquote(urlsplit(self.path).path)
        self.query = parse_qs(urlsplit(self.path).query)
        try:
            if not cale.startswith('/admin'):
                if C.get('dev'):
                    return self.site_public(cale, metoda)
                raise Greseala('Pagina nu există.', 404)
            if cale in ('/admin', '/admin/'):
                return self.pagina_admin()
            if cale.startswith('/admin/static/'):
                return self.static_admin(cale[len('/admin/static/'):])
            if cale == '/admin/previzualizare' :
                return self.trimite(302, b'', antete={'Location': '/admin/previzualizare/'})
            if cale.startswith('/admin/previzualizare/'):
                return self.previzualizare(cale[len('/admin/previzualizare/'):])
            for m, model, f, aut, adm in RUTE:
                if m != metoda:
                    continue
                g = model.fullmatch(cale)
                if not g:
                    continue
                self.utilizator, self.sesiune = None, None
                if aut:
                    self.autentifica(metoda, cale, adm)
                elif metoda == 'POST' and not self.origine_buna():
                    raise Greseala('Cerere respinsă.', 403)
                return f(self, *g.groups())
            raise Greseala('Pagina nu există.', 404)
        except Greseala as e:
            self.trimite(e.status, {'eroare': e.mesaj, 'erori': e.erori})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            jurnal(f'EROARE {metoda} {cale}: {type(e).__name__}: {e}')
            import traceback
            traceback.print_exc()
            try:
                self.trimite(500, {'eroare': 'A apărut o eroare pe server. Încercați din nou; dacă se repetă, anunțați administratorul.'})
            except Exception:  # noqa: BLE001
                pass

    def autentifica(self, metoda, cale, adm):
        s = C['sesiuni'].gaseste(self.cookie())
        u = C['conturi'].dupa_id(s['uid']) if s else None
        if not u:
            raise Greseala('Intrați din nou în cont.', 401)
        if metoda == 'POST':
            if not self.origine_buna() or not hmac.compare_digest(self.headers.get('X-CSRF') or '', s['csrf']):
                raise Greseala('Sesiunea a expirat. Reîncărcați pagina.', 403)
        if u.get('schimba_parola') and cale not in ('/admin/api/sesiune', '/admin/api/parola', '/admin/api/iesire'):
            raise Greseala('Schimbați întâi parola temporară.', 403)
        if adm and u['rol'] != 'admin':
            raise Greseala('Doar administratorul poate face asta.', 403)
        self.utilizator, self.sesiune = u, s

    # -------- static
    def pagina_admin(self):
        html = (ADMIN / 'index.html').read_text('utf8')
        v = amprenta((ADMIN / 'admin.js').read_bytes() + (ADMIN / 'admin.css').read_bytes())
        self.trimite(200, html.replace('{{v}}', v), 'text/html; charset=utf-8')

    def static_admin(self, nume):
        if nume.startswith('fonts/'):
            p = COD / 'static' / 'fonts' / nume[6:]
            base = COD / 'static' / 'fonts'
        else:
            p, base = ADMIN / nume, ADMIN
        p = p.resolve()
        if not p.is_relative_to(base.resolve()) or not p.is_file():
            raise Greseala('Fișierul nu există.', 404)
        self.fisier(p, cache='public, max-age=31536000, immutable' if self.query.get('v') or nume.startswith('fonts/') else 'no-cache')

    def previzualizare(self, rest):
        s = C['sesiuni'].gaseste(self.cookie())
        if not s or not C['conturi'].dupa_id(s['uid']):
            return self.trimite(302, b'', antete={'Location': '/admin/'})
        self.serveste_dosar(C['previz'], rest, csp_previzualizare())

    def serveste_dosar(self, root, rest, csp):
        root = root.resolve()
        p = (root / rest).resolve()
        if not p.is_relative_to(root):
            raise Greseala('Pagina nu există.', 404)
        if p.is_dir():
            if not rest.endswith('/') and rest:
                return self.trimite(308, b'', antete={'Location': self.path.split('?')[0] + '/'}, csp=csp)
            p = p / 'index.html'
        if any(part.startswith('.') for part in p.relative_to(root).parts) or not p.is_file():
            nf = root / '404.html'
            if nf.is_file():
                return self.fisier(nf, csp=csp, status=404)
            raise Greseala('Pagina nu există.', 404)
        self.fisier(p, csp=csp, cache='no-store')

    def site_public(self, cale, metoda):
        """Doar local (--dev): site-ul public la /, ca pe server."""
        if cale == '/consimtamant' and metoda == 'POST':
            return self.trimite(204, b'')
        self.serveste_dosar(C['public'], cale.lstrip('/'), csp_previzualizare())


# ---------------------------------------------------------------- API: account

def date_utilizator(u):
    return {'id': u['id'], 'email': u['email'], 'nume': u['nume'], 'rol': u['rol'], 'schimba_parola': bool(u.get('schimba_parola'))}


@ruta('GET', r'/admin/api/versiune', autentificat=False)
def api_versiune(h):
    v = C.get('versiune', '')   # the code version this process started with (GitHub Actions waits for it)
    p = STARE['public']
    h.trimite(200, {'cod': v, 'public_ok': bool(p.get('ok')), 'eroare': p.get('eroare') if not p.get('ok') else None})


@ruta('GET', r'/admin/api/sesiune', autentificat=False)
def api_sesiune(h):
    s = C['sesiuni'].gaseste(h.cookie())
    u = C['conturi'].dupa_id(s['uid']) if s else None
    if not u:
        return h.trimite(401, {'eroare': 'Nu sunteți autentificat.'})
    h.trimite(200, {'utilizator': date_utilizator(u), 'csrf': s['csrf'], 'dev': bool(C.get('dev'))})


@ruta('POST', r'/admin/api/autentificare', autentificat=False)
def api_autentificare(h):
    global HASH_FALS
    d = h.json_corp()
    email, parola = str(d.get('email') or '').strip().lower()[:200], str(d.get('parola') or '')[:200]
    ip = h.ip()
    minute = C['limitator'].blocat(ip, email)
    if minute:
        raise Greseala(f'Prea multe încercări greșite. Încercați din nou peste {minute} minute.', 429)
    u = C['conturi'].dupa_email(email)
    if HASH_FALS is None:
        HASH_FALS = hash_parola(secrets.token_hex(8))
    ok = verifica_parola(parola, u['parola'] if u else HASH_FALS) and u is not None
    if not ok:
        C['limitator'].greseala(ip, email)
        jurnal(f'autentificare greșită pentru {email!r} de la {ip}')
        raise Greseala('E-mailul sau parola nu sunt corecte.', 401)
    C['limitator'].reuseste(email)
    token = C['sesiuni'].creeaza(u['id'])
    C['conturi'].modifica(u['id'], ultima_intrare=acum())
    jurnal(f'{email} a intrat în cont')
    s = C['sesiuni'].gaseste(token)
    h.trimite(200, {'utilizator': date_utilizator(u), 'csrf': s['csrf']}, antete=h.seteaza_cookie(token, Sesiuni.MAXIM))


@ruta('POST', r'/admin/api/iesire')
def api_iesire(h):
    C['sesiuni'].sterge(token=h.cookie())
    h.trimite(200, {'ok': True}, antete=h.seteaza_cookie('', 0))


@ruta('POST', r'/admin/api/parola')
def api_parola(h):
    d = h.json_corp()
    u = h.utilizator
    if not verifica_parola(str(d.get('veche') or ''), u['parola']):
        raise Greseala('Parola actuală nu este corectă.')
    noua = str(d.get('noua') or '')
    verifica_parola_noua(noua, u['email'])
    if noua == d.get('veche'):
        raise Greseala('Parola nouă trebuie să fie diferită de cea veche.')
    C['conturi'].modifica(u['id'], parola=hash_parola(noua), schimba_parola=False)
    C['sesiuni'].sterge(uid=u['id'], pastreaza=Sesiuni._cheie(h.cookie()))
    jurnal(f'{u["email"]} și-a schimbat parola')
    h.trimite(200, {'ok': True})


# ---------------------------------------------------------------- API: users (admin)

@ruta('GET', r'/admin/api/utilizatori', admin=True)
def api_utilizatori(h):
    h.trimite(200, [{**date_utilizator(u), 'creat': u.get('creat'), 'ultima_intrare': u.get('ultima_intrare')}
                    for u in C['conturi'].toate()])


@ruta('POST', r'/admin/api/utilizatori', admin=True)
def api_utilizator_nou(h):
    d = h.json_corp()
    if C['conturi'].dupa_email(str(d.get('email') or '')):
        raise Greseala('Există deja un cont cu acest e-mail.')
    u, temp = C['conturi'].creeaza_sau_reseteaza(str(d.get('email') or ''), str(d.get('nume') or '').strip()[:80], d.get('rol'))
    jurnal(f'{h.utilizator["email"]} a creat contul {u["email"]} ({u["rol"]})')
    h.trimite(200, {'utilizator': date_utilizator(u), 'parola': temp})


@ruta('POST', r'/admin/api/utilizatori/([0-9a-f]{12})', admin=True)
def api_utilizator(h, uid):
    d = h.json_corp()
    u = C['conturi'].dupa_id(uid)
    if not u:
        raise Greseala('Contul nu există.', 404)
    admini = [x for x in C['conturi'].toate() if x['rol'] == 'admin']
    actiune = d.get('actiune')
    if actiune == 'sterge':
        if uid == h.utilizator['id']:
            raise Greseala('Nu vă puteți șterge propriul cont.')
        C['conturi'].sterge(uid)
        C['sesiuni'].sterge(uid=uid)
        jurnal(f'{h.utilizator["email"]} a șters contul {u["email"]}')
        return h.trimite(200, {'ok': True})
    if actiune == 'reseteaza':
        _, temp = C['conturi'].creeaza_sau_reseteaza(u['email'], u['nume'], u['rol'])
        C['sesiuni'].sterge(uid=uid)
        jurnal(f'{h.utilizator["email"]} a resetat parola pentru {u["email"]}')
        return h.trimite(200, {'parola': temp})
    if actiune == 'rol':
        rol = d.get('rol')
        if rol not in ('admin', 'editor'):
            raise Greseala('Rol necunoscut.')
        if u['rol'] == 'admin' and rol != 'admin' and len(admini) <= 1:
            raise Greseala('Trebuie să rămână cel puțin un administrator.')
        C['conturi'].modifica(uid, rol=rol)
        return h.trimite(200, {'ok': True})
    raise Greseala('Acțiune necunoscută.')


# ---------------------------------------------------------------- API: content

@ruta('GET', r'/admin/api/schema')
def api_schema(h):
    h.trimite(200, {'sectiuni': SCHEMA['sectiuni'], 'servicii': [{'v': s, 'e': n} for s, n in servicii_slugs()]})


def stare_completa():
    lst = []
    for tip, cale in schimbari():
        data = None
        if tip != 'sters' and cale.endswith('.json'):
            try:
                data = json.loads((C['continut'] / cale).read_text('utf8'))
            except (OSError, json.JSONDecodeError):
                pass
        et, sid, eid = eticheta_fisier(cale, data)
        lst.append({'fisier': cale, 'eticheta': et, 'sectiune': sid, 'id': eid, 'tip': tip})
    lst = grupeaza_foto(lst)
    prev = STARE['previzualizare']
    articole_ciorna = set()
    for e in elemente(SECTIUNI['ghid']):
        if e['stare'] != 'publicat':
            articole_ciorna.add(f'ghid/{e["slug"]}/index.html')
    note_site = [n for n in prev.get('note') or [] if n[0] not in articole_ciorna]
    b = {}
    try:
        b, _ = citeste(C['continut'] / 'birou.json')
    except Greseala:
        pass
    ultima = git('log', '-1', '--format=%an%x1f%aI%x1f%s').strip().split('\x1f')
    return {
        'nepublicate': lst,
        'previzualizare': {k: prev.get(k) for k in ('ok', 'eroare', 'avertismente', 'la')},
        'public': {k: STARE['public'].get(k) for k in ('ok', 'eroare', 'la')},
        'ultima': {'autor': ultima[0], 'data': ultima[1], 'mesaj': ultima[2]} if len(ultima) == 3 else None,
        'google': {'domeniu': b.get('domeniu') or '', 'indexare': bool(b.get('indexare')),
                   'note_site': len({(p, t) for p, t in note_site}), 'pagini_cu_note': len({p for p, _ in note_site})},
        'oglinda': {'activa': bool(C.get('oglinda')), **STARE['oglinda']},
    }


@ruta('GET', r'/admin/api/stare')
def api_stare(h):
    with LACAT:
        h.trimite(200, {**stare_completa(), 'note': toate_notele()})


@ruta('GET', r'/admin/api/continut/([a-z]+)')
def api_sectiune(h, sid):
    s = sectiune(sid)
    with LACAT:
        if s['tip'] == 'fisier':
            d, v = citeste(cale_element(s))
            return h.trimite(200, {'date': d, 'versiune': v})
        modificate = {c for _, c in schimbari()}
        lst = elemente(s)
        for e in lst:
            e['nepublicat'] = f'{s["dosar"]}/{e["id"]}.json' in modificate
        h.trimite(200, {'elemente': lst})


@ruta('GET', r'/admin/api/continut/([a-z]+)/([a-z0-9-]+)')
def api_element(h, sid, eid):
    s = sectiune(sid)
    if s['tip'] != 'colectie':
        raise Greseala('Elementul nu există.', 404)
    with LACAT:
        d, v = citeste(cale_element(s, eid))
        publicat = git_arata('HEAD', f'{s["dosar"]}/{eid}.json') is not None
        h.trimite(200, {'date': d, 'versiune': v, 'publicat': publicat})


def salveaza(h, s, eid, nou):
    """Scrie ciorna și regenerează previzualizarea. eid=None: element nou într-o colecție."""
    d = h.json_corp()
    u = h.utilizator
    with LACAT:
        ctx = {'rol': u['rol'], 'servicii': [x for x, _ in servicii_slugs()]}
        if s['tip'] == 'fisier':
            path = cale_element(s)
            vechi, v = citeste(path)
        elif nou:
            vechi, v, path = {}, None, None
        else:
            path = cale_element(s, eid)
            vechi, v = citeste(path)
        if not nou and d.get('versiune') != v:
            raise Greseala('Altcineva a modificat pagina între timp. Copiați-vă textul, reîncărcați pagina și încercați din nou.', 409)
        erori = []
        date_noi = curata_obiect(s['campuri'], d.get('date'), vechi, ctx, '', erori)
        if s['tip'] == 'colectie':
            slug = date_noi.get('slug', '')
            if s['id'] == 'servicii' and slug in REZERVATE:
                erori.append({'cale': 'slug', 'mesaj': 'Această adresă este rezervată. Alegeți alta.'})
            for e in elemente(s):
                if e['id'] != eid and (e['slug'] == slug or (nou and e['id'] == slug)):
                    erori.append({'cale': 'slug', 'mesaj': 'Există deja o pagină cu această adresă.'})
            if nou and slug and not erori:
                path = cale_element(s, slug)
        if erori:
            raise Greseala('Verificați câmpurile marcate cu roșu.', 422, erori)
        data = json_bytes(date_noi)
        scrie_atomic(path, data, 0o640)
        prev = previzualizeaza()
        jurnal(f'{u["email"]} a salvat {path.relative_to(C["continut"])}')
        h.trimite(200, {'versiune': amprenta(data), 'id': path.stem, 'previzualizare': {k: prev.get(k) for k in ('ok', 'eroare', 'avertismente')},
                        'nepublicate': len(grupeaza_foto([{'fisier': c, 'tip': t} for t, c in schimbari()]))})


@ruta('POST', r'/admin/api/continut/([a-z]+)')
def api_salveaza_fisier(h, sid):
    s = sectiune(sid)
    if s['tip'] != 'fisier':
        raise Greseala('Cerere greșită.')
    salveaza(h, s, None, False)


@ruta('POST', r'/admin/api/continut/([a-z]+)/nou')
def api_element_nou(h, sid):
    s = sectiune(sid)
    if s['tip'] != 'colectie':
        raise Greseala('Cerere greșită.')
    salveaza(h, s, None, True)


@ruta('POST', r'/admin/api/continut/([a-z]+)/([a-z0-9-]+)')
def api_salveaza_element(h, sid, eid):
    s = sectiune(sid)
    if s['tip'] != 'colectie' or eid == 'nou':
        raise Greseala('Cerere greșită.')
    salveaza(h, s, eid, False)


@ruta('POST', r'/admin/api/sterge/([a-z]+)/([a-z0-9-]+)')
def api_sterge(h, sid, eid):
    s = sectiune(sid)
    if s['tip'] != 'colectie':
        raise Greseala('Cerere greșită.')
    with LACAT:
        path = cale_element(s, eid)
        if not path.is_file():
            raise Greseala('Elementul nu există.', 404)
        if s['id'] == 'servicii':
            ramase = [e for e in elemente(s) if e['id'] != eid]
            if not ramase:
                raise Greseala('Site-ul trebuie să aibă cel puțin un serviciu.')
            slug = json.loads(path.read_text('utf8')).get('slug') or eid
            a, _ = citeste(C['continut'] / 'acasa.json')
            if any(x.get('serviciu') == slug for x in a.get('situatii') or []):
                raise Greseala('Serviciul apare în „Situațiile din deschidere” de pe prima pagină. Scoateți-l întâi de acolo.')
        path.unlink()
        prev = previzualizeaza()
        jurnal(f'{h.utilizator["email"]} a șters {path.relative_to(C["continut"])}')
        h.trimite(200, {'ok': True, 'previzualizare': {k: prev.get(k) for k in ('ok', 'eroare')}})


@ruta('GET', r'/admin/api/diferente')
def api_diferente(h):
    with LACAT:
        rez = []
        for tip, cale in schimbari():
            vechi = git_arata('HEAD', cale)
            p = C['continut'] / cale
            nou = p.read_bytes() if p.is_file() else None
            rez.append(diferente_fisier(cale, vechi, nou))
        h.trimite(200, grupeaza_foto(rez))


@ruta('POST', r'/admin/api/renunta')
def api_renunta(h):
    d = h.json_corp()
    with LACAT:
        cale = d.get('fisier')
        if cale:
            if cale.startswith('foto/'):
                stem = cale[5:]
                cai = [c for _, c in schimbari() if re.fullmatch(rf'foto/{re.escape(stem)}-\d+\.(webp|jpg)', c)]
            else:
                cai = [c for _, c in schimbari() if c == cale]
            if not cai:
                raise Greseala('Nu există modificări de anulat aici.')
            for c in cai:
                if git_arata('HEAD', c) is not None:
                    git('restore', '--source=HEAD', '--staged', '--worktree', '--', c)
                else:
                    git('rm', '-q', '--cached', '--ignore-unmatch', '--', c)
                    (C['continut'] / c).unlink(missing_ok=True)
        else:
            git('reset', '-q', '--hard', 'HEAD')
            git('clean', '-fdq')
        prev = previzualizeaza()
        jurnal(f'{h.utilizator["email"]} a renunțat la modificări ({cale or "toate"})')
        h.trimite(200, {'ok': True, 'previzualizare': {k: prev.get(k) for k in ('ok', 'eroare')}})


@ruta('POST', r'/admin/api/publica')
def api_publica(h):
    d = h.json_corp()
    u = h.utilizator
    with LACAT:
        lst = schimbari()
        if not lst:
            raise Greseala('Nu există modificări de publicat.')
        azi = date.today().isoformat()
        for f in (C['continut'] / 'ghid').glob('*.json'):
            g = json.loads(f.read_text('utf8'))
            if g.get('stare') == 'publicat' and not g.get('publicat_la'):
                g['publicat_la'] = azi
                f.write_bytes(json_bytes(g))
        etichete = []
        for x in grupeaza_foto([{'fisier': c, 'tip': t, 'eticheta': eticheta_fisier(c)[0]} for t, c in lst]):
            if x['eticheta'] not in etichete:
                etichete.append(x['eticheta'])
        mesaj = str(d.get('mesaj') or '').strip()[:200] or ('Modificări: ' + '; '.join(etichete))[:200]
        git('add', '-A')
        git('commit', '-q', '-m', mesaj, env=autor_env(u))
        rez = construieste('productie', C['continut'], C['public'], istoric=C['continut'])
        if not rez['ok']:
            git('reset', '-q', '--soft', 'HEAD~1')
            git('reset', '-q')
            jurnal(f'publicare oprită pentru {u["email"]}: {rez["eroare"]}')
            raise Greseala(rez['eroare'], 422)
        STARE['public'] = rez
        jurnal(f'{u["email"]} a publicat: {mesaj}')
        oglinda()
        prev = previzualizeaza()
        h.trimite(200, {'ok': True, 'mesaj': mesaj, 'avertismente': rez['avertismente'], 'previzualizare': {k: prev.get(k) for k in ('ok', 'eroare')}})


# ---------------------------------------------------------------- API: history

@ruta('GET', r'/admin/api/istoric')
def api_istoric(h):
    with LACAT:
        out = git('log', '-n', '200', '--name-only', '--format=%x1e%H%x1f%an%x1f%aI%x1f%s')
    rez = []
    for bloc in out.split('\x1e'):
        if not bloc.strip():
            continue
        cap, _, fisiere = bloc.partition('\n')
        sha, autor, data, mesaj = cap.split('\x1f')
        rez.append({'sha': sha, 'autor': autor, 'data': data, 'mesaj': mesaj,
                    'fisiere': len({re.sub(r'-\d+\.(webp|jpg)$', '', f) for f in fisiere.split('\n') if f.strip() and not f.endswith('.gitkeep')})})
    if rez:
        rez[0]['actuala'] = True
    h.trimite(200, rez)


@ruta('GET', r'/admin/api/istoric/([0-9a-f]{40})')
def api_versiune_veche(h, sha):
    with LACAT:
        try:
            cap = git('log', '-1', '--format=%an%x1f%aI%x1f%s%x1f%P', sha).strip().split('\x1f')
        except RuntimeError:
            raise Greseala('Versiunea nu există.', 404)
        parinte = cap[3].split()[0] if cap[3] else None
        if parinte:
            nume = git('diff-tree', '--no-commit-id', '-r', '--name-only', parinte, sha).split('\n')
        else:
            nume = git('ls-tree', '-r', '--name-only', sha).split('\n')
        rez = [diferente_fisier(c, git_arata(parinte, c) if parinte else None, git_arata(sha, c)) for c in nume if c.strip()]
    h.trimite(200, {'autor': cap[0], 'data': cap[1], 'mesaj': cap[2], 'fisiere': grupeaza_foto(rez)})


@ruta('POST', r'/admin/api/istoric/([0-9a-f]{40})/readu')
def api_readu(h, sha):
    with LACAT:
        try:
            git('cat-file', '-e', f'{sha}^{{commit}}')
        except RuntimeError:
            raise Greseala('Versiunea nu există.', 404)
        git('reset', '-q', '--hard', 'HEAD')
        git('clean', '-fdq')
        git('restore', f'--source={sha}', '--staged', '--worktree', '--', '.')
        git('reset', '-q')
        (C['continut'] / 'foto').mkdir(exist_ok=True)
        prev = previzualizeaza()
        jurnal(f'{h.utilizator["email"]} a readus versiunea {sha[:10]} în ciornă')
        h.trimite(200, {'ok': True, 'previzualizare': {k: prev.get(k) for k in ('ok', 'eroare')}})


# ---------------------------------------------------------------- API: photos

@ruta('GET', r'/admin/api/fotografii')
def api_fotografii(h):
    with LACAT:
        h.trimite(200, lista_foto())


@ruta('GET', r'/admin/api/foto/([a-z0-9][a-z0-9._-]{0,150})')
def api_foto(h, nume):
    for folder in (C['continut'] / 'foto', COD / 'static' / 'foto'):
        p = folder / nume
        if p.is_file() and not nume.startswith('.'):
            return h.fisier(p, cache='private, max-age=3600')
    raise Greseala('Fotografia nu există.', 404)


@ruta('POST', r'/admin/api/fotografii')
def api_incarca(h):
    nume = unquote(h.headers.get('X-Nume-Fisier') or 'foto.jpg')[:200]
    data = h.corp(maxim=25 * 1024 * 1024)
    if not data:
        raise Greseala('Fișierul este gol.')
    with LACAT:
        fisier, w, ht = proceseaza_foto(data, nume)
        jurnal(f'{h.utilizator["email"]} a încărcat {fisier} ({w}×{ht})')
        h.trimite(200, {'fisier': fisier, 'latime': w, 'inaltime': ht})


@ruta('POST', r'/admin/api/fotografii/sterge')
def api_sterge_foto(h):
    d = h.json_corp()
    stem = Path(str(d.get('fisier') or '')).stem
    with LACAT:
        f = next((x for x in lista_foto() if x['stem'] == stem), None)
        if not f or f['sursa'] != 'incarcata':
            raise Greseala('Fotografia nu poate fi ștearsă.')
        if f['folosita']:
            raise Greseala('Fotografia este folosită pe site. Alegeți întâi alta în locul ei.')
        for p in (C['continut'] / 'foto').glob(f'{glob_escape(stem)}-*'):
            if re.fullmatch(rf'{re.escape(stem)}-\d+\.(webp|jpg)', p.name):
                p.unlink()
        jurnal(f'{h.utilizator["email"]} a șters fotografia {stem}')
        h.trimite(200, {'ok': True})


# ---------------------------------------------------------------- start

def pregateste(args):
    date_dir = Path(args.date).resolve()
    C.update(date=date_dir, continut=date_dir / 'continut', previz=date_dir / 'previzualizare', cms=date_dir / 'cms',
             public=Path(args.public).resolve() if getattr(args, 'public', None) else date_dir / 'public',
             dev=getattr(args, 'dev', False), oglinda=os.environ.get('ARIS_OGLINDA') or None)
    C['cookie'] = 'aris_sesiune' if C['dev'] else '__Host-aris'
    C['cms'].mkdir(parents=True, exist_ok=True)
    os.chmod(C['cms'], 0o700)
    C['conturi'] = Conturi(C['cms'] / 'utilizatori.json')


def urmareste_codul():
    """Când GitHub urcă o versiune nouă a codului, panoul se oprește; systemd îl repornește."""
    f = COD / 'versiune.txt'
    def citeste_v():
        try:
            return f.read_text().strip()
        except OSError:
            return None
    initial = citeste_v()
    while True:
        time.sleep(5)
        v = citeste_v()
        if v != initial and v is not None:
            time.sleep(3)  # rsync poate fi încă în lucru
            with LACAT:
                jurnal(f'cod nou ({v[:10]}): repornesc')
                os._exit(0)


def porneste(args):
    pregateste(args)
    f = COD / 'versiune.txt'
    C['versiune'] = f.read_text().strip() if f.is_file() else ''

    initializeaza(args.domeniu or os.environ.get('ARIS_DOMENIU', ''))
    C['sesiuni'] = Sesiuni(C['cms'] / 'sesiuni.json')
    C['limitator'] = Limitator()
    if C['dev'] and not C['conturi'].toate():
        u, temp = C['conturi'].creeaza_sau_reseteaza('admin@exemplu.ro', 'Administrator', 'admin')
        C['conturi'].modifica(u['id'], schimba_parola=False)
        print(f'\n  Cont local: admin@exemplu.ro / {temp}\n', file=sys.stderr)
    C['public'].parent.mkdir(parents=True, exist_ok=True)
    with LACAT:
        publica_din_head()
        previzualizeaza()
    if not C['dev']:
        threading.Thread(target=urmareste_codul, daemon=True).start()
    srv = ThreadingHTTPServer(('127.0.0.1', args.port), Cerere)
    srv.daemon_threads = True
    jurnal(f'panoul ascultă pe http://127.0.0.1:{args.port}/admin/')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser(description='Panoul de administrare Aris Expert.')
    sub = ap.add_subparsers(dest='comanda')
    p = sub.add_parser('porneste', help='pornește panoul')
    p.add_argument('--date', required=True, help='dosarul cu datele panoului (de exemplu /var/lib/aris-expert)')
    p.add_argument('--public', required=True, help='unde se scrie site-ul public (de exemplu /var/www/aris-expert/site)')
    p.add_argument('--domeniu', help='domeniul, la prima pornire (altfel ARIS_DOMENIU)')
    p.add_argument('--port', type=int, default=8090)
    p.add_argument('--dev', action='store_true', help=argparse.SUPPRESS)
    u = sub.add_parser('utilizator', help='creează un cont sau îi dă o parolă temporară nouă')
    u.add_argument('--date', required=True)
    u.add_argument('--email', required=True)
    u.add_argument('--nume', default='')
    u.add_argument('--rol', choices=['admin', 'editor'], default='editor')
    l = sub.add_parser('utilizatori', help='lista conturilor')
    l.add_argument('--date', required=True)
    ap.add_argument('--dev', action='store_true', help='local: date în .cms-local/, site-ul public la /, cont creat automat')
    ap.add_argument('--port', type=int, default=8090)
    args = ap.parse_args()

    if args.comanda is None and args.dev:
        args.date, args.public, args.domeniu = str(COD / '.cms-local'), str(COD / '.cms-local' / 'public'), 'exemplu.ro'
        return porneste(args)
    if args.comanda == 'porneste':
        return porneste(args)
    if args.comanda == 'utilizator':
        pregateste(args)
        try:
            u, temp = C['conturi'].creeaza_sau_reseteaza(args.email, args.nume, args.rol)
        except Greseala as e:
            sys.exit(f'Eroare: {e.mesaj}')
        Sesiuni(C['cms'] / 'sesiuni.json').sterge(uid=u['id'])
        print(f'Contul {u["email"]} ({u["rol"]}). Parola temporară: {temp}\nLa prima intrare, panoul cere o parolă nouă.')
        return
    if args.comanda == 'utilizatori':
        pregateste(args)
        for x in C['conturi'].toate():
            print(f'{x["email"]:40} {x["rol"]:7} {x["nume"]}  (ultima intrare: {x.get("ultima_intrare") or "niciodată"})')
        return
    ap.print_help()


if __name__ == '__main__':
    main()
