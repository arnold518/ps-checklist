# Move to another computer

A clone has the code, migrations and Markdown library. It does not have the
items below. They contain account data or passwords, so copy them privately, for
example with `rsync` over SSH, and never through this public repository.

| Item | Holds |
| --- | --- |
| Docker volume `supabase_db_ps-checklist-beta` | The local database: catalog, accounts, practice records, progress, synced submissions |
| `local/files/` | The archive of statements and editorials that the database refers to |
| `local/`, the rest | Notes, contest import work, database exports |
| `.env.storage`, `.env.deployment` | Keys for the local and the hosted services |
| `crawler/credential.json`, `crawler/output/` | Judge logins, and the queue of unpublished admin drafts |
| `~/.config/systemd/user/ps-checklist-*` | The nightly backup, the hosted site's crawler, the local preview and the timed fetches |
| `~/.local/share/ps-checklist/backups/` | The backups |

Not in Git either: `.git/info/exclude`, stashes, and ignored folders such as
`contest-crawler/` and `python-crawler/`. Rebuild `.venv` and `node_modules`
instead of copying them. The hosted site, API and database do not move, but new
contest imports on the site wait until a crawler runs on some computer. Stop the
old crawler service before starting the new one.

## Steps

1. Stop editing on the old computer and run `python3 scripts/backup_local.py`. It
   saves the database, archive, admin queue, notes, `.env.storage` and judge
   logins. It does not save `.env.deployment` or the rest of `local/`.
2. Copy the backups folder and the remaining items in the table.
3. On the new computer, clone the repository, switch to `beta`, and create the
   environments: `.venv` from `requirements.txt`, and `npm ci` with Node 22 or newer.
4. Restore `database.dump` with PostgreSQL 17's `pg_restore` into the local
   Supabase database, and copy the archive to `local/files/`.
5. Compare the row counts of `user_data` and `catalog` with the old computer
   before deleting anything there.

The restore in step 4 has not been tried on another computer.

[Documentation index](../README.md)
