# PS Checklist

A checklist of ICPC and Olympiad contest problems with links, materials and
practice records. Work happens on the `beta` branch.

The repository holds three parts:

| Part | What it does | Where |
|---|---|---|
| **Website** | Browse contests, track progress, edit the shared catalog | `index.html`, `src/`, `assets/`, `preview.py`, `crawler/`, `storage/`, `supabase/`, `deploy/` |
| **Contest catalog** | Collect contests from judges and organizers and publish them | `catalog/`, `data/contests.csv`, `data/catalog/` |
| **Markdown library** | Turn every statement and editorial into Markdown that works offline | `corpus/`, `data/corpus/` |

## Folders

| Folder | Contents |
|---|---|
| `src/`, `assets/`, `problemlists/` | Frontend code, icons and fonts, and three sample contests |
| `crawler/` | Fetches contest and problem data from the judges |
| `storage/` | Database, file archive and admin code |
| `supabase/` | Database migrations |
| `deploy/` | Cloudflare Worker and background services |
| `catalog/` | Contest import and publication commands |
| `corpus/` | Markdown pipeline: `sources/` reads each kind of source, `batches/` handles reviewed batches |
| `scripts/` | Maintenance: backup, database deployment, page build, copy of the hosted catalog |
| `data/` | Hand-checked inputs, kept in Git. [Details](data/README.md) |
| `outputs/` | Everything generated or downloaded. Not in Git; the local site needs `outputs/archive` and `outputs/notes` |
| `tests/` | `app/`, `catalog/`, `corpus/`, and `live/` for tests that need running services |
| `docs/` | [Guides, reference and history](docs/README.md) |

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

## Build the Markdown library

See the [library guide](docs/guides/library.md). The result is `outputs/markdown-library`.

## Publish

A push to `beta` that changes the frontend deploys it to GitHub Pages. The
[setup guide](docs/guides/setup.md) covers the database, files and crawler.

## Test

```bash
npm test
.venv/bin/python -m unittest discover -s tests/app
.venv/bin/python -m unittest discover -s tests/catalog
~/.venvs/ps-checklist-corpus/bin/python -m unittest discover -s tests/corpus
```

Storage tests use the local Docker database. Corpus tests need `requirements-corpus.txt`
and the local corpus in `outputs/`.
