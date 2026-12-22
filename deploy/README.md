# Publicarea pe VPS: manualul tehnic

Pentru cine instalează și întreține serverul. Ghidul pentru birou (domeniu, Cloudflare, Google, acces) este separat și nu stă în acest depozit, pentru că repository-ul este public.

## Cum arată

```
 biroul ──▶ https://DOMENIU/admin  (panoul de administrare: cms/server.py, serviciul aris-admin)
                │ salvează ciorna ─▶ /admin/previzualizare/ (numai pentru cine e autentificat)
                │ „Publică” ─▶ commit în /var/lib/aris-expert/continut (git) ─▶ build.py --productie
                ▼
      /var/www/aris-expert/site ◀── Caddy ◀── Cloudflare (DNS, proxy, HTTPS public) ◀── vizitatori

 programatorul ──push──▶ GitHub (Ion-Stefan/aris-expert-site) ── .github/workflows/publica.yml
                                 ├─ GitHub Pages: previzualizarea, cu textele din repository
                                 └─ rsync al codului în /srv/aris-expert (utilizatorul deploy, rrsync)
                                      ─▶ panoul vede versiune.txt nou, repornește și regenerează site-ul
```

- **Vizitatorii văd un site static** (HTML, CSS, JS, imagini), servit de Caddy. Nu există bază de date sau PHP.
- **Textele stau pe server,** în `/var/lib/aris-expert/continut`, un depozit git: fiecare publicare e un commit, cu autorul ei.
- **Codul stă în GitHub.** O modificare de cod ajunge pe server prin GitHub Actions; panoul repornește singur cu ea.
- **Fără `VPS_HOST`,** GitHub publică doar previzualizarea de pe GitHub Pages.
- **Previzualizarea de pe GitHub Pages** folosește textele din repository, adică textele de pornire. După lansare, textele reale sunt cele din panou; previzualizarea lor e la `/admin/previzualizare/`.

| Unde | Ce | Al cui |
|---|---|---|
| `/srv/aris-expert` | codul: `build.py`, `static/`, `sabloane/`, `cms/`, `continut/` (doar textele de pornire), `versiune.txt` | `deploy` (scrie), toți (citesc) |
| `/var/lib/aris-expert/continut` | textele și fotografiile încărcate, cu istoricul (git) | `aris` |
| `/var/lib/aris-expert/cms` | `utilizatori.json` (parole scrypt), `sesiuni.json` | `aris`, 700 |
| `/var/lib/aris-expert/previzualizare` | ciorna generată | `aris` |
| `/var/www/aris-expert/site` | site-ul public generat | `aris` (scrie), Caddy (citește) |
| `/etc/aris-expert/env` | `ARIS_DOMENIU`, opțional `ARIS_OGLINDA` | root |

## Ce aveți nevoie înainte

1. **Domeniul** cumpărat, pe numele firmei, cu nameserverele schimbate la Cloudflare. Zona trebuie să apară **Active** în Cloudflare.
2. **Acces Administrator** în contul Cloudflare al biroului.
3. **Acces Member** la proiectul VPS, la Hetzner sau DigitalOcean (vedeți ghidul pentru birou).
4. Pe calculatorul dumneavoastră: `ssh`, `scp`, `gh` (autentificat), `python3`.

## 1. Cloudflare

Toate setările de mai jos există în planul gratuit.

1. **DNS → Records:**
   - `A` `@` → IP-ul VPS-ului, **Proxied** (norul portocaliu).
   - `A` `www` → același IP, **Proxied**.
   - Dacă VPS-ul are IPv6, adăugați și `AAAA` pentru amândouă.
   - Înregistrările pentru e-mail (MX, TXT) rămân **DNS only** (norul gri).
2. **SSL/TLS → Overview → Configure → Full (strict).** Dacă e activ „Automatic SSL/TLS”, treceți întâi pe Custom.
3. **SSL/TLS → Origin Server → Create Certificate:**
   - Alegeți „Generate private key and CSR with Cloudflare” și tipul ECC.
   - Lăsați numele implicite: `domeniu.ro` și `*.domeniu.ro`.
   - Validitate **15 ani**, format PEM.
   - Copiați **imediat** certificatul în `origin.pem` și cheia în `origin.key`. Cheia nu se mai poate vedea după ce închideți pagina.
   - Nu le puneți în repository.
