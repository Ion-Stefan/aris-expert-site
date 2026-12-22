# Aris Expert: site-ul

Site static, generat din fișierele din `continut/` de `build.py` (Python 3, fără alte pachete).

- **Previzualizare** (ascunsă de Google, cu ciorne): https://ion-stefan.github.io/aris-expert-site/
- **Site-ul public:** pe VPS, la domeniul din `continut/birou.json`, după pașii din [`deploy/README.md`](deploy/README.md).

## Unde se scriu textele

- **Pages CMS** (https://app.pagescms.org): biroul editează în formulare tot ce e în `continut/`:
  - serviciile;
  - prima pagină, cu situațiile din deschidere;
  - pagina „Despre birou”;
  - articolele din Ghid;
  - politica de confidențialitate;
  - datele biroului.

  Formularele sunt definite în `.pages.yml`. Colaboratorii sunt invitați prin e-mail și nu au nevoie de cont GitHub. Fiecare salvare este un commit, iar site-ul se publică singur în 1–3 minute.
- **Direct în `continut/`**, pentru cine lucrează în cod. Rulați `git pull` înainte, pentru că biroul salvează din CMS.
- **Formatare în câmpurile de text:**
  - `**îngroșat**`;
  - `[link](/evaluare-imobiliara/)`;
  - `[DE CONFIRMAT: …]` pentru o notă galbenă (de completat).
- **Notele galbene** (câmpurile `de_completat` și textele `[DE …]`) sunt lucruri pe care biroul încă trebuie să le completeze. Cât timp există, site-ul nu poate fi trecut în Google: vedeți `--productie`.

## Construire și verificare locală

```bash
python3 build.py                      # site/ (local, cu ciorne)
python3 -m http.server -d site 8000   # http://localhost:8000
python3 build.py --productie --domeniu arisexpert.ro --iesire /tmp/public   # ca pe server
```

Build-ul se oprește cu un mesaj în română dacă lipsește un câmp obligatoriu. Avertizează și despre linkurile stricate.

## Ce face fiecare fișier

| Fișier | Rol |
|---|---|
| `build.py` | generează paginile, datele schema.org, sitemap-ul, `robots.txt`; verifică linkurile și notele galbene |
| `static/site.css`, `static/site.js` | aspectul, animațiile, căutarea, formularele, harta, bannerul de cookie-uri (numai dacă există cod Google Analytics) |
| `static/fonts/` | Gelasio și Libre Franklin, găzduite local (licență OFL) |
| `static/foto/` | fotografiile; `*-600.webp` etc. sunt făcute cu `unelte/optimizeaza-foto.sh` |
| `sabloane/harta.svg` | harta străzii Traian, din datele OpenStreetMap (ODbL) |
| `deploy/` | serverul: `Caddyfile`, `pregateste-serverul.sh`, manualul tehnic |
| `.github/workflows/publica.yml` | publică previzualizarea și, când există VPS-ul, site-ul public |
| `.github/workflows/verifica.yml` | verifică site-ul public la fiecare 6 ore |
| `unelte/` | fotografii optimizate, favicon și imaginea pentru distribuire |

## De unde vine designul

- **Aspectul:** direcția 01 (Fațade).
- **Deschiderea pornește de la situația vizitatorului:** direcția 02 (Situații) și cercetarea pe site-urile firmelor care pornesc de la ce i s-a întâmplat clientului.
- **Pagina „Despre”:** scrisă ca un raport, din direcția 03.
- **Harta din contact:** din direcția 14.

Clientul a ales aceste direcții pe 16 decembrie 2026.
