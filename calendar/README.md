# DUSC Club Calendar (public pages)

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

## What is never published

This repository is public. The build script reads only the title, dates, program, group, status and audience
columns. Owner, People involved, Internal notes, Source and Target never leave the workbook, and rows tagged only
for Ops, Finance, Board or Marketing are not published at all.

`scripts/make_site.py` regenerates the three pages if their design changes. The scheduled task checks the build
script's checksum before running it, so a change to `build_from_master.py` needs the task's prompt updated too.
