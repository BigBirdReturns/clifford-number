"""Pull first-tier subcontract records (USAspending, FFATA) for the prime contracts of key
munitions, and for named energetics makers as sub-awardees.

Reads the DoD contract actions the US side already uses, picks the largest prime awards per
munition, asks api.usaspending.gov for their subawards one request at a time (about one a
second), and keeps every response under raw/subawards/. Ends by itself: fixed request cap.

Run: $PY -I pull_subawards.py   (from the west-map folder)
"""
import json, os, re, sys, time, urllib.request, hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.environ.get('WM_RESEARCH', os.path.join(HERE, '..', '..', 'us-institutional-investigator-20261206', 'data', 'research'))
OUT = os.path.join(HERE, 'raw', 'subawards')
os.makedirs(OUT, exist_ok=True)
API = 'https://api.usaspending.gov/api/v2/search/spending_by_award/'
FIELDS = ['Sub-Award ID', 'Sub-Awardee Name', 'Sub-Award Amount', 'Sub-Award Date', 'Prime Award ID',
          'Prime Recipient Name', 'Sub-Award Description', 'Sub-Recipient Location',
          'Sub-Award Primary Place of Performance', 'sub_award_recipient_id']
MAX_REQ = int(os.environ.get('WM_MAX_REQ', '900'))
PAGES_PER_QUERY = 25

# munition -> (description/program pattern, PSC prefix)
MUNITIONS = {
    'gmlrs': (r'GMLRS|GUIDED MULTIPLE LAUNCH', '14'),
    'prsm': (r'\bPRSM\b|PRECISION STRIKE MISSILE', '14'),
    'pac3': (r'PAC-3|PATRIOT ADVANCED CAPABILITY|\bMRIC\b', '14'),
    'javelin': (r'JAVELIN', '14'),
    'stinger': (r'STINGER', '14'),
    'amraam': (r'AMRAAM|ADVANCED MEDIUM RANGE AIR', '14'),
    'aim9x': (r'AIM-9X|SIDEWINDER', '14'),
    'sm6': (r'\bSM-6\b|\bSM-2\b|STANDARD MISSILE', '14'),
    'tomahawk': (r'TOMAHAWK|TACTOM', '14'),
    'jassm': (r'JASSM|LRASM', '14'),
    'hellfire': (r'HELLFIRE|\bJAGM\b|JOINT AIR-TO-GROUND', '14'),
    'shell155': (r'155MM.*(M795|M107|HIGH EXPLOSIVE|PROJECTILE|LAP)', '13'),
    'macs': (r'\bMACS\b|\bM231\b|\bM232', '13'),
    'smallarms': (r'LAKE CITY|5\.56|7\.62', '13'),
}
TOP_AWARDS = 6

# energetics makers searched as sub-awardees (who reports buying from them)
SUPPLIERS = ['AMERICAN PACIFIC', 'ALZCHEM', 'CRAY VALLEY', 'GOEX', 'HIGH NOON', 'NITRO-CHEM',
             'BAE SYSTEMS ORDNANCE', 'ORDNANCE AND TACTICAL SYSTEMS - CANADA', 'HELICON CHEMICAL',
             'SPECIALIZED MATERIALS', 'VALIMET', 'OCCIDENTAL CHEMICAL', 'EVONIK', 'ENSIGN-BICKFORD',
             'CHEMRING', 'NAMMO', 'EURENCO', 'NITROCHEMIE', 'EXPLOSIA', 'REPKON', 'PALIGEN',
             'AEROJET ROCKETDYNE', 'ARMTEC', 'SPECTRA TECHNOLOGIES', 'ACCURATE ENERGETIC']
KEYWORDS = ['AMMONIUM PERCHLORATE', 'HTPB', 'NITROCELLULOSE', 'NITROGUANIDINE', 'BLACK POWDER', 'DECHLORANE']
SIDE_PAGES = 3  # supplier and keyword searches: the largest 300 rows each

nreq = 0
last = 0.0


def post(body):
    global nreq, last
    if nreq >= MAX_REQ:
        raise SystemExit('request cap reached')
    key = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    path = os.path.join(OUT, key + '.json')
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    wait = 1.1 - (time.time() - last)
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.load(r)
            break
        except Exception as e:
            if attempt == 2:
                print('  failed', e, file=sys.stderr)
                return None
            time.sleep(5 * (attempt + 1))
    last = time.time()
    nreq += 1
    with open(path, 'w') as f:
        json.dump({'request': body, 'response': data}, f)
    return {'request': body, 'response': data}


def query_all(filters, label, pages=PAGES_PER_QUERY):
    rows = []
    for page in range(1, pages + 1):
        body = {'subawards': True, 'limit': 100, 'page': page, 'fields': FIELDS,
                'sort': 'Sub-Award Amount', 'order': 'desc', 'filters': filters}
        got = post(body)
        if not got:
            break
        res = got['response'].get('results', [])
        rows += res
        if not got['response'].get('page_metadata', {}).get('hasNext'):
            break
    print(f'  {label}: {len(rows)} subawards', flush=True)
    return rows


def main():
    import duckdb
    m = duckdb.connect(os.path.join(R, 'us-industrial-map', 'us-industrial-map.duckdb'), read_only=True)
    base = {'award_type_codes': ['A', 'B', 'C', 'D'],
            'agencies': [{'type': 'awarding', 'tier': 'toptier', 'name': 'Department of Defense'}],
            'time_period': [{'start_date': '2021-10-01', 'end_date': '2026-12-31'}]}
    plan = {'munitions': {}, 'suppliers': SUPPLIERS, 'keywords': KEYWORDS}
    for mun, (pat, psc) in MUNITIONS.items():
        rows = m.execute(f"""select award_id, any_value(recipient_name), sum(obligation_cents)/100 usd
            from normalized_actions
            where (regexp_matches(upper(description), ?) or regexp_matches(upper(coalesce(program_label,'')), ?))
              and psc like '{psc}%'
            group by 1 order by 3 desc limit 40""", [pat, pat]).fetchall()
        piids = []
        for aid, who, usd in rows:
            if not aid:
                continue
            piid = aid.split('_')[2] if aid.startswith('CONT_AWD_') else aid
            if piid not in [p[0] for p in piids]:
                piids.append((piid, who, round(usd or 0)))
            if len(piids) >= TOP_AWARDS:
                break
        plan['munitions'][mun] = piids
    with open(os.path.join(OUT, '_plan.json'), 'w') as f:
        json.dump(plan, f, indent=1)
    out = {'munitions': {}, 'suppliers': {}, 'keywords': {}}
    for mun, piids in plan['munitions'].items():
        print(mun, [p[0] for p in piids], flush=True)
        out['munitions'][mun] = {}
        for piid, who, usd in piids:
            out['munitions'][mun][piid] = query_all(dict(base, award_ids=[piid]), f'{mun} {piid}')
    for s in SUPPLIERS:
        out['suppliers'][s] = query_all(dict(base, recipient_search_text=[s]), f'supplier {s}', SIDE_PAGES)
    for k in KEYWORDS:
        out['keywords'][k] = query_all(dict(base, keywords=[k]), f'keyword {k}', SIDE_PAGES)
    with open(os.path.join(HERE, 'raw', 'subawards.json'), 'w') as f:
        json.dump({'plan': plan, 'results': out, 'requests': nreq}, f)
    print('done, requests', nreq)


if __name__ == '__main__':
    main()
