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
| Samples, problem types and graders | `scripts/upload_testing.py`, below |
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

## Update samples, types and graders

`psh` reads these from the online database. They come from the Markdown library, and from pages
that a second script saves in `local/testing/`: the labels of BOJ contests, and the type, limits
and package of oj.uz problems.

```bash
.venv/bin/python catalog/collect_testing.py                 # only pages it does not have yet
.venv/bin/python scripts/upload_testing.py online           # compare only
.venv/bin/python scripts/upload_testing.py online --apply   # back up first
```

[Rebuild the library](../../markdown/README.md) first if it changed. Delete a file in
`local/testing/` to read its page again.

- **Samples** are used only when every sample has a clear input. An oj.uz package comes before the
  library when it has answers, or a grader, which can have its own input format.
- **Types** come from the labels of BOJ and oj.uz, then from clear wording in the statement. What
  is unclear is left out.
- **Graders** come from oj.uz packages: the C++ grader, its headers and the example solution. They
  belong to the contests, so they stay in the database and out of Git.

Packages name the same things in many ways, so files are recognized by what they contain and stored
under fixed names. Samples have no names at all; `psh` numbers them.

| File | Stored as |
| --- | --- |
| Program with `main()` that calls the solution, such as `stub.cpp` or `sample_grader.c` | `grader.cpp` |
| Example solution, such as `art_sample.cpp` | `art.cpp`; `Alice.cpp` and `Bob.cpp` stay |
| Library for a solution with its own `main()`, such as `huntlib-public.cpp` | The name of its header, `huntlib.cpp` |
| Headers and included files | Unchanged, because the code names them |

Every grader is compiled with its example solution, which needs `g++`. One that fails or is unclear is
left out, and the script lists it.

This data replaces data read from a judge page. Data with the source `manual` is never replaced;
there is no page to edit it yet. Collected data that is no longer found is removed.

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
