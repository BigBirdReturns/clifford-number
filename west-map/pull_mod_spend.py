#!/usr/bin/env python3
"""The Ministry of Defence's monthly "spending over £25,000" files from GOV.UK (what it paid each supplier).

One publication page per calendar year; each lists twelve monthly files (CSV up to 2023, spreadsheets after).
Asks GOV.UK's own content service for the list, then fetches each file once, a second apart.
Writes raw/mod-spend-over-25k/<year>/<file> and files.json.
"""
import json, pathlib, sys, time, urllib.request

OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'raw/mod-spend-over-25k'); OUT.mkdir(parents=True, exist_ok=True)
PAGES = {2021: 'mod-spending-over-25000-january-to-december-2021', 2022: 'mod-spending-over-25000-january-to-december-2022',
         2023: 'mod-spending-over-25000-january-2023', 2024: 'mod-spending-over-25000-january-to-december-2024',
         2025: 'mod-spending-over-25000-january-to-december-2025', 2026: 'mod-spending-over-25000-january-to-december-2026'}
UA = {'User-Agent': 'west-map/1.0'}

def get(url, accept=None):
    req = urllib.request.Request(url, headers={**UA, **({'Accept': accept} if accept else {})})
    with urllib.request.urlopen(req, timeout=120) as r: return r.read()

files = []
for year, slug in PAGES.items():
    page = json.loads(get('https://www.gov.uk/api/content/government/publications/' + slug, 'application/json'))
    time.sleep(1)
    for a in page.get('details', {}).get('attachments', []):
        url = a.get('url') or ''
        if not url.startswith('https://assets.publishing.service.gov.uk/'): print('skipped', url); continue
        name = pathlib.PurePosixPath(url).name
        dest = OUT / str(year) / name; dest.parent.mkdir(exist_ok=True)
        if not dest.exists() or dest.stat().st_size != (a.get('file_size') or -1):
            dest.write_bytes(get(url)); time.sleep(1)
        files.append({'year': year, 'title': (a.get('title') or '').strip(), 'url': url, 'file': str(dest.relative_to(OUT)), 'bytes': dest.stat().st_size, 'listed_bytes': a.get('file_size')})
        print(year, name, dest.stat().st_size, flush=True)
json.dump({'pulled_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'files': files}, open(OUT / 'files.json', 'w'), indent=1, ensure_ascii=False)
print('DONE files', len(files), 'bytes', sum(f['bytes'] for f in files), 'size mismatches', sum(1 for f in files if f['bytes'] != f['listed_bytes']))
