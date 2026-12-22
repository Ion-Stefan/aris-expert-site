# Publicarea pe VPS: manualul tehnic

Pentru cine instalează și întreține serverul. Ghidul pentru birou (domeniu, Cloudflare, Google, acces) este separat și nu stă în acest depozit, pentru că repository-ul este public.

## Cum arată

```
Pages CMS (biroul scrie)  ──commit──▶  GitHub (Ion-Stefan/aris-expert-site)
                                           │  .github/workflows/publica.yml
                         ┌─────────────────┴──────────────────┐
             build.py --previzualizare               build.py --productie
                         │                                    │ rsync prin SSH (utilizatorul deploy, rrsync)
                         ▼                                    ▼
        GitHub Pages: previzualizare,             VPS Ubuntu 24.04 + Caddy, /var/www/aris-expert
        cu ciorne, ascunsă de Google                          ▲ HTTPS cu certificat Cloudflare Origin CA
                                                              │
                                           Cloudflare (DNS, proxy, HTTPS public)  ◀── vizitatori
```

- Site-ul este static: HTML, CSS, JS și imagini. Serverul nu rulează nimic în afară de Caddy, deci nu are bază de date sau PHP de actualizat.
- Sursa adevărului este repository-ul. Serverul poate fi refăcut oricând de la zero, în aproximativ 20 de minute, cu pașii de mai jos.
- Producția se publică numai dacă există variabila `VPS_HOST`. Până atunci rulează doar previzualizarea.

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
6. **Speed → Optimization:** Rocket Loader rămâne oprit (este oprit implicit). Rescrie scripturile și ar intra în conflict cu politica de securitate (CSP).

Redirecționarea `www` → fără `www` o face serverul (vedeți `Caddyfile`), deci nu e nevoie de o regulă în Cloudflare.

## 2. Serverul

Creați serverul în panoul furnizorului:

- **Imagine:** Ubuntu 24.04 LTS.
- **Mărime:** cel mai mic plan, de exemplu Hetzner CX23 sau DigitalOcean Basic de 1 GiB.
- **Locație:** în UE, de exemplu Germania sau Finlanda.
- **Acces:** cheia dumneavoastră SSH personală.
- **Backup:** opțional; site-ul se poate reface din repository.

Apoi, pe calculatorul dumneavoastră, din dosarul `final/`:

```bash
IP=1.2.3.4                 # IP-ul serverului
DOMENIU=arisexpert.ro      # domeniul real, fără www

# a) cheia cu care GitHub Actions urcă site-ul (o singură dată; NU o puneți în repository)
ssh-keygen -t ed25519 -N "" -C "github-actions-aris" -f ~/.ssh/aris-deploy

# b) certificatul Cloudflare de la pasul 1.3
ssh root@$IP 'mkdir -p /etc/caddy/certs'
scp origin.pem origin.key root@$IP:/etc/caddy/certs/

# c) pregătirea serverului (Caddy, utilizatorul deploy, paravan, SSH numai cu chei, actualizări automate)
scp -r deploy root@$IP:/root/deploy
ssh root@$IP "bash /root/deploy/pregateste-serverul.sh $DOMENIU '$(cat ~/.ssh/aris-deploy.pub)'"
```

La OVH, utilizatorul implicit este `ubuntu`, nu `root`. Folosiți `ssh ubuntu@$IP` și `sudo bash ...`.

### Ce face scriptul

- **Actualizări și fus orar:** aduce Ubuntu la zi și setează fusul orar Europe/Bucharest.
- **Caddy:** îl instalează din depozitul oficial.
- **Utilizatorul `deploy`:** cheia lui poate doar să urce fișiere în `/var/www/aris-expert`, prin `rrsync`. Nu poate deschide o consolă.
- **Caddyfile:** îl scrie cu domeniul real, plus lista IP-urilor Cloudflare. Așa jurnalele arată IP-ul real al vizitatorului.
- **Jurnale:** cel de acces se șterge după 14 zile, cel de consimțământ după 3 ani (vedeți politica de confidențialitate).
- **ufw (paravanul):** SSH deschis, porturile 80 și 443 **numai pentru IP-urile Cloudflare**.
- **SSH și fail2ban:** dezactivează autentificarea cu parolă, dar numai dacă există deja o cheie de administrare. Pornește fail2ban.
- **Actualizări automate de securitate:** cu repornire, dacă e nevoie, la 04:30.

Scriptul poate fi rulat din nou oricând. De exemplu o dată pe an, ca să reîmprospăteze lista IP-urilor Cloudflare.

## 3. GitHub

