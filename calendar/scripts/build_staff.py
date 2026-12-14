#!/usr/bin/env python3
"""Build the locked staff calendar (calendar/staff-vault.json) from the DUSC master calendar workbook.

Usage (run inside calendar/)
  python3 scripts/build_staff.py <master.xlsx> --site . --finance-vault ../program-dashboard/vault.json
          [--workbook-url https://drive.google.com/...]

<master.xlsx> is "DUSC Master Calendar 2026-27.xlsx" exactly as Google Drive gives it. Needs openpyxl and
cryptography (python3 -m pip install openpyxl cryptography).

What it holds. Every row of the workbook's Master tab (all teams, with owner, notes and people) and every
checkpoint of its Planning tab. Each checkpoint's due date is worked out here the way the workbook does it:
the key date's Start (or End, when "Counts from" says End) less the lead in days. A due date typed over the
formula is kept as typed. Overdue, due soon and so on are decided in the browser from today's date.

How it is locked. Same lock as program-dashboard (see build.py there). staff-vault.json holds the data as one
AES-256-GCM blob under a random content key. Each password has a slot: an RSA-2048 key pair whose private
half is encrypted with a key derived from the password (PBKDF2-SHA256), plus the content key wrapped to the
public half (RSA-OAEP, SHA-256). So this script publishes new data to the public halves without knowing any
password, and nothing in staff-vault.json is readable without one. No password is ever passed to this script
or written to a file.
  - The "admin" slot is the Finance Dashboard's admin slot, copied from --finance-vault on every build, so
    the admin password is always the Finance Dashboard's admin password.
  - Every other slot ("staff", set from the page's Admin panel) is kept as it is.
"digest" is the SHA-256 of the unencrypted data, kept only so that an unchanged workbook writes nothing.

The script writes nothing when the workbook looks incomplete, and prints one line. "no change" means the
locked file already matches the workbook. Its notes give row numbers only, never a cell.
"""
import base64, datetime, hashlib, json, os, sys

MASTER = ['Start', 'End', 'Event', 'Program', 'Group / team', 'Type', 'Status', 'Owner', 'Family-facing text',
          'Target (if no date)', 'People involved', 'Internal notes', 'Source', 'ID']
TEAMS = ['Ops', 'Finance', 'Coaches', 'Vol. coaches', 'Parents', 'Board', 'Marketing']
PLAN = ['Due', 'Checkpoint', 'Team', 'Lead (days before)', 'Done', 'Owner', 'Rule', 'Notes', 'Key date ID', 'Counts from']
MIN_ROWS, MIN_DATED = 120, 80
ITERATIONS = 600_000
e64 = lambda b: base64.b64encode(b).decode('ascii')
d64 = lambda s: base64.b64decode(s)
now = lambda: datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def stop(msg):
    print(msg + ' Nothing written.')
    sys.exit(2)


def as_date(v):
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    return None


