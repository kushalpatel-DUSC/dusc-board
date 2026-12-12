#!/usr/bin/env python3
"""Daily refresh of the DUSC Finance Dashboard from the PlayMetrics exports, and the files build.py needs to republish it.

  python3 -I daily_refresh.py grab  WORK [DIR ...]   copy this run's connector results out of the session's own record into WORK
  python3 -I daily_refresh.py plan  WORK             say which Drive files to read (WORK/plan.json)
  python3 -I daily_refresh.py build WORK             build the five datasets into WORK/out; WORK/out/summary.json says which are new
  python3 -I daily_refresh.py page  WORK REPO        write WORK/page.html and WORK/data/<dataset>.csv for build.py publish

WORK holds what the run collects: datasets.jsonl and files.jsonl (the dashboard's "datasets" and "files" collections as
db_list saves them), assets.json ({opaque_id: sha256}), assets/<opaque_id>.csv, drive_files.json, drive/<Drive title>,
and uploaded.txt (one dataset id per line, for each file uploaded to the dashboard this run).

Payouts are counted once each, by payout date, from the PlayMetrics payout report (Payout_Transactions_Split_<day>.csv in
the dated subfolders, or a <start>_to_<end> report). A day is used only from a report pulled after that day ended, and days
are added in order: the first day with no usable report stops the adding (a day with no payout at all is known from that
day's Transactions file). Counts and totals only: nothing here prints or writes a row of an export.
"""
import sys, os, re, csv, io, json, glob, base64, hashlib, datetime, collections
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
D, DAY = datetime.date, datetime.timedelta(days=1)
FOUR = ['Academy / D League', 'Rec League', 'Classes', 'Camps']
ORDER = FOUR + ['Academy trips and showcases', 'Other']
FIVE = ['payouts_by_week', 'week_activity', 'week_deposits', 'week_registrations', 'winter_rec_registrations']
LOGO_ID, LOGO_SHA = '02a1203dc417bbf322d172cc10d0967c', '75193e40c9682af2434da7b6a15c3931d53ac6bf9443e26f261198060efc7375'
KINDS = {'pay': 'Payout_Transactions_Split_', 'sub': 'Subscriptions_', 'tx': 'Transactions_', 'wr': 'Registrations_Winter_Rec'}

def jload(path, default):
    try: return json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError): return default

def sha(b): return hashlib.sha256(b if isinstance(b, bytes) else b.encode('utf-8')).hexdigest()

# ---------- reading what the connectors returned ----------
def clean(t):
    """Drive returns CSV text with punctuation escaped (\\_ \\#) and lines padded with spaces; undo both."""
    try:
        o = json.loads(t)
        if isinstance(o, list) and o and isinstance(o[0], dict) and 'text' in o[0]: o = json.loads(o[0]['text'])
        if isinstance(o, dict) and 'fileContent' in o: t = o['fileContent']
    except ValueError: pass
    if t.startswith('\ufeff'): t = t[1:]
    if '\\_' in t.split('\n', 1)[0]: t = re.sub(r'\\([^A-Za-z0-9\s])', r'\1', t)
    return '\n'.join(l.rstrip(' ') for l in t.splitlines())

def rows_of(text, need, what):
    rd = csv.DictReader(io.StringIO(text))
    hdr = [(h or '').strip().lower() for h in (rd.fieldnames or [])]
    miss = [c for c in need if c not in hdr]
    if miss: sys.exit('%s: layout changed, missing columns %s' % (what, miss))
    return [{(k or '').strip().lower(): (v or '').strip() for k, v in r.items() if k} for r in rd]

def num(x):
    x = (x or '').replace(',', '').replace('$', '').strip()
    return 0.0 if x in ('', '-') else float(x)

