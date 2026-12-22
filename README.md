# Aris Expert: site-ul

Site static, generat din fișierele din `continut/` de `build.py` (Python 3, fără alte pachete).

- **Previzualizare** (ascunsă de Google, cu ciorne): https://ion-stefan.github.io/aris-expert-site/
- **Site-ul public:** pe VPS, la domeniul din `continut/birou.json`, după pașii din [`deploy/README.md`](deploy/README.md).

## Unde se scriu textele

- **Panoul de administrare** (`https://DOMENIU/admin`, codul în `cms/`): biroul editează în formulare tot ce e în `continut/`:
  - prima pagină, cu situațiile din deschidere;
  - serviciile și articolele din Ghid;
  - pagina „Despre birou”;
  - datele biroului;
  - politica de confidențialitate;
  - fotografiile.

  Ce se salvează e o ciornă, vizibilă în previzualizarea panoului. „Publică” o pune pe site în câteva secunde. Fiecare publicare rămâne în Istoric și poate fi readusă.

  Formularele sunt definite în `cms/schema.json`. Pe server, textele stau în `/var/lib/aris-expert/continut`, un depozit git separat (vedeți [`deploy/README.md`](deploy/README.md)).
- **`continut/` din acest repository** are textele de pornire: cu ele pornește un server nou și din ele se face previzualizarea de pe GitHub Pages. După lansare, textele reale sunt cele din panou.
- **Formatare în câmpurile de text:**
  - `**îngroșat**`;
  - `[link](/evaluare-imobiliara/)`;
  - `[DE CONFIRMAT: …]` pentru o notă galbenă (de completat).
- **Notele galbene** (câmpurile „Notă de completat” și textele `[DE …]`) sunt lucruri pe care biroul încă trebuie să le completeze. Panoul le listează la „De completat”. Cât timp există, site-ul nu poate fi trecut în Google: vedeți `--productie`.

## Construire și verificare locală

```bash
python3 build.py                      # site/ (local, cu ciorne)
python3 -m http.server -d site 8000   # http://localhost:8000
python3 cms/server.py --dev           # panoul, local: http://127.0.0.1:8090/admin/ (contul apare în consolă)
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
| `cms/` | panoul de administrare: `server.py` (Python, fără pachete în plus; fotografiile folosesc `python3-pil`), `schema.json` (formularele), `admin/` (interfața) |
| `deploy/` | serverul: `Caddyfile`, `pregateste-serverul.sh`, serviciul `aris-admin`, manualul tehnic |
| `.github/workflows/publica.yml` | publică previzualizarea și, când există VPS-ul, urcă acolo codul |
| `.github/workflows/verifica.yml` | verifică site-ul public la fiecare 6 ore |
| `unelte/` | fotografii optimizate, favicon și imaginea pentru distribuire |

## De unde vine designul

- **Aspectul:** direcția 01 (Fațade).
- **Deschiderea pornește de la situația vizitatorului:** direcția 02 (Situații) și cercetarea pe site-urile firmelor care pornesc de la ce i s-a întâmplat clientului.
- **Pagina „Despre”:** scrisă ca un raport, din direcția 03.
- **Harta din contact:** din direcția 14.

Clientul a ales aceste direcții pe 16 decembrie 2026.
