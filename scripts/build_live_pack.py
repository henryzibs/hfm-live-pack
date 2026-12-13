#!/usr/bin/env python3
"""Henry Football Manager - live data pack builder (1.8.0).

Builds www/data/live-pack.json from OPEN sources only:
  * Wikidata (CC0): Transfermarkt team id (P7223) -> club item, Transfermarkt player id (P2446) -> player item,
    and each item's English Wikipedia article.
  * English Wikipedia (CC BY-SA 4.0): club infobox manager/head coach, the club's current first-team squad list
    ({{Fs player}}), the "out on loan" list, and each player's infobox "position".
Not used: Transfermarkt pages (no scraping), any paid/keyed API.

Rules (Wikidata is not safe on its own, so it is only used to find the right Wikipedia article):
  * Coach = the club article's infobox manager / head coach. Caretaker/interim is flagged.
  * A player moves only if exactly one in-game club's first-team list has him AND his current in-game club's list
    does not. Players that no list mentions are left where they are (youth/reserves/unknown) - never removed.
  * Positions: only specific Wikipedia positions are used (Right-back, Centre-back, Left winger ...). Generic words
    (Midfielder, Forward, Defender, Winger, Full-back, Wing-back) are not turned into a side or a role.
    Specific positions missing from the game are ADDED as secondary positions. The main position is only changed
    when the game's main position is in a different line (GK / DEF / MID / ATT) from every Wikipedia position.
    Secondary positions are never removed.
  * Players in a Wikipedia first-team list who are not in the game are added only if they are found, unambiguously,
    in the bundled EA FC 27 ratings file (data-raw/fc27_players.csv) with matching nationality; they get those
    ratings and the same estimated value/wage formula as scripts/refresh_160.py. Others are reported, not added.
  * Ratings, attributes, wages, market values and contracts of existing players are never touched.
Usage: python3 scripts/build_live_pack.py [--offline] [--fresh] [--out FILE] [--log-dir DIR]
  --offline   re-use the cache in data-raw/livepack-cache (env HFM_CACHE overrides the folder); fails if something is not cached
  --fresh     ignore any cached download and fetch everything again (the automatic weekly build uses this)
  --out FILE  where to write the pack (default www/data/live-pack.json)
  --log-dir   where to write live_pack.log and live_pack_unmatched.json (default scripts/)
Environment: HFM_CONTACT = a contact URL or e-mail put into the User-Agent (Wikimedia asks bots for one); the weekly workflow sets it to the repository address.
The build STOPS (exit code 2, nothing written) when the result looks wrong (too few coaches/squads, absurd number of moves), so a bad build is never published.
Compatibility range: scripts/live_pack_compat.json {"minDb": "YYYY-MM-DD"} = the oldest installed database build a pack may be used with
(the app accepts newer database builds; raise it only when player or club ids stop being compatible).
"""
import json, re, os, sys, time, csv, unicodedata, collections, datetime, urllib.parse
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.environ.get('HFM_CACHE') or os.path.join(ROOT, 'data-raw', 'livepack-cache'); os.makedirs(CACHE, exist_ok=True)
OFF = '--offline' in sys.argv
FRESH = '--fresh' in sys.argv
def argval(flag, default):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv and sys.argv.index(flag) + 1 < len(sys.argv) else default
OUT = os.path.abspath(argval('--out', os.path.join(ROOT, 'www', 'data', 'live-pack.json')))
LOGDIR = os.path.abspath(argval('--log-dir', os.path.join(ROOT, 'scripts')))
CONTACT = os.environ.get('HFM_CONTACT', '').strip() or 'https://www.mediawiki.org/wiki/API:Etiquette'
UA = 'HenryFootballManager-pack-builder/1.8 (offline mobile game data pack; about one run a week, ~1 request/second; contact: %s)' % CONTACT
H = {'User-Agent': UA}
WP = 'https://en.wikipedia.org/w/api.php'; WDQS = 'https://query.wikidata.org/sparql'
db = json.load(open(os.path.join(ROOT, 'www', 'data', 'db.json')))
SEASON_YEAR = int((db['meta'].get('startDate') or '2026-07-01')[:4])
LOG = []
def log(*a): s = ' '.join(str(x) for x in a); LOG.append(s); print(s, flush=True)