4. **SSL/TLS → Edge Certificates:**
   - **Always Use HTTPS** și **Automatic HTTPS Rewrites:** On.
   - **Minimum TLS Version:** 1.2.
   - **HSTS:** lăsați-l oprit în Cloudflare. Serverul trimite deja `Strict-Transport-Security` pentru 180 de zile.
5. **Web Analytics:** verificați că *nu* este activat pentru acest domeniu. Scriptul lui (beacon) ar avea nevoie de acordul vizitatorului, iar politica de securitate a site-ului îl blochează oricum.
6. **Speed → Optimization:** Rocket Loader rămâne oprit (este oprit implicit). Rescrie scripturile și ar intra în conflict cu politica de securitate (CSP), pe site și în panou.
7. **Opțional, protecție în plus pentru panou:** **Security → WAF → Rate limiting rules** (o regulă e gratuită): dacă URI Path este `/admin/api/autentificare`, maximum 10 cereri în 10 secunde de la același IP, acțiunea Block. Panoul are oricum limita lui (10 încercări greșite pe IP și 5 pe cont, la 15 minute).

Redirecționarea `www` → fără `www` o face serverul (vedeți `Caddyfile`), deci nu e nevoie de o regulă în Cloudflare.

## 2. Serverul

Creați serverul în panoul furnizorului:

- **Imagine:** Ubuntu 24.04 LTS.
- **Mărime:** cel mai mic plan, de exemplu Hetzner CX23 sau DigitalOcean Basic de 1 GiB.
- **Locație:** în UE, de exemplu Germania sau Finlanda.
- **Acces:** cheia dumneavoastră SSH personală.
- **Backup: activați-l** (la Hetzner, +20% din preț; 7 copii zilnice). Textele și conturile stau acum pe server; fără backup, se pot reface numai din oglinda opțională (pasul 5).

Apoi, pe calculatorul dumneavoastră, din dosarul `final/`:

```bash
IP=1.2.3.4                 # IP-ul serverului
DOMENIU=arisexpert.ro      # domeniul real, fără www

# a) cheia cu care GitHub Actions urcă codul (o singură dată; NU o puneți în repository)
ssh-keygen -t ed25519 -N "" -C "github-actions-aris" -f ~/.ssh/aris-deploy

# b) certificatul Cloudflare de la pasul 1.3
ssh root@$IP 'mkdir -p /etc/caddy/certs'
scp origin.pem origin.key root@$IP:/etc/caddy/certs/

# c) pregătirea serverului
scp -r deploy root@$IP:/root/deploy
ssh root@$IP "bash /root/deploy/pregateste-serverul.sh $DOMENIU '$(cat ~/.ssh/aris-deploy.pub)'"
```

La OVH, utilizatorul implicit este `ubuntu`, nu `root`. Folosiți `ssh ubuntu@$IP` și `sudo bash ...`.

### Ce face scriptul

- **Actualizări și fus orar:** aduce Ubuntu la zi și setează fusul orar Europe/Bucharest. Instalează și `git`, `python3`, `python3-pil` (micșorarea fotografiilor).
- **Caddy:** îl instalează din depozitul oficial.
- **Utilizatorul `deploy`:** cheia lui poate doar să urce fișiere în `/srv/aris-expert`, prin `rrsync`. Nu poate deschide o consolă și nu poate scrie în altă parte.
- **Utilizatorul `aris` și serviciul `aris-admin`:** panoul rulează ca `aris`, numai pe `127.0.0.1:8090`, izolat de systemd: poate scrie numai în `/var/lib/aris-expert` și `/var/www/aris-expert`. Pornește singur când apare codul (`aris-admin.path`) și după fiecare repornire a serverului.
- **Comanda `aris-admin`:** pentru conturi și jurnal (vedeți mai jos).
- **Caddyfile:** îl scrie cu domeniul real, plus lista IP-urilor Cloudflare. Așa jurnalele arată IP-ul real al vizitatorului. `/admin` merge la panou, restul la site.
- **Jurnale:** cel de acces se șterge după 14 zile, cel de consimțământ după 3 ani (vedeți politica de confidențialitate).
- **ufw (paravanul):** SSH deschis, porturile 80 și 443 **numai pentru IP-urile Cloudflare**.
- **SSH și fail2ban:** dezactivează autentificarea cu parolă, dar numai dacă există deja o cheie de administrare. Pornește fail2ban.
- **Actualizări automate de securitate:** cu repornire, dacă e nevoie, la 04:30.

