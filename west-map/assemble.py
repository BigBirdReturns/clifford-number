#!/usr/bin/env python3
"""Assemble the map site from work/*_companies.jsonl.

dist/index.html           the page
dist/leaflet/             map library (the copy already vendored in this repo)
dist/data/base.js         one compact row per company (drawn and searched in the browser)
dist/data/d/<n>.js        full company records, 256 per file, loaded when a company is opened
dist/data/people.js       named executives (US), directors and officers (UK), controlling owners (UK); loaded when the People tab is opened
"""
import argparse, collections, datetime, json, pathlib, re, shutil, statistics, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from categories import CATS, CAT_INDEX

ap = argparse.ArgumentParser()
ap.add_argument('--work', default='work'); ap.add_argument('--dist', default='dist'); ap.add_argument('--leaflet', default='../vendor/leaflet-1.9.4')
a = ap.parse_args()
WORK = pathlib.Path(a.work); DIST = pathlib.Path(a.dist); HERE = pathlib.Path(__file__).parent
GBPUSD = 1.27  # ordering only; every figure is shown in its own currency

recs = []
for f in sorted(WORK.glob('*_companies.jsonl')):
    for line in open(f, encoding='utf-8'): recs.append(json.loads(line))
# British firms on the US side reappear in the UK file under their company number, carrying their Pentagon figures
drop = set(json.load(open(WORK / 'drop_ids.json'))) if (WORK / 'drop_ids.json').exists() else set()
recs = [r for r in recs if not (r['cur'] == 'USD' and r['id'] in drop)]

# place companies whose address did not geocode at their city centre (median of the street-level points in that city)
city = collections.defaultdict(list)
for r in recs:
    if r.get('precision') == 'street': city[(r['country'], r['addr'][1].upper(), r['addr'][2])].append((r['lat'], r['lon']))
citymid = {k: (round(statistics.median(p[0] for p in v), 4), round(statistics.median(p[1] for p in v), 4)) for k, v in city.items()}
pc = {}
if (WORK / 'postcodes.json').exists(): pc = json.load(open(WORK / 'postcodes.json'))
def pcode(z): return pc.get((z or '').replace(' ', '').upper())
for r in recs:
    if r.get('lat') is not None: continue
    if r.get('reg_country') in ('GBR', 'GB', 'UK'):
        # where the MOD pays it: the supplier-site postcode on each payment, same row shape as a US place of performance
        sites = []; main = None
        for z, amt, _ in r.get('pay_sites', []):
            p = pcode(z)
            sites.append([p[3] if p and len(p) > 3 else '', z, '', amt, p[0] if p else None, p[1] if p else None, None])
            if main is None and p and amt > 0: main = (z, p)
        if sites: r['sites'] = sites; r['n_sites'] = r.get('n_pay_sites', len(sites))
        p = pcode(r['addr'][3])
        # the dot goes where the MOD pays the company most; the registered office is often a lawyer's or a head office far from the plant
        if main: r.update(lat=main[1][0], lon=main[1][1], precision='postcode', region=main[1][2] or 'UK', dot=[main[0], main[1][3] if len(main[1]) > 3 else ''])
        elif p: r.update(lat=p[0], lon=p[1], precision='postcode', region=p[2] or 'UK')
    elif r.get('reg_country') in ('USA', 'US'):
        k = (r['country'], r['addr'][1].upper(), r['addr'][2])
        if k in citymid: r.update(lat=citymid[k][0], lon=citymid[k][1], precision='city')

# UK directors, secretaries and LLP members in office (pull_uk_officers.py): directors first, longest-serving first
OFF = json.load(open(WORK / 'uk_officers.json', encoding='utf-8')) if (WORK / 'uk_officers.json').exists() else {}
def since(d):
    m = re.search(r'(\d{4})$', d or ''); return m.group(1) if m else ''
