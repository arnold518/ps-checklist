# To do

Open work that has been decided or proposed. Remove an item when it is done.

## Finish releasing solutions, notes and repeated practice

Done on 2026-12-29: the online database was backed up, and
`20261228000000_solutions.sql` and `20261228010000_repeated_practice.sql` were applied to
it. The problem panel has **Show note** and **Show solutions**.

- **Deploy the API**, as in the [data guide](guides/data.md#release-code). Until then the
  online API does not know the solution routes, so do not publish the site before it. The
  private settings list fewer admins than `.env.deployment`; compare with the live Worker first.
- **Publish the site** by pushing `beta`, then try `psh login` and `psh push`.

## Decide on 541 title changes

`20261128010000_restore_catfish_farm_title.sql` and
`20261128020000_restore_qoj_title_priority.sql` were never applied online. On a restored
backup they changed 541 problem titles from the BOJ form to the QOJ form, such as
"Hoof, Paper, Scissors (Bronze)" to "Hoof, Paper, Scissors", and nothing else. The next
`deploy_database.py schema` applies them, so decide before running it.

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