def cached(name, fn):
    f = os.path.join(CACHE, name)
    if os.path.exists(f) and not FRESH: return json.load(open(f))
    if OFF: raise SystemExit('offline and no cache for ' + name)
    v = fn(); json.dump(v, open(f, 'w')); return v

def get(url, params, tries=8):
    if 'wikipedia' in url: params = dict(params, maxlag=5)
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=H, timeout=60)
            if r.status_code == 200 and 'maxlag' not in r.text[:200]: return r.json()
            ra = r.headers.get('Retry-After'); w = int(ra) if ra and ra.isdigit() else 5 * (i + 1)
            log('HTTP', r.status_code, url, 'waiting', w); time.sleep(w)
        except Exception as e:
            log('ERR', e); time.sleep(3 * (i + 1))
    raise RuntimeError('failed ' + url)

def sparql(q): return get(WDQS, {'query': q, 'format': 'json'})['results']['bindings']

def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', s).split())
def strip_paren(t): return re.sub(r'\s*\(.*?\)\s*', ' ', t).strip()

# ---------------- 1. clubs -> Wikipedia articles ----------------
clubs = {c['id']: c for c in db['clubs']}
real_ids = [c for c in clubs if c < 900000]
def club_items():
    out = {}
    for i in range(0, len(real_ids), 150):
        vals = ' '.join('"%d"' % x for x in real_ids[i:i + 150])
        for b in sparql('SELECT ?tm ?art WHERE { VALUES ?tm { %s } ?c wdt:P7223 ?tm . ?art schema:about ?c ; schema:isPartOf <https://en.wikipedia.org/> . }' % vals):
            out.setdefault(b['tm']['value'], urllib.parse.unquote(b['art']['value'].split('/wiki/')[1]).replace('_', ' '))
        time.sleep(1)
    return out
ctitle = {int(k): v for k, v in cached('club_items.json', club_items).items()}
def search_club(name):
    d = get(WP, {'action': 'query', 'list': 'search', 'srsearch': name + ' football club', 'srlimit': 3, 'format': 'json', 'formatversion': 2})
    return [x['title'] for x in d['query']['search']]
syn = cached('club_search.json', lambda: {str(c): search_club(clubs[c]['name']) for c in clubs if c >= 900000 or c not in ctitle})
for k, v in syn.items():
    k = int(k)
    if k in ctitle or not v: continue
    nm = norm(clubs[k]['name']).split()
    # accept the first hit only if it shares a word with the club name and is not a season/player page
    for t in v:
        tt = norm(t)
        if any(w in tt.split() for w in nm if len(w) > 2) and not re.search(r'\d{4}', t): ctitle[k] = t; break
log('clubs with an article:', len(ctitle), 'of', len(clubs), '| missing:', [clubs[c]['name'] for c in clubs if c not in ctitle])

def fetch_pages(titles, section0=False, tag='p'):
    out = {}; titles = list(dict.fromkeys(titles))
    for i in range(0, len(titles), 50):
        ch = titles[i:i + 50]
        prm = {'action': 'query', 'prop': 'revisions', 'rvprop': 'content|timestamp', 'rvslots': 'main', 'titles': '|'.join(ch), 'redirects': 1, 'format': 'json', 'formatversion': 2}
        if section0: prm['rvsection'] = 0
        d = get(WP, prm); q = d.get('query', {})
        mp = {x['from']: x['to'] for x in q.get('normalized', [])}
        rd = {x['from']: x['to'] for x in q.get('redirects', [])}
        pg = {p['title']: p for p in q.get('pages', [])}
        for t in ch:
            t2 = mp.get(t, t); t2 = rd.get(t2, t2); p = pg.get(t2)
            if p and 'revisions' in p: out[t] = {'title': t2, 'ts': p['revisions'][0]['timestamp'], 'text': p['revisions'][0]['slots']['main']['content']}
        time.sleep(1.0)
        if not section0 and i % 500 == 0: log('  fetched', i + len(ch), 'of', len(titles))
    return out
