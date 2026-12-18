# Aris Expert: the website

Static site, generated from the content files by `build.py` (Python 3, no dependencies).

## Edit the texts
- **Pages CMS** (https://app.pagescms.org): the office edits services, the home page, the about page and contact details in forms defined in `.pages.yml`. Collaborators are invited by e-mail and need no GitHub account.
- Or edit `continut/` directly: `birou.json` (contact details, hours, launch settings), `acasa.json`, `despre.json`, and one file per service in `continut/servicii/`.
- Text fields accept `**bold**` and `[link](/evaluare-imobiliara/)`.
- Amber-underlined texts (`de_completat`, `onorariu_de_completat`, `program_todo`) are placeholders the office must fill in, then delete.

## Build and preview
```bash
python3 build.py                     # writes site/
python3 -m http.server -d site 8000  # http://localhost:8000
```
The build stops with a Romanian message if a required field is empty, so a bad edit never replaces the live site.

## Publish
Repository: https://github.com/Ion-Stefan/aris-expert-site. Live (hidden from search engines): https://ion-stefan.github.io/aris-expert-site/

This folder is that repository's clone. Pages CMS saves are commits on GitHub, so run `git pull` before editing here.

Every push to `main` (and so every save in Pages CMS) runs `.github/workflows/publica.yml`, which builds the site and publishes it on GitHub Pages (Settings → Pages → Source: GitHub Actions).

## Where the design comes from
Look from direction 01 (Fațade), service finder from 02 (Situații), the about page written as a report from 03 (Raport), and the map from 14 (Hartă), as the client chose on 2026-12-16. The map in `sabloane/harta.svg` is drawn from OpenStreetMap data (ODbL); its credit is in the footer.

## Before launch
1. Fill in every amber note, add the privacy policy and confirm the WhatsApp number.
2. Put the domain in `birou.json` → `domeniu` (the build then writes `CNAME`, `sitemap.xml` and `robots.txt`).
3. Tick `indexare` so Google may list the site.
4. Self-host the fonts and replace the Wikimedia photos with photos of the office if possible.