def program(name, code=''):
    n = name.lower()
    if 'tryout' in n: return None
    if '2028' in n or ('2027' in n and any(w in n for w in ('fall', 'summer', 'pathway', 'pier 40'))): return 'Other'   # next budget year: flag it, do not count it
    if n.startswith('academy/d-league'): return 'Academy / D League'
    if 'recreation league' in n or 'classic' in n: return 'Rec League'
    if 'classes' in n or 'futsal' in n or 'squads' in n or 'dusc moms' in n or 'dusc dads' in n: return 'Classes'
    if 'camp' in n or 'advanced player pathway' in n or 'clinic' in n or 'school' in n: return 'Camps'
    if code.strip().lower() == 'academy/d-league' or 'showcase' in n or 'mls next' in n: return 'Academy trips and showcases'
    return 'Other'

def docs(path):
    """The dashboard documents in a file saved by db_list (one JSON object a line) or db_get."""
    out, text = {}, open(path, encoding='utf-8').read()
    objs = []
    for line in text.splitlines():
        i = line.find('{')
        if i < 0: continue
        try: objs.append(json.loads(line[i:]))
        except ValueError: pass
    if not objs:
        try: o = json.loads(text); objs = o if isinstance(o, list) else [o]
        except ValueError: pass
    for o in objs:
        if isinstance(o, dict) and isinstance(o.get('data'), dict): out[str(o.get('id') or o.get('path', '').split('/')[-1])] = o
    return out

# ---------- the Drive listing ----------
class Drive:
    def __init__(self, work):
        self.work = work
        self.files = [f for f in jload(os.path.join(work, 'drive_files.json'), []) if f.get('mimeType', 'text/csv') == 'text/csv' and not f.get('trashed')]
    @staticmethod
    def span(title):
        m = re.search(r'_(\d{4}-\d{2}-\d{2})(?:_to_(\d{4}-\d{2}-\d{2}))?\.csv$', title)
        if not m: return None
        a = D.fromisoformat(m.group(1)); return a, (D.fromisoformat(m.group(2)) if m.group(2) else a)
    @staticmethod
    def pulled(f): return datetime.datetime.fromisoformat(f['createdTime'].replace('Z', '+00:00')).astimezone(NY).date()
    def of(self, kind):
        return [f for f in self.files if f['title'].startswith(KINDS[kind]) and self.span(f['title'])]
    def choose(self, kind, day, one_day_only=False):
        """The report to read for one day: a one-day report beats a range; it must have been pulled after the day ended."""
        best = None
        for f in self.of(kind):
            a, b = self.span(f['title'])
            if not (a <= day <= b) or self.pulled(f) <= day or (one_day_only and a != b): continue
            key = (a == b, f['createdTime'])
            if best is None or key > best[0]: best = (key, f)
        return best[1] if best else None
    def text(self, f):
        p = os.path.join(self.work, 'drive', f['title'])
        if not os.path.exists(p): sys.exit('NOT READ: %s (read it from Drive, then run this step again)' % f['title'])
        return clean(open(p, encoding='utf-8').read())

def newest_winter_rec(dr):
    fs = dr.of('wr')
    return max(fs, key=lambda f: (Drive.span(f['title'])[1], f['createdTime'])) if fs else None

def current(work):
    """The dashboard's current datasets: {id: (document, csv rows or None)}."""
    ds, out = docs(os.path.join(work, 'datasets.jsonl')), {}
    shas = jload(os.path.join(work, 'assets.json'), {})
    for k, o in ds.items():
        url = ((o['data'].get('source') or {}).get('url') or '')
        blob = url.rsplit('/', 1)[-1] if '/_blob/' in url else ''
        p = os.path.join(work, 'assets', blob + '.csv')
        rows = None
        if blob and os.path.exists(p):
            raw = open(p, 'rb').read()
            if shas.get(blob) and sha(raw) != shas[blob]: sys.exit('CHECKSUM: assets/%s.csv is not the dashboard file %s (read it again)' % (blob, k))
            rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8'))))
        out[k] = (o, rows, blob)
    return out

def today(): return datetime.datetime.now(NY).date()