def text(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def key_id(v):
    return str(int(v)) if isinstance(v, (int, float)) and float(v).is_integer() else text(v)


def sheet_rows(wb, name, need):
    if name not in wb.sheetnames:
        stop('The workbook has no "%s" tab.' % name)
    it = wb[name].iter_rows(values_only=True)
    head = [text(c) for c in next(it)]
    missing = [h for h in need if h not in head]
    if missing:
        stop('The %s tab is missing the column(s) %s.' % (name, ', '.join(missing)))
    ix = {h: head.index(h) for h in need}
    for n, r in enumerate(it, start=2):
        yield n, (lambda h, r=r: r[ix[h]] if ix[h] < len(r) else None)


def read_workbook(path):
    try:
        import openpyxl
    except ImportError:
        stop('openpyxl is not installed (python3 -m pip install openpyxl).')
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)      # values, as the spreadsheet last worked them out
        wf = openpyxl.load_workbook(path, read_only=True, data_only=False)     # the same cells as typed: a formula or a value
    except Exception as e:
        stop('The workbook could not be opened as an Excel file (%s).' % type(e).__name__)
    notes = []

    dates, seen = [], {}
    for n, g in sheet_rows(wb, 'Master', MASTER + TEAMS):
        event = text(g('Event'))
        if not event:
            continue
        s_raw, e_raw = g('Start'), g('End')
        start, end = as_date(s_raw), as_date(e_raw)
        if s_raw not in (None, '') and not start:
            notes.append('Master row %d: Start is not a date; shown with no date' % n)
        if e_raw not in (None, '') and not end:
            notes.append('Master row %d: End is not a date; ignored' % n)
        if start and end and end < start:
            notes.append('Master row %d: End is before Start; End ignored' % n); end = None
        if start and not (2026 <= start.year <= 2029):
            notes.append('Master row %d: Start year looks wrong; shown with no date' % n); start = end = None
        if not start:
            end = None
        rid = key_id(g('ID'))
        if not rid:
            rid = 'x' + hashlib.sha1(('%s|%s' % (start, event)).encode()).hexdigest()[:10]
            notes.append('Master row %d: no ID' % n)
        if rid in seen:
            stop('Master rows %d and %d share an ID; each row needs its own.' % (seen[rid], n))
        seen[rid] = n
        dates.append({'id': rid, 's': start.isoformat() if start else '', 'e': (end or start).isoformat() if start else '',
                      'ev': event, 'pr': text(g('Program')), 'gr': text(g('Group / team')), 'ty': text(g('Type')),
                      'st': text(g('Status')), 'ow': text(g('Owner')), 'fam': text(g('Family-facing text')),
                      'tg': text(g('Target (if no date)')), 'pe': text(g('People involved')), 'no': text(g('Internal notes')),
                      'so': text(g('Source')), 'au': [t for t in TEAMS if text(g(t)).upper() == 'Y']})
    dated = sum(1 for d in dates if d['s'])
    if len(dates) < MIN_ROWS or dated < MIN_DATED:
        stop('The Master tab has only %d rows (%d with a date); it looks incomplete.' % (len(dates), dated))
    by_id = {d['id']: d for d in dates}

    typed = {n: g('Due') for n, g in sheet_rows(wf, 'Planning', ['Due'])}
    plan, unlinked, differ = [], 0, 0
    for n, g in sheet_rows(wb, 'Planning', PLAN):
        cp = text(g('Checkpoint'))
        if not cp:
            continue
        kid, basis, lead = key_id(g('Key date ID')), text(g('Counts from')) or 'Start', g('Lead (days before)')
        lead = int(lead) if isinstance(lead, (int, float)) and float(lead).is_integer() else None
        key = by_id.get(kid)
        base = ''
        if key and key['s']:
            base = key['e'] if basis.lower() == 'end' else key['s']
        due = ''
        if as_date(typed.get(n)):                                   # someone typed a date over the formula
            due = as_date(typed[n]).isoformat()
        elif base and lead is not None:
            due = (datetime.date.fromisoformat(base) - datetime.timedelta(days=lead)).isoformat()
            cached = as_date(g('Due'))
            if cached and cached.isoformat() != due:
                differ += 1
        elif not kid and as_date(g('Due')):
            due = as_date(g('Due')).isoformat()
        if kid and not key:
            unlinked += 1
        plan.append({'due': due, 'cp': cp, 'team': text(g('Team')), 'kid': kid if key else '', 'lead': lead,
                     'basis': 'End' if basis.lower() == 'end' else 'Start', 'done': text(g('Done')).upper() == 'Y',
                     'ow': text(g('Owner')), 'rule': text(g('Rule')), 'no': text(g('Notes')), 'row': n})
    if unlinked:
        notes.append('%d checkpoint(s) point at a key date ID that is not on the Master tab' % unlinked)
    if differ:
        notes.append('%d checkpoint due date(s) differ from the workbook\'s own saved calculation (open and save it in Excel to refresh)' % differ)
    dates.sort(key=lambda d: (d['s'] or '9999', d['e'], d['id']))
    plan.sort(key=lambda p: (p['due'] or '9999', p['kid'], -(p['lead'] or 0), p['cp'], p['row']))
    return dates, plan, notes


# ---- the lock (the same construction as program-dashboard/build.py)
def crypto():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError:
        stop('cryptography is not installed (python3 -m pip install cryptography).')
    oaep = lambda: padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
    return AESGCM, serialization, oaep


