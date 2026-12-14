#!/usr/bin/env python3
"""Turn the DUSC master calendar workbook into the public calendar files.

Usage
  python3 scripts/build_from_master.py <master.xlsx> --site .       (run inside calendar/)
      writes data/families.json, data/coaches.json, data/volunteers.json, data/version.json,
      families.ics, coaches.ics and volunteers.ics

<master.xlsx> is "DUSC Master Calendar 2026-27.xlsx" exactly as Google Drive gives it. Pass the downloaded
file; never retype or summarise it. Needs openpyxl (python3 -m pip install openpyxl).

The workbook's "Master" tab has one row per date. This script reads only these columns:
Start, End, Event, Program, Group / team, Status, Family-facing text, ID and the audience columns
Coaches, Vol. coaches and Parents. A row is published on an audience's page when
  - that audience's column holds Y (Parents rows are always shown to Coaches too),
  - it has a Start date, and
  - its Status is not Review, Estimate, To schedule or Cancelled.
A row with Status Draft is never shown on the family page (the rule the earlier family page used); on the
coaches and volunteer coaches pages it is shown and marked Tentative.

What never leaves the workbook: Owner, People involved, Internal notes, Source, Target, and every row
tagged only for Ops, Finance, Board or Marketing. This repository is public, so those stay out of it.

The script checks every date, writes nothing when the workbook looks incomplete, and prints one line.
"no change" means the published files already match the workbook.
"""
import datetime, hashlib, json, os, sys

NEED = ['Start', 'End', 'Event', 'Program', 'Group / team', 'Status', 'Family-facing text', 'ID',
        'Coaches', 'Vol. coaches', 'Parents']
HELD = {'review', 'estimate', 'to schedule', 'cancelled'}
SECTION = {'Club-wide': 'General', 'Academy': 'Academy', 'Rec League': 'Rec League', 'Classes': 'Classes', 'Camps': 'Camps'}
SEC_ORDER = ['General', 'Academy', 'Rec League', 'Classes', 'Camps', 'Major Events']
PAGES = {  # page key -> (file stem, calendar name, audience columns that put a row on it, show Draft rows as Tentative)
    'families': ('families', 'DUSC Club Calendar', ['Parents'], False),
    'coaches': ('coaches', 'DUSC Coaches Calendar', ['Coaches', 'Parents'], True),
    'volunteers': ('volunteers', 'DUSC Volunteer Coaches Calendar', ['Vol. coaches'], True),
}
MIN_ROWS, MIN_DATED = 120, 80


def stop(msg):
    print(msg + ' Nothing written.')
    sys.exit(2)


def as_date(v):
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    return None