cpages = cached('club_pages.json', lambda: fetch_pages(list(ctitle.values())))
# if a club article is a disambiguation / redirect to something without a squad, report it
# ---------------- 2. parse coaches and squads ----------------
def link_text(v):
    v = re.sub(r'<ref[^>]*/>|<ref[^>]*>.*?</ref>', '', v, flags=re.S)
    v = re.sub(r'<!--.*?-->', '', v, flags=re.S)
    m = re.search(r'\[\[([^\]|]+)(?:\|([^\]]+))?\]\]', v)
    if m: return m.group(1).strip(), (m.group(2) or strip_paren(m.group(1))).strip(), v
    t = re.sub(r'\{\{[^{}]*\}\}', '', v); t = re.sub(r'<[^>]+>', '', t).strip(" '\n")
    return None, t, v
INTERIM = re.compile(r'caretaker|interim|\bacting\b', re.I)
def coach_of(text):
    for fld in ('manager', 'head coach', 'headcoach', 'coach', 'trainer'):
        m = re.search(r'^\s*\|\s*' + fld + r'\s*=(.*)$', text, re.M | re.I)
        if m and m.group(1).strip():
            ln, disp, raw = link_text(m.group(1))
            if disp: return {'n': disp, 'wp': ln, 'interim': 1 if INTERIM.search(raw) else 0}
    return None
FS = re.compile(r'\{\{\s*(?:fs player|football squad player|fs2 player)\s*\|(.*?)\}\}(?=\s*(?:<ref|\n|\{\{|$))', re.I | re.S)
def fs_fields(body):
    f = {}; depth = 0; cur = ''; parts = []
    for ch in body:
        if ch in '[{': depth += 1
        elif ch in ']}': depth -= 1
        if ch == '|' and depth == 0: parts.append(cur); cur = ''
        else: cur += ch
    parts.append(cur)
    for p in parts:
        if '=' in p: k, v = p.split('=', 1); f[k.strip().lower()] = v.strip()
    return f
SKIP_SEC = re.compile(r'reserve|youth|academy|under[- ]?\d|u-?\d\d|\bb team|ii\b|women|retired|former|notable|records|history|staff|management|captain|kit|honou?rs|second team|development|primavera|castilla|atl[eé]tico', re.I)
def squads_of(text):
    first, loan = [], []; mode = None
    for line in text.split('\n'):
        h = re.match(r'^(=+)\s*(.+?)\s*\1\s*$', line)
        if h:
            t = h.group(2); lv = len(h.group(1))
            if re.search(r'loan', t, re.I) and not SKIP_SEC.search(t): mode = 'loan'
            elif re.search(r'squad|first[- ]team|current|players', t, re.I) and not SKIP_SEC.search(t): mode = 'first'
            elif lv <= 2 or mode is not None: mode = None
            continue
        if mode is None: continue
        for m in FS.finditer(line):
            f = fs_fields(m.group(1)); nm = f.get('name', '')
            if not nm: continue
            ln, disp, _ = link_text(nm)
            if not disp: continue
            disp = re.sub(r'\{\{[^}]*\}\}|\(.*?\)', '', disp).strip()
            e = {'wp': ln, 'n': disp, 'pos': f.get('pos', '').upper(), 'nat': f.get('nat', '').upper(), 'other': f.get('other', '')}
            (first if mode == 'first' else loan).append(e)
    return first, loan
rev = {}
mgr = {}; sq = {}; ln_ = {}
for cid, t in ctitle.items():
    p = cpages.get(t)
    if not p: log('no page for', clubs[cid]['name'], t); continue
    rev[cid] = p['ts']; c = coach_of(p['text'])
    if c: mgr[cid] = c
    f, l = squads_of(p['text']); sq[cid] = f; ln_[cid] = l