# ---------- grab ----------
def grab(work, extra):
    roots = [os.path.expanduser('~/.claude/projects')] + glob.glob('/tmp/claude-tool-results*') + extra
    paths = []
    for r in roots:
        for p in glob.glob(os.path.join(r, '**', '*'), recursive=True):
            if os.path.isfile(p) and os.path.getsize(p) < 64 << 20: paths.append(p)
    paths.sort(key=os.path.getmtime)
    meta, texts, shas, bodies = {}, {}, {}, []
    doc = re.compile(r'<(untrusted-document-[0-9A-Za-z_-]+)>(.*?)</\1>', re.S)
    def scan(s):
        for m in doc.finditer(s): bodies.append(m.group(2))
    def walk(o):
        if isinstance(o, dict):
            if all(isinstance(o.get(k), str) for k in ('id', 'title', 'mimeType', 'createdTime')):
                meta[o['id']] = {k: o.get(k) for k in ('id', 'title', 'mimeType', 'createdTime', 'parentId', 'trashed')}
            if isinstance(o.get('fileContent'), str) and isinstance(o.get('title'), str): texts[o['title']] = o['fileContent']
            if isinstance(o.get('opaque_id'), str) and re.fullmatch(r'[0-9a-f]{64}', str(o.get('sha256', ''))): shas[o['opaque_id']] = o['sha256']
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
        elif isinstance(o, str):
            if '<untrusted-document-' in o: scan(o)
            s = o.lstrip()
            if s.startswith(('{', '[')) and any(w in o for w in ('fileContent', 'mimeType', 'opaque_id')):
                try: walk(json.loads(s))
                except ValueError: pass
    for p in paths:
        try: t = open(p, encoding='utf-8', errors='replace').read()
        except OSError: continue
        if not any(w in t for w in ('fileContent', 'mimeType', 'opaque_id', 'untrusted-document-')): continue
        try: walk(json.loads(t)); continue
        except ValueError: pass
        hit = False
        for line in t.splitlines():
            if line.lstrip().startswith(('{', '[')):
                try: walk(json.loads(line)); hit = True
                except ValueError: pass
        if not hit: walk(t)
    os.makedirs(os.path.join(work, 'drive'), exist_ok=True); os.makedirs(os.path.join(work, 'assets'), exist_ok=True)
    old = {f['id']: f for f in jload(os.path.join(work, 'drive_files.json'), [])}
    old.update(meta)
    json.dump(sorted(old.values(), key=lambda f: f['title']), open(os.path.join(work, 'drive_files.json'), 'w'), indent=0)
    allsha = jload(os.path.join(work, 'assets.json'), {}); allsha.update(shas)
    json.dump(allsha, open(os.path.join(work, 'assets.json'), 'w'), indent=0)
    for title, content in texts.items():
        if '/' in title or title.startswith('.'): continue
        open(os.path.join(work, 'drive', title), 'w', encoding='utf-8').write(content)
    want = {v: k for k, v in allsha.items()}
    got = set()
    for b in bodies:
        for v in (b, b.lstrip('\n'), b.rstrip('\n') + '\n', b.strip('\n') + '\n', b.strip('\n')):
            h = sha(v)
            if h in want:
                open(os.path.join(work, 'assets', want[h] + '.csv'), 'w', encoding='utf-8', newline='').write(v); got.add(want[h]); break
    print('grab | Drive files listed: %d | Drive files read: %d | dashboard checksums: %d | dashboard files saved and checked: %d'
          % (len(old), len(texts), len(allsha), len(got)))
    for title in sorted(texts): print('  read', title, len(texts[title]), 'characters')

