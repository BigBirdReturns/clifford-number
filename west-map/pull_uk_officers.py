"""Current officers (directors, secretaries, LLP members) of every UK company on the map, from Companies House.

Reads each company's public officers page, one request at a time per stream (about one a second), biggest MOD
suppliers first; --shard=0/2 and --shard=1/2 split the list into two streams. The page lists current
officers first, 35 to a page, so a further page is read only while every officer so far is current. Keeps the
pages under raw/officers/<number>.html.gz so a rerun only asks for what it lacks, then writes
work/uk_officers.json: {company number: [[name, role, appointed, occupation], ...]}.

    python3 -I pull_uk_officers.py            # fetch what is missing, then parse
    python3 -I pull_uk_officers.py --parse    # parse only
"""
import gzip, html, json, pathlib, re, sys, time, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
RAW = HERE / 'raw' / 'officers'; WORK = HERE / 'work'
URL = 'https://find-and-update.company-information.service.gov.uk/company/{num}/officers{page}'
UA = 'west-map-officers/1.0'
GAP = 0.9


def log(*a): print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)


def get(url):
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404: return 404, b''
            wait = 30 * (attempt + 1) if e.code in (429, 500, 502, 503, 504) else None
            if wait is None: return e.code, b''
            log('http', e.code, 'waiting', wait, 's'); time.sleep(wait)
        except Exception as e:  # network hiccup
            log('error', type(e).__name__, e); time.sleep(20 * (attempt + 1))
    return 0, b''


def have(n): return (RAW / f'{n}.html.gz').exists() or (RAW / f'{n}.missing').exists()


def fetch(nums):
    RAW.mkdir(parents=True, exist_ok=True)
    todo = [n for n in nums if not have(n)]
    log(len(nums), 'companies,', len(todo), 'to fetch')
    for i, num in enumerate(todo):
        if have(num): continue          # another stream got it first
        code, body = get(URL.format(num=num, page=''))
        if code == 404: (RAW / f'{num}.missing').write_text('404'); continue
        if code != 200: log('gave up on', num, code); continue
        pages, p = [body], 1
        # a full page with no resigned officer may continue on the next page (current officers come first)
        while body.count(b'id="officer-name-') >= 35 and b'ceased-tag' not in body and b'?page=%d"' % (p + 1) in body and p < 10:
            p += 1; time.sleep(GAP); c, body = get(URL.format(num=num, page=f'?page={p}'))
            if c != 200: break
            pages.append(body)
        (RAW / f'{num}.html.gz').write_bytes(gzip.compress(b'\n<!--PAGE-->\n'.join(pages)))
        if i % 200 == 0: log(i, 'of', len(todo), num)
        time.sleep(GAP)


def text(s): return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', s)).split())


def field(block, key, k):
    m = re.search(r'id="officer-%s-%d"[^>]*>(.*?)</(?:dd|span)>' % (key, k), block, re.S)
    return text(m.group(1)) if m else ''


def person(raw):
    """'ANDERSON, Nicholas John' -> 'NICHOLAS JOHN ANDERSON'; a company officer keeps its name."""
    if ',' in raw and not re.search(r'\b(LIMITED|LTD|PLC|LLP|SERVICES|SECRETAR)', raw.upper()):
        last, first = raw.split(',', 1)
        raw = first.split(',')[0].strip() + ' ' + last.strip()     # 'GRIFFITHS, Jane Veronica, Dr': the title after a second comma goes
    return ' '.join(raw.upper().split())


def parse(nums):
    out, n_off = {}, 0
    for num in nums:
        f = RAW / f'{num}.html.gz'
        if not f.exists(): continue
        doc = gzip.decompress(f.read_bytes()).decode('utf-8', 'replace')
        rows, seen = [], set()
        for block in re.split(r'<div class="appointment-\d+">', doc)[1:]:
            k = re.search(r'id="officer-name-(\d+)"', block)
            if not k: continue
            k = int(k.group(1))
            if field(block, 'status-tag', k).lower() not in ('', 'active') or 'id="officer-resigned-on-%d"' % k in block: continue
            m = re.search(r'id="officer-name-%d">\s*<a[^>]*>(.*?)</a>' % k, block, re.S)
            if not m: continue
            row = [person(text(m.group(1))), field(block, 'role', k), field(block, 'appointed-on', k), field(block, 'occupation', k)]
            if row[0] and tuple(row[:2]) not in seen: seen.add(tuple(row[:2])); rows.append(row)
        if rows: out[num] = rows; n_off += len(rows)
    (WORK / 'uk_officers.json').write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    log('parsed', len(out), 'companies with current officers,', n_off, 'officers ->', WORK / 'uk_officers.json')


if __name__ == '__main__':
    recs = [json.loads(l) for l in open(WORK / 'uk_companies.jsonl', encoding='utf-8')]
    nums = [r['id'] for r in sorted(recs, key=lambda r: -((r.get('total') or 0) + (r.get('awarded') or 0)))]   # biggest MOD suppliers first
    if '--parse' not in sys.argv:
        shard = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--shard=')), '0/1')   # --shard=0/2 and --shard=1/2 run as two streams
        k, m = map(int, shard.split('/'))
        fetch(nums[k::m])
    parse(nums)
