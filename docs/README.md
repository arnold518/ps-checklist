# Documentation

[To do](todo.md)

**Guides**: how to do something

- [Where data lives and how to change it](guides/data.md): start here
- [Put the site online](guides/setup.md) and [how the deployment works](guides/deployment.md)
- [Move to another computer](guides/moving.md)
- [Manage contests as an admin](guides/admin.md)
- [Run the fetch APIs](guides/fetch-api.md) and [QOJ access](guides/qoj-access.md)
- [Local database](guides/storage.md) and [accounts and user data](guides/user-data.md)
- [Build the Markdown library](../markdown/README.md), a separate subproject

**Reference**: how things are defined

- [Problem and contest data](reference/data-model.md), [catalog storage](reference/catalog-storage.md), [application model](reference/application-model.md)
- [API decisions](reference/api-decisions.md) and [response examples](reference/api-response-examples.md)
- [oj.uz](reference/ojuz.md) and [platform categories](reference/platform-categories.md)
- Contest CSV: [format](reference/contests/format.md), [tree](reference/contests/tree-rules.md), [standings](reference/contests/standings-rules.md), [ICPC sources](reference/contests/icpc-sources.md), [Olympiad sources](reference/contests/olympiad-sources.md)

**History**: finished plans and dated reports, not kept up to date

- [Contest imports and audits](history/imports/)
- [BOJ crawler plan](history/boj-solvedac-crawler-plan.md), [BOJ database plan](history/boj-solvedac-database-plan.md), [fetch API test report](history/fetch-api-test-report.md)

Older reports use old folder names: `raw/` is now `contests/` and `markdown/`, `storage/output/`
is `local/` and `markdown/work/`, and most of `scripts/` is in `catalog/` or `markdown/corpus/`.