# ---------- plan ----------
def plan(work):
    dr, cur, t = Drive(work), current(work), today()
    pw = cur.get('payouts_by_week', (None, None, ''))[1]
    if not pw: sys.exit('payouts_by_week: the dashboard file is not in WORK/assets (read it, then run plan again)')
    through = max(D.fromisoformat(r['payouts_through']) for r in pw)
    need = {}
    day = through - 6 * DAY
    while day < t:
        f = dr.choose('pay', day)
        if f: need[f['id']] = f
        elif day > through:
            x = dr.choose('tx', day)
            if x: need[x['id']] = x
        day += DAY
    newest = next((t - k * DAY for k in range(1, 60) if dr.choose('sub', t - k * DAY)), None)
    if newest:
        for k in range(7):
            f = dr.choose('sub', newest - k * DAY)
            if not f: break
            need[f['id']] = f
    w = newest_winter_rec(dr)
    if w: need[w['id']] = w
    out = sorted(({'id': f['id'], 'title': f['title'], 'createdTime': f['createdTime']} for f in need.values()), key=lambda f: f['title'])
    json.dump(out, open(os.path.join(work, 'plan.json'), 'w'), indent=1)
    print('plan | payouts loaded through %s | today %s | read these %d Drive files:' % (through, t, len(out)))
    for f in out: print('  %s  %s' % (f['id'], f['title']))

# ---------- build ----------
PAY_COLS = ['type', 'transaction', 'line_item_gross', 'line_item_fees', 'line_item_net', 'payout_date', 'payout_deposit_date', 'program_name', 'program_acct_code']

