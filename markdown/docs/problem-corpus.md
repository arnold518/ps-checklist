# Global problem corpus

Maintain source-faithful statement and editorial Markdown for every published
problem in the ICPC and Olympiad tabs. Maintain one statement PDF and one
editorial PDF for every problem and contest. Files use published problem and
contest UUIDs. Contest packets keep the catalog problem order. Each Markdown
section has its own provenance and review status.

The [Markdown template](problem-markdown-template.md) governs transcription.
The [raw catalog source policy](../../docs/reference/contests/format.md#official-pdf-statements)
governs official CSV inputs. The local corpus can also use catalog archive
copies, excerpts from checked booklets, individual PDFs from checked ZIP
members, and clearly identified rendered or compiled PDFs.

## Export

Install `requirements.txt` in its own environment, plus pandoc 3.8 and
Playwright's Chromium. Its versions are exact because saved reviews depend on them.
The exporter reads the public catalog, the metadata of its published archive
references, and the local content-addressed archive. It writes to the ignored
`work/current/` directory.

```sh
python corpus/export_problem_corpus.py --extract --assemble --scan-visuals
```

The full corpus also contains linked slide excerpts, so export and check it with
`corpus/problem_corpus_linked_review.py export` and `... check`, which take the
same options and accept those excerpts.

With `--catalog` and `--archive-index`, the same command works offline. The
catalog input is the JSON response from the catalog API. The archive index maps
archive UUIDs to metadata with `key`, `sha256`, `size`, and `contentType`.
Use `--archive` if the local archive is stored elsewhere. For a pilot using
`--contest`, use a separate `--output` directory so its manifest describes
that pilot.

- `problems/<uuid>.md` records the shared problem, contest memberships, and both sections.
- `pdf/problems/<uuid>/<role>.pdf` and `pdf/contests/<uuid>/<role>.pdf` link to verified archive files or derived objects.
- `pdf/originals/contests/<uuid>/<role>.pdf` preserves an original booklet when
  the main contest PDF is rebuilt in catalog order.
- `manifest.json` records PDF provenance, candidate sources, and Markdown status.
- `objects/` stores content-addressed derived PDFs. The original PDF links refer
  to the local archive, so that archive must remain available when opening them.

The exporter verifies original file hashes, opens PDFs to inspect their format,
and validates reviewed page and ZIP locators. Initial text extracted from a PDF
is partial. Compare it with the original page layout, figures, formulas, and
examples before marking it ready. Reruns preserve edited Markdown and can
refresh unchanged extraction drafts when the selected excerpt changes. A
fingerprinted HTML review can fill a previously empty section. Native sections
also record `generated_sha256`. A converter correction can refresh that section
when its body still matches the fingerprint and its source URL and digest are
unchanged. Manual body edits survive reruns. A reviewed transcription can replace an
unedited judge page that has no statement text.

`corpus/problem_corpus_content.py` keeps incomplete sections from being ready.
A statement with only a title, limits or samples, an editorial that only refers
to another analysis, and text read with the wrong encoding become partial with
the reason in `issues`. The checker rejects a ready section with these problems,
and the exporter rejects a ready transcription with them.
Reviewed shared
PDF selections are in [the source selection file](../source-lists/sources.json).
Each selection pins the SHA-256 of the archive from which the pages or member
were checked. Record earlier shared instructions as `context_pages` when they
apply to the task. Exported PDFs keep those instructions and retain their
physical source-page numbers in the manifest.
PDF text extraction is recorded on the Markdown source; preferred document
provenance stays stable when an existing draft is reused.
Selections may also record a checked `language` tag and an editorial `kind`
of `official` or `community` when the publication establishes it.

For an archived Word or OpenDocument statement, a selection can include
`locator.document_render`. This records the original document SHA-256, the
converted PDF's relative `inputs/` path and SHA-256, converter name, version,
export filter, and review notes. The original document remains untouched.
Page and figure locators then refer to the saved converted PDF. These are
excerpts of a recorded conversion; they are not original published PDFs.
The checker validates both fingerprints even without `--check-pages` and
compares excerpt pages with that conversion when page checking is enabled.
Conversion does not establish Markdown readiness or prove that every document
feature rendered correctly; review the source figures, formulas, and layout.

Contest materials record `order_status` as `verified`, `unverified`,
`different`, or `missing`. Complete member locators can establish an original
booklet's order. When it differs from the catalog, `--assemble` builds a packet
from the individual PDFs and retains the original bytes and provenance in
`original_pdf`. `original_order` records the locator evidence. An original
without sufficient member locators stays `unverified`; file presence alone
does not establish task order or complete coverage.

[Packet equivalence reviews](../source-lists/packet-equivalence.json)
can establish coverage and order when each problem PDF was archived separately
from the original booklet. A review pins the original URL and SHA-256, every
member PDF's SHA-256 and full source binding, and contiguous physical page
ranges that cover the entire original exactly once. Every complete page must
match in size and rendered content, including figures, tables, and formulas.
URL links and resolved internal destinations must also match, including link
rectangles, destination points, zoom, and page offsets. Unresolved links,
annotations, and form fields require separate review. Matching titles or page
counts alone do not establish equivalence.

Both commands accept `--packet-reviews` and reject stale source bindings,
changed PDF bytes, incomplete ranges, and changed navigation on every run.
The checker repeats every reviewed page comparison with `--check-pages` and
reports equivalence pages and links separately from compiled packet checks.
`original_order.method` and `review_id` connect the manifest to the pinned
review. These reviews leave original PDFs and Markdown readiness unchanged;
a booklet whose verified order differs from the catalog is handled by the
same assembly and original-preservation rules above.

A whole-page source selection may explicitly set
`locator.navigation: "resolved-within-selection-v1"`. This preserves absolute
URL links and recreates named or direct `/XYZ` destinations with the original
position and zoom after mapping source pages to excerpt pages. Context ranges
participate in the same mapping. Native border, color, highlight and annotation
flags are retained; a generated border style must not hide the original border.
Custom link appearances, extra actions, or indirect appearance resources need
separate review. The implementation reads native destination
arrays because the PDF library reports named coordinates in a different frame
and can omit zoom values when reading or copying direct links. Internal targets
outside the selection, unresolved names, null position coordinates, rotated
pages, annotations, and widgets require separate review and stop this policy.

The policy is opt-in: existing selections and archived PDF bytes are unchanged.
The checker verifies its source selection, original hash and every link even
without `--check-pages`; rendering checks remain necessary to verify content.
Compiled packets preserve navigation for opted-in members, record
`navigation_copy_version`, and check the remapped links. Old packet copies with
those members are rebuilt if their navigation copy version is stale.

Judge pages can also link a shared PDF that has not entered the archive.
A PDF-only judge review can record `original_pdf` with a retained input path,
SHA-256, and a fingerprinted source-page anchor. Its `locator.pages` and optional
`context_pages` identify a whole-page task excerpt. The exported PDF is labeled
`excerpt`, retains the original packet separately, and records physical source
pages for figures. The exporter and checker verify the saved link, original
bytes, and page ranges; `--check-pages` also compares every excerpt page and
every compiled contest page with its source. PDF availability leaves Markdown
as a partial draft until its content and figures have been reviewed.

[Source coverage reviews](../source-lists/coverage.json) identify
which published problem UUIDs a checked resource actually explains. Each review
pins the source bytes and records its finding. An unarchived article also pins
its saved evidence under `inputs/`. A mirror of identical archived bytes inherits
the same coverage within that contest. Changed evidence or conflicting reviews
stop the export and checker.

Links that cover another problem remain in `excluded_sources`, with the review
and source provenance. They do not count as applicable sources. `missing` means
no applicable source is currently known in this inventory; it does not establish
that no editorial exists elsewhere. Manual text and images survive a source
exclusion, while a ready claim based on that source becomes partial.

Contest PDFs have a separate `coverage_status`. Compiled packets are verified
against their full membership. An archived booklet without sufficient coverage
evidence stays unverified. A known partial booklet is retained as `original_pdf`,
with `original_coverage` and its covered and excluded member UUIDs, and cannot
occupy the main contest PDF slot. A complete set of independently sourced task
PDFs can still supply the compiled contest packet.

A complete coverage review can additionally carry an `order_review` with
`method: native-heading-anchors-v1`. It partitions every physical source page
into one nonoverlapping, contiguous range per problem, in printed order. Each
range starts with an exact native heading anchor (`page`, `box`, `text`), and
pins the current problem PDF hash and its full source binding. Both commands
recheck the source bytes, every heading and the complete page partition; an
anchor must contain complete glyphs. Changed member PDFs or source bindings
invalidate the order claim. This review requires complete contest coverage
with no additional tasks. Identical-byte source aliases must agree on their
order review. The manifest records its method and coverage review ID in
`original_order`. Reversed catalog order uses the existing assembly and
original-preservation rules. These anchors establish order alongside the
independently reviewed coverage; they do not claim pixel equivalence or alter
`whole-page-member-equivalence` checks.

A coverage review can also list `additional_problem_ids` for tasks in the
source that belong to other contests, such as the other competition day in a
combined IOI booklet. These UUIDs must be unique and outside this contest's
membership. The complete source is preserved as `original_pdf`; the main
contest PDF is assembled from the contest's own task excerpts in catalog order.
It remains missing until all those excerpts are available. The review and
original coverage record retain the additional task UUIDs and source hash.

When consecutive problems share a page, use `locator.regions` instead of a
whole-page range. Each region records its 1-based physical `page` and its
`box` in PDF points. A region can mark shared introductory material with
`context: true`. Regions retain source order and must not overlap.
Use a 1-based `column` on regions for booklets read down the left
column before continuing at the top of the right column. Region order is then
page, column, and vertical position. Shared header context may use column 0;
footer context follows the body columns. Body columns must be horizontally
disjoint, and all regions on a source page must remain nonoverlapping.
Original booklet order uses these declared columns when present.
The exporter clips the original PDF content into a page with those dimensions, retaining
text, vector drawings, and original embedded images. External links remain
clickable; links to other original pages refer to the source PDF. Annotations
or unsupported links require review before a region can be exported.
The checker renders each region independently using the original page's
CropBox and compares every pixel. A single channel quantization step is
allowed for fractional-coordinate rounding when extracted text is identical.
It also verifies the copied link targets and bounds. Graphic records include the region's
original bounds and image coordinates in the source page.

ZIP selections identify a whole PDF with `locator.archive_member`. Page and
region ranges cannot be combined with that locator. The checker reopens the
fingerprinted source ZIP and compares the selected member's hash with the
exported PDF, including without `--check-pages`. This verifies all original
member bytes, including images and links, against the retained source archive.

## Figures and other source content

Keep figures in `assets/` and link them from the correct Markdown section.
Asset records carry the relative path, file hash, source URL, original
location, and alt text. Preserve captions and credits in the body.
`--scan-visuals` lists embedded raster bounds and vector marks by physical
source page in the manifest. Review those pages for task diagrams, table
rules, and other graphics. PDF stencil masks are included; a stretched one-pixel
mask can form a table rule. The manifest records the scan version so older
cached scans are refreshed. A reviewed PDF figure can specify a bounding box
and an optional embedded image reference in the source selection file.
HTML figures keep their downloaded bytes. Embedded PDF images are extracted
without resampling; separately stored PDF soft masks become the image's alpha
channel. The original PDF is retained as evidence. Vector figures
can be rendered from the reviewed page region.
New embedded-image selections should use `image_copy_version: 2` when the
native image is RGB or gray and its soft mask has matching dimensions. This
encodes straight alpha directly, preserving RGB/gray samples even at partially
transparent or fully transparent pixels. Combining premultiplied pixels and
then unpremultiplying can round those colors. Unversioned records keep their
historical MuPDF encoding so existing assets and review receipts remain
reproducible; the original PDFs retain every native component. The selected
copy version is recorded in the asset and rechecked from its source. Unknown
versions, incompatible masks, and applying an image copy version to a page
crop are rejected.

A reviewed page-region figure can request `vector_copy_version: 1` to retain
drawn shapes, opacity, and font outlines as SVG on the original white PDF paper.
This option requires an unrotated source page with its original origin and
cannot be combined with an embedded-image xref. Unversioned region selections
keep their existing PNG encoding. The full original PDF remains retained.
If a damaged PDF Unicode map produces XML-forbidden character references in
SVG glyph metadata, those references are quoted as literal metadata. Native
glyph outlines, colors and drawing coordinates remain unchanged; the original
PDF and raw glyph evidence retain the source mappings.
For a selected published PDF, `publication_original` identifies the retained
original inside corpus inputs by path and SHA-256. Figure pages, boxes, and
xrefs refer to that original; they do not refer to translated excerpt coordinates.
The exporter and checker verify the original's hash before extracting figures.

MuPDF may return matte-backed RGB/gray colors with an extra, entirely opaque
alpha channel. Version 2 retains those decoded color samples and applies the
separate native soft mask, discarding only the redundant opaque channel. An
already nonopaque native alpha channel is rejected rather than overwritten.

Use a region for a layered diagram whose labels or other marks are drawn
separately over an embedded image, so the figure keeps those marks too.
The scan can miss tiny bitmap letters and grid rules. Inspect the full page;
a page containing hundreds of such images can have no extractable text.

Check tables and equations against the original page. Keep sample and code
whitespace and match figures to the text that references them. The exporter
checks that each ready section's asset links resolve and that their bytes
match the recorded hashes.
Embedded image bounds can extend past a page edge. When an exact native xref
and its complete bounds are reviewed, extraction retains the complete image
and its native-resolution alpha mask if part is visible on that page. Fully off-page images,
page-region screenshots outside the page, and figures outside a selected
problem region remain rejected. This avoids including overlaid PDF controls
or footer text in the extracted image.
The checker also recreates PDF figures from their pinned source image and mask
or page region. A valid image file and matching local hash alone do not prove
that its appearance matches the PDF. Corrected figure extraction refreshes
unchanged generated drafts while preserving manual body edits.
The native converters retain literal tabs and meaningful leading and trailing
blank lines in samples and reference code. A focused source audit compares
their code text directly. Sample tables with code blocks retain their columns
through an HTML fallback when fenced code cannot occupy the original cell.
Cached reviews from before these corrections are
rebuilt when their selected preformatted source is affected.
The HTML renderer fits tall figures on one PDF page and retains their original
pixel dimensions in the PDF.

## Automatic PDF conversion

`corpus/convert_corpus_pdfs.py` turns LaTeX-made PDFs into Markdown without a
language model. It handles every unfinished section whose PDF is in English and
has no reviewed transcription:

```bash
PY=~/.venvs/ps-checklist-corpus/bin/python
W=$PWD/work/current
$PY corpus/convert_corpus_pdfs.py --output $W --role statement --role editorial
$PY corpus/problem_corpus_linked_review.py export --output $W --catalog $W/inputs/catalog.json \
    --archive-index $W/inputs/archive-index.json --extract --assemble --scan-visuals
$PY corpus/problem_corpus_linked_review.py check --output $W --progress
$PY corpus/export_markdown_library.py
```

The converter reads glyph positions and the embedded fonts' own character names.
It never guesses: anything it does not fully recognise becomes a reason, and a
section with a reason is queued instead of accepted. An accepted section has also
passed these checks:

- every letter and digit of the PDF is in the text, in a figure, or in a
  recognised running header or footer, and none is repeated;
- every formula renders with the pinned local MathJax;
- every figure matches a fresh render of the original PDF;
- the text is English, and the title matches the catalog when that title is English.

Results are in `<output>/conversions`, and `report.json` there lists each queued
section with its reasons. Conversions can be rebuilt from the PDFs, so they are
not kept in Git. Their sections record the method `tex_pdf` and
`converted_pdf_pages`; they never claim to be reviewed. A reviewed transcription
always takes precedence. The run uses four workers with 2 GB each.

`corpus/problem_corpus_words.txt` lists words of the finished statements. It only
decides whether a hyphen at a line end belongs to the word.

## Standalone library

`corpus/export_markdown_library.py` writes `library`: one
Markdown file per problem, the pictures and attachments that those files use, a
`README.md` by contest, and `index.json`. The folder needs nothing else. Sections
that are unfinished, not in English, or only a copy of a page layout are marked as
not available there.

## Reviewed PDF transcriptions

Keep reviewed PDF transcriptions under
`transcriptions/problems/<uuid>.<role>.md`, with a
matching `.json` review. Keep their images in the sibling `assets/` directory
and use the same `../assets/<sha256>.<ext>` links as the exported problem files.
The BOI 2003 transcriptions provide examples with bitmap text, a vector diagram,
sample columns, example grids, and an open-input scoring formula.

The review pins the selected PDF, its original source and locator, and the
Markdown hash. Record the published language, task mode, reviewed PDF pages,
review notes, assets, and unresolved issues. A ready review must cover every
PDF page and have no unresolved issues. Check the whole source, including its
publication block, limits, formulas, sample whitespace, grader rules, and figures.
Copy apparent source errors as printed and describe them in the review notes.
Use whole-page context regions to retain applicable closing credits after the
task pages while keeping their physical source order.

The exporter imports these bodies before marking the section ready. It retains
the original PDF and records the review fingerprint. For each figure it checks
the recorded source page and bounds against a fresh extraction or render, then
copies the checked asset bytes. A fresh export can reconstruct the reviewed
Markdown and assets from these files and the pinned PDFs.

Edit the versioned transcription and update its review after checking the
changed content against the PDF. Edits to generated problem Markdown are
preserved; an export fails if they differ from the reviewed transcription.
Use `--transcriptions` on the exporter and checker to select another review root.

Reviews can also carry `resources` for original libraries, solution code, test
archives, or contest overviews. Each `native_attachment` records its source URL,
role, required flag, original input path/hash, captured HTTP response path/hash,
and publication-index path/hash and link. ZIP records select actual member names;
required library packages retain all original files. Validation compares every
member's bytes, CRC, filename, order, timestamp, compression, and attributes with
the captured inventory. It preserves the original ZIP without extracting files
or executing archive contents. The public copy uses
`../attachments/<sha256>.zip` or `.pdf`. Required libraries must have a real link
in the Markdown body. Resource records remain attached to the exported section
and material, and the checker rejects changed or missing public copies.

The optional `source-lists/native-resources.json` registry binds a
problem UUID and role to its exact PDF SHA-256 and `required_resources` hashes.
Each registry row also has `review_notes`; the file uses `schema_version: 1`
and a `problems` list. A ready transcription must include every registered
required archive. Partial transcriptions can retain an explicit missing-resource
issue while recovery continues. Use `--native-resources` on the exporter and
checker for a staged registry. This registry does not infer that other source
families have complete resource inventories.

### Writing and checking a batch

`corpus/transcribe.py` prepares, compares, draws and accepts batches; the
[README](../README.md) lists the steps. A page folder holds `info.json`, `page.md`,
`figures.json` (page, box in PDF points, alt text), `notes.json`, `compare.json` and
`second.json`. `page.md` refers to a figure as `![alt](figure:0)`.

`compare` reads the glyphs of the PDF and compares them with the page both ways. It lists
characters that only one side has, raised or lowered digits, sample lines the PDF does not
print, characters the PDF cannot name, headers and footers that the page leaves out,
sentences inside a figure, pictures that are no figure, and sample titles with nothing below.
It never decides that a difference is harmless. `explained` in `notes.json` maps the exact
text of a difference to a reason, and an explanation that is no longer needed is an open
difference too.

It cannot see layout: samples merged side by side, lines run together, wrong headings, or a
diagram written as a formula. Scanned pages have no text to compare. The second reading has to
find those, so it covers the whole page and not only the listed differences. `second.json`
holds the hash of the page that was read, the verdict `same`, and the faults `found` before.

`accept` takes a page only if the comparison is current and has no open difference, and the
second reading is of the same bytes.

## HTML sources

The USACO adapter reads saved organizer HTML, including the figures it
references. It compares the converted Markdown with the source block by block,
including math, sample data, and code. Headless Chromium prints the reviewed
content as a derived PDF.

```sh
python corpus/sources/import_usaco_corpus_html.py \
    --catalog work/current/inputs/catalog.json \
    --contest 5e9836c4-90ae-562a-b999-1ef0aaeb9369 \
    --source-dir work/current/inputs/usaco-2025-january-gold
```

This adapter uses Pandoc and Playwright with Chromium. Install Pandoc through
your system package manager, then add the optional browser tools to the Python
environment.

```sh
python -m pip install playwright
python -m playwright install chromium
```

Supply
`<USACO problem ID>-statement.html` and `<USACO problem ID>-editorial.html` for
each problem in the chosen contest, plus any referenced local image files
under their original basenames. Rerun the exporter to include the reviewed
sections and PDFs in the corpus. The exporter compiles contest PDFs when
every problem has a PDF for the given role.

For batch imports, use `--all --fetch` with the saved catalog. The adapter
caches the cited source pages and figures, reuses completed reviews, and logs
unresolved conversions with their task IDs in `inputs/usaco-import-report.json`.
`--limit` runs a bounded number of eligible contests.
Use `--discover-archive` with `--contest` to recover official task URLs that
are absent from the catalog. The organizer archive must match the year,
contest label, division, and complete ordered task lineup. Each task must have
one statement and one solution link. A saved `organizer_binding` records the
archive, section, and task-row fingerprints; the exporter and checker
revalidate these against the current catalog. This adds reviewed sources to
the corpus without rewriting the published catalog snapshot.
Pages that are valid UTF-8 are read as UTF-8, and an entity name without a
semicolon is expanded only when the HTML standard allows it, so C++ such as
`&order[i]` stays intact. `source_markup_version` records this in the receipt.
A rerun converts an older import again only if its text would change.
For TeX that Pandoc cannot render, `--mathjax` accepts a local
`tex-svg-full.js` bundle. Its digest is recorded in the import receipt.
The renderer flags any expressions it still cannot typeset and keeps their
literal TeX in the PDF. Unknown macros count as errors even when MathJax could
otherwise display their names in red. Those sections remain partial. Embedded supplementary
videos are retained as source links with the original element digest and
location in the receipt.
Pages that explicitly load the older MathJax 2 runtime use its literal text mode
when the MathJax fallback is needed. This retains labels such as
`\text{pos_over_half}` without editing the published TeX. The import receipt
records `mathjax_text_mode: legacy-literal`. Errors outside text mode, including
bare hash characters and unknown math macros, still remain unresolved.
TeX table rules and box outlines use the local MathJax renderer because
Pandoc's MathML conversion can discard those graphics. Printed SVG math fits
the page width. A missing fallback renderer prevents a silent loss of table
rules.

## Historical CEOI and KOI statements

`corpus/sources/import_judge_corpus_statements.py` reads the cached oj.uz source
pages and their verified attachment entries in
`inputs/verified-ojuz-statement-inputs.json`. For the CEOI PDFs, the exporter
keeps the original bytes and records the judge viewer that links to them.
The import checks the task alias, contest year, and contest day in the PDF.
Markdown extracted from one of these PDFs starts as partial.

For KOI, the importer uses the published Korean BIKO revision when its title,
year, division, and task index match the catalog. It keeps the native Markdown
and localizes its figure links. It can also use an asset-complete oj.uz HTML
statement after checking the conversion. For tables with merged cells and
inline formatting that GFM cannot express, it retains the original HTML
blocks. The receipts in `inputs/judge-statements/` record the exact source,
published judge binding, source locator, and file hashes. Run the exporter
after importing to include those statements and their PDFs.

## AtCoder statements

`corpus/sources/import_atcoder_corpus_html.py` follows the published problem links.
It uses the source's English section when available, otherwise its Japanese
section, preserves the formulas in `var` elements, and localizes every
figure. Pages that contain only PDF links or have an empty statement remain
listed in the import report.

```sh
python corpus/sources/import_atcoder_corpus_html.py
```

The exporter can replace an unchanged PDF text draft with a checked native
statement. It keeps any existing original PDF and records that PDF's own
source separately from the Markdown source.

## Codeforces statements

`corpus/sources/import_codeforces_corpus_html.py` uses the existing crawler transport
and published problem links. It retains the source heading, time and memory
limits, I/O filenames, examples, notes, images, and credits. It converts
Codeforces math delimiters outside code and preserves the visible whitespace
of both plain and highlighted sample blocks. It retains semantic font styles
as bold, italic, underline, and inline code, while keeping nested math and
figures outside literal code. Legacy formula images retain their vertical
alignment. Conversion uses the same checked
HTML-to-Markdown comparison and PDF renderer as the other native adapters.
Attribute-free anchors without link targets retain their literal contents;
real links and named anchors retain their source attributes. Literal URLs do
not acquire invented link targets during conversion.

Math normalization removes insignificant padding inside source dollar
delimiters and recognizes published bare equation environments. This keeps
scoring tables and equations in math blocks. Code retains literal TeX syntax.
A literal hash in `\texttt{#}` or `\mathtt{#}` is escaped for
portable TeX, preserving the printed character. Macro parameters such as `#1`
and literal sample or reference code remain unchanged. The original HTML is
retained, and unaffected older conversion receipts remain reusable.

```sh
python corpus/sources/import_codeforces_corpus_html.py --limit 100
```

Use `--mathjax` for the local fallback renderer when needed. The source cache
records the crawler's decoded UTF-8 representation and its digest. Image files
retain their downloaded bytes. PDF shells remain listed in
`inputs/cf-import-report.json` without being marked as complete statements.
The importer checkpoints every completed problem and stops on access blocking
or rate limiting. A later run reuses its checked receipts and cached source pages.
Unresolved redirects, document shells, and file delivery have records under
`inputs/cf-source-gaps/`. Normal batches skip those records. Use `--problem`
with a problem UUID for targeted review or repair, including ready records and
known gaps, and `--report` to keep a separate run report.

Native text can also replace an unchanged extraction from a selected PDF
excerpt. The excerpt and its figure provenance remain attached to the PDF,
while the Markdown records the native source and its own image placements.

## Codeforces editorials

`corpus/sources/import_codeforces_corpus_editorials.py` reviews catalog-linked blog
posts one problem at a time. For dynamically loaded tutorials it saves the
original blog and the public tutorial JSON response, including the request's
problem code, URL, method, timestamp, and SHA-256. The response heading must
match the published task binding. A loading placeholder cannot count as an
editorial. Session tokens are never saved in these receipts.

```sh
python corpus/sources/import_codeforces_corpus_editorials.py \
    --blog 80490 --blog 81919 --blog 82022 --blog 85951 --blog 105126
```

The selected problem keeps applicable introductory text, publication and task
author credits, subtasks, proofs, code, and localized figures. Unsupported
article boundaries remain unresolved. A single-problem article linked from a
whole contest covers only the named task; other members are reported under
`uncovered_tasks` in `inputs/cf-editorial-import-report.json`. Community articles
are labeled when documented; mirror publication alone does not establish that
a tutorial is official. Original PDFs and checked excerpts remain attached
when native editorial Markdown is available. The checker revalidates the
task selection and every saved tutorial payload.

Use `--discover` to include editorial links from already cached published
problem pages, even when the catalog currently lists a different PDF source.
The adapter checks the task heading, the resolved source URL, and the exact
sidebar link, and records the page and link fingerprints as `judge_binding`.
The exporter and checker revalidate that binding. It does not follow arbitrary
links in post discussions. Use `--report` for a separate run report.

Posts with one linked heading per task retain every block up to the next task
heading, including multiple implementations and supplementary examples.
Posts that label every task with an author/preparer credit line also bind that
line to the following matching tutorial code. Missing, duplicate, or mismatched
task letters stop the import. Shared introductory text and credits remain with
each selected task. Unofficial posts
retain their published disclaimer and are labeled as community editorials;
the Markdown and existing official PDF keep their separate source records.

```sh
python corpus/sources/import_codeforces_corpus_editorials.py --discover \
    --blog 109642 --blog 114211 \
    --report work/current/inputs/cf-linked-editorials-report.json
```

## Historical USACO statements

The TJ SCT adapter retains the source index, contest page, division page,
download receipts, original task credits, and mirror attribution. It binds
the year, contest label, division, native task numbers/codes, titles, and
relative task order to the published problem UUIDs. A source packet can cover
an explicitly recorded subset of a larger catalog lineup. Dated contest titles
identify the calendar year; historical fall contests may use the following
season year in the catalog. Translated titles require an explicit reviewed
alias pinned to the edition, task UUID, native code, number, and source hash in
`source-lists/source-aliases.json`.
Known mirror breadcrumbs and related-page links are recorded as navigation
only after checking their edition and sibling-division targets. Unified October
packets can use a generic parent link labeled "Problems" when the source URL
and printed packet identify Gold. Printed point values remain in task headings
and statement text.

```sh
python corpus/sources/import_tjsct_corpus_statements.py \
    --catalog work/current/inputs/catalog.json \
    --contest 48c7e8d8-838d-54fc-8069-01b40a25fdeb
```

Statements retain the literal preformatted text in Markdown, including
sample whitespace and ASCII diagrams. Derived PDFs use an unwrapped character
grid and one height-adjusted page per statement, keeping diagrams together.
An explicitly recorded wider page can retain unusually wide source diagrams.
The exporter and checker reselect the task from the retained source and
verify its text and every nonblank PDF character's source row and column.
Nontext figures, incomplete packets, ambiguous titles, and layouts that do
not fit the bounded renderer remain in the source-review gap report.

Use `--all --manifest work/current/manifest.json` to target
historical contests with missing statement PDFs, and `--report` for a separate
batch log. A later run checks and reuses unchanged native reviews. These
mirror sources retain their own publisher and provenance records.

The BZOJ historical adapter accepts separately reviewed bindings to retained
public mirror pages with the native statement in `window.UiContextNew.pdoc.content`.
It checks the page and payload problem IDs, title, dated USACO edition, published
division when present, catalog membership, and visible native text. It accepts
either a complete preformatted statement in Description followed by exact,
fingerprinted empty mirror placeholders, or complete native Description, Input,
Output and sample sections retained in published order with Hint and Source.
Source labels naming an algorithm remain source text; only an explicit bronze,
silver or gold label establishes a division. Chinese source text retains its
language. Each native section is fingerprinted and checked against the visible
page, including numbered-list markers generated by the mirror's renderer.
Additional content or media stops the import for separate review.
The original HTML is retained; CR/LF sequences are normalized to LF in the
selected text. Chinese translation notes, title suffixes, sample whitespace,
ASCII tables, and calendars remain intact. Derived PDFs verify every character
and source line plus the two-dimensional grid of ASCII text. These mirror
copies do not establish official hosting or verified original authorship.

```sh
python corpus/sources/import_bzoj_corpus_statements.py \
    --catalog work/current/inputs/catalog.json \
    --bindings path/to/reviewed-bindings.json \
    --output work/current
```

Bindings record the problem/contest UUIDs, canonical source URL, retained HTML
path under `inputs/`, SHA-256, and identity-review note. Unchanged reviews are
checked and reused. The exporter and corpus checker independently reconstruct
the native text and validate its rendered PDF against the saved source.

## Native QOJ statements and required files

Rendering profile 2 adds a reviewed fingerprint of every native section and
sample block. It preserves Interaction, Scoring and additional detail sections
in their original order. Interactive and output-only modes propagate to the
canonical problem metadata. An explicit title-alias review can bind a Korean
catalog title to the native English title using the same problem UUID and exact
QOJ problem and contest IDs; both original titles remain unchanged. Publications
marked as reconstructed retain a missing-original completeness issue.

The Pearl Bracelet output-only profile retains the entire public ZIP, its
original nested ZIP, README, and all 15 input files. It checks all original and
current judge filenames, member CRCs and bytes against the native case/M/BEST
table. Original release context and printed problem credits remain separate.
Every native archive link has an explicit local Markdown and canonical PDF URI.

The binary-alpha figure profile preserves the unchanged GIF/PNG asset, checks
every visible RGB and alpha sample, and embeds the complete original image file
in the PDF. Chromium writes zero RGB beneath transparent pixels; the original
hidden palette/RGB values remain in the native asset and embedded original.
The displayed PDF image is unchanged, with exact full-page pixels and figure
geometry before and after embedding. Replacing its hidden RGB directly changes
edge interpolation, so that failed prototype is not a valid print profile.
Partial alpha, animation and unreviewed color/orientation profiles are rejected.
Profile 1 source bindings and PDFs retain their existing validation and bytes.

The `qoj-bound-archive-html` profile keeps an archived original statement separate
from a judge reconstruction. Its NOCOW adapter pins the repository commit,
reconstructs the complete Git tree, checks the index and source blobs, and binds
the complete native year/month/division lineup to catalog UUIDs. The retained
QOJ page checks current problem/contest identity and supplies no replacement
prose. Every original sibling node from the printed task title to the native
printfooter is retained, including raw text, dialogs, incomplete code skeletons,
spaces and source credits. The source binding retains native revision and license
context; a wiki's last editor is separate from original problem authorship.
This initial archive profile accepts native literal ASCII mathematics and rejects
unhandled images, TeX or active content. It does not rewrite reconstructed text
to resemble an original.

The native QOJ adapter binds the canonical problem ID, visible task title and
native contest ID/title to the catalog. A retained page from an explicitly reviewed
alternate host records its retrieved URL separately from the canonical QOJ URL;
the path and query must agree. This does not establish original USACO hosting or
authorship. The complete original HTML remains retained.

Native HTML stays in Markdown, including unchanged TeX, attributes, code/sample
whitespace, source credits and image references. Pandoc GFM roundtrips must retain
the complete selected DOM. The print profile uses a pinned upstream MathJax 2.7.9
reference input parser and prints that exact math tree through native MathML.
It keeps legacy line-range punctuation and identifier grouping without changing
the source TeX or treating a different parser's tokens as identical. The exact
historical publisher runtime binary, original website CSS and original font pixels
are not claimed. Export and checking independently reconstruct the reference math
offline from the retained source and pinned parser bytes.

The derived PDF checks every visible character, sample character position, math
tree/attribute, image placement and original decoded RGB sample. Native rendering
profile 1 accepts static opaque GIF/PNG/JPEG and requires a separate profile
for alpha, animation or vector source images. It never silently flattens them.

Required downloadable data belongs to the source completeness review. Word Games
retains its full native archive and original `scrbl.txt`, `ex_1.in` and `ex_1.ans`
members, with filenames, archive/member hashes, CRCs, bytes and dictionary order.
The complete dictionary must reproduce the native sample in that order. These
data files live under `attachments/`, separately from image assets. The original
native Attachments anchor links the retained local archive in Markdown; the PDF
keeps its canonical web URI. Both mappings and member paths are explicit in the
source binding. Missing required data prevents readiness.

## Classic historical USACO archive

The classic BZOJ archive has a separate historical-statement adapter. Its numeric
file IDs are independent of the Hydro mirror's IDs. A pinned repository snapshot
retains the complete recursive Git tree, native index, original HTML and figures.
The adapter reconstructs every Git tree object and checks each selected HTML/image
blob against that tree. Native dated headings, task titles, catalog membership and
published divisions establish the source identity; conflicting or ambiguous
editions remain unresolved.

Native HTML stays inside the statement Markdown so inline styles, translated text,
custom tags, source labels and exact sample whitespace survive. Original image
bytes retain their references and placement ordinals. Image formats are detected
from their bytes: archive files ending in `.jpg` can actually contain GIF images.
The current rendering profile accepts static opaque images and rejects animation
or alpha that it cannot preserve. It compares the original page and Markdown DOM
in an offline browser, including every sample character's relative geometry, then
prints one bounded uninterrupted derived PDF. The exporter and checker reconstruct
the source and check the complete PDF text, image placements, dimensions and RGB
samples. This records a mirror source and a derived PDF; it does not establish
official hosting or original authorship. Source completeness still needs an
explicit review before an empty issues list can mark a section ready.
ASCII illustrations outside native preformatted blocks need an explicit review
of their exact source-text range. A literal layout span preserves those original
characters, rows and columns; independent browser geometry checks verify the grid.
The raw archived HTML remains unchanged, and the binding records this layout
adaptation separately from the native styles.
An image that contains statement text can supply a complete source PDF after a
fingerprinted visual review, while its Markdown stays partial until editable text
transcription is reviewed. Empty mirror headings may refer to earlier native
sample labels; such coverage needs an explicit section/image binding and keeps
the original published order. Malformed source samples, damaged comparison text
and unreconstructed ASCII diagrams remain separate source-quality gaps.

```sh
python corpus/sources/import_classic_bzoj_corpus_statements.py \
    --catalog work/current/inputs/catalog.json \
    --bindings path/to/reviewed-classic-bindings.json \
    --output work/current
```

## Repository editorials

Native BOI Markdown uses `boi-repository-markdown-v1` entries in
`source-lists/repository-editorials.json`. The same pinned
repository README cell, commit/tree/blob, complete contest lineup and final
statement URL/hash checks used for native publication PDFs establish the task
binding. Source-line anchors and a content review retain version and notation
differences. An explicit unofficial disclaimer keeps community classification;
an unverified publication stays unclassified.

The repository importer accepts these entries with `--font-dir <font-assets>`.
That directory contains `latinmodern-math.otf`, its `GUST-FONT-LICENSE.txt` and
`provenance.json`. Their bytes are retained with fingerprints, and the font
must contain an OpenType MATH table and load successfully in the browser.
Existing C++ explanation imports keep their existing format and CLI behavior.

Native Markdown bytes remain in `editorial.source.md`. The canonical body
retains every source node, formula, table cell and code-block space; only
registered relative text-resource links are rebased to their commit-pinned
source URLs. Every linked resource is also retained locally and listed in
`source_parts` with its repository path, URL, SHA-256 and local path. Images,
raw HTML and unregistered relative resources stop this profile for separate
asset review. They are never silently dropped.

Plain-text BOI editorials use `boi-repository-text-v1` with the same publication
checks and an explicit `encoding` of `utf-8-sig` or `windows-1252`. Original
bytes remain in `editorial.source.txt`. Decoding is strict; only CRLF/CR line
endings become LF in the canonical literal text block. Quotes, punctuation,
line wrapping, blank lines, tabs and trailing spaces remain source text, even
when they resemble Markdown syntax. This format does not interpret Markdown
links or declare linked resources. The renderer checks the entire decoded
text block and retains its encoding in the source locator.

Generated HTML and PDF artifacts have independent fingerprints. Browser
checks cover all source prose, editable TeX, table grids, code spacing, links,
font loading and overflow. PDF text, mathematical glyphs and link targets must
match the source projection. A bounded single tall page preserves native text
diagrams and tables together without inventing source pagination. These PDFs
use `rendered_source` and remain distinguishable from native published PDFs.
The checker repeats the source, resource and rendered-content validation;
missing registry bindings or receipts cannot leave a valid imported editorial.

Complete image-bearing Markdown articles linked by the pinned BOI index use
`boi-linked-markdown-v1` in the repository editorial registry. The saved index
cell, commit/tree/blob, complete contest lineup, explicit judge link and final
statement URL/hash establish applicability. The article's original Markdown and
publication HTML have their own hashes: the index revision pins the link, not
the external article's version. This profile requires community classification
and the complete source document, including broader contextual sections.

The importer reads `source.md`, `publication.html`, the index snapshot and the
registered native PNGs under `assets/` from `--source-dir`. The publication's
`#doc` must exactly match the Markdown export. Only image URLs are rebased in
the canonical body. Original image bytes, source line/ordinal/URL, dimensions
and hashes are retained; missing or ambiguous image bindings stop the import.
Raw HTML and nonopaque images require separate review. The generated HTML embeds
the exact native images for offline rendering. Checks cover original AST nodes,
all prose, punctuation, code spaces, formula annotations and physical token
positions, links and complete footnotes. Every embedded PDF image pixel array
must match its original native PNG.

The derived PDF keeps one bounded complete page. Its named navigation targets
are aligned with the verified browser anchors, including print margins; the
unadjusted Chromium PDF is retained separately as `editorial.chromium.pdf`.
The corrected and unadjusted versions must render identically. Named target
checks convert the bottom-left PDF coordinates returned by
[`resolve_names`](https://pymupdf.readthedocs.io/en/latest/document.html#Document.resolve_names)
to page coordinates before comparison. This changes generated navigation only;
it does not rewrite the archived article, images, formulas or source limitations.

Native editorial PDFs recovered from a publication mirror use a separate,
reviewed registry, `source-lists/published-pdfs.json`. They do not
change the saved public catalog or invent catalog material records. The initial
`boi-repository-pdf-v1` binding pins the published contest UUID, year, day,
complete three-task lineup and task index; its catalogued BOI statement URL;
and an exact task cell in a saved repository README. The repository revision,
commit/tree snapshots, PDF and README SHA-256 values, and Git blob hashes are
checked offline on every export and corpus check. Every PDF page must retain
the reviewed native year/day/task header.

The separate `boi-repository-reviewed-pdf-v1` format handles analyses that lack
those uniform headers. It retains the same catalog, README-cell and Git-blob
checks, and requires an applicable content review bound to the archived final
problem statement URL and SHA-256. Native page/box text anchors are rechecked.
The review identifies slides, solution notes or proposal analysis and records
source-version differences. A related earlier proposal with a different final
interaction contract is retained as discovery evidence and does not fill the
published problem's editorial slot. Applicable proposal analysis keeps its
proposed scoring distinct from the canonical statement.

`corpus/sources/import_published_corpus_pdfs.py --source-dir <saved-snapshot>` installs
the registered native PDF paths plus `readme.md`, `commit.json` and `tree.json`
under `inputs/published-pdfs/`. Repeat `--contest <uuid>` to select contests;
use `--bindings <registry>` for a staged registry. The exporter and checker
accept the same registry with `--published-pdfs`. Existing native sources or
conflicting saved receipts require explicit reconciliation.

A reviewed switch from a native repository editorial to a complete published
PDF uses `--editorial-versions` on both exporter and checker. Its default registry
is `source-lists/editorial-versions.json`; an absent file enables no
reconciliations. The `repository-published-editorial-versions-v1` binding pins the
problem UUID, exact catalog title and contest membership, both publication URLs
and source hashes, both PDFs, the primary Markdown and transcription-review
hashes, and retained section/Markdown snapshots. The new primary must have a
ready transcription. Both original native validators still run; an overlap
without this explicit binding remains an error.

Retained input snapshots live under
`inputs/editorial-versions/<problem-uuid>/<source-sha256>/section.json` and
`body.md`. The old section must exactly retain its native source evidence,
language, kind, assets, status, issues and generated body hash. Its complete body
must match the native validator. A complete official alternative does not repair
truncated formulas or clear the earlier article's partial-source finding, and an
unknown native publication kind remains unknown. This format handles one native
repository alternative and one published primary; other conflicts still require
a separately supported reconciliation.

The canonical section and manifest expose the alternative in `retained_versions`
and pin the explicit decision in `version_reconciliation`. Each retained version
has a separate, frontmatter-bearing Markdown file at
`versions/<problem-uuid>.editorial.<source-sha256>.md` and a PDF slot at
`pdf/versions/<problem-uuid>/<source-sha256>/editorial.pdf`. The Markdown wrapper
retains the old section metadata and exact body bytes. Keeping `versions/` beside
`problems/` preserves original `../assets/` and `../attachments/` references.
Retained PDFs reuse their original objects without reprinting. Edited old
canonical bodies or version files are rejected rather than overwritten.

Problem readiness and coverage counts describe the selected primary once. The
checker reports retained alternatives separately as `retained_editorial_versions`,
includes their PDFs in slot/file totals, retains both native receipt families,
and verifies alternative metadata, body bytes, images and PDF hashes. Missing or
unbound version files fail verification. Hash caching lasts only for one checker
call, so a later call observes files changed after a prior successful check.

These files keep their original bytes and use PDF kind `published_pdf`.
Their full-page locators opt into the existing navigation-preserving packet
assembly policy, retaining internal named targets, offsets, destination points,
zoom and link appearance as well as external URLs. Original native files and
their saved source receipts remain available separately from derived contest
packets. The checker records `published-pdfs` receipts and their link counts.

The `boi-repository-selected-pdf-v1` format applies the same publication and
final-statement checks to a task inside a shared booklet. Its explicit
`selection` contains closed whole-page ranges with the existing navigation
policy, or ordered, nonoverlapping `regions` in physical source coordinates.
Every native text anchor must lie inside the task selection. Region selections
reject clipped embedded images, visible annotations, form fields and unsupported
links. Review the native text, vector drawings and task boundaries separately.
Native originals remain under `inputs/published-pdfs/` and are linked by path
and hash in `publication_original`; problem PDFs are labeled `excerpt`.
Region copies retain external links and convert internal links to the pinned
original URL with its physical page or named destination, following the existing
region-copy policy. Whole-page copies preserve closed internal navigation.
The checker independently derives each excerpt hash without writing or repairing
objects; `--check-pages` also compares selected page or region content and links.
Importing a reviewed PDF leaves its extracted Markdown partial until a separate
complete transcription and asset review passes.

The `organizer-event-section-pdf-v1` format handles a native organizer's shared
solution packet. Its first reviewed profile is CEOI 2006: six task identities,
both day lineups, the official index and download captures, byte-identical native
and catalog statement PDFs, and all original section boundaries are checked.
It uses the actual organizer URL and credits. The complete two-day source stays
separate from each one-day contest packet. Original source mistakes are retained
with review notes, alongside required libraries and other native attachments.

The `sua-2025-ecfinal` organizer profile binds the current original SUA slide
edition to the twelve Universal Cup Stage 15 catalog problems. It keeps the
2025 event edition, the actual 2026-02-02 event date, and the catalog's original
title and year distinct. The native index, captured downloads, both original
booklets, task/page mapping, completed source-content review and exact excerpt
bytes are pinned. Each selected catalog statement has its own checked digest;
the native booklet and individual catalog PDFs are not assumed byte-identical.
Recorded wording, sample-state, time-limit and editorial-edition differences
remain attached to the source. The older catalog booklets and QOJ discussion
editorials remain separate versions requiring explicit reconciliation.

SUA excerpt validation counts actual inline image placements as well as checking
every page and link. Resource-dictionary image listings alone miss its slide
backgrounds, shadows and bullets. Region excerpts retain the cover and closing
credits and link original named destinations through the original publication
URL. The full original keeps its internal navigation. Markdown preserves the
footnote, complement bar, boxed chains and native vector tree diagram; it uses
ordinary prose/list reflow rather than claiming page-image identity.

`corpus/sources/import_organizer_corpus_pdfs.py --bindings <registry> --contest <uuid>`
installs receipts for already retained organizer evidence. The exporter and
checker use the same `--published-pdfs` registry. Reviewed vector-preserving
excerpt bytes are adopted without reprinting or converting them again; the
checker compares every excerpt region and link with the original native PDF.
Read-only validation does not create or repair output objects. New organizer
editions need a separately reviewed source profile. Complete editorial Markdown
still requires its own full transcription, figure and attachment review.

Explicitly reviewed Beamer decks can use `beamer-presentation-v1` navigation.
The reader checks raw PDF annotation objects because the library's normal link
listing omits named viewer actions on these decks. Compilation preserves link
order, resolved targets, offsets, zoom and appearance, the reviewed GoToPage,
GoBack, GoForward and Find controls, inert read-only pdfpages helper widgets,
and simple page-replacement transitions. These are rechecked on copied pages.
Other forms, actions, widget appearances, chained actions, helper-name
collisions or presentation transitions require separate review. The default
navigation policy retains its existing restrictions.

Finding a PDF makes an extracted Markdown section partial. It becomes ready
only after a checked transcription covers its content, figures and samples.
Do not infer official/community classification merely from a mirror's host;
the classification may remain unknown while native source attribution is kept.

The Codeforces profile in the [repository registry](../source-lists/repository-editorials.json)
binds a community editorial to a published problem UUID, Codeforces task and
contest publication page, repository revision, source path, heading, author,
and content hashes. This profile handles C++ files whose leading block
comment contains the explanation. It retains the complete README context,
explanation, and reference implementation. Literal text blocks preserve ASCII
diagrams, formulas, tabs, and blank lines without guessing mathematical markup.

```sh
python corpus/sources/import_repository_corpus_editorials.py \
    --contest 22cdb27a-cde8-5517-b67c-263172db20c2 \
    --source-dir path/to/saved/repository
```

The saved snapshot must include `README.md` and the registered source paths.
The importer checks the original SHA-256 and Git blob hashes and the exact
tutorial link in the saved contest sidebar. It writes the original source,
README, Markdown, PDF, and review to `inputs/repository-editorials/<uuid>/`.
The exporter and checker revalidate those inputs, the task heading and letter,
the publication link, Markdown content, and community label. Parsed Markdown
must retain the README and both literal source blocks. The native PDF's complete
text must match that Markdown after whitespace, Unicode ligature, and invisible
formatting normalization; this catches lost text even if its PDF hash is updated.
Generated PDFs are identified as `rendered_source`; an independently sourced original problem PDF
keeps its existing slot. Complete task sets can supply a compiled contest PDF.

Image-bearing repository documents require an asset-aware adapter and are
rejected by this text-source adapter. Referenced articles remain references;
their content is not silently incorporated. Use `--bindings` on the importer
and `--repository-editorials` on the exporter and checker for another registry.

## Check the corpus

Pinned USACO HTML analyses can use `archived-usaco-html-v1` in the repository
editorial registry. This profile reconstructs the complete native Git tree,
checks both the analysis and full statement-packet blobs, and maps task codes
and unique native titles to catalog UUIDs within the exact year/month/division.
Native problem numbers and catalog indices remain separate; packet order can
differ from judge order. A non-English catalog title needs its existing exact
reviewed native-title/ID/contest alias. Mirror hosting alone establishes neither
official/community classification nor original publisher hosting; an unknown
editorial kind remains `null`, with the native printed author credit retained.

The complete `h2`-to-body-end HTML sibling range stays in Markdown, including raw
unwrapped prose, superscripts, code, native source artifacts and external links.
The repeated header image before that range is recorded explicitly as unselected
source context, with its literal path and dimensions. Its absent archive bytes
are not claimed preserved. Any figure inside the selected guide is rejected
until an asset-aware profile preserves it. Full original HTML remains retained.
PDF checking covers all visible text, links, bounds and every ASCII code/formula
block's rows, columns and blank lines. It recovers exact integer row gaps while
bounding Chromium's occasional one-CSS-pixel PDF text-run transition; a missing
blank line changes a full row and is rejected. Undated saved packets require a
pinned, visibly dated sibling from the same native release, alongside the
analysis's printed month/year and complete task lineup. Saved site chrome is
separate from the packet's own printed division heading. An identical completed native rendering
can be adopted with `--retained-renderings` after independent identity, DOM,
source-byte and PDF code-grid verification; unchanged probes need no rerender.

```sh
python corpus/check_problem_corpus.py --check-pages
```

Add `--progress` to write page comparison progress to standard error while
keeping the JSON report on standard output.

Run the exporter after completing source imports, then run the checker.
The checker reads every problem file, membership, source receipt, and image
hash. It verifies the PDF slots and their bytes, compares excerpt pages with
their originals, and checks every compiled contest page against the individual
problem PDFs in catalog order, including diagrams and interior pages. It also
checks the preserved original booklets and their order evidence. Its counts
are computed from the files and compared with the manifest.
Full-page comparisons retry at native or higher PDF scale when low-resolution
rendering differs. They allow at most one quantization step per color channel
when extracted text is identical. The report counts comparisons by their
accepted rendering scale.
PDF copies with Type3 fonts retain their cross-reference numbers: compacting
those numbers can drop visible glyphs while leaving extracted text unchanged.
Older compiled packets with these fonts are rebuilt before reuse.
Copies also retain page transparency groups and their referenced color spaces,
including indirect ICC objects. A page clipped into a Form keeps the page's
isolated blending behavior, so diagram colors survive both copying methods.
Native PDF slots must match the current rendering recorded in their source receipts.
The checker also verifies that figures in native printed PDFs fit on their pages.
The report states whether page comparisons ran and associates PDF-reader
diagnostics with the affected PDF slot and verification operation. Archived
originals keep their recorded bytes even when the reader repairs them in memory.

Focused conversion and provenance regressions run with
`python -m unittest discover -s tests -p test_problem_corpus.py`. The print-layout regression
uses the optional browser tools above.

The `usaco-release-zip-v1` profile preserves the pinned native October 2008
release ZIP, its complete six-task statement packet and six analysis pages.
It binds the native date/division/task codes/headings to the independent
reviewed contest index, including the existing Korean/English title aliases.
Each statement retains the original contest-wide best-three scoring prefix.
Wheel Rotation retains both original JPEG diagrams at their native positions.
Literal source rows, columns, tabs, blank lines and figure/prose intervals are
checked in the problem PDFs. JPEG checks require unchanged compressed DCT
streams and exactly equal decoded pixels using the same decoder for the native
file and PDF image; separate Pillow fingerprints remain recorded. Figures are
never recompressed to hide decoder differences. Editorials retain their actual
printed authors, solution-author credits, full code and native external links.
An archive mirror does not establish official/community classification or live
original hosting. Full-page checks also cover the assembled contest PDFs.

The same profile pins the complete November/December 2008 and January 2009
native releases. It binds all nine original division packets by date, full
task-code/heading sets and explicit title aliases; native Bronze task numbers
11--13 and Silver numbers 6--8 remain distinct from catalog letters. Original
announcements and scoring prefixes are preserved. All 29 analysis header images
remain available as exact ZIP members outside the selected analysis content.
Explicit native-artifact reviews preserve Auction's empty nested pre block,
Checkers' two nested decimal lists and Toy's subscript inside its code. The
checker accounts for the original list markers and source-derived subscript
font, advance, baseline and line-box geometry. Source markup is unchanged.
Previously printed PDFs can be independently checked against fresh source/GFM
layout evidence without reprinting; successful source renderings remain exact.

Scrabble's required `dict.txt` is bound to the exact native `scrab.dict.txt`
member in the original January 2009 data carrier. The dictionary's 24,830 words
reproduce all ten archived answers, including alphabetical ties and blank-tile
scores. Its printed URL remains unchanged; Markdown links to a local file with
the required download filename. Both problem PDFs embed the exact dictionary,
and required data is copied into assembled contest PDFs. Adding the file and
link is checked to leave the original page pixels unchanged. The source's
printed count of three blank-containing tests agrees with the native carrier;
the published statement and data bytes remain unchanged.

The required-file layer also validates Coggle's identical native dictionary
against all twelve archived boards, counting each word once and forbidding reuse
of a die. Cow Game's output-only native release retains ten input cases and empty
output placeholders in its exact `08feb.zip` carrier. That carrier is a separately
identified version: the original linked `cgame.zip` remains unrecovered. The case-ID
upper bound of 25 does not establish a count of published files. Preserve this gap
in statement completeness issues until the original download coverage is verified.
PDF attachments preserve original data bytes and page pixels; contest assembly
preserves source attachment metadata. Unsupported or mixed native file profiles
require explicit review. Caller edits cannot alter cached native source reviews.

The native-release profile also covers November/December 2007, January through
March 2008, the 2008 US Open, February/March 2009 and the 2009 US Open. The full
original division packets preserve their prefixes and original numbering even
where historical website widgets label every division Silver. Original JPEGs
retain their compressed bytes, native RGB or grayscale samples, and placement
between the source paragraphs. Grayscale diagrams retain PDF DeviceGray.

The `usaco-original-snapshot-html-v1` editorial profile separately retains an
archived original-site capture, its exact URL and timestamp, availability and
response evidence, and the earlier saved native ZIP version. A complete native
statement packet and independent contest index bind its task code, date and
catalog identity. Individually reviewed literal `<` characters in original C++
tokens or mathematical comparisons can be escaped for HTML display. Each edit
has an exact raw-source offset and before/after witness; reversing the edits must
recover the original capture byte for byte. No words, code, formulas, whitespace
or original mistakes are corrected. Both source versions remain retained. The
repeated publication banner is separately archived and verified outside the full
selected analysis body. Retained first-print PDFs can be adopted after matching
their source DOM, Markdown, native text and code-grid evidence.

The `atcoder-native-editorial-html-v1` profile binds the original task URL,
editorial page and author to the catalog membership. It retains the complete
Japanese article and native HTML/TeX Markdown, original response metadata,
publisher KaTeX 0.12.0 runtime/configuration/license, and unchanged semantic
MathML with original TeX annotations. Original mistakes and author uncertainty
remain unchanged. Input-only clarifications and pages containing only a link to
another solution require separate complete sources; they are not ready editorials.
Hosting alone does not establish official authorship. Original rating/crown PNGs
are retained separately with native dimensions, mode and RGBA fingerprints when
they occur outside the selected article.

For PDF presentation, all native proof disclosures are expanded following the
publisher's print template. Source Markdown retains their original state. Visible
text audits account explicitly for native list markers, implicit radical signs
and reviewed display-summation paint order without changing MathML. A wrapped
source link may produce several PDF annotations: each URI and rectangle is
checked against independently measured source line boxes. Existing complete PDFs
are imported byte for byte after source/GFM, math, text and code-grid checks;
reviewed renderings are never silently printed again.

The `atcoder-linked-editorial-html-v1` profile retains an original task's explicit
solution pointer and the complete linked article as separate credited source
parts. Both original responses, native task headings and author links remain
available. An independent equivalence review binds the original and linked task
versions, including input-layout/domain differences; the linked statement never
replaces the original statement or its figures. Native Japanese code comments
use source-browser glyph advances and literal row gaps in PDF checks. These
checks detect changed spacing even when extracted characters are identical.
The already reviewed combined PDF is adopted byte for byte without printing.

Native discussion editorial recovery retains the exact problem/discussion IDs,
published type, title, author and timestamps, canonical URL and retrieved alias.
A native Editorial label does not establish complete solution coverage. Empty
posts, notices, supplements, partial-score methods and linked hints retain their
source-role findings; original model credits and publisher formula mistakes are
preserved. Truncated native formulas require a completeness finding rather than
an invented repair.

New source families can supply an explicit stylesheet and PDF verifier to the
native renderer. Defaults retain the existing source-family behavior. Native
`menclose notation="box"` receives additive border/padding CSS because Chromium
otherwise omits the enclosure. The original MathML remains unchanged. Box checks
require independently measured source geometry before the first print, complete
native-color vector rectangles with the source border width, and visible pixels
on all four edges. The geometry permits two CSS pixels for MathML font-metric and
paint rounding. Missing or hidden borders are rejected even with identical text.

Link geometry ignores only zero-area DOM line boxes, which have no clickable
PDF area. Unicode code checks retain the original full-width punctuation as
literal PDF characters in addition to the complete normalized text audit, source
glyph advances, font sizes and blank-line gaps. Source geometry loads the original
retained image bytes offline before measuring; native WebP figures retain their
original files and undergo the same exact PDF RGB checks as other opaque images.

The `qoj-discussion-editorial-html-v1` registry binds the exact original response,
canonical problem/discussion IDs, native title/author/timestamps, published type,
source-role review and completeness issues. It retains the publisher's original
MathJax 2.7.9 SVG configuration, input parser dependencies, license and source
TeX alongside the unchanged MathML. Reviewed existing PDFs are adopted byte for
byte. A partial source stays partial through import and receipt validation;
changing its issues, attribution, assets or saved verification counts is rejected.

Some native links contain math. Chromium emits an annotation for the anchor and
additional annotations for linked MathML nodes and text ranges. Their original
URLs and independently measured source rectangles are all checked. A source
reconstruction at the rounded PDF content width can supplement a preprint link
witness when rounding changes a line break. This uses only the bounded paper
size as layout context, with at most one CSS pixel of paper-format rounding;
target text/link positions never supply source expectations. A supplementary
measurement made after printing is recorded as such, and the original preprint
witness remains retained.
