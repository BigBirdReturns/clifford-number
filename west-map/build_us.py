#!/usr/bin/env python3
"""US side of the Western defence-industrial map.

One record per DoD contract recipient (UEI), built from the USAspending DoD
contract actions FY2024-FY2026 already held by Clifford's US industrial map:
what the DoD bought from it (product/service codes -> category), named weapon
programs, parent, work sites (place of performance), named executives, money.

Reads only. Writes work/us_companies.jsonl.
"""
import argparse, collections, json, pathlib, re, sys, time
import duckdb
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from categories import cat_of, CATS

ap = argparse.ArgumentParser()
ap.add_argument('--map-data', required=True, help='.../data/research/us-industrial-map')
ap.add_argument('--geocoding', required=True, help='.../data/research/us-industrial-geocoding/all-procurement')
ap.add_argument('--out', required=True)
a = ap.parse_args()
MAP = pathlib.Path(a.map_data); GEO = pathlib.Path(a.geocoding); OUT = pathlib.Path(a.out); OUT.mkdir(parents=True, exist_ok=True)
t0 = time.time()
def log(*x): print(f'[{time.time()-t0:6.1f}s]', *x, flush=True)

con = duckdb.connect(str(MAP / 'us-industrial-map.duckdb'), read_only=True, config={'threads': 12, 'memory_limit': '16GB'})
con.execute("create temp view a as select * from actions where source_id like 'usaspending-%'")
q = lambda s: con.execute(s).fetchall()