```bash
REPO=Ion-Stefan/aris-expert-site
gh variable set VPS_HOST --repo $REPO --body "$IP"
# gh variable set VPS_PORT --repo $REPO --body 2222    # numai dacă SSH nu e pe portul 22
gh secret set VPS_SSH_KEY --repo $REPO < ~/.ssh/aris-deploy
ssh-keyscan -t ed25519 $IP | gh secret set VPS_KNOWN_HOSTS --repo $REPO
```

În Pages CMS → **Datele biroului**, completați **Domeniul site-ului**. Salvarea pornește publicarea. Puteți porni publicarea și manual:

```bash
gh workflow run publica.yml --repo $REPO && gh run watch --repo $REPO
```

`build.py --productie` refuză să publice dacă domeniul lipsește.

## 4. Verificări după prima publicare

```bash
curl -sI https://$DOMENIU/ | grep -iE "^HTTP|strict-transport|content-security|cache-control"
curl -sI https://www.$DOMENIU/despre/ | grep -iE "^HTTP|location"      # 301 spre domeniul fără www
curl -s https://$DOMENIU/robots.txt; curl -s https://$DOMENIU/sitemap.xml | head
curl -s -o /dev/null -w '%{http_code}\n' https://$DOMENIU/nu-exista     # 404
```

Apoi, în browser:

- [PageSpeed Insights](https://pagespeed.web.dev/), pentru prima pagină și o pagină de serviciu.
- [Rich Results Test](https://search.google.com/test/rich-results), pentru prima pagină. Trebuie să apară `LocalBusiness`.
- Consola browserului (F12): fără erori „Content-Security-Policy”.
- De pe un telefon: butoanele de apel, WhatsApp și formularul.

## 5. Lansarea (când site-ul trebuie să apară în Google)

1. Biroul completează toate notele galbene. Le vedeți pe previzualizare sau în jurnalul `build.py`, care le numără.
2. În Pages CMS → Datele biroului se bifează **Site-ul apare în Google**.
   - Dacă mai sunt note necompletate, build-ul de producție se oprește cu lista lor, iar site-ul vechi rămâne neatins.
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
| Verificarea site-ului | automat, la 6 ore | `.github/workflows/verifica.yml`; GitHub vă scrie dacă pică |
| Lista IP-urilor Cloudflare | o dată pe an | rulați din nou `pregateste-serverul.sh` |
| Certificatul Origin CA | expiră după 15 ani | Cloudflare nu trimite avertizare; refaceți-l la pasul 1.3 |
| Domeniul | anual | plătit de birou la registrar; vedeți ghidul |
| Fotografii noi | la nevoie | `unelte/optimizeaza-foto.sh static/foto/NUME.jpg 800 1400`, apoi commit |
| Favicon și imaginea pentru distribuire | dacă se schimbă numele sau adresa | `node unelte/imagini-site.cjs` (are nevoie de Playwright) |

### Jurnale

```bash
sudo tail -f /var/log/caddy/acces.log          # cereri (14 zile)
sudo cat /var/log/caddy/consimtamant.log       # alegeri cookie, numai dacă e activ Google Analytics
sudo journalctl -u caddy --since today         # erori Caddy
```

### Revenirea la o versiune anterioară

- **Din GitHub:** în pagina commit-ului greșit alegeți **Revert**, sau rulați `git revert <commit> && git push`. Publicarea pornește singură.
- **Din Pages CMS:** fiecare fișier are istoricul lui.

### Refacerea serverului de la zero

1. Creați un VPS nou.
2. Repetați pașii 2 și 3, cu noul IP în `VPS_HOST` și `VPS_KNOWN_HOSTS`.
3. Schimbați IP-ul în înregistrările A din Cloudflare.
4. Porniți publicarea.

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
| Redirecționare la nesfârșit | SSL/TLS nu este pe Full (strict) |
| Publicarea pică la „Host key verification failed” | s-a schimbat serverul; refaceți `VPS_KNOWN_HOSTS` |
| Publicarea pică la „Eroare: …” | o editare din CMS; mesajul spune ce câmp trebuie corectat |
| Elemente lipsă și erori CSP în consolă | un script nou, încărcat din alt domeniu; adăugați-l în `Content-Security-Policy` din `Caddyfile` |

## Securitate pe scurt

- **Fără parole în repository:** cheia de publicare stă numai în secretele GitHub, iar certificatul numai pe server.
- **Cheia `deploy` este limitată:** poate doar sincroniza `/var/www/aris-expert`.
- **Serverul web acceptă numai Cloudflare,** iar SSH acceptă numai chei.
- **Antetele de securitate** (CSP, HSTS, X-Frame-Options, Referrer-Policy, Permissions-Policy) sunt în `Caddyfile`. Singurul script din pagină este permis prin hash: `python3 build.py --csp`.
