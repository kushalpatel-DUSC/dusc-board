# DUSC Club Calendar (public pages and the locked staff page)

Three public pages of club dates, one per audience, in the same design as the earlier `calendar-site/` pages:

- `index.html` — families. Rows marked for Parents that have a date. Draft rows are left out.
- `coaches.html` — coaches. Everything families see, plus coach-only dates. Draft rows show as Tentative.
- `volunteers.html` — Rec League volunteer coaches.

Each page has an "Add to my calendar" button that gives a subscription address (`families.ics`, `coaches.ics`,
`volunteers.ics`). A subscribed calendar follows later changes on its own.

## Where the dates come from

Dates are entered in the Excel workbook "DUSC Master Calendar 2026-27.xlsx" in Google Drive (one row per date,
with a Y under each audience that should see it). A scheduled task downloads the workbook each morning and runs
`scripts/build_from_master.py`, which rewrites the files in `data/` and the three `.ics` files. Nothing here is
edited by hand: to change a date, change the workbook.

A row is published when its audience column holds Y, it has a Start date, and its Status is not Review, Estimate,
To schedule or Cancelled.

## What is never published in the open

This repository is public. `build_from_master.py` reads only the title, dates, program, group, status and audience
columns. Owner, People involved, Internal notes, Source and Target, and every row tagged only for Ops, Finance,
Board or Marketing, appear nowhere in this repository in readable form.

`scripts/make_site.py` regenerates the three pages if their design changes. The scheduled task checks each build
script's checksum before running it, so a change to `build_from_master.py` or `build_staff.py` needs the task's
prompt updated too.

## The staff page (locked)

`staff.html` is the staff calendar. It has three tabs: Key dates (every team's dates as a list, with filters for
Ops, Finance, Coaches, Vol. coaches, Parents, Board and Marketing, and owner and notes), Calendar (the same dates on
a month grid, with the planning checkpoints as an optional overlay) and Planning (the Planning tab's checkpoints
shown as overdue, due in 2 weeks, upcoming, no date yet or done). Two switches on the first two tabs hide or show
holidays (rows whose Type says holiday) and the school calendar (rows whose Type says school); a browser
remembers its switches. It is not linked from the public pages and asks search engines not to list it.

The page itself holds no calendar data. The data is in `staff-vault.json`, encrypted the same way as
`program-dashboard/vault.json` (see `program-dashboard/build.py`): one AES-256-GCM blob, with a slot per password
that wraps the content key. `scripts/build_staff.py` writes it each morning from the workbook without knowing any
password, and writes nothing when the workbook has not changed.

- **Admin password**: the Finance Dashboard's admin password. `build_staff.py` copies that dashboard's admin slot
  on every build, so changing it there changes it here by the next morning.
- **Staff password**: set, replaced or turned off from the page's Admin panel (admin sign-in only). It is typed
  in the browser and saved to this repository as a new slot; it is never sent anywhere else or written down here.
- "Keep this device signed in" stores the slot's private key in that browser, not extractable. A new staff
  password signs every such device out.

The file is public, so the passwords are the only lock: an old `staff-vault.json` in this repository's history
stays openable with the password that was current then.

`scripts/make_staff_page.py` rebuilds `staff.html` from `scripts/staff.src.html`. The page's one script is pinned
by hash in its content security policy, and every word from the workbook is drawn as text, never as markup.
