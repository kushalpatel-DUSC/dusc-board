#!/usr/bin/env python3
"""Build the password-protected copy of the DUSC Weekly Program Dashboard for GitHub Pages.

Usage:  DASH_PASSWORD='...' python3 -I build.py PAGE_HTML DATA_DIR D3_MIN_JS OUT_HTML "Nov 29, 2026"

PAGE_HTML  the dashboard page (the text of files/index.html in the Claude dashboard)
DATA_DIR   the dashboard's data files, one <dataset id>.csv each (counts and totals only)
D3_MIN_JS  d3 v7 (d3.min.js), inlined so the page needs nothing else to draw
OUT_HTML   the page to publish

Everything that comes from the dashboard (its words, its script and its numbers) goes into one
AES-256-GCM blob. The key is derived from the password with PBKDF2-SHA256. The password is read
from the environment and is never written to a file. Nothing in OUT_HTML is readable without it.
"""
import os, sys, csv, json, base64, glob, re
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

ITERATIONS = 600_000
page_path, data_dir, d3_path, out_path, published = sys.argv[1:6]
password = os.environ.get('DASH_PASSWORD', '').strip()
if len(password) < 16: sys.exit('DASH_PASSWORD must be set and at least 16 characters: the encrypted page is public, so the password is the only lock.')

# ---- the dashboard page: markup and styles go in as HTML, its script runs after a small stand-in for the dashboard runtime
page = open(page_path, encoding='utf-8').read()
a, b = page.index('<script>'), page.rindex('</script>')
html = re.sub(r'<meta name="dash-[^>]*>\s*', '', page[:a] + page[b + 9:])
script = page[a + 8:b]

# ---- data: CSV cells are text and an empty cell is null, as the dashboard reads them
data = {}
for f in sorted(glob.glob(os.path.join(data_dir, '*.csv'))):
    rows = list(csv.DictReader(open(f, newline='', encoding='utf-8')))
    data[os.path.basename(f)[:-4]] = [{k: (v if v != '' else None) for k, v in r.items()} for r in rows]

SHIM = r'''
const dash = (() => {
  const DATA = __DATA__, calcs = {}, made = {}, draws = [], before = [];
  const one = ([name, fn]) => document.querySelectorAll('[data-draw="' + name + '"]').forEach((el) => { if (el.closest('[hidden]')) return; try { fn(el); } catch (e) { console.error('draw ' + name, e); } });
  return {
    colors: ['#FA6B0D', '#2F6FD0', '#3DDC97', '#9FB0CC'],
    data(id) {
      if (DATA[id]) return {status: 'ok', data: DATA[id]};
      if (!calcs[id]) return {status: 'error', data: []};
      if (!made[id]) {
        const ins = calcs[id].inputs.map((i) => this.data(i));
        if (ins.some((s) => s.status !== 'ok')) return {status: 'error', data: []};
        try { made[id] = calcs[id].fn(...ins.map((s) => s.data.map((r) => ({...r})))); } catch (e) { console.error('calc ' + id, e); return {status: 'error', data: []}; }
      }
      return {status: 'ok', data: made[id]};
    },
    calc(id, o) { calcs[id] = o; },
    draw(name, fn) { if (fn === undefined) { draws.filter((d) => d[0] === name).forEach(one); return; } draws.push([name, typeof fn === 'function' ? fn : fn.update]); },
    onData(fn) { before.push(fn); },
    setLink(id) { try { history.replaceState(null, '', '#' + id); } catch (e) { /* no history here */ } },
    params() { return {}; }, setParams() {}, resetParams() {},
    run() { before.forEach((f) => { try { f(); } catch (e) { console.error(e); } }); draws.forEach(one); },
  };
})();
'''
RUN = r'''
dash.run();
let waiting = null;
window.addEventListener('resize', () => { clearTimeout(waiting); waiting = setTimeout(() => dash.run(), 150); });
window.addEventListener('beforeprint', () => dash.run());
'''
TOKENS = '''
#dash-root { --color-fg: #0F1F44; --color-fg-muted: #4F6184; --color-bg: #F3F6FB; --color-panel: #FFFFFF; --color-border-line: #D5DEEC; --color-ok: #177245; --color-warn: #9A6700; --color-bad: #B4312B;
  --font-anthropic-sans: 'Instrument Sans', system-ui, -apple-system, 'Segoe UI', sans-serif; --font-anthropic-serif: 'Fraunces', Georgia, 'Times New Roman', serif;
  --cds-font-size-caption: .8rem; --cds-font-size-body: .92rem; --cds-font-size-heading: 1.12rem; --cds-font-size-title: 1.7rem; --cds-font-weight-medium: 600;
  --cds-gap-xs: .3rem; --cds-gap-sm: .5rem; --cds-gap-md: .8rem; --cds-gap-lg: 1.1rem; --cds-gap-xl: 1.9rem; --cds-pad-xs: .3rem; --cds-pad-sm: .5rem; --cds-pad-md: .8rem; --cds-pad-lg: 1.1rem; --cds-pad-xl: 1.6rem; --cds-radius: 10px;
  --cds-chart-muted: #A9B6CC; --cds-chart-grid: #E4EAF3; --cds-chart-axis: #A9B6CC; --cds-chart-reference: #6B7FA3; --cds-text-secondary: #4F6184; --cds-surface-popover: #FFFFFF; --cds-border: #C9D4E5; --cds-shadow-popover: 0 6px 18px rgba(15, 31, 68, .16); }
@media (prefers-color-scheme: dark) { #dash-root { --color-fg: #F2F5FB; --color-fg-muted: #9FB0CC; --color-bg: #07132B; --color-panel: #10224C; --color-border-line: #24396B; --color-ok: #3DDC97; --color-warn: #FFD166; --color-bad: #FF7B88;
  --cds-chart-muted: #56698F; --cds-chart-grid: #1B2E5A; --cds-chart-axis: #56698F; --cds-chart-reference: #9FB0CC; --cds-text-secondary: #9FB0CC; --cds-surface-popover: #13285A; --cds-border: #2E4780; --cds-shadow-popover: 0 6px 18px rgba(0, 0, 0, .45); } }
#dash-root .dash-select { font: inherit; font-size: var(--cds-font-size-caption); color: var(--color-fg); background: var(--color-panel); border: 1px solid var(--color-border-line); border-radius: 8px; padding: .3rem .5rem; }
'''
payload = json.dumps({'css': TOKENS, 'html': html, 'js': SHIM.replace('__DATA__', json.dumps(data, separators=(',', ':'))) + script + RUN}).encode('utf-8')