def read_master(path):
    try:
        import openpyxl
    except ImportError:
        stop('openpyxl is not installed (python3 -m pip install openpyxl).')
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # not a workbook, or cut short in the download
        stop('%s could not be opened as an Excel workbook (%s).' % (path, type(e).__name__))
    if 'Master' not in wb.sheetnames:
        stop('The workbook has no "Master" tab.')
    it = wb['Master'].iter_rows(values_only=True)
    head = [str(c).strip() if c is not None else '' for c in next(it)]
    missing = [h for h in NEED if h not in head]
    if missing:
        stop('The Master tab is missing the column(s) %s.' % ', '.join(missing))
    ix = {h: head.index(h) for h in NEED}
    rows, problems, seen = [], [], {}
    for n, r in enumerate(it, start=2):
        g = lambda h: r[ix[h]] if ix[h] < len(r) else None
        event = str(g('Event') or '').strip()
        if not event:
            continue
        start_raw, end_raw = g('Start'), g('End')
        start, end = as_date(start_raw), as_date(end_raw)
        if start_raw not in (None, '') and not start:
            problems.append('row %d: Start "%s" is not a date; row left out' % (n, str(start_raw)[:20])); continue
        if end_raw not in (None, '') and not end:
            problems.append('row %d: End "%s" is not a date; treated as a one-day row' % (n, str(end_raw)[:20]))
        if start:
            end = end or start
            if end < start:
                problems.append('row %d: End is before Start; treated as a one-day row' % n); end = start
            if not (2026 <= start.year <= 2029):
                problems.append('row %d: Start year %d looks wrong; row left out' % (n, start.year)); continue
        rid = g('ID')
        rid = str(int(rid)) if isinstance(rid, (int, float)) else str(rid or '').strip()
        if not rid:
            rid = 'x' + hashlib.sha1(('%s|%s' % (start, event)).encode()).hexdigest()[:10]
            problems.append('row %d: no ID (give it the next ID on the Guide tab)' % n)
        if rid in seen:
            stop('Rows %d and %d share the ID %s; each row needs its own.' % (seen[rid], n, rid))
        seen[rid] = n
        yes = lambda h: str(g(h) or '').strip().upper() == 'Y'
        program = str(g('Program') or '').strip()
        rows.append(dict(id=rid, start=start, end=end, event=event, program=program,
                         group=str(g('Group / team') or '').strip(), status=str(g('Status') or '').strip(),
                         family=str(g('Family-facing text') or '').strip(),
                         aud={h for h in ('Coaches', 'Vol. coaches', 'Parents') if yes(h)}))
    return rows, problems


def feed_title(r):
    """Calendar-app title: the family-facing text, or the event with its program so it reads on its own."""
    if r['family']:
        t = r['family']
    elif r['program'] in ('', 'Club-wide') or r['event'].lower().startswith(r['program'].lower()):
        t = r['event']
    elif r['program'] in ('Academy', 'Rec League', 'Classes', 'Camps') and r['group'] and not r['event'].lower().startswith(r['group'].lower()):
        t = '%s · %s: %s' % (r['program'], r['group'], r['event'])
    else:
        t = '%s: %s' % (r['program'], r['event'])
    if r['tentative'] and 'tentative' not in t.lower() and 'proposed' not in t.lower():
        t += ' (tentative)'
    return t


def public_events(rows, cols, drafts):
    out = []
    for r in rows:
        if not r['start'] or r['status'].lower() in HELD or not (r['aud'] & set(cols)):
            continue
        r = dict(r, tentative=r['status'].lower() in ('draft', 'tentative'))
        if r['tentative'] and not drafts:
            continue
        section = SECTION.get(r['program'], 'Major Events')
        group = '' if r['program'] == 'Club-wide' else r['group']
        out.append(dict(id=r['id'], section=section, group=group, title=r['family'] or r['event'],
                        start=r['start'].isoformat(), end=r['end'].isoformat(), tentative=r['tentative'],
                        _feed=feed_title(r)))
    out.sort(key=lambda e: (e['start'], e['end'], SEC_ORDER.index(e['section']), e['title']))
    for i, e in enumerate(out):
        e['order'] = i
    return out