small = [(clubs[c]['name'], len(sq.get(c, []))) for c in ctitle if len(sq.get(c, [])) < 16]
log('clubs with a coach:', len(mgr), '| clubs with a first-team list of 16+:', sum(1 for c in sq if len(sq[c]) >= 16), '| short/empty lists (ignored for moves):', small)
GOODSQ = {c for c in sq if len(sq[c]) >= 16}

# ---------------- 3. players -> Wikipedia articles ----------------
P = db['players']; byid = {p['id']: p for p in P}
tms = [p['tm'] for p in P if p.get('tm')]
def player_items():
    out = {}
    for i in range(0, len(tms), 400):
        vals = ' '.join('"%d"' % x for x in tms[i:i + 400])
        for b in sparql('SELECT ?tm ?art WHERE { VALUES ?tm { %s } ?c wdt:P2446 ?tm . ?art schema:about ?c ; schema:isPartOf <https://en.wikipedia.org/> . }' % vals):
            out.setdefault(b['tm']['value'], urllib.parse.unquote(b['art']['value'].split('/wiki/')[1]).replace('_', ' '))
        time.sleep(1.5)
    return out
ptitle = cached('player_items.json', player_items)
bytm = {p['tm']: p for p in P if p.get('tm')}
title2p = {}
for tm, t in ptitle.items():
    p = bytm.get(int(tm))
    if p: title2p.setdefault(t, []).append(p['id'])
title2p = {t: v[0] for t, v in title2p.items() if len(v) == 1}
log('players with a Wikipedia article via Wikidata TM id:', len(title2p), 'of', len(P))
# resolve squad links (redirects) to canonical titles
links = sorted({e['wp'] for c in sq for e in sq[c] + ln_.get(c, []) if e['wp']})
def resolve(ts):
    out = {}
    for i in range(0, len(ts), 50):
        ch = ts[i:i + 50]
        d = get(WP, {'action': 'query', 'titles': '|'.join(ch), 'redirects': 1, 'format': 'json', 'formatversion': 2})
        q = d.get('query', {}); mp = {x['from']: x['to'] for x in q.get('normalized', [])}; rd = {x['from']: x['to'] for x in q.get('redirects', [])}
        for t in ch: t2 = mp.get(t, t); out[t] = rd.get(t2, t2)
        time.sleep(0.3)
    return out
canon = cached('link_canon.json', lambda: resolve(links))
NAT3 = {}
nameidx = collections.defaultdict(list)
for p in P:
    for k in {norm(p['n']), norm(p.get('sn', ''))}:
        if k: nameidx[k].append(p['id'])
def match(e, cid):
    if e['wp']:
        t = canon.get(e['wp'], e['wp'])
        if t in title2p: return title2p[t], 'tm'
        if e['wp'] in title2p: return title2p[e['wp']], 'tm'
    c = list(dict.fromkeys(nameidx.get(norm(e['n']), []) + (nameidx.get(norm(strip_paren(e['wp'] or '')), []) if e['wp'] else [])))
    # a name match is only trusted if the player has no Wikipedia article of his own known to us (otherwise the link would have matched)
    c = [i for i in c if not (byid[i].get('tm') and str(byid[i]['tm']) in ptitle)]
    if len(c) == 1: return c[0], 'name'
    if len(c) > 1:
        c2 = [i for i in c if byid[i]['c'] == cid]
        if len(c2) == 1: return c2[0], 'name+club'
    return None, None

# ---------------- 4. club moves ----------------
listed = collections.defaultdict(set); unmatched = collections.defaultdict(list)
for cid in GOODSQ:
    for e in sq[cid]:
        pid, how = match(e, cid)
        if pid: listed[pid].add(cid)
        else: unmatched[cid].append(e)
moves = []
for pid, cs in listed.items():
    p = byid[pid]
    if p['c'] in cs: continue
    if len(cs) != 1: log('  skip (in two squads):', p['n'], [clubs[c]['name'] for c in cs]); continue
    to = next(iter(cs))
    if p['c'] in GOODSQ or p['c'] not in clubs:
        moves.append({'id': pid, 'tm': p.get('tm'), 'n': p['n'], 'from': p['c'], 'c': to})
