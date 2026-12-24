# PS Checklist

A checklist of ICPC and Olympiad contest problems with links, materials and
practice records. Work happens on the `beta` branch.

This folder is the **website**. The [`markdown/`](markdown/README.md) folder is a separate
subproject that turns the same problems into an offline Markdown library. It reads the
website's PDFs; the website never uses anything from it.

## Folders

| Folder | Contents |
|---|---|
| `index.html`, `src/`, `assets/`, `problemlists/` | The pages, icons and fonts, and three sample contests |
| `preview.py` | The local server |
| `crawler/` | Fetches contest and problem data from the judges |
| `storage/`, `supabase/` | Database, files and admin code, and the database migrations |
| `catalog/` | Programs that import and publish contests |
| `contests/` | The contest list and link records those programs use. [Details](contests/README.md) |
| `deploy/`, `scripts/` | Cloudflare Worker, background services, backup and other maintenance |
| `local/` | **Not in Git.** This computer's files, below |
| `tests/` | `app/`, `catalog/`, and `live/` for tests that need running services |
| `docs/` | [Guides, reference and history](docs/README.md) |
| `markdown/` | [The Markdown library](markdown/README.md) |

`local/` holds what the site needs on this computer:

| Folder | Contents |
|---|---|
| `local/files/` | PDFs and attachments. The Markdown library reads these too |
| `local/notes/` | Private notes written on the local site |
| `local/contest-import/` | Results of fetching and publishing contests |
| `local/database-exports/` | Saved database copies. They can contain accounts |
| `local/old/` | Old experiments and logs that no code uses |

Contests, accounts and practice records are in the database: Supabase for the public
site, and Docker for the local one.

## Run the site locally

With Python 3.10 or newer, Node.js and Docker:

```bash
python3 -m pip install -r requirements.txt
python3 -m storage.local start
python3 preview.py
```

Open http://127.0.0.1:8001, or pass `--port`. Sign up for a local test account and
add its ID to `ADMIN_USER_IDS` in `.env.storage` for admin access.

A new local database holds three sample contests. With `.env.deployment` filled in,
copy the published catalog and its files (about 2.5 GB). Hosted is only read, and no
accounts or personal data are copied:

```bash
python3 scripts/pull_hosted_catalog.py --apply
```

Run it again to pick up later changes. Keep production keys out of `.env.storage`.

## Publish

A push to `beta` that changes the frontend deploys it to GitHub Pages. The
[setup guide](docs/guides/setup.md) covers the database, files and crawler.

## Test

```bash
npm test
.venv/bin/python -m unittest discover -s tests/app
.venv/bin/python -m unittest discover -s tests/catalog
```

Storage tests use the local Docker database.
