#!/usr/bin/env python3
"""Read the MOD's monthly "spending over £25,000" files (CSV, .ods and .xlsx) into one table.

raw/mod-spend-over-25k/<year>/*  ->  work/uk_mod_spend.tsv
columns: date (yyyy-mm-dd), expense type, expense area, supplier, supplier site postcode, transaction number, description, amount (pounds), file

Standard library only: the spreadsheets are read straight from their XML.
"""
import csv, datetime, io, json, pathlib, re, sys, zipfile
import xml.etree.ElementTree as ET

RAW = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'raw/mod-spend-over-25k'); WORK = pathlib.Path('work')
T = '{urn:oasis:names:tc:opendocument:xmlns:table:1.0}'; O = '{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'
X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def csv_rows(path):
    raw = path.read_bytes()
    try: text = raw.decode('utf-8-sig')
    except UnicodeDecodeError: text = raw.decode('cp1252', errors='replace')
    yield from csv.reader(io.StringIO(text))


def ods_rows(path):
    root = ET.parse(zipfile.ZipFile(path).open('content.xml')).getroot()
    for sheet in root.iter(T + 'table'):
        for row in sheet.iter(T + 'table-row'):
            cells = []
            for cell in row:
                if cell.tag not in (T + 'table-cell', T + 'covered-table-cell'): continue
                kind = cell.get(O + 'value-type')
                if kind in ('float', 'currency', 'percentage'): v = cell.get(O + 'value') or ''
                elif kind == 'date': v = (cell.get(O + 'date-value') or '')[:10]
                else: v = ' '.join(''.join(p.itertext()) for p in cell)
                cells.extend([v] * min(int(cell.get(T + 'number-columns-repeated', 1)), 40))
            if any(c.strip() for c in cells): yield cells


def xlsx_rows(path):
    z = zipfile.ZipFile(path)
    shared = [''.join(t.text or '' for t in si.iter(X + 't')) for si in ET.parse(z.open('xl/sharedStrings.xml')).getroot()] if 'xl/sharedStrings.xml' in z.namelist() else []
    for name in sorted(n for n in z.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)):
        for row in ET.parse(z.open(name)).getroot().iter(X + 'row'):
            cells = []
            for c in row.iter(X + 'c'):
                col = 0
                for ch in re.match(r'[A-Z]+', c.get('r', 'A')).group(0): col = col * 26 + ord(ch) - 64
                v = c.find(X + 'v'); val = v.text if v is not None and v.text is not None else ''
                if c.get('t') == 's' and val: val = shared[int(val)]
                elif c.get('t') == 'inlineStr': val = ''.join(t.text or '' for t in c.iter(X + 't'))
                while len(cells) < col - 1: cells.append('')
                cells.append(val)
            if any(str(c).strip() for c in cells): yield cells


def money(s):
    s = re.sub(r'[^0-9.()\-]', '', str(s))
    if not s or s in ('-', '.'): return None
    neg = s.startswith('(') or s.startswith('-')
    try: v = float(s.strip('()-'))
    except ValueError: return None
    return -v if neg else v


def date(s):
    s = str(s).strip()
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m: return s[:10]
    m = re.match(r'(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})', s)
    if m:
        y = int(m.group(3)); y += 2000 if y < 100 else 0
        return f'{y:04d}-{int(m.group(2)):02d}-{int(m.group(1)):02d}'
    if re.fullmatch(r'\d{5}(\.\d+)?', s): return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(s)))).isoformat()
    return ''


WANT = {'date': r'date', 'etype': r'expense\s*type', 'area': r'expense\s*area', 'supplier': r'supplier(\s*name)?$', 'pc': r'post\s*code',
        'txn': r'transaction', 'desc': r'description', 'amount': r'total|amount'}
files = json.load(open(RAW / 'files.json'))['files']
out = open(WORK / 'uk_mod_spend.tsv', 'w', encoding='utf-8'); report = []; seen = {}; dup = 0
for f in files:
    path = RAW / f['file']; ext = path.suffix.lower()
    rows = csv_rows(path) if ext == '.csv' else ods_rows(path) if ext == '.ods' else xlsx_rows(path)
    cols = None; n = 0; total = 0.0; bad = 0
    for r in rows:
        r = [str(c).strip() for c in r]
        if cols is None:
            low = [c.lower() for c in r]
            if any(re.search(WANT['supplier'], c) for c in low) and any(re.search(WANT['amount'], c) for c in low):
                cols = {k: next((i for i, c in enumerate(low) if re.search(p, c)), None) for k, p in WANT.items()}
            continue
        g = lambda k: r[cols[k]] if cols[k] is not None and cols[k] < len(r) else ''
        amt = money(g('amount')); name = re.sub(r'\s+', ' ', g('supplier'))
        if amt is None or not name: bad += bool(name or g('amount')); continue
        d = date(g('date'))
        key = (d, name, g('txn'), amt, g('desc'))
        if key in seen and seen[key] != f['file']: dup += 1; continue      # the same payment in two monthly files
        seen[key] = f['file']
        out.write('\t'.join(x.replace('\t', ' ').replace('\n', ' ') for x in (d, g('etype'), g('area'), name, g('pc').upper(), g('txn'), g('desc'), f'{amt:.2f}', f['file'])) + '\n')
        n += 1; total += amt
    report.append([f['title'], n, round(total), bad, cols is not None])
    print(f['year'], f['title'][-18:], 'rows', n, 'sum', round(total / 1e6), 'm', 'unread', bad, '' if cols else 'NO HEADER FOUND', flush=True)
out.close()
json.dump({'files': report, 'rows': sum(r[1] for r in report), 'pounds': sum(r[2] for r in report), 'same_payment_in_two_files': dup}, open(WORK / 'uk_mod_spend.json', 'w'), indent=1, ensure_ascii=False)
print('DONE rows', sum(r[1] for r in report), 'pounds', sum(r[2] for r in report), 'repeats dropped', dup, 'files without header', sum(1 for r in report if not r[4]))
