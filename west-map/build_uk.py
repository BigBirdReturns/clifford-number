#!/usr/bin/env python3
"""UK side of the Western defence-industrial map.

Who is on it:
  A  suppliers the Ministry of Defence paid (its monthly "spending over £25,000" files, January 2021 onward)
  B  suppliers named on MOD contract award notices (Contracts Finder, 2021 onward)
  C  live companies whose registered trade is defence manufacture or defence activity (Companies House trade codes)
  D  British firms that sell to the Pentagon (from the US side; folded in here under their UK company number)

For each: UK company number, registered address, what the MOD paid it and at which supplier sites, its award notices,
a category, the company at the top of its ownership chain, and the people who control it.

Reads raw/ and work/, writes work/uk_companies.jsonl, work/drop_ids.json and work/uk_build.json.
"""
import collections, html, io, json, math, multiprocessing, pathlib, re, sys, unicodedata, zipfile
import duckdb
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from categories import cat_of_cpv, SIC as TRADE

RAW = pathlib.Path('raw'); WORK = pathlib.Path('work')
NOTICES = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else RAW / 'contracts-finder-mod' / 'notices.jsonl'
SPEND = WORK / 'uk_mod_spend.tsv'
MOD = re.compile(r"ministry of defence|\bmod\b|defence equipment|de&s|defence infrastructure|defence science and technology|\bdstl\b|submarine delivery|"
                 r"atomic weapons|\bawe\b|defence digital|royal navy|navy command|royal air force|air command|british army|army headquarters|"
                 r"strategic command|hydrographic|defence electronics and components|defence support|defence medical|defence business services|\bdio\b", re.I)
# registered trades that are defence manufacture or defence activity -> category
SIC = {'25400': 'gun', '30400': 'veh', '30300': 'air', '30110': 'shp', '20510': 'amm', '84220': 'svc'}
SIC_LABEL = {'25400': 'Manufacture of weapons and ammunition', '30400': 'Manufacture of military fighting vehicles',
             '30300': 'Manufacture of air and spacecraft', '30110': 'Building of ships', '20510': 'Manufacture of explosives', '84220': 'Defence activities'}
UKREG = re.compile(r'england|wales|scotland|kingdom|britain|northern ireland|companies house|^\s*(uk|gb|u\.k\.)\s*$|^\s*$', re.I)
UKNUM = re.compile(r'\b([A-Z]{2}\d{6}|\d{5,8})\b')
POSTCODE = re.compile(r'^[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$')
HONORIFIC = re.compile(r'^(MR|MRS|MS|MISS|DR|SIR|DAME|LORD|LADY|PROFESSOR|PROF|THE HON|HON|REV|CAPTAIN|MAJOR|COLONEL)\.?\s+', re.I)
# two subject codes say only "defence equipment" / "repair of defence equipment"; the notice title usually says what it is
HINT = [(re.compile(p, re.I), c) for p, c in (
    (r'missile|guided weapon', 'msl'), (r'uncrewed|unmanned|drone|\buas\b|\brpas\b', 'uas'), (r'torpedo|munition|ammunition|explosive|pyrotechnic', 'amm'),
    (r'satellite|\bspace\b', 'spc'), (r'nuclear|reactor', 'nuc'), (r'sonar|radar|electronic warfare|communication|\bradios?\b|antenna', 'elc'), (r'sensor|optronic|\bsights?\b|periscope', 'sen'),
    (r'\bengines?\b|propulsion|gas turbine', 'eng'), (r'helicopter|aircraft|aviation|airframe|\bair\b', 'air'), (r'submarine|frigate|destroyer|warship|\bships?\b|vessel|naval|maritime|\bmarine\b', 'shp'),
    (r'vehicle|armour|\btanks?\b', 'veh'), (r'\bguns?\b|cannon|small arms|rifle|mortar|artillery|weapon', 'gun'), (r'simulat|training', 'trn'), (r'software|cyber|digital', 'cmp'))]