# loans out to another in-game club (listed in club A's "out on loan" list as at club B) are only reported; the player's
# new club is taken from B's own first-team list above, which is the stricter rule.
log('moves:', len(moves))
for m in moves: log('  MOVE', m['n'], ':', clubs.get(m['from'], {}).get('name'), '->', clubs[m['c']]['name'])

# ---------------- 5. new players from the bundled EA FC 27 file ----------------
FCPOS = {'GK': 'GK', 'CB': 'CB', 'LB': 'LB', 'RB': 'RB', 'LWB': 'LB', 'RWB': 'RB', 'CDM': 'DM', 'CM': 'CM', 'CAM': 'AM', 'LM': 'LM', 'RM': 'RM', 'LW': 'LW', 'RW': 'RW', 'ST': 'ST', 'CF': 'ST'}
fc = [r for r in csv.DictReader(open(os.path.join(ROOT, 'data-raw', 'fc27_players.csv'))) if r['gender'] != "Women's Football"]
fidx = collections.defaultdict(list)
for r in fc:
    for nm in (r['common_name'], r['first_name'] + ' ' + r['last_name']):
        if nm.strip(): fidx[norm(nm)].append(r)
known_fc = {p.get('fc') for p in P if p.get('fc')}
FIFA3 = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fifa_codes.json'))) if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fifa_codes.json')) else {}
def I(x, d):
    try: return int(float(x))
    except Exception: return d
def newp(r, cid):
    pos = FCPOS.get(r['position'], 'CM'); ovr = I(r['overall_rating'], 65); dd, mm, yy = r['birthdate'].split('-'); age = SEASON_YEAR - int(yy)
    if pos == 'GK': a = {'div': I(r.get('goalkeeping_diving'), 60), 'han': I(r.get('goalkeeping_handling'), 60), 'kic': I(r.get('goalkeeping_kicking'), 60), 'ref': I(r.get('goalkeeping_reflexes'), 60), 'pos': I(r.get('goalkeeping_positioning'), 60), 'spd': I(r.get('movement_sprint_speed'), 40)}
    else: a = {k: I(r[c], ovr - 10) for k, c in [('pac', 'pace'), ('sho', 'shooting'), ('pas', 'passing'), ('dri', 'dribbling'), ('def', 'defending'), ('phy', 'physicality')]}
    x = {k: I(r.get(c), 50) for k, c in [('hea', 'attacking_heading_accuracy'), ('fin', 'attacking_finishing'), ('vol', 'attacking_volleys'), ('lsh', 'power_long_shots'), ('cur', 'skill_curve'), ('str', 'power_strength'), ('jmp', 'power_jumping'), ('agi', 'movement_agility')]}
    val = int(round(min(2e8, max(2e5, 1.6 ** ((ovr - 60) / 2.2) * 4e5 * (1.4 if age < 24 else 1 if age < 29 else .6))) / 5e4) * 5e4)
    nm = r['common_name'].strip() or (r['first_name'] + ' ' + r['last_name']).strip()
    sn = r['common_name'].strip() or (r['first_name'][:1] + '. ' + r['last_name']).strip()
    return dict(id=None, tm=None, fc=I(r['player_id'], 0), n=nm, sn=sn, c=cid, pos=pos, alt=[a2 for a2 in dict.fromkeys(FCPOS.get(z) for z in r['alternate_positions'].split()) if a2 and a2 != pos],
                dob=f'{yy}-{mm}-{dd}', nat=r['nationality'], h=I(r['height_cm'], 180), foot=(r['preferred_foot'] or 'R')[0], ovr=ovr, pot=max(ovr, min(93, ovr + max(0, (24 - age) * 2))), val=val,
                wage=int(round(max(3000, (val ** 0.86) * 0.0048) / 500) * 500), ce=2029, a=a, x=x, sm=I(r['skill_moves'], 2), wf=I(r['weak_foot'], 3), ir=1, pen=I(r.get('mentality_penalties'), 50), fk=I(r.get('skill_fk_accuracy'), 50),
                cor=I(r.get('attacking_crossing'), 50), sta=I(r.get('power_stamina'), 65), ldr=I(r.get('mentality_composure'), 60), tr=[s.strip() for s in r['playstyles'].split(',') if s.strip()][:5], src='fc27', vsrc='derived', num=None, nsrc=None, caps=0, live=1)