def build(work):
    dr, cur, t = Drive(work), current(work), today()
    out_dir = os.path.join(work, 'out'); os.makedirs(out_dir, exist_ok=True)
    S = {'today': str(t), 'notes': [], 'new': {}}
    cache = {}
    def pay_rows(f):
        if f['id'] not in cache: cache[f['id']] = rows_of(dr.text(f), PAY_COLS, f['title'])
        return cache[f['id']]
    def day_rows(day):
        """(rows of payouts dated `day`, report used) or (None, why) when the day cannot be counted yet."""
        f = dr.choose('pay', day)
        if f: return [r for r in pay_rows(f) if r['payout_date'][:10] == str(day)], f
        x = dr.choose('tx', day)
        if x:
            tx = rows_of(dr.text(x), ['type', 'date', 'payout_date'], x['title'])
            if not any(r['type'].lower() == 'payout' and (r['payout_date'][:10] or r['date'][:10]) == str(day) for r in tx): return [], x
            return None, 'a payout was made on %s but no payout report covers it' % day
        return None, 'no payout report pulled after %s has ended' % day
    def check(day, rows):
        paid = round(-sum(num(r['line_item_gross']) for r in rows if r['type'].lower() == 'payout'), 2)
        items = round(sum(num(r['line_item_net']) for r in rows if r['type'].lower() != 'payout'), 2)
        if abs(paid - items) > 0.01: S['notes'].append('CHECK: payouts dated %s total %.2f, but their line items add up to %.2f.' % (day, paid, items))
        odd = sorted({r['type'] for r in rows if r['type'].lower() not in ('payment', 'refund', 'payout')})
        if odd: S['notes'].append('Line types other than payment and refund on %s, counted with refunds when negative: %s' % (day, odd))
        return paid

    # 1. payouts to date: add every day after the last one loaded, in order, while each day has a usable report
    _, pw, _ = cur['payouts_by_week']
    if not pw: sys.exit('payouts_by_week: the dashboard file is not in WORK/assets')
    pw = [dict(r) for r in pw]
    through0 = max(D.fromisoformat(r['payouts_through']) for r in pw)
    todate = {p: max(((r['payouts_through'], num(r['payouts_to_date'])) for r in pw if r['program'] == p), default=('', 0.0))[1] for p in FOUR}
    S['to_date_before'] = {'payouts_through': str(through0), **{p: round(v, 2) for p, v in todate.items()}}
    added, used, day, batch = [], [], through0 + DAY, collections.Counter()
    while day < t:
        rows, src = day_rows(day)
        if rows is None:
            if day < t - DAY: S['notes'].append('GAP: %s; payouts from %s on are waiting. A payout report for that day is needed in the folder.' % (src, day))
            else: S['notes'].append('Waiting for the payout report for %s (it normally arrives early the next morning).' % day)
            break
        check(day, rows)
        for r in rows:
            p = program(r['program_name'], r['program_acct_code'])
            if r['type'].lower() != 'payout' and p in FOUR: batch[p] += num(r['line_item_gross'])
        added.append(str(day)); used.append(src['title']); day += DAY
    through = D.fromisoformat(added[-1]) if added else through0
    if added:
        for p in FOUR:
            todate[p] = round(todate[p] + batch[p], 2)
            pw.append({'week_ending': str(through), 'program': p, 'payouts': round(batch[p], 2), 'payouts_to_date': todate[p], 'payouts_through': str(through)})
        pw.sort(key=lambda r: (FOUR.index(r['program']) if r['program'] in FOUR else 9, r['week_ending']))
        cols = ['week_ending', 'program', 'payouts', 'payouts_to_date', 'payouts_through']
        write(out_dir, 'payouts_by_week.csv', cols, [[r[c] for c in cols] for r in pw])
        S['new']['payouts_by_week'] = 'Payout reports for payouts dated %s to %s: %s' % (added[0], added[-1], ', '.join(sorted(set(used))))
    S['added_days'] = added
    S['to_date_after'] = {'payouts_through': str(through), **{p: round(v, 2) for p, v in todate.items()}}

    # 2. latest payouts: the seven days ending on the last payout date loaded, and the deposits behind them
    start, srcs, wk = through - 6 * DAY, [], []
    for k in range(7):
        d = through - k * DAY
        rows, src = day_rows(d)
        if rows is None: start = d + DAY; break
        wk.append((d, rows, src)); srcs.append(src)
    wk.sort(key=lambda x: x[0])
    if wk:
        g = collections.OrderedDict(); deps = []
        for d, rows, _ in wk:
            for r in rows:
                ty = r['type'].lower()
                if ty == 'payout':
                    deps.append([r['payout_date'][:10], r['payout_deposit_date'][:10], round(-num(r['line_item_gross']), 2)]); continue
                p = program(r['program_name'], r['program_acct_code'])
                if not p: continue
                a = g.setdefault((p, r['program_name'] or '(no program)'), {'tx': set(), 'paid_in': 0.0, 'refunds': 0.0, 'fees': 0.0, 'net': 0.0})
                gross = num(r['line_item_gross'])
                if ty == 'payment': a['tx'].add(r['transaction']); a['paid_in'] += gross
                elif gross < 0: a['refunds'] += gross
                else: a['paid_in'] += gross
                a['fees'] -= num(r['line_item_fees']); a['net'] += num(r['line_item_net'])
        pulled = Drive.pulled(next(s for d, _, s in wk if d == through)) if wk[-1][0] == through else ''
        rows = [[start, through, p, n, len(a['tx']), round(a['paid_in'], 2), round(a['refunds'], 2), round(a['fees'], 2), round(a['net'], 2), '', pulled] for (p, n), a in g.items()]
        rows.sort(key=lambda r: (ORDER.index(r[2]), -r[5], r[3]))
        deps.sort()
        old = cur.get('week_activity', (None, None, ''))[1] or []
        old_span = (max((r['week_end'] for r in old), default=''), min((r['week_start'] for r in old), default=''))
        S['week'] = {'start': str(start), 'end': str(through), 'pulled_on': str(pulled), 'days': len(wk),
                     'net_by_program': {p: round(sum(r[8] for r in rows if r[2] == p), 2) for p in ORDER if any(r[2] == p for r in rows)},
                     'net_all': round(sum(r[8] for r in rows), 2), 'deposits': len(deps), 'deposited': round(sum(r[2] for r in deps), 2)}
        S['week']['deposits_less_net'] = round(S['week']['deposited'] - S['week']['net_all'], 2)
        unk = sorted({r[3] for r in rows if r[2] == 'Other'})
        if unk: S['notes'].append('Programs not mapped to one of the four (shown under other programs): %s' % unk)
        if (str(through), '') > old_span or (str(through) == old_span[0] and str(start) < old_span[1]):
            names = ', '.join(sorted({s['title'] for s in srcs}))
            write(out_dir, 'week_activity.csv', ['week_start', 'week_end', 'program', 'playmetrics_program', 'payments', 'paid_in', 'refunds', 'fees', 'net_to_bank', 'discounts', 'pulled_on'], rows)
            write(out_dir, 'week_deposits.csv', ['payout_date', 'deposit_date', 'amount'], deps)
            S['new']['week_activity'] = 'Payout reports for payouts dated %s to %s: %s' % (start, through, names)
            S['new']['week_deposits'] = S['new']['week_activity']

    # 3. registrations and cancellations: the newest run of up to seven days that each have a Subscriptions report
    newest = next((t - k * DAY for k in range(1, 60) if dr.choose('sub', t - k * DAY)), None)
    if newest:
        c, days, srcs = collections.defaultdict(lambda: [0, 0]), [], set()
        for k in range(7):
            d = newest - k * DAY; f = dr.choose('sub', d)
            if not f: break
            days.append(d); srcs.add(f['title'])
            for r in rows_of(dr.text(f), ['program_name', 'subscription_date', 'canceled_date'], f['title']):
                p = program(r['program_name'])
                if p not in FOUR: continue
                if r['subscription_date'][:10] == str(d): c[(p, r['program_name'])][0] += 1
                if r['canceled_date'][:10] == str(d): c[(p, r['program_name'])][1] += 1
        a, b = min(days), max(days)
        rows = sorted(([a, b, p, n, v[0], v[1]] for (p, n), v in c.items() if v[0] or v[1]), key=lambda r: (ORDER.index(r[2]), -r[4], r[3]))
        old = cur.get('week_registrations', (None, None, ''))[1] or []
        oe, os_ = max((r['week_end'] for r in old), default=''), min((r['week_start'] for r in old), default='')
        S['registrations'] = {'start': str(a), 'end': str(b), 'new': sum(r[4] for r in rows), 'cancellations': sum(r[5] for r in rows)}
        if str(b) > oe or (str(b) == oe and str(a) < os_):
            write(out_dir, 'week_registrations.csv', ['week_start', 'week_end', 'program', 'playmetrics_program', 'new_registrations', 'cancellations'], rows)
            S['new']['week_registrations'] = 'Subscriptions reports for %s to %s: %s' % (a, b, ', '.join(sorted(srcs)))

    # 4. Winter Rec registrations by day and age group, from the newest registrations export
    w = newest_winter_rec(dr)
    if w:
        R = rows_of(dr.text(w), ['registered_on', 'status', 'package_name'], w['title'])
        c = collections.Counter((r['registered_on'][:10], r['package_name']) for r in R if r['status'] == 'Completed')
        mark = '%s @ %s' % (w['title'], w['createdTime'])
        old = (cur.get('winter_rec_registrations', ({'data': {}}, None, ''))[0] or {'data': {}})['data'].get('builtFrom') or ''
        od = Drive.span(old.split(' @ ')[0]) if old else None
        S['winter_rec'] = {'file': w['title'], 'registrations': sum(c.values())}
        if mark != old and (not od or Drive.span(w['title'])[1] >= od[1]):
            write(out_dir, 'winter_rec_registrations.csv', ['registered_on', 'age_group', 'registrations'], [[d, g, n] for (d, g), n in sorted(c.items())])
            S['new']['winter_rec_registrations'] = mark

    f = lambda d: '%s %d' % (D.fromisoformat(d).strftime('%b'), D.fromisoformat(d).day)
    parts = []
    if added: parts.append('payouts through %s' % f(added[-1]))
    if 'week_registrations' in S['new']: parts.append('registrations through %s' % f(S['registrations']['end']))
    if 'winter_rec_registrations' in S['new']: parts.append('Winter Rec through %s' % f(str(Drive.span(w['title'])[1])))
    S['published'] = '%s %d, %d' % (t.strftime('%b'), t.day, t.year)
    S['commit_message'] = 'Finance dashboard: %s, %s' % (', '.join(parts) if parts else 'republished, no new figures', S['published'])
    json.dump(S, open(os.path.join(out_dir, 'summary.json'), 'w'), indent=1, default=str)
    print(json.dumps(S, indent=1, default=str))