for r in recs:
    if r['cur'] == 'GBP' and OFF.get(r['id']):
        rows = sorted(OFF[r['id']], key=lambda o: ('director' not in o[1].lower(), since(o[2]) or '9999', o[0]))
        r['officers'] = [[o[0], o[1], since(o[2]), o[3]] for o in rows]

def usd(r): return r['w'] if 'w' in r else r['total'] * (GBPUSD if r['cur'] == 'GBP' else 1)
recs.sort(key=lambda r: -usd(r))
N = len(recs)

def kidx(r):
    c = r.get('reg_country') or r['country']
    return 0 if c in ('USA', 'US') else 1 if c in ('GBR', 'GB', 'UK') else 2
def region(r):
    k = kidx(r)
    return r['addr'][2] if k == 0 else (r.get('region') or 'UK') if k == 1 else (r.get('reg_country') or '')

# groups: companies reporting the same parent
SUFFIX = {'CORPORATION': 'CORP', 'INCORPORATED': 'INC', 'COMPANY': 'CO', 'LIMITED': 'LTD'}
def gkey(r):
    """One group per parent name: the same parent often reports under several identifiers."""
    if not r.get('parent'): return None
    words = re.sub(r'[^A-Z0-9& ]', ' ', r['parent'][0].upper()).split()
    if words and words[0] == 'THE': words = words[1:]
    return ' '.join(SUFFIX.get(w, w) for w in words) or None
members = collections.defaultdict(list)
for i, r in enumerate(recs):
    if gkey(r): members[gkey(r)].append(i)
groups = []
for k, m in members.items():
    if len(m) >= 2 or any(recs[i]['id'] != recs[i]['parent'][1] for i in m):
        name = collections.Counter(recs[i]['parent'][0] for i in m).most_common(1)[0][0]
        groups.append((sum(max(usd(recs[i]), 0) for i in m), name, k, m))
groups.sort(key=lambda g: -g[0])
gof = [-1] * N
for gi, (_, _, _, m) in enumerate(groups):
    for i in m: gof[i] = gi

# weapon programs
prog = collections.defaultdict(list); pname = {}
for i, r in enumerate(recs):
    for code, label, amt in r.get('programs', []):
        k = (r.get('prog_cur', r['cur']), code); prog[k].append((i, amt)); pname[k] = label
programs = sorted(((sum(a for _, a in m), k, m) for k, m in prog.items()), key=lambda p: -p[0])

regions = sorted({region(r) for r in recs}); ridx = {x: i for i, x in enumerate(regions)}
FLAG = {'maker': 1, 'foreign_owned': 2, 'nonprofit': 4, 'edu': 8, 'ffrdc': 16, 'gov': 32}
def flags(r):
    f = sum(FLAG.get(x, 0) for x in r.get('flags', []))
    return f | (64 if r.get('people') or r.get('officers') else 0) | (128 if r.get('programs') else 0)
PREC = {None: 0, 'city': 1, 'street': 2, 'postcode': 2}
UKB = json.load(open(WORK / 'uk_build.json')) if (WORK / 'uk_build.json').exists() else {}