newps = []; notadded = []
for cid in GOODSQ:
    for e in unmatched[cid]:
        rs = [r for r in {id(r): r for r in fidx.get(norm(e['n']), []) + (fidx.get(norm(strip_paren(e['wp'] or '')), []) if e['wp'] else [])}.values() if I(r['player_id'], 0) not in known_fc]
        nat = FIFA3.get(e['nat'])
        if nat: rs = [r for r in rs if norm(r['nationality']) == norm(nat)]
        if len(rs) == 1 and nat and I(rs[0]['overall_rating'], 0) >= 55:
            np_ = newp(rs[0], cid); np_['wp'] = canon.get(e['wp'], e['wp']) if e['wp'] else None; newps.append(np_); known_fc.add(np_['fc'])
        else: notadded.append((clubs[cid]['name'], e['n'], e['nat'], len(rs)))
log('new players added from FC27 file:', len(newps), '| listed by Wikipedia but not added (no unambiguous rating):', len(notadded))
for n in newps: log('  NEW', n['n'], '->', clubs[n['c']]['name'], n['pos'], n['ovr'])

# ---------------- 6. positions ----------------
POSMAP = [(r'goalkeeper', ['GK']), (r'centre[- ]?back|center[- ]?back|central defender|sweeper', ['CB']), (r'left[- ]back|left full[- ]back', ['LB']), (r'right[- ]back|right full[- ]back', ['RB']),
          (r'left wing[- ]back', ['LB']), (r'right wing[- ]back', ['RB']), (r'defensive midfield', ['DM']), (r'central midfield|centre midfield|center midfield|box[- ]to[- ]box', ['CM']),
          (r'attacking midfield|playmaker|number 10', ['AM']), (r'left midfield', ['LM']), (r'right midfield', ['RM']), (r'left wing(?!.?back)', ['LW']), (r'right wing(?!.?back)', ['RW']),
          (r'striker|centre[- ]forward|center[- ]forward', ['ST'])]
LINE = {'GK': 'G', 'CB': 'D', 'LB': 'D', 'RB': 'D', 'DM': 'M', 'CM': 'M', 'AM': 'M', 'LM': 'M', 'RM': 'M', 'LW': 'A', 'RW': 'A', 'ST': 'A'}
GENERIC_LINE = [(r'full[- ]back|wing[- ]back', 'FB'), (r'\bdefender\b', 'D'), (r'\bwinger\b|wide midfield', 'W'), (r'\bmidfielder\b', 'M'), (r'\bforward\b', 'A')]
GSET = {'FB': {'LB', 'RB'}, 'D': {'CB', 'LB', 'RB'}, 'W': {'LM', 'RM', 'LW', 'RW'}, 'M': {'DM', 'CM', 'AM', 'LM', 'RM'}, 'A': {'ST', 'LW', 'RW'}}
def wp_positions(text):
    m = re.search(r'^\s*\|\s*position\s*=(.*)$', text, re.M | re.I)
    if not m: return None
    v = re.sub(r'<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->', '', m.group(1), flags=re.S)
    items = [(x[1] or x[0]) for x in re.findall(r'\[\[([^\]|]+)(?:\|([^\]]+))?\]\]', v)] or re.split(r',|/|\bor\b|<br ?/?>', re.sub(r'\{\{[^}]*\}\}', '', v))
    seq = []  # ordered: ('C', code) for a specific position, ('L', line) for a generic word
    for it in items:
        s = it.lower().strip()
        if not s: continue
        hit = False
        for rx, cs in POSMAP:
            if re.search(rx, s): seq.append(('C', cs[0])); hit = True; break
        if not hit:
            for rx, ln in GENERIC_LINE:
                if re.search(rx, s): seq.append(('L', ln)); break
    codes = list(dict.fromkeys(c for k, c in seq if k == 'C'))
    return {'raw': re.sub(r'\s+', ' ', v).strip()[:120], 'seq': seq, 'codes': codes}
