#!/usr/bin/env python3
"""Look up UK postcodes (latitude, longitude, region, district) through the public postcodes.io service, 100 per request, one request a second.
Reads work/*_companies.jsonl: registered offices, and the supplier-site postcodes on MOD payments. Writes work/postcodes.json.
Only postcodes not yet held are requested; one the service does not know is held as null, so it is not asked for again."""
import json, pathlib, sys, time, urllib.error, urllib.request
WORK = pathlib.Path('work'); out = WORK / 'postcodes.json'
have = json.load(open(out)) if out.exists() else {}
key = lambda z: (z or '').replace(' ', '').upper()
offices = set(); sites = set()
for f in WORK.glob('*_companies.jsonl'):
    for line in open(f, encoding='utf-8'):
        r = json.loads(line)
        if r.get('reg_country') in ('GBR', 'GB', 'UK') and r.get('lat') is None: offices.add(key(r['addr'][3]))
        for s in r.get('pay_sites', []): sites.add(key(s[0]))
# a paid site also needs its district, which the earliest lookups did not keep
again = '--retry-unknown' in sys.argv      # ask once more for the ones held as unknown
want = sorted(z for z in offices | sites if 5 <= len(z) <= 7 and (z not in have or (again and not have[z]) or (z in sites and have[z] and len(have[z]) < 4)))
print('offices', len(offices), 'paid sites', len(sites), 'to look up', len(want))
for i in range(0, len(want), 100):
    body = json.dumps({'postcodes': want[i:i + 100]}).encode()
    req = urllib.request.Request('https://api.postcodes.io/postcodes', data=body, headers={'Content-Type': 'application/json', 'User-Agent': 'west-map/1.0'})
    res = json.load(urllib.request.urlopen(req, timeout=60))
    for item in res['result']:
        r = item['result']
        have[item['query']] = [round(r['latitude'], 5), round(r['longitude'], 5), r.get('region') or r.get('country') or 'UK', r.get('admin_district') or ''] if r and r.get('latitude') is not None else None
    time.sleep(1)
# a postcode no longer in use: its last point from the service's list of terminated postcodes, one at a time;
# region and district from a live neighbour in the same outward code
near = {}
for z, v in sorted(have.items(), key=lambda kv: -len(kv[1] or [])):
    if v: near.setdefault(z[:-3], v)
for z in [z for z in want if have.get(z) is None]:
    try: r = json.load(urllib.request.urlopen(urllib.request.Request('https://api.postcodes.io/terminated_postcodes/' + z, headers={'User-Agent': 'west-map/1.0'}), timeout=60))['result']
    except urllib.error.HTTPError as e:
        if e.code != 404: raise
        r = None
    if r and r.get('latitude') is not None:
        n = near.get(z[:-3]) or []
        have[z] = [round(r['latitude'], 5), round(r['longitude'], 5), n[2] if len(n) > 2 else 'UK', n[3] if len(n) > 3 else '']
    time.sleep(1)
json.dump(have, open(out, 'w')); print('held', len(have), 'unknown to the service', sum(1 for v in have.values() if not v))
