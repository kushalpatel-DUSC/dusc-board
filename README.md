# DUSC Action Board — data

This private repo is the database for the DUSC Action Board (the page at dusc.netlify.app).

- `data/cards.json` — to-dos, keyed by card id. Statuses: todo · doing · waiting · done.
- `data/notes.json` — digests of KP's Drive meeting notes.
- `data/inbox.json` — email threads that need KP, from the two-hour sweep.
- `data/meetings.json` — upcoming calendar events with prep and agendas (key = Google event id).
- `data/series.json` — recurring meeting groups: where things stand, running notes.
- `data/meta.json` — `sync` (morning Drive sync) and `inbox` (email sweep) status and the state-of-play summary.
- `scripts/apply_ops.py` — applies a list of changes to the data files, with guards so an automated sync never overwrites something KP changed by hand.

The page writes directly to `data/*.json` with a fine-grained token (Contents: read & write). The scheduled tasks clone the repo, run `apply_ops.py`, commit and push.

## Hosting

`index.html` at the top of this repo is the board. It reads the live data in `data/` straight from
GitHub, so anyone with the link sees the current board with no sign-in. A device only needs a GitHub
token (Contents: read and write on this repo) to make changes; it is pasted once into the board's
"Connect to edit" box and kept in that browser.

## Finance dashboard (password protected)

`program-dashboard/` is a snapshot of the DUSC Finance Dashboard (Overview, Academy / D League, Rosters, New players,
Rec and Classes registrations). It holds counts and totals only, no player or family names.

- `index.html` is the page shell: the sign-in, the admin panel and the d3 charting library. It holds no dashboard content.
- `vault.json` holds the dashboard as one AES-256-GCM blob. Each password has a slot: an RSA-2048 key pair whose private
  half is encrypted with a key derived from the password (PBKDF2-SHA256, 600,000 rounds), and the content key wrapped to
  the public half. Nothing in this folder is readable without a password, and no password is stored in this repo.
- Two passwords: the **admin** password (KP) opens the dashboard and an Admin panel; the **board** password, which the
  admin creates or replaces on that panel, opens the dashboard only. Saving from the panel re-encrypts the dashboard under
  a new key and commits `vault.json` with the GitHub token this browser already holds for the Action Board.
- `build.py publish` writes a newer snapshot to the same passwords without knowing them. `build.py init` starts over with
  a new admin password (`DASH_ADMIN_PASSWORD` in the environment).
- The sign-in page is built from `shell.src.html` by `make_shell.py`. Change the page there, not in `build.py`: the weekly
  task checks `build.py` before running it. After `build.py init`, run `make_shell.py` once more, because init writes the
  older page kept inside `build.py`.
- The page takes the newest copy of `vault.json` it can reach: the raw file, the Pages copy and GitHub's API, which every
  browser asks directly (with the token where the browser holds one). A saved password then works within moments. After a
  save the Admin panel checks the new board password and says when other browsers are getting the new version.

- `daily_refresh.py` is the daily finance task's script (no data in it). Each morning the task refreshes the dashboard's
  payout, deposit and registration datasets from the PlayMetrics exports, including the one-day files in the dated
  subfolders, then republishes `vault.json` here with `build.py publish`. The task checks both scripts' checksums before
  running them, so a change to either one needs the task's prompt updated too.

The scheduled board and inbox tasks do not touch this folder.