def write(out_dir, name, header, rows):
    with open(os.path.join(out_dir, name), 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh); w.writerow(header); w.writerows(rows)

# ---------- page ----------
def page(work, repo):
    S = jload(os.path.join(work, 'out', 'summary.json'), None)
    if S is None: sys.exit('Run build first.')
    up = {l.strip() for l in open(os.path.join(work, 'uploaded.txt'))} if os.path.exists(os.path.join(work, 'uploaded.txt')) else set()
    up.discard('')
    left = [k for k in S['new'] if k not in up]
    if left: sys.exit('STOP: built but not uploaded to the dashboard: %s. Upload them (or find out why not) before publishing.' % left)
    fd = docs(os.path.join(work, 'files.jsonl'))
    if 'index.html' not in fd or not isinstance(fd['index.html']['data'].get('text'), str): sys.exit('files.jsonl: no index.html document with text')
    html = fd['index.html']['data']['text']
    if '<script>' not in html or 'dash.calc(' not in html: sys.exit('STOP: the dashboard page does not look like the dashboard page')
    cur, shas = current(work), jload(os.path.join(work, 'assets.json'), {})
    used = [k for k in cur if re.search(r'(?<![\w])' + re.escape(k) + r'(?![\w])', html)]
    dd = os.path.join(work, 'data'); os.makedirs(dd, exist_ok=True)
    for f in glob.glob(os.path.join(dd, '*.csv')): os.remove(f)
    for k in used:
        if k in up: raw = open(os.path.join(work, 'out', k + '.csv'), 'rb').read()
        else:
            blob = cur[k][2]; p = os.path.join(work, 'assets', blob + '.csv')
            if not blob or not os.path.exists(p): sys.exit('STOP: %s: its dashboard file (%s) is not in WORK/assets' % (k, blob or 'no file'))
            raw = open(p, 'rb').read()
            if shas.get(blob) != sha(raw): sys.exit('STOP: %s: WORK/assets/%s.csv does not match the dashboard file (checksum %s)' % (k, blob, 'missing' if blob not in shas else 'differs'))
        open(os.path.join(dd, k + '.csv'), 'wb').write(raw)
    icon = open(os.path.join(repo, 'icon-192.png'), 'rb').read()
    if sha(icon) != LOGO_SHA: sys.exit('STOP: icon-192.png is not the club logo the dashboard uses')
    html = html.replace('/_blob/' + LOGO_ID, 'data:image/png;base64,' + base64.b64encode(icon).decode('ascii'))
    if '/_blob/' in html: sys.exit('STOP: the page loads a dashboard file the GitHub page cannot reach: %s' % re.findall(r'/_blob/\w+', html)[:3])
    open(os.path.join(work, 'page.html'), 'w', encoding='utf-8').write(html)
    print('page | page.html written | %d data files for build.py: %s | new this run: %s' % (len(used), ', '.join(used), ', '.join(sorted(up)) or 'none'))

if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == 'grab': grab(a[1], a[2:])
    elif len(a) == 2 and a[0] == 'plan': plan(a[1])
    elif len(a) == 2 and a[0] == 'build': build(a[1])
    elif len(a) == 3 and a[0] == 'page': page(a[1], a[2])
    else: sys.exit(__doc__)