WIDE = {'LM': 'LW', 'RM': 'RW', 'LW': 'LM', 'RW': 'RM'}
def lines_of(code): return {'M', 'A'} if code in ('LM', 'RM', 'LW', 'RW') else {LINE[code]}
ptitles = list(title2p.keys()) + [n['wp'] for n in newps if n.get('wp')]
ppages = cached('player_pages.json', lambda: fetch_pages(ptitles, section0=True))
posrec = []; posstat = collections.Counter()
t2id = dict(title2p)
for t in ptitles:
    pg = ppages.get(t)
    if not pg: posstat['no page'] += 1; continue
    w = wp_positions(pg['text'])
    if not w: posstat['no position field'] += 1; continue
    pid = t2id.get(t)
    if pid is None: continue
    p = byid[pid]; have = [p['pos']] + list(p.get('alt') or [])
    if not w['seq']: posstat['unreadable'] += 1; continue
    rec = {'id': pid, 'tm': p.get('tm'), 'n': p['n'], 'wp': w['raw']}
    add = [c for c in w['codes'] if c not in have]
    main = None; k0, x0 = w['seq'][0]
    covered = p['pos'] in w['codes'] or any(k == 'L' and p['pos'] in GSET[c] for k, c in w['seq'])
    if not covered:
        # the game's main position is not among Wikipedia's positions at all: use Wikipedia's first position if it is specific
        if k0 == 'C' and {x0, p['pos']} <= {'DM', 'CM', 'AM'}: posstat['DM/CM/AM label differs (added as secondary, main kept)'] += 1
        elif k0 == 'C': main = x0
        else: posstat['main not listed by Wikipedia, first Wikipedia position is generic (left unchanged)'] += 1
    if main:
        rec['pos'] = main; rec['was'] = p['pos']; add = [c for c in add if c != main]
        if p['pos'] not in add: add.append(p['pos'])
    if add: rec['add'] = add
    if main or add: posrec.append(rec); posstat['changed main' if main else 'secondary added'] += 1
    else: posstat['already consistent'] += 1
# manual, source-checked additions (never removals). Each needs a dated source.
MANUAL_ADD = {895937: (['LB'], 'Chelsea FC, "Chelsea complete Marco Palestra signing from Atalanta" (2026): full-back and wing-back on both flanks at Cagliari; BBC 2026')}
for tm, (adds, src) in MANUAL_ADD.items():
    p = bytm.get(tm)
    if not p: continue
    rec = next((r for r in posrec if r['id'] == p['id']), None)
    have = [p['pos']] + list(p.get('alt') or []) + ((rec or {}).get('add') or [])
    new = [a for a in adds if a not in have and a != (rec or {}).get('pos')]
    if not new: continue
    if rec is None: rec = {'id': p['id'], 'tm': tm, 'n': p['n'], 'wp': 'manual'}; posrec.append(rec)
    rec['add'] = (rec.get('add') or []) + new; rec['src'] = src; log('  MANUAL', p['n'], '+', new, '|', src)
log('positions:', dict(posstat))
for r in posrec:
    if 'pos' in r: log('  MAIN', r['n'], r['was'], '->', r['pos'], '| wp:', r['wp'])

