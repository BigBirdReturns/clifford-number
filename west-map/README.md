# West map

A Varta-style map of the Western defence industry: one dot per company, coloured by what the
buyer bought from it, with parent group, named weapon programs, work sites, people and export.

US side built 2026-12-06 from data Clifford's US industrial map already holds (read, never written).
UK side built 2026-12-07 from the Companies House registers, the MOD's published payments over £25,000
(January 2021 – March 2026) and MOD contract award notices. A UK company's headline figure is what the MOD paid it.

## Rebuild

```
O=<worktree that holds data/research/us-industrial-map>     # us-institutional-investigator-20261206 today
PY=$O/data/research/us-industrial-map/runtime/bin/python   # any python with duckdb
$PY build_us.py --map-data $O/data/research/us-industrial-map \
   --geocoding $O/data/research/us-industrial-geocoding/all-procurement --out work
$PY -I build_uk.py              # needs the UK inputs below
python3 -I fetch_postcodes.py   # UK postcodes -> coordinates (postcodes.io), only new ones
python3 -I pull_uk_officers.py  # current directors and officers from Companies House, only companies not yet read (~1 h as two --shard streams)
$PY -I pull_subawards.py        # Pentagon subcontract reports for the chokepoint weapons (USAspending, cached in raw/subawards/)
$PY -I build_chain.py           # chain_spec.json + contracts + subcontracts -> work/chain.js (Chokepoints view)
$PY -I assemble.py              # work/*_companies.jsonl -> dist/
```

`check_chain.py [weapon ids]` prints each weapon's steps, plants and the evidence found for each.

`dist/` is a static site: open `dist/index.html` through any web server.

## Publish

The map is served by Clifford Number's own site at `https://bigbirdreturns.github.io/clifford-number/west-map/`.
`dist/` is committed so the site's builder can copy it; every file is on `data/project/publication-allowlist.json`
as `west-map/<file>` read from `west-map/dist/<file>`. After a rebuild, from the checkout root:

```
python3 -I west-map/add_to_clifford_allowlist.py .   # replaces the West map's allowlist paths, keeps one policy-change entry
npm run release:check                                # the project's own gate; the deploy workflow runs it again on main
```

then a pull request into `main`; merging it deploys the site.

## UK inputs (under `raw/`, not in git)

```
bash pull_companies_house.sh              # register (BasicCompanyDataAsOneFile, ~470 MB) and ownership snapshot (33 parts, ~2.6 GB)
python3 pull_mod_awards.py                # MOD award notices from Contracts Finder, one request at a time
python3 pull_mod_spend.py                 # MOD "spending over £25,000" monthly files from GOV.UK (63 files, 21 MB)
python3 -I prep_spend.py                  # -> work/uk_mod_spend.tsv (one row per payment; CSV, XLSX and ODS read alike)
$PY -I prep_uk.py register                # -> work/uk_register.duckdb (5.7M companies, name keys)
$PY -I prep_uk.py previous                # -> earlier company names, so renamed suppliers are still matched
$PY -I prep_uk.py owners                  # -> work/uk_psc_corporate.tsv (companies that control companies)
$PY -I prep_uk.py rekey                   # only after changing the name key in prep_uk.py: recompute keys in place
```

`fetch_postcodes.py --retry-unknown` asks once more for postcodes held as unknown (retired postcodes are
looked up one at a time).

## What each file does

- `categories.py` — product/service code -> category (US PSC, UK CPV).
- `build_us.py` — one record per DoD contract recipient (UEI), FY2024–FY2026.
- `prep_uk.py`, `pull_mod_awards.py` — load the UK register and ownership files; pull MOD award notices.
- `pull_mod_spend.py`, `prep_spend.py` — pull the MOD payment files and read them into one table.
- `build_uk.py` — one record per UK company number: companies the MOD paid, MOD award suppliers, companies whose
  registered trade is defence, and British firms that sell to the Pentagon (moved here from the US file via
  `work/drop_ids.json`). Payee and supplier names are matched to company numbers by current name, earlier name,
  then name without its British legal form; a foreign form (INC, GMBH, AB) is never matched to a British namesake.
  Writes `work/uk_build.json` with match counts and the largest names it could not match.
- `pull_uk_officers.py` — reads each UK company's public officers page on Companies House (pages kept in
  `raw/officers/`) and writes `work/uk_officers.json`: the directors, secretaries and LLP members in office, with
  the date each was appointed. Resigned officers are left out.
- `assemble.py` — merges every `work/*_companies.jsonl`, builds groups and weapon programs, writes the site.
  A UK company the MOD pays is placed at the supplier site it is paid most, not at its registered office.
- `chain_spec.json` — the Chokepoints chains: for the missiles and rounds the US and UK fire most, every step from
  chemical to finished round, the plants named for each step, and the evidence for each link (a public source, a
  Pentagon contract query, or a subcontract query). Edit this file to add a weapon, a plant or a source.
- `pull_subawards.py` — asks USAspending for first-tier subcontracts under the largest Pentagon contracts for each
  weapon, plus energetics suppliers and keywords (perchlorate, HTPB, nitrocellulose…). About 220 requests, one at a time.
- `build_chain.py` — runs the spec's contract queries against the DoD actions, matches the subcontract queries,
  places each plant (Nominatim, cached in `raw/chain_geocode.json`), marks steps with one producing plant, and ranks
  plants by how many weapons they would halt. Logs any evidence query that found nothing.
- `index.html` — the page. Canvas dots and clusters over Leaflet; no build step.

## Adding a country

Write `work/<xx>_companies.jsonl` with the same fields as `us_companies.jsonl`
(`country, cur, id_label, id, name, total, cat, cats, products, programs, parent, people, addr, lat, lon, precision, sites, flags, reg_country, src`)
and run `assemble.py`.

## Not done

Find a Tender notices; UK directors and job titles; subcontractors beyond the chokepoint weapons; MOD payments before 2021.
Chokepoints: the MOD does not publish UK munitions supply chains, so UK chemical steps show no plant; primer and
warhead-fill makers the Army calls single-source are not named in public; subcontract reports go one tier down only.
The MOD payment lists are a floor: MBDA UK shows £142m and BAE Systems Marine £61m in five years, and AWE
almost nothing for 2022–2024. About £7bn of the £54.7bn published went to payees that are not British companies
(the US government £2.6bn, OCCAR £1.2bn, foreign firms, public bodies) and is not on the map.
