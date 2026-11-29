#!/usr/bin/env python3
"""Build the password-protected copy of the DUSC Finance Dashboard for GitHub Pages.

  First time (sets the admin password, writes index.html and vault.json):
      DASH_ADMIN_PASSWORD='...' python3 -I build.py init PAGE_HTML DATA_DIR OUT_DIR "Nov 29, 2026" D3_MIN_JS
  A newer snapshot (keeps every password already set, and needs none of them):
      python3 -I build.py publish PAGE_HTML DATA_DIR OUT_DIR "Dec 6, 2026"
  The page shell alone (index.html: the sign-in, the admin panel and d3; no dashboard content):
      python3 -I build.py shell OUT_DIR D3_MIN_JS

PAGE_HTML  the dashboard page (the text of files/index.html in the Claude dashboard)
DATA_DIR   the dashboard's data files, one <dataset id>.csv each (counts and totals only)
OUT_DIR    this folder (program-dashboard)

How it is locked. vault.json holds the dashboard (its words, script and numbers) as one AES-256-GCM blob
under a random content key. Each password has a slot: an RSA-2048 key pair whose private half is encrypted
with a key derived from the password (PBKDF2-SHA256), plus the content key wrapped to the public half
(RSA-OAEP, SHA-256). So a new snapshot can be published to the public halves without knowing any password,
and nothing in vault.json or index.html is readable without one. Passwords are never written to a file.
"""
import os, sys, csv, json, base64, glob, re, datetime
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding

ITERATIONS = 600_000
e64 = lambda x: base64.b64encode(x).decode('ascii')
d64 = lambda s: base64.b64decode(s)
OAEP = lambda: padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
now = lambda: datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat().replace('+00:00', 'Z')

def make_slot(password, key):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pkcs8 = priv.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    spki = priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    salt, iv = os.urandom(16), os.urandom(12)
    kek = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS).derive(password.encode('utf-8'))
    return {'salt': e64(salt), 'iv': e64(iv), 'sk': e64(AESGCM(kek).encrypt(iv, pkcs8, None)), 'pk': e64(spki), 'wk': e64(priv.public_key().encrypt(key, OAEP())), 'set': now()}

def rewrap(slot, key):
    pub = serialization.load_der_public_key(d64(slot['pk']))
    return {**slot, 'wk': e64(pub.encrypt(key, OAEP()))}

def payload(page_path, data_dir):
    page = open(page_path, encoding='utf-8').read()
    a, b = page.index('<script>'), page.rindex('</script>')
    html = re.sub(r'<meta name="dash-[^>]*>\s*', '', page[:a] + page[b + 9:])
    data = {}
    for f in sorted(glob.glob(os.path.join(data_dir, '*.csv'))):      # CSV cells are text and an empty cell is null, as the dashboard reads them
        rows = list(csv.DictReader(open(f, newline='', encoding='utf-8')))
        data[os.path.basename(f)[:-4]] = [{k: (v if v != '' else None) for k, v in r.items()} for r in rows]
    js = SHIM.replace('__DATA__', json.dumps(data, separators=(',', ':'))) + page[a + 8:b] + RUN
    return json.dumps({'css': TOKENS, 'html': html, 'js': js}).encode('utf-8'), data

def seal(plain, slots, published):
    key, iv = os.urandom(32), os.urandom(12)
    return key, {'v': 2, 'published': published, 'kdf': {'name': 'PBKDF2-SHA256', 'iter': ITERATIONS}, 'wrap': 'RSA-OAEP-2048-SHA256', 'cipher': 'AES-256-GCM',
                 'content': {'iv': e64(iv), 'ct': e64(AESGCM(key).encrypt(iv, plain, None))}, 'slots': slots(key), 'updated': now()}

def check_sealed(text, data, extra=''):
    words = {v for rows in data.values() for r in rows for v in r.values() if isinstance(v, str) and len(v) >= 6 and not re.fullmatch(r'[\d.\-]+', v)}
    leaks = sorted(w for w in words if w in text) + [w for w in ('Academy / D League', 'Rec League', 'registrations', 'budget') if w in text.replace(extra, '')]
    if leaks: sys.exit('STOP: dashboard words found outside the encrypted blob: %s' % leaks[:8])

