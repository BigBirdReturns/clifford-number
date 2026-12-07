"""Put the West map's built site (west-map/dist) on Clifford Number's publication allowlist.

Served at west-map/<file>, read from west-map/dist/<file>, recorded as a policy change in the
project's own form. Rerun after rebuilding the map: it replaces the West map's paths and keeps one change entry.
Usage: python3 -I add_to_clifford_allowlist.py <clifford checkout>
"""
import json, os, sys

root = sys.argv[1]
pp = os.path.join(root, 'data', 'project', 'publication-allowlist.json')
raw = open(pp, encoding='utf-8').read()
p = json.loads(raw)
dist = os.path.join(root, 'west-map', 'dist')
add, over, size = [], {}, 0
for dp, _, fn in os.walk(dist):
    for f in fn:
        rel = os.path.relpath(os.path.join(dp, f), dist).replace(os.sep, '/')
        add.append('west-map/' + rel); over['west-map/' + rel] = 'west-map/dist/' + rel
        size += os.path.getsize(os.path.join(dp, f))
keep = [x for x in p['paths'] if not x.startswith('west-map/')]
p['paths'] = sorted(set(keep) | set(add))
src = {k: v for k, v in p.get('source_overrides', {}).items() if not k.startswith('west-map/')}
src.update(dict(sorted(over.items())))
p['source_overrides'] = src
p['policy_changes'] = [c for c in p.get('policy_changes', []) if c.get('paths') != ['west-map/']] + [{
    'date': '2026-12-07', 'decided_by': 'owner', 'kind': 'paths_added', 'paths': ['west-map/'],
    'reason': ('West map (owner words 2026-12-07, “i want to be able to drop a link and be like here, look around”, then '
               '“clifford number has its OWN … repo and page”): the Western defence industry company by company, US '
               'Pentagon contract recipients FY2024–26 and UK companies the MOD paid January 2021 – March 2026, with the '
               'Chokepoints view tracing the plants behind each weapon. Built by west-map/assemble.py from public records into '
               'west-map/dist and served at west-map/; %d files, %d bytes, within the existing budgets.' % (len(add), size))}]
indent = 2 if raw.startswith('{\n  "') else None
open(pp, 'w', encoding='utf-8').write(json.dumps(p, indent=indent, ensure_ascii=False) + ('\n' if raw.endswith('\n') else ''))
print('added', len(add), 'paths,', size, 'bytes; total paths', len(p['paths']))
