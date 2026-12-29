# To do

Open work that has been decided or proposed. Remove an item when it is done.

## Move the online crawler

It still runs on the old computer. This one has the needed keys and logins. Stop it
there first, then install `deploy/systemd/ps-checklist-crawler.service` here as in the
[setup guide](guides/setup.md#5-run-your-crawler).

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