# The dashboard's script expects the dashboard runtime. This small stand-in gives it the same calls over the data sealed with it.
SHIM = r'''
const dash = (() => {
  const DATA = __DATA__, calcs = {}, made = {}, draws = [], before = [], picks = {};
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
    params() { return picks; }, setParams(o) { Object.assign(picks, o || {}); setTimeout(() => this.run(), 0); }, resetParams() { Object.keys(picks).forEach((k) => { delete picks[k]; }); setTimeout(() => this.run(), 0); },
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

SHELL = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow, noarchive">
<meta name="referrer" content="no-referrer">
<title>DUSC Finance Dashboard</title>
<link rel="icon" href="../favicon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,500&family=Instrument+Sans:wght@400;500;600&display=swap">
<style>
:root { --bg: #F3F6FB; --panel: #FFFFFF; --fg: #0F1F44; --muted: #4F6184; --line: #D5DEEC; --navy: #013471; --orange: #FA6B0D; --bad: #B4312B; --ok: #177245; color-scheme: light dark; }
@media (prefers-color-scheme: dark) { :root { --bg: #07132B; --panel: #10224C; --fg: #F2F5FB; --muted: #9FB0CC; --line: #24396B; --bad: #FF7B88; --ok: #3DDC97; } }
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
.gate-body p, .admin p { margin: 0; color: var(--muted); }
label { display: block; font-size: .85rem; font-weight: 600; margin-bottom: .35rem; }
.row { display: flex; gap: .5rem; flex-wrap: wrap; }
input[type=password], input[type=text] { flex: 1; min-width: 12rem; font: inherit; padding: .65rem .75rem; border-radius: 9px; border: 1px solid var(--line); background: var(--bg); color: var(--fg); }
button { font: inherit; cursor: pointer; }
.go { font-weight: 600; padding: .65rem 1.1rem; border-radius: 9px; border: 0; background: var(--orange); color: #1A0D03; }
.quiet { color: var(--fg); background: none; border: 1px solid var(--line); border-radius: 9px; padding: .6rem .9rem; }
button[disabled] { opacity: .6; cursor: progress; }
input:focus-visible, button:focus-visible { outline: 2px solid var(--orange); outline-offset: 2px; }
.bad { color: var(--bad) !important; font-weight: 500; } .good { color: var(--ok) !important; font-weight: 500; }
.fine { font-size: .8rem; }
.wrap { max-width: 1120px; margin: 0 auto; padding: 16px; }
.foot { max-width: 1120px; margin: 0 auto; padding: 0 16px 20px; color: var(--muted); font-size: .8rem; display: flex; gap: .6rem; align-items: center; flex-wrap: wrap; }
.foot button { color: var(--fg); background: none; border: 1px solid var(--line); border-radius: 99px; padding: .25rem .8rem; }
.admin { max-width: 1120px; margin: 0 auto 28px; padding: 0 16px; }
.admin-card { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 1.2rem 1.3rem; display: flex; flex-direction: column; gap: 1.3rem; }
.admin h2 { margin: 0; font-family: 'Fraunces', Georgia, serif; font-weight: 500; font-size: 1.3rem; }
.admin h3 { margin: 0 0 .2rem; font-size: 1rem; }
.admin section { display: flex; flex-direction: column; gap: .6rem; padding-top: 1.1rem; border-top: 1px solid var(--line); }
.admin section:first-of-type { border-top: 0; padding-top: 0; }
@media print { .foot button, .admin { display: none; } }
</style>
</head>
<body>
<main class="gate" id="gate">
  <div class="gate-card">
    <div class="gate-band"><p>Downtown United Soccer Club</p><h1>DUSC Finance Dashboard</h1></div>
    <div class="gate-body">
      <p>This page is private. Enter the password to open it.</p>
      <form id="gate-form">
        <label for="pw">Password</label>
        <div class="row"><input id="pw" type="password" autocomplete="current-password" autocapitalize="none" autocorrect="off" spellcheck="false" required><button type="submit" class="go" id="go">Open</button></div>
      </form>
      <p id="gate-msg" class="bad" role="alert" hidden></p>
      <p class="fine" id="gate-date" hidden>Snapshot published <span class="published"></span>.</p>
    </div>
  </div>
</main>
<div class="wrap" hidden id="wrap"><div id="dash-root"></div></div>
<div class="foot" hidden id="foot"><span>Snapshot published <span class="published"></span>. Figures do not update on this page.</span><button type="button" id="lock">Lock</button><button type="button" id="admin-open" hidden>Admin</button></div>
<div class="admin" hidden id="admin">
  <div class="admin-card">
    <h2>Admin</h2>
    <section>
      <h3>Board password</h3>
      <p id="board-status"></p>
      <p>Board members open this page with this password. They see the dashboard and nothing on this panel. Saving a new one stops the old one working.</p>
      <div><label for="board-pw">New board password</label>
        <div class="row"><input id="board-pw" type="password" autocomplete="new-password" autocapitalize="none" autocorrect="off" spellcheck="false"><button type="button" class="quiet" id="board-show">Show</button><button type="button" class="quiet" id="board-suggest">Suggest one</button></div></div>
      <p class="fine">At least 12 characters. A short sentence or a few unrelated words works well. The locked page is public, so a short password could be guessed by a computer.</p>
      <div class="row"><button type="button" class="go" id="board-save">Save board password</button><button type="button" class="quiet" id="board-off" hidden>Turn off board access</button></div>
      <p id="board-msg" role="status" hidden></p>
    </section>
    <section>
      <h3>Admin password</h3>
      <p>Your own password for this page. It opens the dashboard and this panel.</p>
      <div><label for="admin-pw">New admin password</label>
        <div class="row"><input id="admin-pw" type="password" autocomplete="new-password" autocapitalize="none" autocorrect="off" spellcheck="false"><button type="button" class="quiet" id="admin-show">Show</button></div></div>
      <p class="fine">At least 16 characters. There is no reset: if it is lost, the page has to be rebuilt.</p>
      <div class="row"><button type="button" class="go" id="admin-save">Save admin password</button></div>
      <p id="admin-msg" role="status" hidden></p>
    </section>
    <section>
      <h3>Saving to GitHub</h3>
      <p id="token-status"></p>
      <div id="token-box" hidden><label for="token">GitHub token</label>
        <div class="row"><input id="token" type="password" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false"><button type="button" class="quiet" id="token-save">Use this token</button></div>
        <p class="fine">The same kind of token the Action Board uses: fine-grained, this repository only, Contents read and write. It stays in this browser.</p></div>
    </section>
  </div>
</div>
<script>__D3__</script>
<script>
(() => {
  const CFG = {owner: 'kushalpatel-DUSC', repo: 'dusc-board', branch: 'main', path: 'program-dashboard/vault.json', tokenKey: 'dusc-board-gh-token', repoKey: 'dusc-board-gh-repo'};
  const KEPT = 'dusc-dash-session', RSA = {name: 'RSA-OAEP', hash: 'SHA-256'};
  const el = (id) => document.getElementById(id);
  const enc = new TextEncoder(), dec = new TextDecoder();
  const bytes = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const b64 = (buf) => { const u8 = new Uint8Array(buf); let s = ''; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); };
  const rand = (n) => crypto.getRandomValues(new Uint8Array(n));
  const say = (id, words, cls) => { const p = el(id); p.textContent = words; p.className = cls || ''; p.hidden = !words; };
  let VAULT = null, SESSION = null;      // SESSION: {role, key, plain} once the page is open

  const repo = () => { let r = {owner: CFG.owner, repo: CFG.repo, branch: CFG.branch}; try { const s = JSON.parse(localStorage.getItem(CFG.repoKey) || 'null'); if (s && s.owner && s.repo) r = {...r, ...s}; } catch (e) { /* defaults */ } return r; };
  const token = () => { try { return localStorage.getItem(CFG.tokenKey) || null; } catch (e) { return null; } };

  // ---- reading: the vault is public and unreadable without a password
  const loadVault = async () => {
    const r = repo(), t = Date.now();
    for (const u of ['https://raw.githubusercontent.com/' + [r.owner, r.repo, r.branch].map(encodeURIComponent).join('/') + '/' + CFG.path + '?t=' + t, 'vault.json?t=' + t]) {
      try { const res = await fetch(u, {cache: 'no-store'}); if (res.ok) { const v = await res.json(); if (v && v.content && v.slots && v.slots.admin) return v; } } catch (e) { /* try the next place */ }
    }
    throw new Error('vault');
  };
  const aes = (raw, use) => crypto.subtle.importKey('raw', raw, 'AES-GCM', false, use);
  const fromPassword = async (password, salt) => {
    const base = await crypto.subtle.importKey('raw', enc.encode(password), 'PBKDF2', false, ['deriveBits']);
    return new Uint8Array(await crypto.subtle.deriveBits({name: 'PBKDF2', salt, iterations: VAULT.kdf.iter, hash: 'SHA-256'}, base, 256));
  };
  const openSlot = async (password, slot) => {
    const pkcs8 = await crypto.subtle.decrypt({name: 'AES-GCM', iv: bytes(slot.iv)}, await aes(await fromPassword(password, bytes(slot.salt)), ['decrypt']), bytes(slot.sk));   // fails on a wrong password
    const priv = await crypto.subtle.importKey('pkcs8', pkcs8, RSA, false, ['decrypt']);
    return new Uint8Array(await crypto.subtle.decrypt({name: 'RSA-OAEP'}, priv, bytes(slot.wk)));
  };
  const openContent = async (key) => new Uint8Array(await crypto.subtle.decrypt({name: 'AES-GCM', iv: bytes(VAULT.content.iv)}, await aes(key, ['decrypt']), bytes(VAULT.content.ct)));
  const unlock = async (password) => {
    for (const role of ['admin', 'board']) {
      const slot = VAULT.slots[role]; if (!slot) continue;
      let key; try { key = await openSlot(password, slot); } catch (e) { continue; }
      return {role, key, plain: await openContent(key)};
    }
    throw new Error('password');
  };

  // ---- writing (admin only): a new content key every time, so a replaced password opens nothing that is saved from then on
  const makeSlot = async (password, key) => {
    const pair = await crypto.subtle.generateKey({name: 'RSA-OAEP', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256'}, true, ['encrypt', 'decrypt']);
    const salt = rand(16), iv = rand(12);
    const sk = await crypto.subtle.encrypt({name: 'AES-GCM', iv}, await aes(await fromPassword(password, salt), ['encrypt']), await crypto.subtle.exportKey('pkcs8', pair.privateKey));
    return {salt: b64(salt), iv: b64(iv), sk: b64(sk), pk: b64(await crypto.subtle.exportKey('spki', pair.publicKey)), wk: b64(await crypto.subtle.encrypt({name: 'RSA-OAEP'}, pair.publicKey, key)), set: new Date().toISOString()};
  };
  const rewrap = async (slot, key) => ({...slot, wk: b64(await crypto.subtle.encrypt({name: 'RSA-OAEP'}, await crypto.subtle.importKey('spki', bytes(slot.pk), RSA, false, ['encrypt']), key))});
  const rebuild = async (change) => {
    const key = rand(32), iv = rand(12), slots = {};
    const ct = await crypto.subtle.encrypt({name: 'AES-GCM', iv}, await aes(key, ['encrypt']), SESSION.plain);
    slots.admin = change.admin ? await makeSlot(change.admin, key) : await rewrap(VAULT.slots.admin, key);
    if (change.board) slots.board = await makeSlot(change.board, key);
    else if (change.board === undefined && VAULT.slots.board) slots.board = await rewrap(VAULT.slots.board, key);
    return {key, vault: {...VAULT, content: {iv: b64(iv), ct: b64(ct)}, slots, updated: new Date().toISOString()}};
  };
  const github = async (method, body) => {
    const r = repo();
    const url = 'https://api.github.com/repos/' + encodeURIComponent(r.owner) + '/' + encodeURIComponent(r.repo) + '/contents/' + CFG.path + (method === 'GET' ? '?ref=' + encodeURIComponent(r.branch) : '');
    let res;
    try { res = await fetch(url, {method, cache: 'no-store', headers: {'Authorization': 'Bearer ' + token(), 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json'}, body: body ? JSON.stringify({...body, branch: r.branch}) : undefined}); }
    catch (e) { const n = new Error('offline'); n.code = 'offline'; throw n; }
    if (!res.ok) { const n = new Error('github ' + res.status); n.code = res.status; throw n; }
    return res.json();
  };
  const save = async (change, message) => {
    if (!token()) { const n = new Error('token'); n.code = 'token'; throw n; }
    const live = await github('GET');
    const current = JSON.parse(dec.decode(bytes(String(live.content || '').replace(/\s/g, ''))));
    if (!current.content || current.content.iv !== VAULT.content.iv) { const n = new Error('stale'); n.code = 'stale'; throw n; }
    const next = await rebuild(change);
    await github('PUT', {message, sha: live.sha, content: b64(enc.encode(JSON.stringify(next.vault)))});
    VAULT = next.vault; SESSION.key = next.key; keep();
  };
  const why = (e) => {
    const c = e && e.code;
    if (c === 'token') return 'This browser has no GitHub token yet. Add one under Saving to GitHub, below.';
    if (c === 'stale') return 'A newer snapshot was published after you opened this page. Reload, sign in again, then save.';
    if (c === 'offline') return 'Could not reach GitHub. Check the connection and try again.';
    if (c === 401) return 'GitHub did not accept this browser\'s token. Paste a working one under Saving to GitHub, below.';
    if (c === 403 || c === 404) return 'GitHub refused the save. The token needs Contents read and write on the dusc-board repository.';
    if (c === 409 || c === 422) return 'The page changed while you were saving. Reload and try again.';
    return 'The save did not go through. Nothing was changed.';
  };

  // ---- the page
  const keep = () => { try { sessionStorage.setItem(KEPT, JSON.stringify({role: SESSION.role, key: b64(SESSION.key), iv: VAULT.content.iv})); } catch (e) { /* private window: ask again next time */ } };
  const forget = () => { try { sessionStorage.removeItem(KEPT); } catch (e) { /* nothing kept */ } };
  const day = (iso) => { try { return new Date(iso).toLocaleDateString(undefined, {year: 'numeric', month: 'short', day: 'numeric'}); } catch (e) { return ''; } };
  const status = () => {
    const b = VAULT.slots.board;
    el('board-status').textContent = b ? 'A board password is set (' + day(b.set) + ').' : 'No board password yet. Only the admin password opens this page.';
    el('board-off').hidden = !b; el('board-off').textContent = 'Turn off board access'; el('board-off').dataset.sure = '';
    const t = token();
    el('token-status').textContent = t ? 'This browser is connected to GitHub with the Action Board\'s token, so saving works here.' : 'This browser has no GitHub token, so it cannot save. Paste one here, or use the browser where the Action Board is connected.';
    el('token-box').hidden = !!t;
  };
  const show = (session) => {
    SESSION = session;
    const p = JSON.parse(dec.decode(session.plain));
    const style = document.createElement('style'); style.textContent = p.css; document.head.appendChild(style);
    el('dash-root').innerHTML = p.html;
    el('gate').hidden = true; el('wrap').hidden = false; el('foot').hidden = false;
    el('admin-open').hidden = session.role !== 'admin';
    new Function('d3', p.js)(window.d3);
  };
  const busy = (btn, on, label) => { btn.disabled = on; if (label) btn.textContent = label; };
  const act = async (btn, idle, working, msg, change, message, done) => {
    busy(btn, true, working); say(msg, '');
    try { await save(change, message); say(msg, done, 'good'); el('board-pw').value = ''; el('admin-pw').value = ''; status(); }
    catch (e) { say(msg, why(e), 'bad'); if (e && (e.code === 'token' || e.code === 401)) { el('token-box').hidden = false; } }
    busy(btn, false, idle);
  };

  if (!(window.crypto && crypto.subtle)) { say('gate-msg', 'This browser cannot open the page. Try a current version of Chrome, Safari, Edge or Firefox.', 'bad'); el('go').disabled = true; return; }
  el('lock').addEventListener('click', () => { forget(); location.reload(); });
  el('admin-open').addEventListener('click', () => { const a = el('admin'); a.hidden = !a.hidden; if (!a.hidden) { status(); a.scrollIntoView({behavior: 'smooth', block: 'start'}); } });
  for (const [btn, input] of [['board-show', 'board-pw'], ['admin-show', 'admin-pw']]) el(btn).addEventListener('click', () => { const i = el(input), on = i.type === 'password'; i.type = on ? 'text' : 'password'; el(btn).textContent = on ? 'Hide' : 'Show'; });
  el('board-suggest').addEventListener('click', () => { const a = 'abcdefghjkmnpqrstuvwxyz23456789', r = rand(15); let s = ''; for (let i = 0; i < 15; i++) { s += a[r[i] % a.length]; if (i % 5 === 4 && i < 14) s += '-'; } el('board-pw').value = s; el('board-pw').type = 'text'; el('board-show').textContent = 'Hide'; });
  el('board-save').addEventListener('click', () => {
    const pw = el('board-pw').value.trim();
    if (pw.length < 12) { say('board-msg', 'Use at least 12 characters.', 'bad'); return; }
    act(el('board-save'), 'Save board password', 'Saving', 'board-msg', {board: pw}, 'Finance dashboard: set the board password', 'Saved. Give the board this password. It can take a few minutes to start working, and the old one stops.');
  });
  el('board-off').addEventListener('click', () => {
    const b = el('board-off');
    if (!b.dataset.sure) { b.dataset.sure = '1'; b.textContent = 'Press again to turn it off'; return; }
    act(b, 'Turn off board access', 'Saving', 'board-msg', {board: null}, 'Finance dashboard: turn off board access', 'Board access is off. Only the admin password opens this page now.');
  });
  el('admin-save').addEventListener('click', () => {
    const pw = el('admin-pw').value.trim();
    if (pw.length < 16) { say('admin-msg', 'Use at least 16 characters.', 'bad'); return; }
    act(el('admin-save'), 'Save admin password', 'Saving', 'admin-msg', {admin: pw}, 'Finance dashboard: change the admin password', 'Saved. Use the new admin password from now on.');
  });
  el('token-save').addEventListener('click', () => { const t = el('token').value.trim(); if (!t) return; try { localStorage.setItem(CFG.tokenKey, t); } catch (e) { /* cannot keep it */ } el('token').value = ''; status(); });
  el('gate-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!VAULT) return;
    busy(el('go'), true, 'Opening'); say('gate-msg', '');
    try { const s = await unlock(el('pw').value.trim()); el('pw').value = ''; show(s); keep(); }
    catch (e) { say('gate-msg', 'That password did not open it. Check for a typo and try again.', 'bad'); busy(el('go'), false, 'Open'); el('pw').select(); }
  });
  (async () => {
    busy(el('go'), true);
    try { VAULT = await loadVault(); } catch (e) { say('gate-msg', 'The page could not load. Check the connection and reload.', 'bad'); return; }
    document.querySelectorAll('.published').forEach((s) => { s.textContent = VAULT.published || ''; }); el('gate-date').hidden = !VAULT.published;
    let kept = null;
    try { kept = JSON.parse(sessionStorage.getItem(KEPT) || 'null'); } catch (e) { kept = null; }
    if (kept && kept.iv === VAULT.content.iv) { try { const key = bytes(kept.key); show({role: kept.role === 'admin' ? 'admin' : 'board', key, plain: await openContent(key)}); return; } catch (e) { forget(); } }
    busy(el('go'), false); el('pw').focus();
  })();
})();
</script>
</body>
</html>
'''