def hint(title): return next((c for rx, c in HINT if rx.search(title)), None)
# the accounting label on a payment -> category, where the label says what was bought; equipment labels say nothing about the kind
PAY_PLAIN = re.compile(r'military equipment|assets under construction|sume|defence equip|p\+m general|accrual|inventory|raw materials|materiel', re.I)
PAY_HINT = [(re.compile(p, re.I), c) for p, c in (
    (r'fuel|heating oil|utilit|electric', 'fue'), (r'estate|facilit|rental payments - buildings|property|construction|accommodation', 'con'),
    (r'telecom|(?-i:\bIT\b)|software|comput', 'cmp'), (r'research|development', 'rnd'), (r'education|training', 'trn'), (r'medical|health|dental', 'med'),
    (r'food|clothing|catering', 'sup'), (r'transport|travel|freight|movement|shipping', 'bas'), (r'spares', 'mch'),
    (r'prof services|professional|consultan|legal|design services|general services and support|manpower|contractor', 'svc'))]
def pay_cat(label, area, trade):
    """One payment's category: what its label says; under an equipment label, the payee's own specific trade, then the part of the MOD that paid."""
    if re.search(r'nuclear', label, re.I): return 'nuc'
    if not PAY_PLAIN.search(label):
        k = next((c for rx, c in PAY_HINT if rx.search(label)), None)
        if k: return k
    return trade or ('nuc' if re.search(r'nuclear', area, re.I) else 'con' if re.search(r'infrastructure', area, re.I) else None)
SHARE = [('75-to-100', 'more than 75%'), ('50-to-75', '50–75%'), ('25-to-50', '25–50%')]


def norm(name):
    """The same name key prep_uk.py gives every company on the register."""
    s = ''.join(ch for ch in unicodedata.normalize('NFKD', name or '') if not unicodedata.combining(ch)).upper().replace('&', ' AND ')
    s = re.sub(r'[^A-Z0-9 ]', ' ', s)
    for a, b in (('LIMITED', 'LTD'), ('COMPANY', 'CO'), ('CORPORATION', 'CORP'), ('INCORPORATED', 'INC')): s = re.sub(rf'\b{a}\b', b, s)
    s = re.sub(r'^\s*THE\s+', '', s)
    return re.sub(r'\bPUBLIC LTD CO\b', 'PLC', re.sub(r'\s+', ' ', s).strip())
# a supplier's name without its British legal form. A foreign form (INC, GMBH, AB...) stays on, so the American parent is never taken for its British subsidiary
def loose(nn): return re.sub(r'\s+UK$', '', re.sub(r'\s+(UK\s+)?(LTD|PLC|LLP|LP|CO LTD)$', '', nn)).strip()
TA = re.compile(r'\s+(?:t/a|trading as)\s+', re.I)
def keys_of(name):
    """name keys to try, in order: the whole name, each side of a 'trading as', and each of those with UK written the other way (UK / U K)"""
    parts = TA.split(name)
    ks = [k for k in [norm(name)] + ([norm(p) for p in parts] if len(parts) > 1 else []) if len(k) > 2]
    for k in list(ks):
        for alt in (re.sub(r'\bU K\b', 'UK', k), re.sub(r'\bUK\b', 'U K', k)):
            if alt not in ks: ks.append(alt)
    return ks

con = duckdb.connect(config={'threads': 12})
con.execute(f"attach '{WORK / 'uk_register.duckdb'}' as reg (read_only)")
HAS_PREV = bool(con.execute("select count(*) from information_schema.tables where table_catalog='reg' and table_name='prev'").fetchone()[0])
HAS_PREV_NL = bool(con.execute("select count(*) from information_schema.columns where table_catalog='reg' and table_name='prev' and column_name='nl'").fetchone()[0])

