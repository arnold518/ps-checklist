# Where data lives and how to change it

**Online is real. Local is for testing.**

1. All real data lives in the online database: contests, problems, statuses, practice
   records, solutions and notes. Note text and archived PDFs are in Cloudflare R2.
2. A local database is a disposable copy. Each computer has its own, and they do not need
   to match. Use a test account in it.
3. Code goes up and shared data comes down. Never load a local database over the online one.
4. Back up online before every release or bulk update.

| To change | Do this |
| --- | --- |
| Statuses, practice records, notes | Use the online site. Judge sync also adds practice records |
| Solutions | `psh push`, from ps-helper |
| A few contests | The [admin page](admin.md) of the online site |
| Many contests | The import scripts, below |
| Database structure or code | A release, below |

All commands run from the repository root and read the online keys from `.env.deployment`.

## Back up online

```bash
.venv/bin/python scripts/backup_hosted.py
```

It only reads. Each copy is a folder in `local/hosted-backups/` with the database, the
notes, row counts and checksums. It contains accounts and private notes: never publish it.
It also warns when an archived PDF is missing from `local/files/`. Old copies are not
deleted automatically, and they are on the same disk as the project.

To look inside a copy, restore `database.dump` into an empty PostgreSQL 17 database with
`pg_restore`. Checked on 2026-12-29 with a temporary Supabase PostgreSQL container: every
table loaded, with one harmless message that schema `public` exists. Restoring over the
online database has not been tried.

## Update many contests

1. Put the new contests in their own CSV file, in the [usual format](../reference/contests/format.md).
2. Fetch them with `catalog/fetch_raw_contests.py`, then run `catalog/publish_raw_contests.py`
   with the same `--csv`, and `--fetched` set to the first command's `--output`. Without `--publish` it only reports what is ready.
3. Back up online.
4. Publish with `--env-file .env.deployment --publish` and a `--receipts` folder used only
   for online. Receipts from a local trial make the online run stop.
5. If `contests/contests.csv` changed, run `scripts/deploy_database.py order`.
6. Refresh each local copy: `scripts/pull_hosted_catalog.py --apply`. This replaces local
   contest edits. It stops, changing nothing, if a local practice record refers to a
   contest that is not online.

## Release code

Each step must work with the older version of the next one.

1. Test locally. Add a new migration for a structure change; never edit an applied one.
2. Back up online.
3. `scripts/deploy_database.py schema` applies **every** migration that online lacks. Check
   the list first, and try them on a restored backup if they change existing data.
4. Deploy the API with the private settings:

   ```bash
   npx wrangler deploy --config local/database-exports/wrangler.hosted.json
   ```

   Do not use `npm run worker:deploy` with the committed `wrangler.jsonc`: its address and
   admin list are placeholders.
5. Push `beta`. A push that changes site files publishes the site.

[Documentation index](../README.md)
