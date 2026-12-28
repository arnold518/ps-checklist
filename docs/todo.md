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

Not on the public site yet. Back up the public database, apply
`20261228000000_solutions.sql` and `20261228010000_repeated_practice.sql` with any
earlier missing migrations, deploy the Worker, then publish the site.

The existing local database must be sorted out first: `supabase migration up`
refuses to run there, because its history lists `20261121140000`,
`20261121150000` and `20261121170000`, which are not in the repository.