def match(names):
    """supplier names -> {name: company number}. In order: the exact current name (a live company before a closed one);
    an earlier name of exactly one company; the name without its legal form when exactly one live company fits;
    the same against earlier names (a plc that became a limited company and was then renamed)."""
    cand = {n: keys_of(n) for n in names}
    con.execute('create or replace temp table s(k varchar, kl varchar)')
    pairs = sorted({(k, loose(k)) for ks in cand.values() for k in ks})
    for i in range(0, len(pairs), 2000):
        con.execute('insert into s values ' + ','.join(['(?,?)'] * len(pairs[i:i + 2000])), [x for p in pairs[i:i + 2000] for x in p])
    exact = {}
    for k, num in con.execute("select s.k, co.num from s join reg.co co on co.nn = s.k order by (co.status='Active') desc, co.num").fetchall():
        exact.setdefault(k, num)
    earlier = collections.defaultdict(lambda: (set(), set()))
    if HAS_PREV:
        for k, num, status in con.execute("select distinct s.k, p.num, co.status from s join reg.prev p on p.nn = s.k join reg.co co on co.num = p.num").fetchall():
            earlier[k][0 if status == 'Active' else 1].add(num)
    loosely = collections.defaultdict(set)
    for kl, num in con.execute("select s.kl, co.num from s join reg.co co on co.nl = s.kl where co.status='Active' and length(s.kl) >= 4").fetchall():
        loosely[kl].add(num)
    was = collections.defaultdict(set)
    if HAS_PREV_NL:
        for kl, num in con.execute("select distinct s.kl, p.num from s join reg.prev p on p.nl = s.kl where length(s.kl) >= 6 and s.kl <> s.k").fetchall():
            was[kl].add(num)
    def find(ks):
        for k in ks:
            if k in exact: return exact[k]
        for k in ks:
            live, closed = earlier.get(k, ((), ()))
            if len(live) == 1: return next(iter(live))
            if not live and len(closed) == 1: return next(iter(closed))
        for k in ks:
            if len(loosely.get(loose(k), ())) == 1: return next(iter(loosely[loose(k)]))
        for k in ks:
            if len(was.get(loose(k), ())) == 1: return next(iter(was[loose(k)]))
    out = {}
    for n, ks in cand.items():
        num = find(ks)
        if num: out[n] = num
    return out

# ---------- A: what the MOD paid (date, expense type, expense area, supplier, site postcode, transaction, description, pounds, file)
pay = []; card = 0.0
if SPEND.exists():
    for line in open(SPEND, encoding='utf-8'):
        p = line.rstrip('\n').split('\t')
        if len(p) < 9: continue
        if re.search(r'procurement card', p[1], re.I): card += float(p[7]); continue      # settlement of card bills with the bank, not a purchase from it
        pay.append((p[3], float(p[7]), p[0][:4] if '2021' <= p[0][:4] <= '2026' else '', p[1], re.sub(r'\s+', ' ', p[4]).strip(), p[2]))
pay_by_name = collections.defaultdict(list)
for r in pay: pay_by_name[r[0]].append(r)
m_p = match(pay_by_name.keys())

# ---------- B: MOD award notices
notices = [json.loads(l) for l in open(NOTICES, encoding='utf-8')] if NOTICES.exists() else []
for n in notices:
    for f in ('awardedSupplier', 'organisationName', 'title', 'cpvDescription'): n[f] = html.unescape(n.get(f) or '').strip()
mod = [n for n in notices if MOD.search(n['organisationName']) and not re.search(r'museum', n['organisationName'], re.I) and n['awardedSupplier']
       and (n.get('publishedDate') or '9') >= '2021']
# the figure typed on a notice is sometimes 100 or 1,000 times the contract (pence, or a slipped decimal): the notice's own estimate shows it
repaired = []
for n in mod:
    v = float(n.get('awardedValue') or 0); est = max(float(n.get('valueLow') or 0), float(n.get('valueHigh') or 0))
    if est >= 1000 and any(abs(v / est / k - 1) < 0.02 for k in (100, 1000)): repaired.append([n['awardedSupplier'][:60], n['title'][:80], v, est]); v = est
    n['_v'] = v; n['_est'] = est
# the same award published twice (same supplier, title and contract dates): keep the one whose figure sits closest to its estimate, else the latest
best = {}
for n in mod:
    k = (n['awardedSupplier'].lower(), n['title'].lower(), (n.get('start') or '')[:10], (n.get('end') or '')[:10])
    score = (-abs(math.log((n['_v'] + 1) / (n['_est'] + 1))) if n['_est'] > 0 else -99, n.get('publishedDate') or '')
    if k not in best or score > best[k][0]: best[k] = (score, n)
duplicates = len(mod) - len(best); mod = [b[1] for b in best.values()]
whole = match({n['awardedSupplier'] for n in mod})        # a notice usually names one supplier; some list several, comma-separated
parts_of = {}
for n in mod:
    s = n['awardedSupplier']
    if s in whole or ',' not in s: parts_of[s] = [s]
    else: parts_of[s] = [p.strip() for p in s.split(',') if len(p.strip()) > 3 and not re.fullmatch(r'(ltd|limited|plc|llp|inc|uk|the)\.?', p.strip(), re.I)] or [s]