Scriptul poate fi rulat din nou oricând. De exemplu o dată pe an, ca să reîmprospăteze lista IP-urilor Cloudflare. Nu atinge textele și conturile.

## 3. GitHub și prima publicare

```bash
REPO=Ion-Stefan/aris-expert-site
gh variable set VPS_HOST --repo $REPO --body "$IP"
gh variable set DOMENIU --repo $REPO --body "$DOMENIU"
# gh variable set VPS_PORT --repo $REPO --body 2222    # numai dacă SSH nu e pe portul 22
gh secret set VPS_SSH_KEY --repo $REPO < ~/.ssh/aris-deploy
ssh-keyscan -t ed25519 $IP | gh secret set VPS_KNOWN_HOSTS --repo $REPO
gh workflow run publica.yml --repo $REPO && gh run watch --repo $REPO
```

Ce se întâmplă:

1. GitHub urcă codul în `/srv/aris-expert`.
2. Serviciul `aris-admin` pornește.
3. La prima pornire, copiază textele de pornire din `continut/` în `/var/lib/aris-expert/continut` și pune domeniul din `/etc/aris-expert/env`.
4. Generează site-ul public.
5. GitHub așteaptă până când `https://DOMENIU/admin/api/versiune` arată codul nou și verifică prima pagină.

## 4. Conturile panoului

Pe server, după prima publicare:

```bash
sudo aris-admin utilizator --email EU@exemplu.ro --nume "Numele meu" --rol admin
sudo aris-admin utilizator --email birou@exemplu.ro --nume "Numele din birou" --rol editor
sudo aris-admin utilizatori          # lista
```

- Fiecare comandă afișează o **parolă temporară**, o singură dată. La prima intrare, panoul cere o parolă nouă (minimum 10 caractere).
- Restul conturilor le puteți face direct în panou, la **Utilizatori**.
- **Rolurile:**
  - **editor:** textele, fotografiile, previzualizarea, publicarea, istoricul.
  - **admin:** în plus, conturile și câmpurile tehnice din „Datele biroului”: domeniul, apariția în Google, Google Analytics, verificarea Search Console.
- **Parolă uitată:** un admin apasă **Parolă nouă** în **Utilizatori**, sau rulați din nou `sudo aris-admin utilizator --email … --rol …` pe server. Parola veche și sesiunile deschise nu mai merg.
- Trimiteți adresa panoului și parola temporară pe canale diferite (de exemplu e-mail și telefon).

## 5. Copia de siguranță a textelor (recomandat)

Pe lângă backup-ul VPS-ului, panoul poate copia istoricul textelor după fiecare publicare într-un repository **privat**:

1. Creați pe GitHub un repository privat, de exemplu `aris-expert-continut`. Nu îl faceți public: conține și articolele nepublicate și toate versiunile vechi.
2. Pe server, faceți cheia de scriere:

   ```bash
   sudo -u aris ssh-keygen -t ed25519 -N "" -C aris-oglinda -f /var/lib/aris-expert/cms/oglinda
   sudo cat /var/lib/aris-expert/cms/oglinda.pub
   ```

3. În repository-ul privat: **Settings → Deploy keys → Add deploy key**. Lipiți cheia și bifați **Allow write access**.
4. În `/etc/aris-expert/env`, scoateți `#` din fața liniei `ARIS_OGLINDA=` și puneți adresa, de exemplu `git@github.com:Ion-Stefan/aris-expert-continut.git`. Apoi rulați `sudo aris-admin reporneste`.

Panoul afișează pe prima pagină dacă ultima copie a eșuat. Pentru o copie locală a textelor: `git clone` din acest repository, apoi `python3 build.py --continut DOSAR`.

## 6. Verificări după prima publicare

