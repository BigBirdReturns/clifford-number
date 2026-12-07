#!/usr/bin/env python3
"""Turn the two Companies House bulk products into small working tables.

  register  -> work/uk_register.duckdb  table co (every company: number, name, address, status, SIC, name keys)
  previous  -> table prev in the same file (earlier names of each company, so a renamed supplier is still found)
  owners    -> work/uk_psc_corporate.tsv (company number -> the companies and legal bodies that control it)

Run:  python prep_uk.py register|previous|owners   (python needs duckdb for 'register')
"""
import io, json, multiprocessing, pathlib, sys, zipfile

RAW = pathlib.Path('raw'); WORK = pathlib.Path('work'); WORK.mkdir(exist_ok=True)
BASIC = RAW / 'companies-house-basic-20261206'; PSC = RAW / 'companies-house-psc-20261206'

# name key: how a supplier name on a notice is matched to the register
NORM = r"""trim(regexp_replace(regexp_replace(regexp_replace(regexp_replace(regexp_replace(regexp_replace(regexp_replace(
  regexp_replace(regexp_replace(upper(strip_accents(name)), '&', ' AND ', 'g'), '[^A-Z0-9 ]', ' ', 'g'),
  '\bLIMITED\b', 'LTD', 'g'), '\bCOMPANY\b', 'CO', 'g'), '\bCORPORATION\b', 'CORP', 'g'), '\bINCORPORATED\b', 'INC', 'g'), '^\s*THE\s+', ''), '\s+', ' ', 'g'),
  '\bPUBLIC LTD CO\b', 'PLC', 'g'))"""
LOOSE = r"""trim(regexp_replace(nn, '\s+(UK\s+)?(LTD|PLC|LLP|LP|INC|CO LTD)$', ''))"""


def unpacked():
    """The register CSV, unpacked beside its zip when it is not there (2.8 GB; safe to delete after the tables are built)."""
    z = zipfile.ZipFile(next(BASIC.glob('*.zip'))); out = BASIC / 'extracted'; out.mkdir(exist_ok=True)
    member = z.infolist()[0]; csv = out / pathlib.PurePosixPath(member.filename).name
    if not csv.exists():
        with z.open(member) as src, open(csv, 'wb') as dst:
            while chunk := src.read(1 << 24): dst.write(chunk)
    return csv


def register():
    import duckdb
    csv = unpacked()
    db = WORK / 'uk_register.duckdb'
    if db.exists(): db.unlink()
    con = duckdb.connect(str(db), config={'threads': 12, 'memory_limit': '16GB'})
    cols = {f'c{i}': 'VARCHAR' for i in range(55)}
    con.execute(f"""create table co as select c0 name, c1 num, c4 a1, c5 a2, c6 town, c7 county, c8 ctry, c9 pc, c10 kind, c11 status, c12 origin, c14 inc,
        c26 sic1, c27 sic2, c28 sic3, c29 sic4 from read_csv('{csv}', header=false, skip=1, columns={cols!r}, quote='"', escape='"', ignore_errors=true, null_padding=true, strict_mode=false, parallel=false)""")
    con.execute(f"alter table co add column nn varchar"); con.execute(f"update co set nn = {NORM}")
    con.execute(f"alter table co add column nl varchar"); con.execute(f"update co set nl = {LOOSE}")
    print('companies', con.execute('select count(*), count(*) filter (where status=\'Active\') from co').fetchone())
    print(con.execute("select name, num, nn, nl, pc, sic1 from co where nn like 'BAE SYSTEMS SURFACE%' limit 3").fetchall())


def previous():
    import duckdb
    csv = unpacked()
    con = duckdb.connect(str(WORK / 'uk_register.duckdb'), config={'threads': 12, 'memory_limit': '16GB'})
    cols = {f'c{i}': 'VARCHAR' for i in range(55)}
    old = ','.join(f'c{i}' for i in range(34, 53, 2))      # PreviousName_1..10.CompanyName
    con.execute(f"""create or replace table prev as select num, nn, {LOOSE} nl from (select num, {NORM} nn from (select c1 num, unnest([{old}]) name
        from read_csv('{csv}', header=false, skip=1, columns={cols!r}, quote='"', escape='"', ignore_errors=true, null_padding=true, strict_mode=false, parallel=false))
        where name is not null and trim(name) <> '')""")
    print('previous names', con.execute('select count(*), count(distinct num) from prev').fetchone())
    print(con.execute("select p.nn, co.name from prev p join co using(num) where p.nn like 'SODEXO MOTIVATION%' limit 3").fetchall())


def rekey():
    """Recompute the name keys in place after a change to NORM (no need for the CSV)."""
    import duckdb
    con = duckdb.connect(str(WORK / 'uk_register.duckdb'), config={'threads': 12, 'memory_limit': '16GB'})
    con.execute(f"update co set nn = {NORM}"); con.execute(f"update co set nl = {LOOSE}")
    con.execute(r"update prev set nn = trim(regexp_replace(nn, '\bPUBLIC LTD CO\b', 'PLC', 'g'))")
    con.execute("alter table prev add column if not exists nl varchar"); con.execute(f"update prev set nl = {LOOSE}")
    print(con.execute("select name, nn, nl from co where name like 'ATKINSR%ALIS UK LIMITED' or name like 'BRITISH TELECOMMUNICATIONS L%'").fetchall())


def one_part(path):
    """Controlling companies and legal bodies in one snapshot part (people are read later, only for the companies on the map)."""
    rows = []
    z = zipfile.ZipFile(path)
    with z.open(z.infolist()[0]) as f:
        for line in io.TextIOWrapper(f, encoding='utf-8', errors='replace'):
            if 'corporate-entity-person' not in line and 'legal-person-person' not in line: continue
            d = json.loads(line); x = d.get('data', {})
            if x.get('ceased_on') or x.get('ceased'): continue
            idn = x.get('identification') or {}
            rows.append('\t'.join(s.replace('\t', ' ').replace('\n', ' ') for s in (
                d.get('company_number', ''), x.get('name', ''), idn.get('registration_number', '') or '',
                idn.get('country_registered', '') or (x.get('address') or {}).get('country', '') or '', x.get('kind', '')[:9],
                ';'.join(x.get('natures_of_control') or []), x.get('notified_on', '') or '')))
    return rows


def owners():
    parts = sorted(PSC.glob('psc-snapshot-*.zip')); n = 0
    with multiprocessing.Pool(11) as pool, open(WORK / 'uk_psc_corporate.tsv', 'w', encoding='utf-8') as out:
        for rows in pool.imap_unordered(one_part, parts):
            n += len(rows); out.write('\n'.join(rows) + '\n')
    print('parts', len(parts), 'controlling bodies', n)


if __name__ == '__main__':
    {'register': register, 'previous': previous, 'rekey': rekey, 'owners': owners}[sys.argv[1]]()
