#!/usr/bin/env python3
"""UK Ministry of Defence contract award notices from Contracts Finder (the government's own search service).

Asks only for notices that name an MOD body, in date windows small enough to come back whole
(the service returns at most 100 per query). One request at a time, a second apart.
Writes raw/contracts-finder-mod/notices.jsonl (one notice per line, de-duplicated) and windows.json.
"""
import datetime as dt, json, pathlib, sys, time, urllib.request

OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'raw/contracts-finder-mod'); OUT.mkdir(parents=True, exist_ok=True)
URL = 'https://www.contractsfinder.service.gov.uk/api/rest/2/search_notices/json'
START, END = dt.date(2021, 1, 1), dt.date(2026, 12, 8)
MAIN = ['"Ministry of Defence"']
OTHER = ['"Defence Equipment and Support"', '"Defence Infrastructure Organisation"', '"Defence Science and Technology Laboratory"', 'Dstl',
         '"Submarine Delivery Agency"', '"Atomic Weapons Establishment"', 'AWE', '"Defence Digital"', '"Royal Navy"', '"Royal Air Force"',
         '"British Army"', '"Strategic Command"', '"UK Hydrographic Office"', '"Defence Electronics and Components Agency"', '"Navy Command"', '"Air Command"']
seen = {}; log = []

def ask(keyword, a, b):
    body = json.dumps({'searchCriteria': {'types': ['Contract'], 'statuses': ['Awarded'], 'keyword': keyword,
                                          'publishedFrom': a.isoformat() + 'T00:00:00', 'publishedTo': b.isoformat() + 'T00:00:00'}, 'size': 100}).encode()
    req = urllib.request.Request(URL, data=body, headers={'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'west-map/1.0'})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r: return json.load(r)
        except Exception as e:
            print('retry', keyword, a, b, repr(e)[:120], flush=True); time.sleep(20 * (attempt + 1))
    return None

def window(keyword, a, b):
    d = ask(keyword, a, b); time.sleep(1)
    if d is None: log.append([keyword, str(a), str(b), 'FAILED', 0]); return
    hits, got = d.get('hitCount', 0), d.get('noticeList', [])
    if hits > len(got) and (b - a).days > 1:
        mid = a + (b - a) / 2; mid = dt.date(mid.year, mid.month, mid.day)
        window(keyword, a, mid); window(keyword, mid, b); return
    for n in got:
        it = n.get('item', n); seen[it['id']] = it
    log.append([keyword, str(a), str(b), hits, len(got)])
    print(keyword, a, b, 'hits', hits, 'held', len(seen), flush=True)

def spans(months):
    a = START
    while a < END:
        y, m = a.year + (a.month - 1 + months) // 12, (a.month - 1 + months) % 12 + 1
        b = min(dt.date(y, m, 1), END); yield a, b; a = b

for k in MAIN:
    for a, b in spans(3): window(k, a, b)
for k in OTHER:
    for a, b in spans(12): window(k, a, b)
with open(OUT / 'notices.jsonl', 'w', encoding='utf-8') as f:
    for it in seen.values(): f.write(json.dumps(it, ensure_ascii=False) + '\n')
json.dump({'pulled_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'service': URL, 'from': str(START), 'to': str(END), 'windows': log, 'notices': len(seen)}, open(OUT / 'windows.json', 'w'), indent=1)
print('DONE notices', len(seen), 'requests', len(log))