def write_shell(out_dir, d3_path):
    d3 = open(d3_path, encoding='utf-8').read()
    assert '</script' not in d3.lower()
    open(os.path.join(out_dir, 'index.html'), 'w', encoding='utf-8').write(SHELL.replace('__D3__', d3))
    return d3

mode = sys.argv[1] if len(sys.argv) > 1 else ''
if mode == 'shell':
    out_dir, d3_path = sys.argv[2:4]
    write_shell(out_dir, d3_path); print('wrote', os.path.join(out_dir, 'index.html'))
elif mode in ('init', 'publish'):
    page_path, data_dir, out_dir, published = sys.argv[2:6]
    plain, data = payload(page_path, data_dir)
    vault_path = os.path.join(out_dir, 'vault.json')
    if mode == 'init':
        password = os.environ.get('DASH_ADMIN_PASSWORD', '').strip()
        if len(password) < 16: sys.exit('DASH_ADMIN_PASSWORD must be set and at least 16 characters: the locked page is public, so the password is the only lock.')
        key, vault = seal(plain, lambda k: {'admin': make_slot(password, k)}, published)
        check_sealed(SHELL, data)
        write_shell(out_dir, sys.argv[6])
    else:
        old = json.load(open(vault_path, encoding='utf-8'))
        key, vault = seal(plain, lambda k: {role: rewrap(slot, k) for role, slot in old['slots'].items()}, published)
    text = json.dumps(vault, separators=(',', ':'))
    check_sealed(text, data)
    open(vault_path, 'w', encoding='utf-8').write(text)
    print(mode, '| vault.json', len(text), 'bytes | datasets', len(data), '| passwords set for:', ', '.join(vault['slots']), '| nothing from the dashboard is readable outside the blob')
else:
    sys.exit(__doc__)
