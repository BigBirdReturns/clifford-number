"""What a company makes, read from what the buyer bought.

US: federal Product and Service Codes (PSC) on each contract action.
UK: CPV codes on contract notices and SIC codes on the company register.
One shared category list so both countries sit on one legend.
"""
# id, label, colour, core defence-industrial (1) or support (0)
CATS = [
    ('air', 'Aircraft', '#4ea8ff', 1),
    ('uas', 'Drones', '#9ef01a', 1),
    ('msl', 'Missiles', '#ff4d6d', 1),
    ('spc', 'Space', '#b794f6', 1),
    ('shp', 'Ships & submarines', '#2dd4bf', 1),
    ('veh', 'Ground vehicles', '#f59e0b', 1),
    ('gun', 'Guns & fire control', '#fb923c', 1),
    ('amm', 'Ammunition & explosives', '#dc2626', 1),
    ('nuc', 'Nuclear', '#fde047', 1),
    ('eng', 'Engines & propulsion', '#f472b6', 1),
    ('elc', 'Electronics, radar & comms', '#22d3ee', 1),
    ('sen', 'Sensors & instruments', '#86efac', 1),
    ('cmp', 'Computing & software', '#818cf8', 1),
    ('mch', 'Machinery & parts', '#cbd5e1', 1),
    ('mat', 'Materials & chemicals', '#d6a45d', 1),
    ('sol', 'Soldier equipment', '#65a30d', 1),
    ('trn', 'Training & simulation', '#e879f9', 1),
    ('rnd', 'Research & development', '#c4b5fd', 1),
    ('svc', 'Engineering & professional services', '#7c8aa0', 0),
    ('con', 'Construction & facilities', '#a8a29e', 0),
    ('bas', 'Base services & logistics', '#8d7f76', 0),
    ('fue', 'Fuel & energy', '#b88a1e', 0),
    ('med', 'Medical', '#34d399', 0),
    ('sup', 'Food & general supplies', '#6b7280', 0),
]
CAT_INDEX = {c[0]: i for i, c in enumerate(CATS)}

# Federal Supply Group (first two digits of a product PSC) -> category
FSG = {
    '10': 'gun', '11': 'nuc', '12': 'gun', '13': 'amm', '14': 'msl', '15': 'air', '16': 'air', '17': 'air', '18': 'spc',
    '19': 'shp', '20': 'shp', '22': 'mch', '23': 'veh', '24': 'veh', '25': 'veh', '26': 'veh', '28': 'eng', '29': 'eng',
    '30': 'mch', '31': 'mch', '32': 'mch', '34': 'mch', '35': 'mch', '36': 'mch', '37': 'mch', '38': 'con', '39': 'mch',
    '40': 'mch', '41': 'mch', '42': 'sol', '43': 'mch', '44': 'mch', '45': 'con', '46': 'mch', '47': 'mch', '48': 'mch',
    '49': 'mch', '51': 'mch', '52': 'mch', '53': 'mch', '54': 'con', '55': 'con', '56': 'con', '58': 'elc', '59': 'elc',
    '60': 'elc', '61': 'elc', '62': 'elc', '63': 'elc', '65': 'med', '66': 'sen', '67': 'sen', '68': 'mat', '69': 'trn',
    '70': 'cmp', '71': 'sup', '72': 'sup', '73': 'sup', '74': 'sup', '75': 'sup', '76': 'sup', '77': 'sup', '78': 'sup',
    '79': 'sup', '80': 'mat', '81': 'sup', '83': 'sol', '84': 'sol', '85': 'sup', '87': 'sup', '88': 'sup', '89': 'sup',
    '91': 'fue', '93': 'mat', '94': 'mat', '95': 'mat', '96': 'mat', '99': 'sup',
}
SERVICE = {'A': 'rnd', 'B': 'svc', 'C': 'con', 'D': 'cmp', 'E': 'con', 'F': 'bas', 'G': 'bas', 'H': 'svc', 'M': 'bas', 'P': 'bas',
           'Q': 'med', 'R': 'svc', 'S': 'bas', 'T': 'svc', 'U': 'trn', 'V': 'bas', 'X': 'bas', 'Y': 'con', 'Z': 'con'}