```bash
curl -sI https://$DOMENIU/ | grep -iE "^HTTP|strict-transport|content-security|cache-control"
curl -sI https://$DOMENIU/admin/ | grep -iE "^HTTP|content-security|x-frame"  # CSP-ul panoului, cu frame-ancestors 'self'
curl -sI https://www.$DOMENIU/despre/ | grep -iE "^HTTP|location"      # 301 spre domeniul fără www
curl -s https://$DOMENIU/robots.txt; curl -s https://$DOMENIU/sitemap.xml | head
curl -s -o /dev/null -w '%{http_code}\n' https://$DOMENIU/nu-exista     # 404
curl -s https://$DOMENIU/admin/api/versiune                             # codul și starea site-ului public
```

Apoi, în browser:

- [PageSpeed Insights](https://pagespeed.web.dev/), pentru prima pagină și o pagină de serviciu.
- [Rich Results Test](https://search.google.com/test/rich-results), pentru prima pagină. Trebuie să apară `LocalBusiness`.
- Consola browserului (F12): fără erori „Content-Security-Policy”, nici pe site, nici în `/admin`.
- De pe un telefon: butoanele de apel, WhatsApp și formularul.
- În panou: o modificare mică, previzualizarea, „Publică”, apoi „Istoric”.

## 7. Lansarea (când site-ul trebuie să apară în Google)

1. Biroul completează toate notele galbene. Panoul le arată pe prima pagină, la **De completat**, cu link direct la fiecare câmp.
2. Un admin bifează în panou **Datele biroului → Site-ul apare în Google** și apasă **Publică**.
   - Dacă mai sunt note pe paginile publice, publicarea se oprește cu lista lor, iar site-ul rămâne neatins.
   - Când reușește, `robots.txt` primește linia `Sitemap:` și dispare `noindex`.
3. În **Google Search Console**:
   - Adăugați o proprietate de tip **Domain**, verificată cu înregistrarea TXT în Cloudflare (DNS → Add record → TXT, nume `@`).
   - Trimiteți `https://DOMENIU/sitemap.xml`.
   - Folosiți **URL Inspection → Request indexing** pentru prima pagină și pentru pagina de evaluare imobiliară.
4. În **Bing Webmaster Tools**, folosiți Import din Search Console.

## Întreținere

| Ce | Cât de des | Cum |
|---|---|---|
| Actualizări Ubuntu | automat, zilnic | `unattended-upgrades`; repornire la 04:30 dacă e nevoie |
| Verificarea site-ului și a panoului | automat, la 6 ore | `.github/workflows/verifica.yml`; GitHub vă scrie dacă pică |
| Lista IP-urilor Cloudflare | o dată pe an | rulați din nou `pregateste-serverul.sh` |
| Certificatul Origin CA | expiră după 15 ani | Cloudflare nu trimite avertizare; refaceți-l la pasul 1.3 |
| Domeniul | anual | plătit de birou la registrar; vedeți ghidul |
| Fotografii | la nevoie | biroul le încarcă în panou, la **Fotografii**; serverul face singur variantele WebP |
| Favicon și imaginea pentru distribuire | dacă se schimbă numele sau adresa | `node unelte/imagini-site.cjs` (are nevoie de Playwright), apoi commit |
| Conturile | când pleacă cineva din birou | ștergeți contul în panou, la **Utilizatori** |

### Lucrul local

```bash
python3 cms/server.py --dev     # http://127.0.0.1:8090/admin/ ; site-ul generat la http://127.0.0.1:8090/
```

- Datele locale stau în `.cms-local/` (ignorat de git). La prima pornire primiți un cont `admin@exemplu.ro` cu parola afișată în consolă.
- Pentru fotografii, local, aveți nevoie de Pillow (`pip install pillow` într-un mediu virtual). Pe server, Pillow vine din `python3-pil`.
- `python3 build.py` merge și singur, cu textele din `continut/`.

### Jurnale

```bash
sudo aris-admin jurnal                        # panoul: intrări în cont, salvări, publicări, erori
sudo tail -f /var/log/caddy/acces.log         # cereri (14 zile)
sudo cat /var/log/caddy/consimtamant.log      # alegeri cookie, numai dacă e activ Google Analytics
sudo journalctl -u caddy --since today        # erori Caddy
```

### Revenirea la o versiune anterioară

- **Textele:** în panou, **Istoric → versiunea dorită → Readu această versiune**, apoi **Publică**.
- **Codul:** `git revert <commit> && git push`. GitHub urcă codul, iar panoul regenerează site-ul.

### Refacerea serverului de la zero

1. Creați un VPS nou (sau refaceți-l din backup-ul furnizorului: atunci nu mai trebuie nimic altceva).
2. Repetați pașii 2 și 3, cu noul IP în `VPS_HOST` și `VPS_KNOWN_HOSTS`.
3. Readuceți textele, **înainte** de prima publicare din GitHub:
   - din oglindă: `sudo -u aris git clone ADRESA /var/lib/aris-expert/continut`;
   - sau dintr-o arhivă a dosarului `/var/lib/aris-expert` (păstrează și conturile).
   Fără ele, panoul pornește cu textele de pornire din repository.
4. Schimbați IP-ul în înregistrările A din Cloudflare.
5. Faceți din nou conturile (pasul 4), dacă nu le-ați readus din arhivă.

### Fără Cloudflare (dacă biroul renunță la el)

Certificatul Origin CA este acceptat numai de Cloudflare, nu și de browsere. În acest caz:

1. În `Caddyfile`, scoateți cele două linii `import certificat`. Caddy obține singur certificate Let's Encrypt.
2. Scoateți blocul `servers { ... }` din opțiunile globale.
3. În ufw, deschideți porturile 80 și 443 pentru toată lumea: `ufw allow 80,443/tcp`.

## Probleme frecvente

| Ce vedeți | De obicei înseamnă |
|---|---|
| Cloudflare 526 „Invalid SSL certificate” | lipsește certificatul din `/etc/caddy/certs/` sau a fost făcut pentru alt domeniu |
| Cloudflare 521 „Web server is down” | Caddy nu rulează (`systemctl status caddy`) sau ufw blochează Cloudflare (rulați din nou scriptul) |
| Cloudflare 522 „Connection timed out” | paravanul furnizorului VPS (dacă există unul în panou) nu lasă porturile 80 și 443 |
| 502 la `/admin` | panoul nu rulează: `sudo aris-admin jurnal`, apoi `sudo aris-admin reporneste` |
| Redirecționare la nesfârșit | SSL/TLS nu este pe Full (strict) |
| Publicarea din GitHub pică la „Host key verification failed” | s-a schimbat serverul; refaceți `VPS_KNOWN_HOSTS` |
| Publicarea din GitHub pică la „Panoul nu a pornit cu codul nou” | `sudo aris-admin jurnal` arată eroarea; site-ul public rămâne cel vechi |
| „Publică” din panou se oprește cu un mesaj | o regulă a site-ului: un câmp obligatoriu, o adresă dublă, note galbene după lansare. Mesajul spune ce trebuie corectat |
| Elemente lipsă și erori CSP în consolă | un script nou, încărcat din alt domeniu; adăugați-l în `Content-Security-Policy` din `Caddyfile` |

## Securitate pe scurt

- **Fără parole în repository:** cheia de publicare stă numai în secretele GitHub, iar certificatul numai pe server.
- **Cheia `deploy` este limitată:** poate doar sincroniza `/srv/aris-expert`.
- **Serverul web acceptă numai Cloudflare,** iar SSH acceptă numai chei.
- **Antetele de securitate ale site-ului** (CSP, HSTS, X-Frame-Options, Referrer-Policy, Permissions-Policy) sunt în `Caddyfile`. Singurul script din pagină este permis prin hash: `python3 build.py --csp`.
- **Panoul:**
  - **Conturi:** fiecare om are contul lui. Parolele sunt păstrate cu scrypt (N=2^15, r=8, p=3). Parolele temporare trebuie schimbate la prima intrare.
  - **Sesiuni:** cookie `__Host-` cu `Secure`, `HttpOnly` și `SameSite=Strict`. Expiră după 24 de ore fără activitate și după cel mult 14 zile.
  - **Cereri:** fiecare modificare cere un token CSRF și aceeași origine.
  - **Încercări greșite:** cel mult 10 pe IP și 5 pe cont, la 15 minute.
  - **Antete proprii:** CSP fără scripturi inline, `frame-ancestors 'self'`, `no-store`, `noindex`.
  - **Fotografii:** sunt decodate și re-codate (JPEG, PNG, WebP). Nu se păstrează fișierul original, iar SVG nu e acceptat.
  - **Izolare:** systemd îl lasă să scrie numai în dosarele lui.
- **Istoricul git** nu conține e-mailurile oamenilor, doar numele lor și un identificator.
