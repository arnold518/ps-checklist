# Documentation

**Guides**: how to do something

- [Put the site online](guides/setup.md) and [how the deployment works](guides/deployment.md)
- [Manage contests as an admin](guides/admin.md)
- [Run the fetch APIs](guides/fetch-api.md) and [QOJ access](guides/qoj-access.md)
- [Local database](guides/storage.md) and [accounts and user data](guides/user-data.md)
- [Build the Markdown library](guides/library.md)

**Reference**: how things are defined

- [Problem and contest data](reference/data-model.md), [catalog storage](reference/catalog-storage.md), [application model](reference/application-model.md)
- [API decisions](reference/api-decisions.md) and [response examples](reference/api-response-examples.md)
- [oj.uz](reference/ojuz.md) and [platform categories](reference/platform-categories.md)
- [Problem corpus rules](reference/problem-corpus.md) and the [Markdown template](reference/problem-markdown-template.md)
- Contest CSV: [format](reference/contests/format.md), [tree](reference/contests/tree-rules.md), [standings](reference/contests/standings-rules.md), [ICPC sources](reference/contests/icpc-sources.md), [Olympiad sources](reference/contests/olympiad-sources.md)

**History**: finished plans and dated reports, not kept up to date

- [Corpus batches](history/problem-corpus-workflow.md) and their [measurements](history/benchmarks/)
- [Contest imports and audits](history/imports/)
- [BOJ crawler plan](history/boj-solvedac-crawler-plan.md), [BOJ database plan](history/boj-solvedac-database-plan.md), [fetch API test report](history/fetch-api-test-report.md)

Older reports use the names from before 2026-12-24: `scripts/` for code now in `catalog/`
or `corpus/`, `raw/` for `data/`, and `storage/output/` for `outputs/`.
