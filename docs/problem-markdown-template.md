---
schema_version: 1
problem_id: "<catalog.problems.id>"
title: "<catalog title>"
task_mode: null
judge_links: {}
judge_parts: {}
contest_memberships:
    - contest_id: "<catalog.contests.id>"
      index: "<display label>"
      group_id: null
statement:
    status: pending
    language: null
    representation: null
    sources:
        - url: "<original source URL>"
          language: null
          scope: problem
          contest_id: "<catalog.contests.id>"
          material_id: null
          archive_id: null
          source_sha256: null
          method: null
          locator: null
    assets: []
    issues: []
editorial:
    status: missing
    language: null
    representation: null
    kind: null
    sources: []
    assets: []
    issues: []
---

# [Catalog title]

## Statement

<!-- Copy the source statement in its published language and order. -->

## Editorial

<!-- Copy the source editorial in its published language and order. -->

<!--
Save one file per problem UUID as problems/<uuid>.md. The export serializes
frontmatter as JSON inside the delimiters, which is also valid YAML. Keep
contest-specific labels and groups in memberships. Store split BOJ links with
their native order under judge_parts.boj and use the complete original task
for the statement.

Keep the source's headings, wording, formulas, bounds, limits, figures,
tables, examples, grader interfaces, and scoring. Use Markdown headings,
TeX delimiters, code fences, and relative image links to reproduce the
source. Preserve significant whitespace inside sample and code blocks.
Include symbolic layouts only where the source supplies them. Retain
explanations, proofs, and reference code in the editorial's source order.
Record a published language variant and its URL when using it.

Record the original URL and any known material ID, archive ID, and SHA-256
of the source bytes. For a shared document, record the problem heading or
anchor, inclusive 1-based physical PDF pages, or exact ZIP member path.
If problems share a page, use ordered regions with physical page numbers and
bounding boxes in PDF points. Keep applicable introductory regions as context.
Record each image's relative path, SHA-256, source URL and locator, and alt text
under the section that uses it. For PDF figures, record the source PDF digest,
physical page, and bounding box in points. Preserve source captions and credits.
Use html, markdown, pdf_text, pdf_ocr, or manual for the transcription method.
Set task_mode from the source when known. For editorials, record kind as
official or community when documented.

Use missing when no source is known, pending before extraction, and partial
when content needs review or correction. Mark ready after comparing the
whole section with its source. Record ambiguities and omissions in issues.
Optional excluded_sources records retain pinned coverage findings for catalog
links that explain other problems. Those links do not count as applicable
sources. Missing describes this inventory rather than editorial nonexistence.
Keep sections without source content empty. Use the Statement section alone
when providing a problem for someone to solve.
-->