log('base')
base = {}
for r in q("""select organization_id, arg_max(recipient_uei, signed_date), arg_max(cage_code, signed_date),
  arg_max(recipient_name, signed_date), arg_max(recipient_parent_uei, signed_date), arg_max(recipient_parent_name, signed_date),
  arg_max(recipient_street, signed_date), arg_max(recipient_city, signed_date), arg_max(recipient_state, signed_date),
  arg_max(recipient_zip, signed_date), arg_max(recipient_country, signed_date),
  sum(obligation_cents), count(*), min(signed_date), max(signed_date),
  sum(case when fiscal_year=2024 then obligation_cents else 0 end), sum(case when fiscal_year=2025 then obligation_cents else 0 end),
  sum(case when fiscal_year=2026 then obligation_cents else 0 end),
  cast(arg_max(company_facts_json, signed_date) as varchar), count(distinct award_id)
  from a group by 1"""):
    facts = {}
    try: facts = json.loads(r[18]) if r[18] else {}
    except Exception: pass
    base[r[0]] = dict(id=r[0], uei=r[1] or '', cage=r[2] or '', name=(r[3] or '').strip(), puei=r[4] or '', pname=(r[5] or '').strip(),
                      street=r[6] or '', city=r[7] or '', state=r[8] or '', zip=r[9] or '', country=r[10] or '',
                      total=int(r[11] or 0) // 100, actions=r[12], first=str(r[13])[:10], last=str(r[14])[:10],
                      fy={'2024': int(r[15] or 0) // 100, '2025': int(r[16] or 0) // 100, '2026': int(r[17] or 0) // 100},
                      awards=r[19],
                      maker=facts.get('manufacturer_of_goods') == 't', foreign_owned=facts.get('foreign_owned') == 't',
                      nonprofit=facts.get('nonprofit_organization') == 't', edu=facts.get('educational_institution') == 't',
                      ffrdc=facts.get('federally_funded_research_and_development_corp') == 't',
                      gov=any(facts.get(k) == 't' for k in ('us_federal_government', 'us_state_government', 'us_local_government', 'foreign_government')))
log('orgs', len(base))

log('psc')
psc = collections.defaultdict(list)
for oid, code, label, cents, n in q("select organization_id, psc, any_value(psc_label), sum(obligation_cents), count(*) from a group by 1,2"):
    psc[oid].append((code or '', (label or '').strip(), int(cents or 0) // 100, n))
log('naics')
naics = {}
for oid, code, label in q("""select organization_id, arg_max(naics, c), arg_max(naics_label, c) from
  (select organization_id, naics, any_value(naics_label) naics_label, sum(greatest(obligation_cents,0)) c from a where naics<>'' group by 1,2) group by 1"""):
    naics[oid] = (code, (label or '').strip())
log('programs')
prog = collections.defaultdict(list); plabel = {}
for code, label in q("select program, arg_max(program_label, c) from (select program, program_label, sum(obligation_cents) c from a where program not in ('000','') and upper(program_label)<>'NONE' and program not like 'Z%' group by 1,2) group by 1"):
    plabel[code] = (label or code).strip()
for oid, code, cents, n in q("select organization_id, program, sum(obligation_cents), count(*) from a where program not in ('000','') and upper(program_label)<>'NONE' and program not like 'Z%' group by 1,2"):
    prog[oid].append((code, plabel.get(code, code), int(cents or 0) // 100, n))
log('sites')
loc = {}
for key, body in q("select key, body_json from map_locations where layer_id like 'usaspending-%-performance'"):
    b = json.loads(body); g = b.get('geometry')
    if g: loc[key] = (round(g['coordinates'][1], 4), round(g['coordinates'][0], 4))
sites = collections.defaultdict(dict)
for oid, key, city, st, ctry, cents, n in q("""select organization_id, any_value(performance_location_key), performance_city, performance_state, performance_country,
  sum(obligation_cents), count(*) from a where performance_city<>'' group by organization_id, performance_city, performance_state, performance_country"""):
    sites[oid][(city, st, ctry)] = [int(cents or 0) // 100, n, key]
# coordinates: any performance layer key for the same city/state
cityloc = {}
for key, city, st in q("select distinct performance_location_key, performance_city, performance_state from a where performance_city<>''"):
    if key in loc: cityloc.setdefault((city, st), loc[key])
log('site localities located', len(cityloc))
# category of the work done at each site
sitecat = collections.defaultdict(lambda: collections.Counter())
for oid, city, st, ctry, code, cents in q("""select organization_id, performance_city, performance_state, performance_country, psc, sum(greatest(obligation_cents,0))
  from a where performance_city<>'' group by 1,2,3,4,5"""):
    sitecat[(oid, city, st, ctry)][cat_of(code)] += int(cents or 0) // 100
log('officers')
off = collections.defaultdict(list)
for oid, slot, name, amount, last in q("""select organization_id, slot, name, amount, last_observed from officer_disclosures o
  where source_id like 'usaspending-%' and last_observed = (select max(last_observed) from officer_disclosures x where x.organization_id=o.organization_id and x.source_id like 'usaspending-%')
  order by organization_id, slot"""):
    try: amt = int(float(amount))
    except Exception: amt = 0
    nm = ' '.join((name or '').split())
    # the field is free text: keep only entries that read as a person's name
    if re.fullmatch(r"[A-Za-z][A-Za-z.'\-]*(?: [A-Za-z][A-Za-z.'\-]*){1,4}", nm) and sum(1 for t in nm.split() if len(t.strip('.')) >= 2) >= 2 and not re.search(r'\b(NONE|EXECUTIVE|OFFICER|APPLICABLE|UNKNOWN|VACANT|TBD|NA|N A)\b', nm.upper()):
        off[oid].append((nm, amt, str(last)[:4]))
con.close()

log('addresses')
best = {}
for line in open(GEO / 'address-results.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('match_status') != 'Match' or not r.get('geometry'): continue
    lon, lat = r['geometry']['coordinates']
    for s in r.get('assertions', []):
        score = (max(s.get('fiscal_years') or [0]), s.get('action_count') or 0)
        for oid in s.get('organization_ids', []):
            if oid not in best or score > best[oid][0]:
                best[oid] = (score, round(lat, 5), round(lon, 5), s.get('street', ''), s.get('city', ''), s.get('state', ''), s.get('zip', ''))
log('street-level', len(best))
# fallback: locality centroid from the recipient layers
fallback = {}
con = duckdb.connect(str(MAP / 'us-industrial-map.duckdb'), read_only=True)
for oid, body in con.execute("select organization_id, body_json from map_locations where layer_id like 'usaspending-%-recipient' order by layer_id").fetchall():
    g = json.loads(body).get('geometry')
    if g: fallback[oid] = (round(g['coordinates'][1], 4), round(g['coordinates'][0], 4))
con.close()
log('city fallback', len(fallback))

n_prog = 0
with open(OUT / 'us_companies.jsonl', 'w', encoding='utf-8') as f:
    for oid, b in base.items():
        cats = collections.Counter()
        for code, label, usd, n in psc[oid]:
            if usd > 0: cats[cat_of(code)] += usd
        if not cats:
            for code, label, usd, n in psc[oid]: cats[cat_of(code)] += abs(usd)
        top = sorted(psc[oid], key=lambda x: -x[2])[:8]
        rec = dict(country='US', src='usaspending-dod-fy2024-fy2026', cur='USD', id_label='UEI', id=b['uei'], cage=b['cage'], name=b['name'],
                   total=b['total'], fy=b['fy'], actions=b['actions'], awards=b['awards'], first=b['first'], last=b['last'],
                   cat=(cats.most_common(1)[0][0] if cats else 'sup'), cats=[[k, v] for k, v in cats.most_common(6)],
                   products=[[c, l, u] for c, l, u, n in top if u > 0],
                   naics=list(naics.get(oid, ('', ''))),
                   programs=[[c, l, u] for c, l, u, n in sorted(prog[oid], key=lambda x: -x[2])[:12] if u > 0],
                   parent=None, people=[[n_, amt, y] for n_, amt, y in off[oid][:5]],
                   flags=[k for k in ('maker', 'foreign_owned', 'nonprofit', 'edu', 'ffrdc', 'gov') if b[k]],
                   reg_country=b['country'])
        if b['puei'] and b['pname']: rec['parent'] = [b['pname'], b['puei']]
        if rec['programs']: n_prog += 1
        if oid in best:
            _, lat, lon, street, city, st, z = best[oid]
            rec.update(lat=lat, lon=lon, precision='street', addr=[street, city, st, z[:5], b['country']])
        else:
            rec['addr'] = [b['street'], b['city'], b['state'], (b['zip'] or '')[:5] if b['country'] == 'USA' else b['zip'], b['country']]
            if oid in fallback: rec.update(lat=fallback[oid][0], lon=fallback[oid][1], precision='city')
        ss = []
        for (city, st, ctry), (usd, n, key) in sorted(sites[oid].items(), key=lambda kv: -kv[1][0])[:10]:
            if usd <= 0: continue
            ll = cityloc.get((city, st))
            sc = sitecat[(oid, city, st, ctry)].most_common(1)
            ss.append([city, st, ctry, usd, ll[0] if ll else None, ll[1] if ll else None, sc[0][0] if sc else ''])
        rec['sites'] = ss
        rec['n_sites'] = sum(1 for v in sites[oid].values() if v[0] > 0)
        f.write(json.dumps(rec, ensure_ascii=False, separators=(',', ':')) + '\n')
log('written', len(base), 'with programs', n_prog)
