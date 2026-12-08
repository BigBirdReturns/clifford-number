#!/usr/bin/env python3
"""Build the chokepoint layer: for each weapon, every plant from chemical to finished round.

chain_spec.json   the chain: steps, the plants named for each step, and the public source for each claim
DoD contracts     evidence the Pentagon pays a plant directly (USAspending, FY2024-26, the US side's own data)
raw/subawards.json  first-tier subcontract reports for the weapons' prime contracts (pull_subawards.py)
raw/chain_geocode.json  place lookups (OpenStreetMap Nominatim, one a second, kept)

Writes work/chain.js (window.WM_CHAIN) and work/chain.json; assemble.py copies the first into dist/data.
Run from the west-map folder: $PY -I build_chain.py
"""
import collections, json, os, re, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.environ.get('WM_RESEARCH', os.path.join(HERE, '..', '..', 'us-institutional-investigator-20261206', 'data', 'research'))
spec = json.load(open(os.path.join(HERE, 'chain_spec.json'), encoding='utf-8'))
SRC = spec['sources']; PL = spec['plants']


def log(*a): print(*a, file=sys.stderr, flush=True)


# ---------- Pentagon contract evidence
def contract_queries():
    qs = []
    for pid, p in PL.items():
        if p.get('c'): qs.append(p['c'])
    for w in spec['weapons']:
        for st in w['steps']:
            for e in st.get('ev', []):
                if 'c' in e: qs.append(e['c'])
            for pp in st['plants']:
                for e in pp.get('ev', []):
                    if 'c' in e: qs.append(e['c'])
    return qs


def qkey(c): return json.dumps(c, sort_keys=True)


def run_contracts():
    import duckdb
    m = duckdb.connect(os.path.join(R, 'us-industrial-map', 'us-industrial-map.duckdb'), read_only=True)
    qs = {qkey(c): c for c in contract_queries()}
    who = '|'.join(sorted({'(' + c['who'] + ')' for c in qs.values()}))
    log('contracts: one pass over', len(qs), 'queries')
    m.execute("""create temp table cand as select award_id, signed_date, recipient_name, recipient_uei, performance_city, performance_state,
        performance_country, obligation_cents, description, psc from normalized_actions where regexp_matches(upper(recipient_name), ?)""", [who])
    log('  candidate actions', m.execute('select count(*) from cand').fetchone()[0])
    out = {}
    for k, c in qs.items():
        where = ["regexp_matches(upper(recipient_name), ?)"]; args = [c['who']]
        if c.get('what'): where.append("regexp_matches(upper(coalesce(description,'')), ?)"); args.append(c['what'])
        if c.get('where'): where.append("regexp_matches(upper(coalesce(performance_city,'')), ?)"); args.append(c['where'])
        w = ' and '.join(where)
        tot = m.execute(f'select count(*), coalesce(sum(obligation_cents),0)/100 from cand where {w}', args).fetchone()
        top = m.execute(f"""select award_id, max(signed_date), sum(obligation_cents)/100 usd, arg_max(description, obligation_cents), any_value(performance_city), any_value(performance_state), any_value(recipient_name)
            from cand where {w} group by 1 order by 3 desc limit 2""", args).fetchall()
        uei = m.execute(f'select recipient_uei from cand where {w} and recipient_uei is not null group by 1 order by sum(obligation_cents) desc limit 1', args).fetchone()
        def piid(a): return a.split('_')[2] if a and a.startswith('CONT_AWD_') else a
        out[k] = dict(n=tot[0], usd=round(tot[1]), u=uei[0] if uei else None,
                      top=[dict(id=piid(a), date=d, usd=round(u), text=(t or '').strip()[:220], place=', '.join(x for x in (pc, ps) if x), who=rn) for a, d, u, t, pc, ps, rn in top])
        if not tot[0]: log('  no contract actions for', c)
    return out


# ---------- subcontract evidence
def load_subawards():
    path = os.path.join(HERE, 'raw', 'subawards.json')
    if not os.path.exists(path):
        log('no raw/subawards.json; subcontract evidence left out'); return {}
    d = json.load(open(path))
    rows = collections.defaultdict(list)
    for mun, by in d['results']['munitions'].items():
        seen = set()
        for piid, rs in by.items():
            for r in rs:
                k = (r.get('Sub-Award ID'), r.get('Sub-Awardee Name'), r.get('Sub-Award Amount'))
                if k in seen: continue
                seen.add(k); rows[mun].append(r)
    return rows


def sub_evidence(SUB, s):
    hits = [r for r in SUB.get(s['mun'], []) if re.search(s['who'], (r.get('Sub-Awardee Name') or '').upper())
            and re.search(s.get('what', '.'), (r.get('Sub-Award Description') or '').upper())]
    if not hits: return None
    hits.sort(key=lambda r: -(r.get('Sub-Award Amount') or 0))
    b = hits[0]; loc = b.get('Sub-Recipient Location') or {}
    return dict(n=len(hits), usd=round(sum(r.get('Sub-Award Amount') or 0 for r in hits)), big=round(b.get('Sub-Award Amount') or 0),
                date=b.get('Sub-Award Date'), text=(b.get('Sub-Award Description') or '').strip()[:200], prime=b.get('Prime Recipient Name'),
                prime_id=b.get('Prime Award ID'), who=b.get('Sub-Awardee Name'), place=', '.join(x for x in (loc.get('city_name'), loc.get('state_code') or loc.get('country_name')) if x))