base = dict(
    cats=[list(c) for c in CATS],
    n=[r['name'] for r in recs], la=[r.get('lat') for r in recs], lo=[r.get('lon') for r in recs],
    c=[CAT_INDEX.get(r['cat'], len(CATS) - 1) for r in recs], t=[r['total'] for r in recs], cur=[0 if r['cur'] == 'USD' else 1 for r in recs],
    k=[kidx(r) for r in recs], r=[ridx[region(r)] for r in recs], rg=regions, g=gof, u=[r['id'] for r in recs], cg=[r.get('cage', '') for r in recs],
    pr=[PREC.get(r.get('precision'), 0) for r in recs], f=[flags(r) for r in recs], px=[round(r['pentagon'][0]) if r.get('pentagon') else 0 for r in recs],
    aw=[r.get('awarded', 0) if r['cur'] == 'GBP' else 0 for r in recs],
    groups=dict(n=[g[1] for g in groups], t=[round(g[0]) for g in groups], m=[len(g[3]) for g in groups]),
    programs=dict(c=[p[1][1] for p in programs], n=[pname[p[1]] for p in programs], t=[p[0] for p in programs], cur=[0 if p[1][0] == 'USD' else 1 for p in programs],
                  mi=[[i for i, _ in sorted(p[2], key=lambda x: -x[1])] for p in programs], ma=[[amt for _, amt in sorted(p[2], key=lambda x: -x[1])] for p in programs]),
    meta=dict(built=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC'), n=N,
              located=sum(1 for r in recs if r.get('lat') is not None),
              by_country=[sum(1 for r in recs if kidx(r) == j) for j in range(3)],
              usd=sum(r['total'] for r in recs if r['cur'] == 'USD') + sum(r['pentagon'][0] for r in recs if r.get('pentagon')), gbp=sum(r['total'] for r in recs if r['cur'] == 'GBP'),
              gbp_awarded=sum(r.get('awarded', 0) for r in recs if r['cur'] == 'GBP'),
              uk_paid=sum(1 for r in recs if r['cur'] == 'GBP' and r.get('payments')), uk_award=sum(1 for r in recs if r['cur'] == 'GBP' and r.get('awarded', 0) > 0),
              uk_sited=sum(1 for r in recs if r.get('dot')), uk_pay={k: UKB.get(k, 0) for k in ('paid_gbp', 'paid_matched_gbp', 'card_settlements_left_out_gbp', 'unmatched_british_form_gbp')},
              uk_pentagon=sum(1 for r in recs if r.get('pentagon')),
              uk_trade=sum(1 for r in recs if r.get('trade')), uk_people=sum(len(r.get('people', [])) for r in recs if r['cur'] == 'GBP'),
              uk_officers=sum(len(r.get('officers', [])) for r in recs), uk_with_officers=sum(1 for r in recs if r.get('officers')),
              with_programs=sum(1 for r in recs if r.get('programs')), people=sum(len(r.get('people', [])) for r in recs),
              # every named person once per company: an owner who is also a director, or a director who is also secretary, counts once
              named=sum(len({str(p[0]).upper().strip() for p in r.get('people', [])} | {str(o[0]).upper().strip() for o in r.get('officers', [])}) for r in recs),
              makers=sum(1 for r in recs if 'maker' in r.get('flags', [])), sources=sorted({r['src'] for r in recs})))

if DIST.exists(): shutil.rmtree(DIST)
(DIST / 'data' / 'd').mkdir(parents=True)
shutil.copytree(a.leaflet, DIST / 'leaflet')
dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(',', ':'))
(DIST / 'data' / 'base.js').write_text('window.WM_BASE=' + dump(base) + ';', encoding='utf-8')
for c in range(0, N, 256):
    (DIST / 'data' / 'd' / f'{c >> 8}.js').write_text(f'WM_D({c >> 8},' + dump(recs[c:c + 256]) + ');', encoding='utf-8')
people = sorted([(p[0], i, p[1], p[3] if len(p) > 3 else p[2]) for i, r in enumerate(recs) for p in r.get('people', [])]
                + [(o[0], i, 0, ', '.join(x for x in (o[1], o[3]) if x)) for i, r in enumerate(recs) for o in r.get('officers', [])], key=lambda x: x[0])
(DIST / 'data' / 'people.js').write_text('WM_PEOPLE(' + dump(people) + ');', encoding='utf-8')
shutil.copy(HERE / 'index.html', DIST / 'index.html')
if (WORK / 'chain.js').exists(): shutil.copy(WORK / 'chain.js', DIST / 'data' / 'chain.js')  # chokepoint layer from build_chain.py
print(json.dumps(base['meta'], indent=1)); print('groups', len(groups), 'programs', len(programs), 'base.js', (DIST / 'data' / 'base.js').stat().st_size)