def ics(events, name, stamp, seq):
    def esc(t):
        return str(t).replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r', '').replace('\n', '\\n')

    def fold(line):
        b, parts = line.encode('utf-8'), []
        while len(b) > 75:
            cut = 75
            while (b[cut] & 0xC0) == 0x80:
                cut -= 1
            parts.append(b[:cut].decode('utf-8')); b = b' ' + b[cut:]
        parts.append(b.decode('utf-8'))
        return '\r\n'.join(parts)

    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//DUSC//Club Calendar//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
             'X-WR-CALNAME:' + esc(name), 'X-WR-TIMEZONE:America/New_York', 'REFRESH-INTERVAL;VALUE=DURATION:PT12H',
             'X-PUBLISHED-TTL:PT12H']
    for e in events:
        s, en = datetime.date.fromisoformat(e['start']), datetime.date.fromisoformat(e['end'])
        if (en - s).days > 13 and e['section'] != 'General':     # long spans: a start marker and an end marker
            parts = [(e['id'] + '-start', e['_feed'] + ' starts', s, s), (e['id'] + '-end', e['_feed'] + ' ends', en, en)]
        else:
            parts = [(e['id'], e['_feed'], s, en)]
        desc = e['section'] + (' · ' + e['group'] if e['group'] else '') + ('\nTentative: this date is not final.' if e['tentative'] else '')
        for uid, title, a, b in parts:
            lines += ['BEGIN:VEVENT', 'UID:dusc-%s@dusc.net' % uid, 'DTSTAMP:' + stamp, 'LAST-MODIFIED:' + stamp, 'SEQUENCE:%d' % seq,
                      'DTSTART;VALUE=DATE:' + a.strftime('%Y%m%d'), 'DTEND;VALUE=DATE:' + (b + datetime.timedelta(days=1)).strftime('%Y%m%d'),
                      'SUMMARY:' + esc(title), 'DESCRIPTION:' + esc(desc), 'CATEGORIES:' + esc(e['section']),
                      'STATUS:' + ('TENTATIVE' if e['tentative'] else 'CONFIRMED'), 'TRANSP:TRANSPARENT', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    return '\r\n'.join(fold(l) for l in lines) + '\r\n'


def write(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)


def main():
    if len(sys.argv) < 2:
        stop('Usage: build_from_master.py <master.xlsx> --site <dir>.')
    src = sys.argv[1]
    site = sys.argv[sys.argv.index('--site') + 1] if '--site' in sys.argv else '.'
    rows, problems = read_master(src)
    dated = [r for r in rows if r['start']]
    if len(rows) < MIN_ROWS or len(dated) < MIN_DATED:
        stop('Only %d rows (%d with a date) were read from %s; the master has about 215. Check that the whole workbook was downloaded.' % (len(rows), len(dated), src))
    views = {k: public_events(rows, cols, drafts) for k, (_, _, cols, drafts) in PAGES.items()}
    if not views['families']:
        stop('No row is marked for Parents; the family calendar would be empty.')
    payload = {k: [{f: e[f] for f in ('id', 'section', 'group', 'title', 'start', 'end', 'tentative', 'order')} for e in v] for k, v in views.items()}
    feeds = {k: [(e['id'], e['_feed']) for e in v] for k, v in views.items()}
    v = hashlib.sha1(json.dumps([payload, feeds], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]
    vpath = os.path.join(site, 'data', 'version.json')
    old = {}
    if os.path.exists(vpath):
        try:
            old = json.load(open(vpath))
        except ValueError:
            old = {}
    counts = ', '.join('%s %d' % (k, len(x)) for k, x in views.items())
    note = (' Notes: ' + '; '.join(problems[:8]) + ('; and %d more' % (len(problems) - 8) if len(problems) > 8 else '')) if problems else ''
    if old.get('v') == v and all(os.path.exists(os.path.join(site, PAGES[k][0] + '.ics')) for k in PAGES):
        print('no change (%d rows read; published: %s).%s' % (len(rows), counts, note))
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp, updated = now.strftime('%Y%m%dT%H%M%SZ'), now.strftime('%Y-%m-%dT%H:%M:%SZ')
    seq = int((now - datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)).total_seconds() // 60)
    os.makedirs(os.path.join(site, 'data'), exist_ok=True)
    for k, (stem, name, _, _) in PAGES.items():
        write(os.path.join(site, 'data', stem + '.json'), json.dumps({'events': payload[k], 'meta': {'total': len(payload[k]), 'updatedAt': updated}}, ensure_ascii=False, indent=1) + '\n')
        write(os.path.join(site, stem + '.ics'), ics(views[k], name, stamp, seq))
    write(vpath, json.dumps({'updatedAt': updated, 'v': v}, indent=1) + '\n')
    print('published %s from %d rows (%d with a date).%s' % (counts, len(rows), len(dated), note))


if __name__ == '__main__':
    main()