rows = []  # (supplier name, share of value, date, cpv, cpv description, notice id, title, suppliers on the notice)
for n in mod:
    sup = parts_of[n['awardedSupplier']]
    cpv = re.split(r'[\s,;]+', (n.get('cpvCodes') or '').strip())[0]
    for s in sup: rows.append((s, n['_v'] / len(sup), (n.get('awardedDate') or n.get('publishedDate') or '')[:10], cpv, n['cpvDescription'], n['id'], n['title'], len(sup)))
by_name = collections.defaultdict(list)
for r in rows: by_name[r[0]].append(r)
m_a = match(by_name.keys())

# ---------- D: British firms on the US side
us_gb = [r for r in (json.loads(l) for l in open(WORK / 'us_companies.jsonl', encoding='utf-8')) if r.get('reg_country') == 'GBR']
m_c = match([r['name'] for r in us_gb])

# ---------- C: registered defence trades
b_sic = {}
for num, *sics in con.execute("select num, sic1, sic2, sic3, sic4 from reg.co where status='Active' and (" + ' or '.join(
        f"sic{i} like '{c}%'" for i in range(1, 5) for c in SIC) + ")").fetchall():
    for s in sics:
        if s and s[:5] in SIC: b_sic.setdefault(num, s[:5])

targets = set(m_p.values()) | set(m_a.values()) | set(m_c.values()) | set(b_sic)

# ---------- ownership: climb the chain of controlling companies to the top
ctrl = collections.defaultdict(list)
for line in open(WORK / 'uk_psc_corporate.tsv', encoding='utf-8'):
    p = line.rstrip('\n').split('\t')
    if len(p) < 6 or not p[0] or not p[1]: continue
    m = UKNUM.search(re.sub(r'[^A-Z0-9]', ' ', p[2].upper())) if p[2] and UKREG.search(p[3] or '') else None
    num = (m.group(1).zfill(8) if m else '')
    rank = next((i for i, (key, _) in enumerate(SHARE) if key in p[5]), 3)
    ctrl[p[0]].append((p[4] != 'corporate', rank, p[1], num))
def top(num):
    """(name at the top, its UK company number or '', steps climbed)"""
    seen, name, cur, hops = {num}, None, num, 0
    while cur in ctrl and hops < 12:
        _, _, name, nxt = min(ctrl[cur]); hops += 1
        if not nxt or nxt in seen: cur = ''; break
        seen.add(nxt); cur = nxt
    return (name, cur, hops) if name else None
tops = {t: top(t) for t in targets}
top_nums = {v[1] for v in tops.values() if v and v[1]}

con.execute('create or replace temp table t(num varchar)')
allnums = sorted(targets | top_nums)
for i in range(0, len(allnums), 5000): con.execute('insert into t values ' + ','.join(['(?)'] * len(allnums[i:i + 5000])), allnums[i:i + 5000])
reg = {r[1]: r for r in con.execute("select co.name, co.num, a1, a2, town, county, pc, status, inc, sic1, sic2, sic3, sic4 from reg.co co join t using(num)").fetchall()}
con.close()

# ---------- people who control the companies on the map (second pass over the ownership snapshot)
def people_in(path):
    out = []
    z = zipfile.ZipFile(path)
    with z.open(z.infolist()[0]) as f:
        for line in io.TextIOWrapper(f, encoding='utf-8', errors='replace'):
            if line[19:27] not in TARGETS or 'individual-person' not in line: continue
            d = json.loads(line); x = d.get('data', {})
            if x.get('ceased_on') or x.get('ceased') or not x.get('name'): continue
            nat = ' '.join(x.get('natures_of_control') or [])
            share = next((label for key, label in SHARE if key in nat), '')
            role = ('owns ' + share) if share and 'ownership-of-shares' in nat else ('holds ' + share + ' of votes') if share else 'has significant control'
            out.append((d['company_number'], HONORIFIC.sub('', x['name']).upper(), (x.get('notified_on') or '')[:4], role))
    return out
def init(t):
    global TARGETS; TARGETS = t