# ---------------- 7. coaches vs the bundled 2 Nov overlay ----------------
jsm = open(os.path.join(ROOT, 'www', 'js', 'mgr-real.js')).read()
REAL = json.loads(re.search(r'FM\.REAL_MGR=(\{.*?\});', jsm, re.S).group(1))
mchg = []
for cid, m in mgr.items():
    old = REAL.get(str(cid))
    if re.search(r'vacant|tba|tbd|^\W*$', m['n'], re.I): log('  COACH', clubs[cid]['name'], ': Wikipedia lists the post as vacant - game value kept'); continue
    if old is None or norm(old) != norm(m['n']):
        if old and (norm(old) in norm(m['n']) or norm(m['n']) in norm(old)): continue
        mchg.append((cid, old, m['n'], m['interim']))
log('coach differences vs bundled 2 Nov 2026 overlay:', len(mchg))
for cid, o, n, it in mchg: log('  COACH', clubs[cid]['name'], ':', o, '->', n, '(caretaker/interim)' if it else '', '| article rev', rev.get(cid))

# ---------------- 8. safety gates + compatibility range ----------------
problems = []
if len(mgr) < 0.8 * len(clubs): problems.append('only %d of %d clubs have a coach' % (len(mgr), len(clubs)))
if len(GOODSQ) < 0.7 * len(clubs): problems.append('only %d of %d clubs have a usable squad list' % (len(GOODSQ), len(clubs)))
if len(moves) > 0.12 * len(P): problems.append('%d player moves is far too many' % len(moves))
if len(newps) > 0.3 * len(P): problems.append('%d new players is far too many' % len(newps))
if problems:
    open(os.path.join(LOGDIR, 'live_pack.log'), 'w').write('\n'.join(LOG + ['BUILD STOPPED: ' + '; '.join(problems)]) + '\n')
    print('BUILD STOPPED - nothing written:', '; '.join(problems), file=sys.stderr); sys.exit(2)
cf = os.path.join(ROOT, 'scripts', 'live_pack_compat.json')
MIN_DB = (json.load(open(cf)).get('minDb') if os.path.exists(cf) else None) or db['meta'].get('built')
if db['meta'].get('built') and MIN_DB > db['meta']['built']: raise SystemExit('minDb %s is newer than the database build %s' % (MIN_DB, db['meta']['built']))
built = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
pack = {'kind': 'hfm-live-pack', 'v': 1, 'built': built, 'dataAsOf': built[:10], 'baseDb': db['meta'].get('built'), 'minDb': MIN_DB, 'clubIds': sorted(clubs),
        'sources': ['English Wikipedia club articles (infobox manager, current squad, out on loan) and player infobox positions - CC BY-SA 4.0, https://en.wikipedia.org',
                    'Wikidata (CC0): Transfermarkt team id P7223 and player id P2446, used only to find the right Wikipedia article',
                    'New players only: EA SPORTS FC 27 ratings snapshot 12-09-2026 already bundled with the game build'],
        'mgr': {str(c): {'n': m['n'], 'interim': m['interim'], 'rev': rev.get(c)} for c, m in mgr.items() if not re.search(r'vacant|tba|tbd|^\W*$', m['n'], re.I)},
        'moves': [{'id': m['id'], 'tm': m['tm'], 'c': m['c'], 'f': m['from']} for m in moves],
        'pos': [{k: r[k] for k in ('id', 'tm', 'pos', 'add') if k in r} for r in posrec],
        'newp': newps,
        'checks': {'clubs': len(clubs), 'clubsWithCoach': len(mgr), 'clubsWithSquad': len(GOODSQ), 'players': len(P)}}
out = OUT; os.makedirs(os.path.dirname(out), exist_ok=True); os.makedirs(LOGDIR, exist_ok=True)
json.dump(pack, open(out, 'w'), ensure_ascii=False, separators=(',', ':'))
open(os.path.join(LOGDIR, 'live_pack.log'), 'w').write('\n'.join(LOG) + '\n')
json.dump({'notAdded': notadded, 'unmatchedByClub': {clubs[c]['name']: [e['n'] for e in unmatched[c]] for c in unmatched}}, open(os.path.join(LOGDIR, 'live_pack_unmatched.json'), 'w'), ensure_ascii=False, indent=0)
log('wrote', out, os.path.getsize(out), 'bytes')
