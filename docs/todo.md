# To do

Open work that has been decided or proposed. Remove an item when it is done.

## Notes and solutions on the site

Both are stored and have an API, but the site does not show them yet. The API is
in [hosted behavior](guides/deployment.md#api-and-ownership).

- **Solutions:** show the saved versions of a problem's code, read-only. New
  versions come from `psh push` in ps-helper. Allow deleting a version.
- **Notes:** show a problem's note as Markdown. Proposed, not decided: write and
  edit notes on the site too, because the API already protects against
  overwriting a newer version, and leave notes out of `psh`.
- Open both from the problem row, in ICPC, Olympiad, Platforms and Practice
  Records.

## Release solutions and repeated practice

The site's own code allows a second practice record for a contest since
2026-12-29, but the public database and API do not have these changes yet: until
they do, the server still refuses a second record. Back up the public database, apply
`20261228000000_solutions.sql` and `20261228010000_repeated_practice.sql` with any
earlier missing migrations, deploy the Worker, then publish the site.

The existing local database must be sorted out first: `supabase migration up`
refuses to run there, because its history lists `20261121140000`,
`20261121150000` and `20261121170000`, which are not in the repository.

Not checked yet: which migrations the public database has, and whether it holds
the practice records made on the local database after its last export on
2026-11-21.

## Move to another computer

Follow [what Git does not carry](guides/moving.md). On the old computer:

- The local files are still in `storage/output/`, but the code reads `local/`.
  The nightly backup has failed since 2026-12-27 for this reason; the last good
  one is from 2026-12-26. Move `storage/output/archive` to `local/files`, then run
  `scripts/backup_local.py` once before copying anything.
- `storage/output/` is no longer ignored by Git and holds database exports. Do not
  use `git add .` until it has been moved.
- `AGENTS.md` is ignored locally and describes the old site (Firebase,
  `problemlists/`, no tests). Rewrite it, and decide whether to commit it.