def cat_of(psc: str) -> str:
    """Category id for a US Product and Service Code."""
    p = (psc or '').strip().upper()
    if len(p) < 2: return 'sup'
    if p[0].isdigit():
        if p == '4470': return 'nuc'            # nuclear reactors
        if p == '1550': return 'uas'            # unmanned aircraft
        if p in ('1555', '1677'): return 'spc'  # space vehicles, space vehicle remote control
        if p in ('1336', '1337', '1338'): return 'msl'   # missile and space propulsion units
        if p == '7G22': return 'elc'            # satellite and RF communications products
        if p[0] == '7' and p[1].isalpha(): return 'cmp'   # 7A-7K IT products
        return FSG.get(p[:2], 'sup')
    k = p[0]
    if p == 'V126' or p[:2] == 'AR' or p == 'H318': return 'spc'   # space launch, space R&D, space vehicle inspection
    if p[:3] == 'AC2': return 'nuc'             # atomic energy defense R&D
    if p == 'DG11': return 'elc'                # satellite communications services
    if k in 'JKLNW' and len(p) == 4:            # repair / modify / tech rep / install / lease of equipment: FSG is embedded
        if p in ('J998', 'J999'): return 'shp'   # non-nuclear ship repair
        return FSG.get(p[2:4], 'bas') if p[1] == '0' and p[2:4].isdigit() else 'bas'   # J015 = repair of FSG 15 (aircraft)
    if k == 'S' and p[1] == '1': return 'fue'   # utilities
    return SERVICE.get(k, 'sup')


# UK / EU Common Procurement Vocabulary (first digits) -> category
CPV = [
    ('3561', 'air'), ('3562', 'msl'), ('3563', 'spc'), ('3564', 'air'), ('356', 'air'), ('3551', 'shp'), ('3552', 'shp'), ('355', 'shp'),
    ('3541', 'veh'), ('3542', 'veh'), ('354', 'veh'), ('3533', 'amm'), ('3532', 'gun'), ('3531', 'gun'), ('3534', 'gun'), ('353', 'gun'),
    ('3571', 'elc'), ('3572', 'elc'), ('3573', 'elc'), ('3574', 'trn'), ('357', 'elc'), ('3581', 'sol'), ('358', 'sol'),
    ('351', 'sol'), ('352', 'sol'), ('35', 'gun'), ('356131', 'uas'), ('347112', 'uas'), ('34712', 'spc'), ('347311', 'eng'), ('3431', 'eng'), ('4211', 'eng'),
    ('3471', 'air'), ('3473', 'air'), ('3474', 'trn'), ('3472', 'air'), ('347', 'air'), ('4421', 'con'), ('3451', 'shp'), ('3452', 'shp'), ('345', 'shp'), ('341', 'veh'),
    ('342', 'veh'), ('343', 'veh'), ('344', 'veh'), ('346', 'veh'), ('349', 'mch'), ('34', 'veh'),
    ('5021', 'air'), ('5022', 'veh'), ('5023', 'con'), ('5024', 'shp'), ('502', 'bas'), ('501', 'veh'), ('508', 'bas'), ('503', 'cmp'), ('504', 'sen'), ('505', 'mch'),
    ('5062', 'gun'), ('5063', 'veh'), ('5064', 'shp'), ('5065', 'air'), ('5066', 'elc'), ('506', 'gun'), ('507', 'con'), ('50', 'bas'),
    ('73', 'rnd'), ('72', 'cmp'), ('48', 'cmp'), ('30', 'cmp'), ('32', 'elc'), ('31', 'elc'), ('38', 'sen'), ('33', 'med'), ('85', 'med'),
    ('0934', 'nuc'), ('4215', 'nuc'), ('2461', 'amm'), ('09', 'fue'), ('65', 'bas'), ('24', 'mat'), ('14', 'mat'), ('19', 'mat'), ('44', 'mat'), ('42', 'mch'), ('43', 'mch'), ('16', 'mch'),
    ('18', 'sol'), ('45', 'con'), ('71', 'svc'), ('79', 'svc'), ('75', 'svc'), ('66', 'svc'), ('80', 'trn'), ('60', 'bas'), ('63', 'bas'),
    ('64', 'cmp'), ('90', 'bas'), ('98', 'bas'), ('55', 'bas'), ('70', 'con'), ('77', 'bas'), ('15', 'sup'), ('03', 'sup'), ('39', 'sup'),
    ('22', 'sup'), ('37', 'sup'), ('41', 'bas'), ('51', 'mch'), ('76', 'bas'), ('92', 'svc'),
]
CPV.sort(key=lambda kv: -len(kv[0]))


def cat_of_cpv(code: str) -> str:
    c = ''.join(ch for ch in (code or '') if ch.isdigit())
    for prefix, cat in CPV:
        if c.startswith(prefix): return cat
    return 'sup'


# UK SIC 2007 -> category (the defence-relevant manufacturing and service classes)
SIC = {
    '25400': 'gun', '30300': 'air', '30400': 'veh', '30110': 'shp', '30120': 'shp', '33150': 'shp', '33160': 'air',
    '20510': 'amm', '24460': 'nuc', '26110': 'elc', '26120': 'elc', '26200': 'cmp', '26301': 'elc', '26309': 'elc',
    '26511': 'sen', '26512': 'sen', '26513': 'sen', '26514': 'sen', '26600': 'sen', '26701': 'sen', '27900': 'elc',
    '28110': 'eng', '29100': 'veh', '51220': 'spc', '72190': 'rnd', '62012': 'cmp', '62020': 'cmp', '71121': 'svc', '71122': 'svc', '71129': 'svc',
    '84220': 'bas',
}