salt, iv = os.urandom(16), os.urandom(12)
key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS).derive(password.encode('utf-8'))
ct = AESGCM(key).encrypt(iv, payload, None)
e = lambda x: base64.b64encode(x).decode('ascii')
blob = json.dumps({'v': 1, 'kdf': 'PBKDF2-SHA256', 'iter': ITERATIONS, 'salt': e(salt), 'iv': e(iv), 'ct': e(ct)})

SHELL = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="referrer" content="no-referrer">
<title>DUSC Program Dashboard</title>
<link rel="icon" href="../favicon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,500&family=Instrument+Sans:wght@400;500;600&display=swap">
<style>
:root { --bg: #F3F6FB; --panel: #FFFFFF; --fg: #0F1F44; --muted: #4F6184; --line: #D5DEEC; --navy: #013471; --orange: #FA6B0D; --bad: #B4312B; color-scheme: light dark; }
@media (prefers-color-scheme: dark) { :root { --bg: #07132B; --panel: #10224C; --fg: #F2F5FB; --muted: #9FB0CC; --line: #24396B; --bad: #FF7B88; } }
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--bg); color: var(--fg); font-family: 'Instrument Sans', system-ui, -apple-system, 'Segoe UI', sans-serif; line-height: 1.45; }
[hidden] { display: none !important; }
.gate { min-height: 100vh; display: grid; place-items: center; padding: 16px; }
.gate-card { width: min(100%, 26rem); background: var(--panel); border: 1px solid var(--line); border-radius: 14px; overflow: hidden; }
.gate-band { background: var(--navy); color: #fff; padding: 1.3rem 1.4rem; }
.gate-band p { margin: 0 0 .3rem; font-size: .74rem; letter-spacing: .12em; text-transform: uppercase; color: #FF9A52; font-weight: 600; }
.gate-band h1 { margin: 0; font-family: 'Fraunces', Georgia, serif; font-weight: 500; font-size: 1.6rem; line-height: 1.15; text-wrap: balance; }
.gate-body { padding: 1.3rem 1.4rem 1.4rem; display: flex; flex-direction: column; gap: .9rem; }
.gate-body p { margin: 0; color: var(--muted); }
.gate-body label { display: block; font-size: .85rem; font-weight: 600; margin-bottom: .35rem; }
.gate-row { display: flex; gap: .5rem; }
.gate-body input { flex: 1; min-width: 0; font: inherit; padding: .65rem .75rem; border-radius: 9px; border: 1px solid var(--line); background: var(--bg); color: var(--fg); }
.gate-body button { font: inherit; font-weight: 600; padding: .65rem 1.1rem; border-radius: 9px; border: 0; background: var(--orange); color: #1A0D03; cursor: pointer; }
.gate-body button[disabled] { opacity: .6; cursor: progress; }
.gate-body input:focus-visible, .gate-body button:focus-visible, .foot button:focus-visible { outline: 2px solid var(--orange); outline-offset: 2px; }
#gate-msg { color: var(--bad); font-weight: 500; }
.fine { font-size: .8rem; }
.wrap { max-width: 1120px; margin: 0 auto; padding: 16px; }
.foot { max-width: 1120px; margin: 0 auto; padding: 0 16px 28px; color: var(--muted); font-size: .8rem; display: flex; gap: .8rem; align-items: center; flex-wrap: wrap; }
.foot button { font: inherit; color: var(--fg); background: none; border: 1px solid var(--line); border-radius: 99px; padding: .25rem .8rem; cursor: pointer; }
@media print { .foot button { display: none; } }
</style>
</head>
<body>
<main class="gate" id="gate">
  <div class="gate-card">
    <div class="gate-band"><p>Downtown United Soccer Club</p><h1>Weekly Program Dashboard</h1></div>
    <div class="gate-body">
      <p>This page is private. Enter the password to open it.</p>
      <form id="gate-form">
        <label for="pw">Password</label>
        <div class="gate-row"><input id="pw" type="password" autocomplete="current-password" autocapitalize="none" autocorrect="off" spellcheck="false" required><button type="submit" id="go">Open</button></div>
      </form>
      <p id="gate-msg" role="alert" hidden>That password did not open it. Check for a typo and try again.</p>
      <p id="gate-old" role="alert" hidden>This browser cannot open the page. Try a current version of Chrome, Safari, Edge or Firefox.</p>
      <p class="fine">Snapshot published __PUBLISHED__.</p>
    </div>
  </div>
</main>
<div class="wrap" hidden id="wrap"><div id="dash-root"></div></div>
<div class="foot" hidden id="foot"><span>Snapshot published __PUBLISHED__. Figures do not update on this page.</span><button type="button" id="lock">Lock</button></div>
<script>__D3__</script>
<script>
(() => {
  const B = __BLOB__;
  const bytes = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const text = (u8) => { let s = ''; for (let i = 0; i < u8.length; i++) s += String.fromCharCode(u8[i]); return btoa(s); };
  const SLOT = 'dusc-dash-' + B.salt;
  const el = (id) => document.getElementById(id);
  const open = async (raw) => {
    const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt']);
    const plain = await crypto.subtle.decrypt({name: 'AES-GCM', iv: bytes(B.iv)}, key, bytes(B.ct));
    return JSON.parse(new TextDecoder().decode(plain));
  };
  const derive = async (password) => {
    const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(password), 'PBKDF2', false, ['deriveBits']);
    return new Uint8Array(await crypto.subtle.deriveBits({name: 'PBKDF2', salt: bytes(B.salt), iterations: B.iter, hash: 'SHA-256'}, base, 256));
  };
  const show = (p) => {
    const style = document.createElement('style'); style.textContent = p.css; document.head.appendChild(style);
    el('dash-root').innerHTML = p.html;
    el('gate').hidden = true; el('wrap').hidden = false; el('foot').hidden = false;
    new Function('d3', p.js)(window.d3);
  };
  const remember = (raw) => { try { sessionStorage.setItem(SLOT, text(raw)); } catch (e) { /* private window: ask again next time */ } };
  const forget = () => { try { sessionStorage.removeItem(SLOT); } catch (e) { /* nothing kept */ } };
  if (!(window.crypto && crypto.subtle)) { el('gate-old').hidden = false; el('go').disabled = true; return; }
  el('lock').addEventListener('click', () => { forget(); location.reload(); });
  el('gate-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const go = el('go'); go.disabled = true; go.textContent = 'Opening'; el('gate-msg').hidden = true;
    try { const raw = await derive(el('pw').value.trim()); const p = await open(raw); remember(raw); show(p); }
    catch (e) { el('gate-msg').hidden = false; go.disabled = false; go.textContent = 'Open'; el('pw').select(); }
  });
  (async () => {
    let kept = null;
    try { kept = sessionStorage.getItem(SLOT); } catch (e) { kept = null; }
    if (kept) { try { show(await open(bytes(kept))); return; } catch (e) { forget(); } }
    el('pw').focus();
  })();
})();
</script>
</body>
</html>
'''
d3 = open(d3_path, encoding='utf-8').read()
assert '</script' not in d3.lower()
out = SHELL.replace('__PUBLISHED__', published).replace('__BLOB__', blob).replace('__D3__', d3)
open(out_path, 'w', encoding='utf-8').write(out)

# ---- prove nothing readable is left outside the blob
plain_part = out.replace(blob, '')
words = set()
for rows in data.values():
    for r in rows:
        for v in r.values():
            if isinstance(v, str) and (len(v) >= 6) and not re.fullmatch(r'[\d.\-]+', v): words.add(v)
leaks = sorted(w for w in words if w in plain_part)
leaks += [w for w in ('Academy / D League', 'Rec League', 'registrations', 'budget') if w in plain_part.replace(d3, '')]
if leaks: sys.exit('STOP: dashboard words found outside the encrypted blob: %s' % leaks[:8])
print('built', out_path, len(out.encode()), 'bytes | datasets', len(data), '| payload', len(payload), 'bytes | PBKDF2 iterations', ITERATIONS, '| nothing from the dashboard is readable outside the blob')