# ---------- places
def geocode(plants):
    path = os.path.join(HERE, 'raw', 'chain_geocode.json')
    cache = json.load(open(path)) if os.path.exists(path) else {}
    last = 0
    for pid, p in plants.items():
        q = p.get('geo')
        if not q or q in cache: continue
        wait = 1.2 - (time.time() - last)
        if wait > 0: time.sleep(wait)
        url = 'https://nominatim.openstreetmap.org/search?' + urllib.parse.urlencode({'q': q, 'format': 'json', 'limit': 1})
        req = urllib.request.Request(url, headers={'User-Agent': 'west-map-chain/1.0 (research map; low volume)'})
        try:
            with urllib.request.urlopen(req, timeout=30) as r: res = json.load(r)
            cache[q] = [float(res[0]['lat']), float(res[0]['lon'])] if res else None
        except Exception as e:
            log('  geocode failed', q, e); cache[q] = None
        last = time.time(); log('  geocoded', q, cache[q])
        json.dump(cache, open(path, 'w'), indent=0)
    return cache


def main():
    con = run_contracts()
    SUB = load_subawards()
    geo = geocode(PL)
    pids = list(PL); pix = {p: i for i, p in enumerate(pids)}
    srcs = list(SRC); six = {s: i for i, s in enumerate(srcs)}

    def ev(e):
        if 'p' in e: return {'t': 'p', 's': six[e['p']]}
        if 'c' in e:
            r = con.get(qkey(e['c']))
            if not r or not r['n']: log('  no contracts for', e['c']); return None
            return {'t': 'c', 'says': e.get('says', ''), 'usd': r['usd'], 'n': r['n'], 'top': r['top']}
        if 's' in e:
            r = sub_evidence(SUB, e['s'])
            if not r: log('  no subawards for', e['s'])
            return dict(r, t='s') if r else None
        return None

    plants = []
    for pid in pids:
        p = PL[pid]; ll = geo.get(p.get('geo')) if p.get('geo') else None
        link = con.get(qkey(p['c'])) if p.get('c') else None
        plants.append(dict(id=pid, name=p['name'], op=p['op'], place=p['place'], country=p['country'], status=p.get('status', 'producing'),
                           la=ll[0] if ll else None, lo=ll[1] if ll else None, u=link['u'] if link else None,
                           paid=link['usd'] if link else 0, note=p.get('note', '')))
    weapons = []; halts = collections.defaultdict(list)
    for wi, w in enumerate(spec['weapons']):
        home = 'US' if w['k'] == 0 else 'GB'
        sids = {st['id']: j for j, st in enumerate(w['steps'])}
        steps = []
        for st in w['steps']:
            rows = []
            for pp in st['plants']:
                stat = pp.get('status') or PL[pp['p']].get('status', 'producing')
                rows.append(dict(p=pix[pp['p']], status=stat, role=pp.get('role', ''), ev=[x for x in (ev(e) for e in pp.get('ev', [])) if x]))
            live = [r for r in rows if r['status'] == 'producing']
            single = len(live) == 1
            abroad = bool(live) and all(PL[pids[r['p']]]['country'] != home for r in live)
            steps.append(dict(id=st['id'], label=st['label'], kind=st['kind'], to=[sids[t] for t in st.get('to', [])], plants=rows,
                              single=single, abroad=abroad, none=not live, note=st.get('note', ''),
                              ev=[x for x in (ev(e) for e in st.get('ev', [])) if x]))
            if single: halts[live[0]['p']].append([wi, len(steps) - 1])
        weapons.append(dict(id=w['id'], label=w['label'], sub=w.get('sub', ''), k=w['k'], steps=steps))
    rank = sorted(([p, h] for p, h in halts.items()), key=lambda x: (-len({wi for wi, _ in x[1]}), -len(x[1])))
    out = dict(sources=[SRC[s] for s in srcs], plants=plants, weapons=weapons, rank=rank,
               built=time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime()), about=spec['about'])
    os.makedirs(os.path.join(HERE, 'work'), exist_ok=True)
    json.dump(out, open(os.path.join(HERE, 'work', 'chain.json'), 'w'), indent=1, ensure_ascii=False)
    open(os.path.join(HERE, 'work', 'chain.js'), 'w', encoding='utf-8').write('window.WM_CHAIN&&window.WM_CHAIN(' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ');')
    for p, h in rank[:15]:
        log(f"  {plants[p]['name']:42s} halts {len({wi for wi,_ in h})} weapons: " + '; '.join(f"{weapons[wi]['label']} ({weapons[wi]['steps'][s]['label']})" for wi, s in h))
    log('plants', len(plants), 'weapons', len(weapons), 'unplaced', [p['name'] for p in plants if p['la'] is None])


if __name__ == '__main__':
    main()
