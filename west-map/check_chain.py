"""Print each weapon's steps, the plants named for each, and the evidence behind them (one line each)."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
d = json.load(open(os.path.join(HERE, 'work', 'chain.json'), encoding='utf-8'))
P = d['plants']
only = sys.argv[1:]
for w in d['weapons']:
    if only and w['id'] not in only: continue
    print('==', w['label'])
    for s in w['steps']:
        flag = 'ONLY' if s['single'] else ('NONE' if s['none'] else '')
        if s['abroad']: flag += ' ABROAD'
        print(f"  [{s['kind']}] {s['label']} {flag}")
        for r in s['plants']:
            evs = []
            for e in r['ev']:
                if e['t'] == 'p': evs.append('src:' + d['sources'][e['s']][0].split('/')[2])
                elif e['t'] == 'c': evs.append(f"contracts n={e['n']} ${e['usd']/1e6:.1f}M")
                elif e['t'] == 's': evs.append(f"subs n={e['n']} ${e['usd']/1e6:.1f}M {e.get('who','')[:30]} <- {e.get('prime','')[:25]}")
            print(f"      {P[r['p']]['name'][:38]:38s} {r['status'][:10]:10s} " + ' | '.join(evs))