def usable_slot(s):
    try:
        return isinstance(s, dict) and all(isinstance(s.get(k), str) and s[k] for k in ('salt', 'iv', 'sk', 'pk')) and len(d64(s['pk'])) > 200
    except Exception:
        return False


def main(argv):
    if len(argv) < 2 or argv[1].startswith('-'):
        sys.exit(__doc__)
    opt = {'--site': '.', '--finance-vault': '', '--workbook-url': ''}
    i = 2
    while i < len(argv):
        if argv[i] in opt and i + 1 < len(argv):
            opt[argv[i]] = argv[i + 1]; i += 2
        else:
            sys.exit(__doc__)
    site, out = opt['--site'], os.path.join(opt['--site'], 'staff-vault.json')
    dates, plan, notes = read_workbook(argv[1])
    url = opt['--workbook-url'] if opt['--workbook-url'].startswith('https://') else ''
    data = {'v': 1, 'teams': TEAMS, 'workbook': url, 'dates': dates, 'plan': plan}
    plain = json.dumps(data, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8')
    digest = hashlib.sha256(plain).hexdigest()

    old = None
    if os.path.exists(out):
        try:
            old = json.load(open(out, encoding='utf-8'))
            assert isinstance(old.get('slots'), dict) and usable_slot(old['slots'].get('admin'))
        except Exception:
            stop('The existing staff-vault.json could not be read.')
    admin = None
    if opt['--finance-vault']:
        try:
            admin = json.load(open(opt['--finance-vault'], encoding='utf-8'))['slots']['admin']
        except Exception:
            admin = None
        if not usable_slot(admin):
            stop('The Finance Dashboard vault has no usable admin slot.')
    if not admin and not old:
        stop('No admin slot: pass --finance-vault ../program-dashboard/vault.json.')
    slots = dict(old['slots']) if old else {}
    if admin:
        slots['admin'] = admin
    for role, s in slots.items():
        if not usable_slot(s):
            stop('The password slot "%s" is damaged.' % role)

    line = 'staff: %d dates (%d with a date), %d checkpoints | passwords set for: %s' % (
        len(dates), sum(1 for d in dates if d['s']), len(plan), ', '.join(sorted(slots)))
    tail = (' Notes: ' + '; '.join(notes) + '.') if notes else ''
    if old and old.get('digest') == digest and old['slots']['admin'].get('pk') == slots['admin']['pk']:
        print('no change | ' + line + tail)
        return

    AESGCM, serialization, oaep = crypto()
    key, iv = os.urandom(32), os.urandom(12)
    wrapped = {}
    for role, s in slots.items():
        pub = serialization.load_der_public_key(d64(s['pk']))
        wrapped[role] = {k: s[k] for k in ('salt', 'iv', 'sk', 'pk')}
        wrapped[role]['wk'] = e64(pub.encrypt(key, oaep()))
        wrapped[role]['set'] = s.get('set', '')
    changed = not old or old.get('digest') != digest
    vault = {'v': 2, 'kind': 'dusc-staff-calendar', 'kdf': {'name': 'PBKDF2-SHA256', 'iter': ITERATIONS},
             'wrap': 'RSA-OAEP-2048-SHA256', 'cipher': 'AES-256-GCM',
             'content': {'iv': e64(iv), 'ct': e64(AESGCM(key).encrypt(iv, plain, None))}, 'slots': wrapped,
             'digest': digest, 'dataUpdated': now() if changed else old.get('dataUpdated', now()), 'updated': now()}
    body = json.dumps(vault, separators=(',', ':'))

    # Before anything is written: the blob opens with its key, and no cell of the workbook is readable beside it.
    if AESGCM(key).decrypt(d64(vault['content']['iv']), d64(vault['content']['ct']), None) != plain:
        stop('The sealed data did not open again.')
    words = {v for d in dates for v in (d['ev'], d['gr'], d['fam'], d['tg'], d['pe'], d['no'], d['ow'])} | \
            {v for p in plan for v in (p['cp'], p['no'], p['ow'])}
    if any(len(w) >= 8 and w in body for w in words):
        stop('Workbook text was found outside the encrypted blob.')
    tmp = out + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(body)
    os.replace(tmp, out)
    print(('updated' if changed else 'admin password slot refreshed') + ' | ' + line + tail)


if __name__ == '__main__':
    main(sys.argv)