if __name__ == '__main__':
    people = collections.defaultdict(list)
    parts = sorted((RAW / 'companies-house-psc-20261206').glob('psc-snapshot-*.zip'))
    with multiprocessing.get_context('fork').Pool(11, initializer=init, initargs=(targets,)) as pool:
        for res in pool.imap_unordered(people_in, parts):
            for num, name, year, role in res: people[num].append([name, 0, year, role])

    us_by_num = collections.defaultdict(list)
    for r in us_gb:
        if r['name'] in m_c: us_by_num[m_c[r['name']]].append(r)
    notice_by_num = collections.defaultdict(list)
    for name, rs in by_name.items():
        if name in m_a: notice_by_num[m_a[name]].extend(rs)
    pay_by_num = collections.defaultdict(list)
    for name, rs in pay_by_name.items():
        if name in m_p: pay_by_num[m_p[name]].extend(rs)

    recs = []
    for num in targets:
        if num not in reg: continue
        name, _, a1, a2, town, county, pc, status, inc, sic1, *more_sic = reg[num]
        ns = notice_by_num.get(num, []); us = us_by_num.get(num, []); ps = pay_by_num.get(num, [])
        paid = sum(r[1] for r in ps); awarded = sum(r[1] for r in ns); pent = sum(r['total'] for r in us)
        sic_code = (sic1 or '')[:5]
        trades = [c for c in (SIC.get(x[:5]) or TRADE.get(x[:5]) for x in [sic1, *more_sic] if x) if c]
        trade_cat = next((c for c in trades if c not in ('svc', 'bas')), None)      # a specific trade; "defence activities" alone says nothing about the kind
        us_cat = max(us, key=lambda r: r['total'])['cat'] if us and pent > 0 else None
        # what the award notices cover
        cats = collections.Counter(); prod = collections.defaultdict(float); plabel = {}
        for _, share, date, cpv, desc, nid, title, nsup in ns:
            k = (hint(title) or trade_cat or us_cat or ('svc' if cpv.startswith('506') else 'sol')) if cpv[:5] in ('35000', '50600') else cat_of_cpv(cpv)
            cats[k] += max(share, 1); prod[cpv] += share; plabel[cpv] = desc
        # what the payments were for, by the accounting label
        ptype = collections.Counter(); pcat = collections.Counter(); years = collections.Counter(); sites = collections.Counter(); site_n = collections.Counter()
        for _, amt, year, etype, site, area in ps:
            ptype[etype] += amt
            if year: years[year] += amt
            k = pay_cat(etype, area, trade_cat)
            if k: pcat[k] += amt
            if POSTCODE.match(site): sites[site] += amt; site_n[site] += 1
        # colour: where the most money is, each pound described by the best account of it there is
        blend = collections.Counter(cats)
        for r in us:
            for k, v in r['cats']: blend[k] += max(v, 0) / 1.27
        uncovered = max(paid - awarded, 0)                    # paid, with no notice saying what for
        if uncovered and paid:
            for k, v in pcat.items(): blend[k] += v * uncovered / paid
        cat = blend.most_common(1)[0][0] if blend else (trade_cat or (trades[0] if trades else None) or (us[0]['cat'] if us else 'svc'))
        t = tops.get(num)
        parent = None
        if t:
            tname = reg[t[1]][0] if t[1] in reg else t[0]
            parent = [tname.upper(), t[1] or tname.upper()]
        elif num in top_nums: parent = [name.upper(), num]      # the company at the top of a chain heads its own group
        rec = dict(country='UK', reg_country='GBR', src='uk-mod', cur='GBP', id_label='Company no.', id=num, cage=(us[0]['cage'] if us else ''),
                   name=name.upper(), total=round(paid), payments=len(ps), fy={y: round(v) for y, v in sorted(years.items())},
                   pay_types=[[k, round(v)] for k, v in ptype.most_common(6)],
                   pay_sites=[[s, round(v), site_n[s]] for s, v in sites.most_common(12)], n_pay_sites=len(sites),
                   awarded=round(awarded), awards=len({r[5] for r in ns}), first=min((r[2] for r in ns if r[2]), default=''), last=max((r[2] for r in ns if r[2]), default=''),
                   cat=cat, cats=[[k, round(v)] for k, v in cats.most_common(6)] if awarded > 0 else [],
                   products=[[c, plabel[c], round(v)] for c, v in sorted(prod.items(), key=lambda kv: -kv[1])[:8] if v > 0],
                   notices=[[r[6][:140], round(r[1]), r[2], r[7]] for r in sorted(ns, key=lambda r: -r[1])[:8]],
                   naics=['', ''], sic=sic1 or '', status=status or '', incorporated=inc or '', chain=t[2] if t else 0,
                   programs=[], parent=parent, people=sorted(people.get(num, []), key=lambda p: p[3])[:8],
                   flags=(['maker'] if sic_code[:2].isdigit() and 10 <= int(sic_code[:2]) <= 33 else []),
                   trade=SIC_LABEL.get(b_sic.get(num, ''), ''), addr=[', '.join(x for x in (a1, a2) if x), town or '', county or '', pc or '', 'GBR'], sites=[], n_sites=0,
                   w=round(max(paid, 0) * 1.27 + max(pent, 0)))      # size follows money that moved; a notice is a promise, often a shared ceiling
        if us:
            big = max(us, key=lambda r: r['total'])
            rec['pentagon'] = [pent, big['id'], big['cage'], len(us)]
            rec['programs'] = big['programs']; rec['prog_cur'] = 'USD'
            rec['us_cats'] = big['cats']; rec['us_products'] = big['products']; rec['us_sites'] = big['sites']; rec['n_us_sites'] = big['n_sites']
        recs.append(rec)
    with open(WORK / 'uk_companies.jsonl', 'w', encoding='utf-8') as f:
        for r in recs: f.write(json.dumps(r, ensure_ascii=False, separators=(',', ':')) + '\n')
    json.dump(sorted(r['id'] for r in us_gb if r['name'] in m_c), open(WORK / 'drop_ids.json', 'w'))
    unmatched = sorted(((sum(r[1] for r in rs), n) for n, rs in by_name.items() if n not in m_a), reverse=True)
    unpaid = sorted(((sum(r[1] for r in rs), n) for n, rs in pay_by_name.items() if n not in m_p), reverse=True)
    summary = dict(paid_rows=len(pay), paid_gbp=round(sum(r[1] for r in pay)), paid_matched_gbp=round(sum(r[1] for n, rs in pay_by_name.items() if n in m_p for r in rs)),
                   card_settlements_left_out_gbp=round(card), payee_names=len(pay_by_name), payee_names_matched=len(m_p), from_payments=len(set(m_p.values())),
                   # unmatched money whose payee carries a British legal form (the rest is governments, agencies and foreign firms)
                   unmatched_british_form_gbp=round(sum(v for v, n in unpaid if re.search(r'\b(LTD|PLC|LLP|LP)$', norm(n)))),
                   unmatched_british_form_names=sum(1 for v, n in unpaid if re.search(r'\b(LTD|PLC|LLP|LP)$', norm(n))),
                   biggest_unmatched_payees=[[round(v), n] for v, n in unpaid[:60]],
                   notices_pulled=len(notices), notices_mod_with_supplier=len(mod), duplicate_notices_dropped=duplicates, values_repaired=len(repaired),
                   repaired=sorted(repaired, key=lambda r: -r[2])[:40], supplier_names=len(by_name), supplier_names_matched=len(m_a),
                   award_value_gbp=round(sum(r[1] for r in rows)), award_value_matched_gbp=round(sum(r[1] for n, rs in by_name.items() if n in m_a for r in rs)),
                   companies=len(recs), from_notices=len(set(m_a.values())), from_registered_trade=len(b_sic), from_pentagon=len(set(m_c.values())),
                   us_side_british=len(us_gb), us_side_matched=len([r for r in us_gb if r['name'] in m_c]),
                   with_parent=sum(1 for r in recs if r['parent']), with_people=sum(1 for r in recs if r['people']), people=sum(len(r['people']) for r in recs),
                   with_pay_site=sum(1 for r in recs if r['pay_sites']),
                   biggest_unmatched=[[round(v), n] for v, n in unmatched[:60]],
                   other_buyers_dropped=collections.Counter(n.get('organisationName') for n in notices if not MOD.search(n.get('organisationName') or '')).most_common(25))
    json.dump(summary, open(WORK / 'uk_build.json', 'w'), indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in summary.items() if k not in ('biggest_unmatched', 'other_buyers_dropped', 'repaired', 'biggest_unmatched_payees')}, indent=1))
    print('unmatched payees', summary['biggest_unmatched_payees'][:30])
    print('top', [(r['name'][:30], round(r['total'] / 1e6), r['cat'], (r['parent'] or [''])[0][:24]) for r in sorted(recs, key=lambda r: -r['w'])[:30]])
