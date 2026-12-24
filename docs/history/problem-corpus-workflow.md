# Corpus workflow with bounded AI use

Maintain the complete Global ICPC/Olympiad scope: faithful statement and editorial
Markdown per problem, plus statement and editorial PDFs per problem and contest.
The canonical UUID Markdown, separate reviewed transcriptions, source versions,
native assets and attachments remain authoritative. Source errors stay as printed.

Latest verified snapshot: **2026-12-24** (`2026-12-24-automatic-conversions`), 6,133
Global ICPC/Olympiad problems in 1,045 contests. `scripts/convert_corpus_pdfs.py` added
1,810 statements and 116 editorials from LaTeX PDFs without a language model or a
reviewer; `conversions/report.json` lists the sections it queued, with reasons.

| Problem role | PDF available | Markdown ready |
| --- | ---: | ---: |
| Statement | 6,133 / 6,133 (100%) | 4,075 / 6,133 (66.4%) |
| Editorial | 2,726 / 6,133 (44.4%) | 1,565 / 6,133 (25.5%) |

Both sections are ready for 1,511 problems. Contest PDFs cover all 1,045 statement
sets and 670 editorial sets. The complete goal remains active; unfinished roles
and unavailable recorded sources remain explicit in checkpoint worklists.

Some tools named below finished their work and were removed on 2026-12-24. Git keeps
them: `git show 2346741:scripts/<name>.py`.

## Work allocation

| Stage | Local deterministic work | AI work |
| --- | --- | --- |
| Inventory | Read catalog and manifests; deduplicate source bytes; prioritize missing roles | None |
| Acquire | Cache referenced original documents and all assets; record URL/hash/version | Investigate ambiguous or unavailable sources only |
| Bind | Match exact task IDs and complete contest lineup; propose heading/page/region locators | Resolve ambiguous mappings and shared context |
| Convert | Convert LaTeX PDFs with `convert_corpus_pdfs.py`; use a source-family HTML/Markdown/TeX adapter; copy native PDFs and media; preserve literal blocks | Transcribe unsupported PDF fragments and resolve specific discrepancies |
| Verify | Source structure/math/code/table comparisons; native asset/hash/alpha checks; PDF page checks | Compare unresolved source regions against rendered candidates |
| Integrate | Validate a closed affected scope, accumulate accepted changes, export/check one larger global batch | None |

The first implementation is [problem_corpus_pipeline.py](../../corpus/problem_corpus_pipeline.py).
It is an offline runner with **no model client and no global installer**. Current
adapters are native AtCoder statement HTML and archived PDF sources with existing
task locators. Other source families produce an explicit unsupported outcome.
The existing source importers remain reusable adapters; the pilot does not claim
to replace all of them.

## States and review policy

- `validated`: fresh HTML conversion passed the production source-structure
  round trip, native asset checks and offline PDF rendering without renderer issues.
  This is a staging decision; it does not rewrite a global ready status.
- `partial`: a PDF text draft exists, but editable math, tables, figures, literals,
  source context or completeness still need comparison. A readable PDF or matching
  word count is insufficient.
- `ready` with `unchanged-approved-review-reused`: the production transcription
  validator accepted an existing complete review bound to the same original source,
  locator, selected PDF, Markdown and asset bytes. This reuses earlier review;
  it is not fresh PDF transcription.
- `failed`: identity, bytes, source structure, media, locator or another validation
  gate failed. Failure is not automatically sent to AI or converted into readiness.

Keep publication dates, author/copyright blocks, interactive protocols, grader files,
all languages and alternate editorial versions. Do not infer editorial nonexistence
from a missing recorded source. Problem PDFs and contest coverage/order are separate
claims. Ambiguous mappings and unrecognized layouts remain unresolved.

## Storage, cache and execution

Each stage writes into a temporary directory, then atomically publishes a completion
receipt and artifact hashes. Interrupted jobs have no valid completion receipt.
Warm runs verify cache contents before reuse. Changed source bytes, selections,
review bytes, relevant implementation hashes, dependencies, font inventory, math
runtime or browser version invalidate the corresponding cache identity.
Native page evidence is cached by source digest and physical page; a shared cover
is extracted once even when five task excerpts use it.

Use one writer per output directory. Independent batches can use separate staging
outputs. The integration coordinator writes global registries/manifests and compares
its verified baseline before installing. A corpus-wide writer lock prevents
different batches from integrating concurrently. Bulk source
acquisition and staging should not block on a global export. This replaces keeping
source captures solely in a chat tool cache or a long-running process's RAM.

Preserve original image bytes and hashes. Native PDF figures retain physical source
page/region/xref metadata, vector outlines and transparency. The production figure
validator is reused for approved PDFs. Fresh PDF drafts expose graphics inventories
but do not claim complete Markdown artwork extraction. Native source PDFs retain
that content while review is pending. Missing assets fail validation.

The runner reads the main corpus and writes only to an isolated output. It blocks
HTTP(S) browser requests and has no download or model-execution stage. Trial output
is on `/tmp` because the main disk has little space; reports needed for retention
are copied into this repository. `/tmp` is disposable and is not long-term storage.

## AI boundary and accounting

The pilot batch sets `max_ai_calls: 0`. Its exception queue records a source digest,
exact role, local evidence paths, a bounded text draft, and a specific review reason.
It carries no embedded screenshots or base64. If text exceeds its input-character
budget, the request says `scope_requires_split`; it never silently truncates source.

For the future AI adapter:

1. Read one pending request; load only its task region and necessary shared context.
2. Enforce input tokens, output tokens, attempts and per-batch budget before a call.
   The prototype's character bound is not an exact token count.
3. Return Markdown/locator changes as data. Re-run deterministic checks, and retain
   the source-to-render review evidence. The model cannot declare its own output
   ready merely by setting a JSON flag.
4. Record actual provider usage per request. Reuse accepted fragments by exact
   source/configuration hash. A failed or exhausted request remains partial.

Pipeline model usage excludes the interactive work used to implement and inspect
the pipeline. The pilot's zero model calls do **not** mean this development
conversation used zero tokens. No percentage saving for the remaining corpus is
claimed from this small regression batch.

## Pilot and acceptance criteria

The [batch definition](../../tests/fixtures/problem-corpus-pilot.json) contains seven
completed problems / twelve sections:

- All five JOI 2008 Finals statement/editorial pairs: Japanese text, math, literal
  pseudocode, diagrams, scoring tables and publication credits.
- NERC 2020 Finals L editorial: native masked bitmap artwork.
- NERC 2020 Finals N statement: native vector sample diagrams and literal samples.

Fresh conversion runs first without reading the gold Markdown. It uses existing
catalog/source bindings and reviewed PDF page locators, so this is **not** a blind
test of automatic contest splitting or source discovery. Reviewed mode then tests
reuse of complete source-bound PDF approvals. Gold text is compared after those
runs. This is known regression data, not an untouched evaluation set.

Accept this prototype only if fresh HTML matches reviewed body bytes and assets,
PDF drafts stay partial, reviewed reuse matches all twelve bodies/assets, all seven
native PDF reconstructions match prior bytes, warm runs execute no conversion
stages, and injected errors fail validation. Focused tests additionally exercise
interruption recovery, corrupt receipts/artifacts, input/version invalidation and
single-writer protection.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/problem_corpus_pipeline.py benchmark \
    --batch tests/fixtures/problem-corpus-pilot.json \
    --output /tmp/ps-checklist-corpus-workflow-pilot

PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_problem_corpus_pipeline -v
```

Use a new output directory for a cold benchmark. `plan` describes dispatch without
conversion; `run --mode fresh` writes candidates and `exceptions.json`; `run --mode
reviewed` permits exact prior-review reuse. The CLI exits nonzero for failed jobs.
The retained fixture pins the original verified manifest. After another global
checkpoint, explicitly create a new batch copy with that checkpoint's manifest
digest and review its target bindings before running. Keep the original fixture
and report as historical evidence; a baseline mismatch is not a cache failure.

## Measured results

The retained [pilot report](benchmarks/problem-corpus-pipeline-pilot.json) records
the twelve-section trial and all thirteen fault probes. The final local fresh run
took 7.22 seconds; its warm run took 1.15 seconds with zero stages re-executed.
Those times exclude pipeline initialization and a full global export/check.
The complete benchmark command, including initialization, four runs and fault
probes, took 16.49 seconds on this machine.

| Measurement | Result |
| --- | --- |
| Fresh native HTML bodies and asset records matching gold | 5 / 5 |
| Fresh PDF Markdown drafts correctly left partial | 7 / 7 |
| Native PDF reconstructions matching previously reviewed bytes | 7 / 7 |
| Source PDF page/region comparisons | 25 passed |
| Review-reuse bodies and asset records matching gold | 12 / 12 |
| Corruption/source/coverage fault probes rejected | 13 / 13 |
| Cache, recovery, source-content and locking tests | 8 passed |
| Model calls and pipeline model tokens | 0 |

The seven PDF cases in the review-reuse result inherit an earlier complete review;
they are not evidence of fresh automatic PDF-to-Markdown transcription. The fresh
PDF drafts remain partial, including those whose source has no artwork.

## Bounded fresh PDF review

[problem_corpus_review.py](../../corpus/batches/problem_corpus_review.py) validates partial
source-bound candidates with the production transcription validator, renders each
candidate locally, and caches its Markdown, equation inventory and preview. An
optional combined preview shares only an exact common publication-context prefix.
It never grants approval or installs global files. AI authorship and actual visual
source review are separate from this renderer's zero model calls.

[problem_corpus_review_scope.py](../../corpus/batches/problem_corpus_review_scope.py) takes
explicit approved review files, closes all affected contest memberships, overlays
them onto retained reviews in an isolated output, and runs the production exporter
and checker. It requires every native PDF slot, contest record, unrelated role and
root metadata field to stay unchanged. An exported target body must exactly match
its approved Markdown. Temporary output on another filesystem uses atomic copies
when hardlinks are unavailable.

The first fresh batch is Moscow2024's thirteen editorials from its shared three-page
native source. All source pages and all four combined-preview pages were actually
viewed; all 77 math expressions and full bodies were compared. This source has no
bitmap figures or non-mathematical diagrams. Its reprint header and apparent errors,
including the printed `digtis` and `numbed`, were preserved. Source algorithms were
not independently corrected or certified. The thirteen new review files passed
the production validator and an isolated export/check covering 28 PDF slots.
All statements, native PDFs, source versions and root metadata stayed unchanged.

The approved Markdown, source captures, previews, implementation snapshots and
scoped canonical evidence are retained under
`storage/output/problem-corpus-workflow/moscow2024-editorial-markdown-preparation`.
See the [source/render review](benchmarks/problem-corpus-moscow2024-markdown-review.json)
and [scoped preservation audit](benchmarks/problem-corpus-moscow2024-markdown-scope.json).
These thirteen ready transcriptions are staged; they have not increased the global
ready count. Their source reading/transcription and visual comparison used the
interactive assistant; that work is not represented as zero AI tokens.

The first global PDF checkpoint passed and was frozen with thirteen additional
problem editorial PDFs. The next integration combines these thirteen reviewed
Markdown roles and Moscow2022's twelve new editorial PDFs. Its concrete inputs,
expected counts and runtime pointers are recorded in
`storage/output/problem-corpus-workflow/next-combined-integration.json`.

## Shared editorial booklet preparation

[problem_corpus_shared_book.py](../../corpus/batches/problem_corpus_shared_book.py) adds a
conservative native heading profile. It requires exact task indices/titles for
the complete contest lineup, aligned task headings, ruled common header/footer
context, single-contest membership closure and no annotations or navigation.
Unsupported or ambiguous source layouts are rejected. Matching normalization is
limited to identity comparison; printed text, ligatures and punctuation remain.

The mapper proposes full-width regions, preserves cross-page continuations and
shared publication context, rejects cuts through native glyphs/paths/images,
and proves every native visible component is covered. It uses the production PDF
splitter and source-region comparisons. The resulting Markdown is still partial.
It does not decide official/community classification or update contest coverage.

Against the completed NERC2020 Finals booklet, all fifteen task selections matched
the previously reviewed native glyph identities and positions, and all sixty
source-region comparisons passed. Blank-margin cuts can differ, so byte identity
with the old excerpts is not claimed. Six additional tests reject wrong/missing
headings, crossed artwork and annotations, and check cross-page context handling.
See the [booklet report](benchmarks/problem-corpus-shared-book-pilot.json).

After that verification, the same profile prepared Moscow2024's thirteen missing
individual editorial PDFs in 6.16 seconds, with forty-two region comparisons and
zero model calls. They are staged outside the global corpus. Source text retains
the booklet's Tsinghua2025 reprint header; the catalog's Moscow2024 identity is not
silently substituted into the source. The Markdown drafts remain partial. This is
new corpus preparation, separate from the global coverage count.
The subsequent isolated contest export/check passed for all twenty-eight PDF
slots. All thirteen original statement materials/bodies/root metadata and both
original contest PDFs remained unchanged. The thirteen new PDFs matched the
independently compared staging bytes. These are scoped checks, not a full global
check. See the
[next-batch pilot audit](benchmarks/problem-corpus-workflow-next-batch-pilot.json).

The Moscow staging was additionally saved under
`storage/output/problem-corpus-workflow/moscow2024-staging.tar.gz`, with a sibling
receipt containing the archive hash and all seventy-one restored member hashes.
This preserves the staging beyond `/tmp` cleanup. The subsequent global integration
passed its exact export comparison and is undergoing the full global check. Consult
the [rollout progress](benchmarks/problem-corpus-workflow-progress.json) for the
last verified checkpoint; an exported manifest alone is not a verified checkpoint.

Moscow2022 independently passed the same profile: twelve missing editorial PDFs,
fifty-seven native region comparisons, and a complete scoped export/check of
twenty-six PDF slots. Its statement bodies/materials, root metadata and original
contest PDFs stayed unchanged. Its Markdown remains partial. The durable staging
archive has sixty-six verified member hashes. The
[second scoped audit](benchmarks/problem-corpus-workflow-moscow2022-pilot.json)
records this preparation separately from global integration.

The [layout coverage scan](benchmarks/problem-corpus-layout-coverage.json) tested
all 107 previously inventoried pending-role contests with archived editorial books
and closed single-contest membership, excluding the already selected Moscow2024
batch. Only Moscow2022 matched this profile, covering twelve missing individual
PDFs. The other 106 were rejected: 67 require an unruled/other-layout profile, 38
have rotation or native navigation/annotations, and one has an incomplete or
different ordered heading lineup. These are routing results, not proof that a
source lacks editorials. They show that the current mapper is conservative and
has narrow coverage; its completed-data regression is not evidence of universal
booklet splitting.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/problem_corpus_shared_book.py \
    --contest 30ec0162-2183-5da2-9806-97e4245a8393 --compare-reviewed \
    --output /tmp/ps-checklist-shared-book-regression

PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest tests.test_problem_corpus_shared_book -v
```

## Reusable preparation and integration

Use the same four commands for each supported booklet, without adding a contest
script:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/problem_corpus_shared_book.py \
    --contest CONTEST_UUID --output /tmp/corpus-native-stage
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/problem_corpus_scoped.py \
    --stage /tmp/corpus-native-stage --output /tmp/corpus-scoped-pilot
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/problem_corpus_archive.py \
    --stage /tmp/corpus-native-stage \
    --archive storage/output/problem-corpus-workflow/BATCH-staging.tar.gz
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/problem_corpus_merge.py prepare \
    --corpus storage/output/problem-corpus \
    --checkpoint storage/output/problem-corpus/checkpoints/VERIFIED_BASELINE \
    --pilot /tmp/corpus-scoped-pilot \
    --source-archive storage/output/problem-corpus-workflow/BATCH-staging.tar.gz \
    --work storage/output/problem-corpus/inputs/BATCH --name CHECKPOINT_NAME
```

Inspect the prepared plan, then run `problem_corpus_merge.py run --work` with that
same work directory. Preparation checks every
previous input pin and canonical Markdown hash. It permits only the exact scoped
missing-PDF recovery, keeps PDF-derived Markdown partial, and rejects unrelated
role/source/version changes. Twelve focused merger tests cover those guards,
diagnostic rejection, cross-batch writer exclusion and interrupted-check recovery.

The runner performs one full export/check, compares the exact expected manifest
and affected Markdown, preserves old PDF slots, images and reviewed transcription
counts, and freezes the next checkpoint only after those checks pass. It retains
raw diagnostics and permits only changes to repetition counts. Successful export
and check receipts are reused on resume. Source evidence becomes immutable at
freeze; mutable process state stays in a sibling `.runtime` directory.

If both an interrupted check and its parent are confirmed absent, use
`recover-interrupted-check --work` before resuming. It retains the original records
and diagnostics, refuses to discard a completed or nonempty report, and preserves
the successful export. The runner validates completed report hashes on reuse.
Unrelated test changes require explicit old/new hashes and both retained byte
versions; source-data changes cannot use this test-only mechanism. Historical
test results remain historical.

The native-only merger handles one closed contest per prepared native archive.
Global integrations are serialized; independent staging is supported.

The [combined coordinator](../../corpus/batches/problem_corpus_integrate.py) now accepts a
prepared native-PDF component and a disjoint approved-Markdown scope. It verifies
both source snapshots, canonical bodies, native slots and retained artwork, then
installs their inputs for one full global export/check. The native-only merger
above remains available for individual native components. Scopes are disjoint by
default. Explicit `--review-after-native` permits Markdown approval for the same
recovered native role only when the reviewed baseline exactly matches the native
recovery result, including PDF bytes and contest metadata. Approval bytes are bound
to the checked Markdown scope; partial or
already-ready roles cannot be counted as new approvals. New transcripts are added
without overwriting previously retained review versions.

Twenty-one focused tests passed for composition, source/version/artwork retention,
ready counts, closure, source drift, both ready-role queues, individual versus
contest PDF gaps, corpus locking and interrupted checks. The first combined batch
contains twelve new native editorial PDFs and thirteen freshly reviewed editorial
Markdown bodies across twenty-five problems. Expected totals are 2,657 problem
editorial PDFs and 1,383 ready editorial Markdown sections. Its full export/check
passed and the checkpoint is now frozen at those totals. The
[result audit](benchmarks/problem-corpus-combined-integration-result.json) also
records 82 pinned source/current-render evidence files and 598 validated PDF
transcriptions. The new bodies, native PDFs and unchanged-role guards passed.

The [checkpoint writer](../../corpus/batches/problem_corpus_checkpoint.py) recomputes complete
remaining-work queues and PDF gaps, preserves historical native/source-completeness
evidence, and retains immutable implementation snapshots with the batch. Runtime
records remain outside pinned evidence. Long global jobs use an independent
process session; a supervised runner was observed terminating with exit 143 after
about fifteen minutes, before its checker completed. Its records were retained,
both stopped processes were confirmed absent, and the successful export was reused.
The subsequent independent check completed successfully.

## Static slide source profile

[problem_corpus_slides.py](../../corpus/batches/problem_corpus_slides.py) adds full-page
selection for static landscape presentations. It requires one known native task
heading on every content page, complete ordered ownership, consistent heading
geometry, an explicit review/solutions cover with the catalog year, and no native
navigation, actions, transitions, forms or attachments. Colon-suffixed continuation
headings may continue only the active task. Covers and their credits are included
in every individual PDF. Unknown pages and ambiguous titles are rejected.

When catalog titles are translated, native English titles can be read from the
already-bound statement PDF, after checking its bytes, contest and printed task
index. This records an independent source alias without translating or changing
the catalog or native publication. NEERC2010 needed three such aliases.

The profile staged eleven NEERC2010 editorial PDFs from fifteen original pages.
All twenty-five selected full-page regions matched their native sources. The
complete scoped export/check passed for twenty-four PDF slots, preserving all
statements, original contest PDFs and root metadata. Markdown remains partial.
The durable archive has sixty-one verified member hashes. See the
[batch report](benchmarks/problem-corpus-static-slides-neerc2010.json).

The eleven NEERC2010 editorial bodies have subsequently passed fresh source and
current-render comparison, covering fifteen source slides, four rendered pages
and 56 math expressions. Credits, continuation headings, bullet hierarchy, literal
digit patterns, grouping markers, emphasis and apparent source errors are retained.
There are no substantive diagrams or bitmap figures; border decoration remains in
the native PDFs. The approved scoped export/check passed for all twenty-four PDF
slots, preserving the complete statement roles and all native PDF bindings.

Twenty-five focused integration/recovery tests passed, including four dependent
integration cases. The new combined job installs eleven native PDFs and eleven
approved editorial bodies in one full global export/check. Its expected totals
are 2,668 problem editorial PDFs and 1,394 ready editorial Markdown sections;
these totals remain unverified until that job completes. The preceding verified
checkpoint remains authoritative. Source/render evidence was copied and checked
before launch; interactive AI authorship and review consume tokens separately
from the offline renderer's zero model calls. See the
[review receipt](benchmarks/problem-corpus-neerc2010-markdown-review.json).

That combined NEERC2010 job has now passed the complete global export/check and
is frozen. The checkpoint contains 2,668 problem editorial PDFs, 1,394 ready
editorial Markdown sections, 10,540 PDF slots and 609 validated PDF
transcriptions. All 6,122 unrelated canonical files and prior PDF payloads remain
unchanged. See the
[integration result](benchmarks/problem-corpus-neerc2010-integration-result.json).

Nine focused tests passed. Three already-completed interactive presentations were
correctly rejected because their names, opening actions or transitions require
another profile; there is no positive completed static-booklet fixture in this
regression. The new batch instead has direct native-page comparisons. A scan of
106 remaining closed booklet candidates supported only NEERC2010: 45 require a
portrait profile, 43 preserve navigation/actions, and the rest exceed budgets or
need other heading/context handling. This is conservative routing, not a general
PDF conversion claim. See the
[routing audit](benchmarks/problem-corpus-static-slide-layout-coverage.json).

## Portrait books with shared summaries and statistics

[problem_corpus_portrait.py](../../corpus/batches/problem_corpus_portrait.py) identifies the
upper and lower margin rules repeated across every source page. Additional body
table rules are retained. It requires matching publication context and contest
year, exact physical pagination, complete ordered source-bound task headings and
safe whitespace boundaries. Native navigation, actions, forms, attachments and
annotations require another profile.

An explicit initial "Problems summary" section is retained as shared context in
every individual PDF, including its author/developer table, statistics, charts
and other native ink. Per-task credits, tables and diagrams retain their task
ownership. Every glyph, bitmap placement and vector path must lie inside a
selected region; boundaries crossing native ink are rejected. Source-bound
statement headings supply aliases without translating the catalog or source.

Ten focused tests passed. A positive regression on the already completed NERC
2020 online booklet matched native glyph identities/origins and bitmap/vector
ownership for all fifteen problems; all sixty new native-region comparisons
passed. This is a source-preservation regression, not fresh Markdown approval.

The new NERC2017 batch stages twelve editorial PDFs from fourteen source pages.
All 109 native-region comparisons and the isolated export/check for twenty-six
PDF slots passed. Statements, root metadata and both original contest PDFs are
preserved. Its durable archive contains sixty-six hash-verified members; the
complete checked scope, regression payloads and implementation are retained.
The isolated baseline also records full-catalog membership closure and exact
canonical-body hashes from the frozen global checkpoint, avoiding concurrent
global export changes during staging.

The [batch receipt](benchmarks/problem-corpus-portrait-nerc2017.json) records twelve
staged PDFs, zero global installs and partial fresh Markdown. Of forty-five
portrait candidates, this profile supports one; twenty-nine require different
margin handling, eleven contain document navigation/actions and four need other
heading/page handling. See the
[routing audit](benchmarks/problem-corpus-portrait-layout-coverage.json).

The twelve NERC2017 editorial Markdown bodies have subsequently passed comparison
against all fourteen source pages and all thirteen current combined-preview
pages. This covers 395 editable math expressions and 32 placements of 21 native
SVG assets. Shared summary tables and shaded bars, author/developer credits,
submission charts, records, diagrams and labelled grids are retained. The dense
three-row Great Wall expansion remains a native vector figure and was compared
at enlarged size, including its unlabelled final row. Apparent source errors and
claims are preserved. The approved scope passed export/check and preservation
for all twenty-six PDF slots. See the
[source/render receipt](benchmarks/problem-corpus-nerc2017-markdown-review.json)
and [scope audit](benchmarks/problem-corpus-nerc2017-markdown-scope.json).

The shared preview backend previously expected every figure to become a raster
image in the PDF; Chromium prints SVGs as vector paths. The review-only
[SVG preview adapter](../../corpus/batches/problem_corpus_review_render.py) makes 4x PNG
references at each SVG's native layout width. Original Markdown and source SVG
bytes stay unchanged. It checks unchanged prose, math, code and figure-placement
structure, allowing only outer math whitespace and preview image attributes;
the existing PDF raster-dimension and page-bound checks still apply. Three focused
browser tests cover the prior failure, repeated figures, inline/display math and
literal code. The guarded figures' source index must exactly equal the approved
assets, and retained native figures cannot disappear.

Thirty-three focused integration, recovery and preview tests passed. The combined
global job subsequently passed the complete export/check and was frozen at
`2026-12-06-nerc2017-pdfs-and-editorials-ready`: 2,680 problem editorial PDFs,
1,406 ready editorial sections, 2,127 ready statements and 997 active image assets.
Its twelve native PDFs, twelve approved bodies and twenty-one source SVG assets
are installed. See the [integration result](benchmarks/problem-corpus-nerc2017-integration-result.json).
The checkpoint also retains an audited freeze recovery: a concurrent fetcher edit
changed only its guarded CLI main body, while its imported helpers were identical;
the publisher script was unreferenced by corpus execution. Exact before/after
bytes were retained, and all 10,533 PDF and 997 image payloads were rehashed.

The integrator now also accepts a checked Markdown scope without `--pdf-work`:
provide `--previous-checkpoint` and the existing review pilot, approval and
transcription arguments. This mode preserves every PDF slot and source selection,
requires complete contest/membership closure, installs only approved Markdown and
assets, and retains the full global export/check/freeze gate. It creates no native
recovery receipt and records zero new PDFs. A replay of thirteen completed Moscow
2024 editorials reproduced the previously verified rows with every native PDF
unchanged; an injected PDF change was rejected. This is reuse verification, not
fresh transcription evidence. See the [gold replay](benchmarks/problem-corpus-markdown-only-gold-regression.json).

NEERC2010 statement review found defects in the selected original booklet itself:
Cactus and Dome lack their illustrations, Jungle is clipped, and K-Graph lacks
the two graphs and clips its color legend. Fresh downloads from both official
URLs still match the saved original bytes. Independent MuPDF and Poppler renders
confirm the blank Cactus figure. A [complete native mirror](https://avt.vogu35.ru/problems/statements/neerc2010/problems.pdf)
restores these graphics; all thirteen pages were viewed and all prose/sample tokens
outside explicitly reviewed figure rectangles match. Both full editions, original
problem PDFs and original Markdown are retained in isolated staging. Eleven new
native excerpts passed page-content comparisons, and eleven alternate-edition
Markdown bodies passed source/render review (202 editable formulas, eighteen
editable sample cases, eight SVG assets). The visible-space-marker sample remains
native vector artwork. All eleven statements are now verified and frozen. The
seven intact original PDF selections stayed unchanged; four problem PDFs and the
contest booklet were replaced with complete native mirror versions. Five retired
PDF payloads and the four exact prior Markdown files remain in an indexed vault.
The mirror keeps its actual publication URL/hash and is recorded as an explicit
local catalog/archive augmentation. The existing native-heading order validator
checks all eleven task bindings even though seven still use the original edition.
No core exporter/checker change was needed. The full export/check passed with
2,138 ready statements, 1,406 ready editorials, 1,005 active images and 632 reviewed
transcriptions in the 6,133-problem snapshot. See the
[source recovery report](benchmarks/problem-corpus-neerc2010-statement-source-recovery.json)
and [verified result](benchmarks/problem-corpus-neerc2010-all-statements-result.json).

Nine focused edition/crop guards and thirty-five integration/recovery tests passed.
Visual review caught a clipped outer Game of 10 table border before approval;
the corrected crop passes a guard against cutting through source words, vector
ink and bitmap placements. The corrected native asset and render were viewed,
and the initial rejected crop evidence remains available. Text equality alone is
never treated as proof of diagram completeness.

Fifty-five focused integration, recovery, edition and source-transition tests
subsequently passed, including rejecting an unverified predecessor, a changed
sealed input and a corrupt retained checkpoint manifest before installation.
The real four-source scope also rejected seven injected preservation faults.

The next statement batch has twelve NERC2017 problems and fourteen native pages,
all captured and viewed. Source discovery found twelve native TeX statements in
the [official jury ZIP](https://nerc.itmo.ru/archive/2017/neerc-2017-archive.zip)
(212,474 bytes), and the previous contest also publishes a 32,359-byte statement
source RAR. These archives are retained with member hashes; no downloaded build,
generator or solution code was executed. Prefer source discovery before fresh PDF
transcription when this kind of material is available.

The new [native TeX converter](../../corpus/batches/problem_corpus_latex.py) protects literal
samples and numbered code before stripping comments, preserves math and struck
text, binds every illustration to an explicit native PDF asset, and rejects
unreviewed prose commands/environments. Pandoc can silently discard unknown TeX
commands, so checking only its raw nodes was insufficient; a focused regression
now requires the explicit dialect guard. Nine focused converter tests passed,
including preserving the native singular/plural example heading and the
Connections layout command. All twelve NERC2017 units converted without model
calls. The eleven native illustration placements have explicit PDF-bound SVGs;
word, vector-ink and bitmap crop guards rejected an initial clipped shot marker
and negative-axis tails before the corrected crops passed. Both rejected and
corrected evidence are retained.

All fourteen native statement pages and seventeen combined rendered pages have
been reviewed. Literal prose comparison found no missing or replaced source
words, and all nineteen input/output sample cases match row by row and token by
token. The separate visual comparison checked 354 editable math expressions,
interaction formats, the numbered nine-line Hack listing, struck text, Box's
eleven cube nets and the complete diagram axes. Word alignment alone did not
establish formula or typography fidelity. The twelve approved statements passed
the closed-scope export/check with all twenty-six PDF slots and unrelated roles
unchanged. See the [source/render review](benchmarks/problem-corpus-nerc2017-statement-markdown-review.json)
and [scope audit](benchmarks/problem-corpus-nerc2017-statement-markdown-scope.json).
The Markdown-only global export/check subsequently passed and was frozen at
`2026-12-07-nerc2017-all-statements-ready`. All twelve statements are globally
ready; every statement and editorial in this contest is now ready. The full
6,133-problem snapshot has 2,150 ready statements, 1,406 ready editorials, 1,348
problems with both sections ready, 1,016 active image assets and 644 reviewed PDF
transcriptions. All 10,552 native PDF slots and source selections stayed unchanged.
The frozen work retains 64,661 review inputs. See the
[verified integration result](benchmarks/problem-corpus-nerc2017-statement-markdown-result.json).

A fresh-source gold experiment used four already completed NEERC2010 problems.
Factorial Simplification and Ideal Path matched prose words, ordered formulas
under documented notation/spacing normalization, and every sample row/token.
Evacuation Plan's official TeX has different wording and an additional variable
reference compared with the selected PDF, so it is flagged as a source-edition
exception. Hands of Poker uses unreviewed custom macros and remains queued.
The experiment grants no new readiness and does not replace the existing approved
PDF transcriptions. Punctuation/typography, arbitrary algebraic equivalence and
native figure fidelity remain separate checks. See the
[gold experiment](benchmarks/problem-corpus-native-tex-gold-regression.json) and
[fresh conversion queue](benchmarks/problem-corpus-native-tex-first-pass.json).
The converter itself makes no model or network calls; source discovery, AI coding
and visual review have separate costs.

The next source-discovery batch retained 92 NEERC2016 statement, editorial, style
and graphic members using checked HTTP ranges and native ZIP CRC validation.
The range capture pins a strong HTTP ETag, response ranges, response/member hashes
and archive size; it does not claim a whole-archive SHA. A warm offline replay
reproduced all 92 members in 0.27 seconds with no HTTP calls. Corrupt cached bytes,
a changed archive ETag and a corrupt compressed member with an updated cache hash
were all rejected. An initial whole-archive attempt exceeded its 20 MiB bound,
and the first range pass encountered a connection timeout; retained valid ranges
were reused when it resumed. The retained ranges total 1,583,119 bytes, excluding
the discarded initial attempt. See the
[acquisition and review report](benchmarks/problem-corpus-neerc2016-native-source-preparation.json).

This new batch also exposed a real sample-conversion exception: List of Primes
uses TeX's active tilde to print a leading space. The literal row comparison
caught the incorrect tilde before any readiness approval. The initial partial
draft and mismatch evidence remain retained, and the converter now queues TeX
active sample characters for an explicit profile. Ten focused converter tests
pass, and fresh conversion still reproduces all twelve approved NERC2017 bodies
byte for byte. Literal code listings continue to preserve percent operators.

Five NEERC2016 statements subsequently passed their complete native-page and
six-page combined-render comparison, covering 99 editable math expressions and
seven sample cases. Their closed contest scope passed export/check for all
fifteen PDF slots with no source changes. These five approvals remain staged for
the next larger global batch. Eight other statement roles need source profiles
or native graphic bindings. The selected statement booklet includes errata; its
archive member matches exactly, while seven QOJ member pages fail strict visual
equivalence despite matching extracted text. The selected individual PDFs remain
authoritative. The archive's 56-page editorial differs from the selected 49-page
version, and its navigation and trailing credits require a separate profile.
Those editorial sources have no new readiness claims or automatic replacements.

The remaining eight NEERC2016 statement cases now pass conversion and source/render
review. The explicit `olymp-2016` sample profile handles the reviewed escaped
ampersands, active tilde and comments while retaining literal spaces and lines;
unknown macros still fail. The converter also retains stacked examples, minipage
caption order and printed footnotes. Fourteen focused tests pass, and all twelve
previously approved NERC2017 bodies still reproduce byte for byte. All five prior
NEERC2016 approved bodies also remain byte-identical.

The full thirteen-statement scope covers 252 editable math expressions,
twenty-four sample cases, eleven native SVG figures and three erratum notes with
their old wording. Ten new source pages were viewed and five unchanged prior
source reviews reused; all nineteen combined preview pages were viewed. The crop
guard rejected the first cactus construction crop for clipping its top labels;
the corrected crop passes and both versions remain in the evidence. The sole
literal-prose diagnostic is the reviewed source line break `cor-`/`responding`.
All fifteen PDF slots and unrelated roles remain unchanged in the closed scope.
See the [source/render approval](benchmarks/problem-corpus-neerc2016-all-statement-review.json)
and [scope audit](benchmarks/problem-corpus-neerc2016-all-statement-scope.json).
The Markdown-only global export/check passed and was frozen at
`2026-12-08-neerc2016-all-statements-ready`. The audited snapshot now has 2,163
ready statements, 1,406 ready editorials, 1,348 problems with both sections ready,
1,027 active image assets and 657 reviewed PDF transcriptions. All native PDFs
and source selections stayed unchanged. See the
[verified result](benchmarks/problem-corpus-neerc2016-statement-markdown-result.json).

Before this batch, byte-identical files in completed pilot outputs were replaced
with verified hardlinks to recover disk space. File paths and hashes stay the
same, and canonical/frozen corpus files were not replaced. The subsequent
integration preparation rechecked all prior pinned inputs. Future writes to these
files must remain atomic so that retained versions cannot change through a shared
inode.

The next batch captures all thirteen Moscow2024 selected statement PDFs (fourteen
pages). Their standalone title-only headings and italic monospace file labels
differ from the separately retained contest booklet; its layout is not silently
substituted. B, C, D and E now pass source/render comparison with 84 editable math
expressions and five sample cases, and the closed scope preserves all twenty-eight
PDF slots. An initial `that`/`this` transcription typo was caught by the literal
comparison and corrected before approval; initial evidence is retained. These
four problem transcriptions use interactive AI, whose cost is separate from the
renderer's zero model calls. They remain staged for a larger global batch. Nine
statement roles remain, and all thirteen corresponding editorials are already
ready. See the [preparation report](benchmarks/problem-corpus-moscow2024-statement-preparation.json).

On 2026-12-11 the complete Moscow2024 statement batch passed native-source and
render review: thirteen roles, fourteen source pages, sixteen preview pages,
302 editable formulae and twenty sample cases. The optics diagram is retained
as one complete native SVG, including its labels and both colored trajectories.
The interactive sample retains two columns and the identical sequence of queries
and responses, checked from PDF coordinates. The original four approval bodies
and metadata were reused byte-identically. Problem M keeps its printed regular
file labels and “1024 megabytes”; the other statements keep their own printed
labels and units. Literal sample apostrophe glyphs are retained in problem K.
The closed scope preserves every existing editorial, all twenty-eight PDF slots,
and root metadata. See the [complete review](benchmarks/problem-corpus-moscow2024-all-statement-review.json)
and [scope audit](benchmarks/problem-corpus-moscow2024-all-statement-scope.json).
The full global export/check/freeze passed and was frozen at
`2026-12-11-moscow2024-all-statements-ready`. The verified snapshot has 2,176
ready statements, 1,406 ready editorials, 1,361 problems with both sections ready,
1,028 active image assets and 670 reviewed PDF transcriptions. PDFs and source
selections stayed unchanged. See the
[verified result](benchmarks/problem-corpus-moscow2024-statement-markdown-result.json).
Its durable transaction is
`inputs/workflow-moscow2024-thirteen-selected-pdf-statements`, with runtime
receipts in the sibling `.runtime` directory.

## Rollout after verification

### Fresh-PDF automation gap and CPU OCR pilot (2026-12-11)

The existing `Pipeline.pdf_job()` creates an extracted-text draft and an
`ai_needed` queue item for fresh PDFs. `Pipeline.run()` marks that item's
execution as `disabled-in-this-zero-AI-batch`; it has no automatic transcription
worker. The completed reuse tests established preservation of approved reviews,
not unattended fresh-PDF conversion. Interactive AI has been filling that gap.

The user selected local CPU OCR with no API fees. A separate environment under
`storage/output/problem-corpus-ocr-env` is installed with
`marker-pdf==2.2.1`, using its local ONNX fast mode. The bounded worker is
`problem_corpus_cpu_ocr.py`.
Three exact selected PDFs/four pages test simple statements, editable formulae,
vector artwork/labels and an alternating interactive sample. Only PDFs go to
the converter; approved Markdown is held separately for evaluation. Outputs
remain partial and cannot be installed by the worker. Setup/download time,
conversion time, memory, literal/sample errors and formula/artwork failures
must be reported separately.

The fresh PDF-only pilot completed. Forced OCR took 58.72 seconds for all four
pages, including first-run model downloads. Retaining native text plus math OCR
took 33.87 seconds, with peak worker memory about 811 MiB. All three raw results
retain fidelity exceptions: malformed/flattened math, input/output table header
misassociation, and a missing vector diagram in the optics problem. None is
automatically approved. Three warm cache hits and rejection of a deliberately
modified cache copy passed; two source-binding probes reject changed PDFs and
reference files before launching conversion. Model hashes and environment
versions are retained in the pilot evidence. Interactive setup/evaluation still
uses AI tokens; the local OCR subprocess makes no model API calls.

The new source-only
`problem_corpus_moscow_structure.py`
separately extracts printed header fields, exact sample rows and native SVG
artwork. On the complete thirteen-problem Moscow family, every header, all
twenty sample cases, the interactive column/blank-row sequence and the complete
diagram region with labels match the reviewed versions. Extraction takes about
two seconds. Gold is read only after extraction. This establishes automatic
structure extraction for this explicit family; full body/math conversion remains
unfinished. See the [CPU OCR report](benchmarks/problem-corpus-local-cpu-ocr-pilot-20261211.json)
and [native structure comparison](benchmarks/problem-corpus-native-structure-pilot-20261211.json).

The original pipeline/exporter/checker source files are pinned inputs to earlier
checkpoints. Preserve those bytes and introduce a successor driver for the new
stages. The standalone worker has not silently changed the old zero-AI pilot's
dispatch policy.

Full global export/check after each small contest also adds unnecessary repeated
work. [`problem_corpus_batch_plan.py`](../../corpus/batches/problem_corpus_batch_plan.py)
now combines independent checked contest closures with a publication budget of
up to 500 roles while retaining small visual-review chunks. Three historical
replays (32 roles) reproduce their completed full-export manifest hashes.
Combining the twelve NERC2017 and thirteen NEERC2016 roles also reproduces the
final full manifest exactly, in 7.4 seconds for composition. Pin hashing,
installation, fidelity verification and fresh PDF transcription are excluded
from that timing. Four focused tests cover native-source preservation, stale
scopes, ownership collisions and budget enforcement. This is a read-only
planner. The checked publication stage described below now consumes these
independent approvals; a production incremental exporter is still pending. See the
[replay report](benchmarks/problem-corpus-larger-batch-replay-20261211.json).

### Connected CPU drafts and accumulated publication (2026-12-11)

`problem_corpus_hybrid_drafts.py`
now runs the CPU worker and the explicit Moscow native-structure profile in one
command. A fresh three-PDF/four-page run took **40.56 seconds**, including
35.69 seconds in OCR, with no OCR cache hits or model API calls. It restores the
printed headers, literal sample streams and interactive blank rows, and the one
native vector diagram, without reading reference Markdown. Four focused tests
cover assembly and rejection cases. All three bodies remain partial: a malformed
OCR exponent such as `1 0 ^ 6` is still a fidelity failure. The
[connected-run report](benchmarks/problem-corpus-hybrid-draft-pilot-20261211.json)
separates those remaining body/math issues from the successfully restored native
structure. Interactive implementation and review use AI tokens.

The Warsaw 4th Universal Cup batch now has **eleven locally approved statement
roles**, after all fifteen native pages and sixteen rendered preview pages were
inspected. The review retains 280 editable math expressions, fifteen samples,
four problem diagrams and twenty-two host/sponsor artwork placements. Comparison
caught a missing article and incorrect action-letter typography before approval.
Its closed-scope export/check preserves all twenty-four PDF slots and all existing
editorial states. The selected PDF's EUC2026 heading/date is retained.

The official NEERC2015 jury archive supplies twelve TeX statements and nine native
illustration source members. The full 2.7 MiB ZIP is retained with SHA-256 and CRC
checks; previously captured HTTP ranges match it byte for byte. Direct conversion
uses no model calls and does not execute downloaded code. All fourteen selected
PDF pages were inspected. **Eleven statement roles are locally approved** after
sixteen final preview pages were inspected: 369 editable math expressions,
nineteen samples, six editable ruled tables and twelve selected-PDF vector figures.
Every table value and horizontal rule, the order-book sample's blank output line,
and all diagram pairs/captions were checked. The printed erroneous base-ten
subscript in Binary vs Decimal remains unchanged. The twelfth problem, Jump,
remains partial because native small-cap formula operators are not faithfully
rendered. A CSS attempt produced no renderer error but failed visual comparison;
that is retained as an exception, not an approval.

The TeX converter now has a finite explicit ruled-grid profile and supports
unnumbered display equations. Seventeen converter tests pass, and all twenty-five
previously approved NEERC2016/NERC2017 bodies reproduce byte for byte. Native
cubic river curves require exact derivative extrema plus round-cap stroke width:
their control-polygon bounds extend beyond the visible curve. Six boundary probes
accept complete curves and reject real cuts and unsupported path styles. A preview
fix preserves attributed SVG images inside table cells, retaining strict comparison
of prose, math, code and placement; all four renderer tests pass.

An isolated scope must also carry sources for unchanged roles. The scope helper
now retains per-problem native caches, recursive metadata dependencies, shared
licenses/runtimes and old assets. Two regression tests cover preservation and
rejection of escapes/changed copies. The two initial Warsaw scope failures are
retained as evidence; neither changed the global database.

[`problem_corpus_publication.py`](../../corpus/batches/problem_corpus_publication.py)
combines the two approved contest scopes into a **twenty-two-role publication**.
It verifies existing approval/body hashes and completion receipts, requires
disjoint complete contest ownership, and grants no new source/render approvals.
Its combined export/check preserves thirty-eight PDF slots and all unrelated
roles. The resulting scoped values exactly match composition of the checked
components. Scope comparison retains applicable coverage/packet reviews and
ignores only JSON object insertion order; array order and every value still match.
Three publication tests cover receipt/body/source changes and registry projection.
The combined focused suite passes **57 tests**. Global export, check and checkpoint
freeze remain mandatory before these twenty-two roles count as globally ready.

Retained working evidence is under
`storage/output/problem-corpus-workflow/approved-publication-warsaw-neerc2015-20261211`,
`warsaw-4ucup-statement-preparation` and `neerc2015-native-source-preparation`.
The successor checkpoint
`2026-12-11-warsaw-neerc2015-twenty-two-statements-ready` passed on 2026-12-11.
It has **2,198 statement roles ready, 1,406 editorial roles ready and 1,371 problems
with both ready**, out of 6,133 problems/1,045 contests. All 10,552 PDF slots and
10,533 unique PDF payloads are retained; active images increase to 1,066 and
reviewed PDF transcriptions to 692. The immutable input ledger has 68,971 pins.
See the [verified result](benchmarks/problem-corpus-warsaw-neerc2015-statement-markdown-result.json).

The completed global check exposed one additional native-font diagnostic.
Its original collector attached queued figure warnings to the first PDF it
subsequently verified. The source was traced independently to Warsaw Multiset
Variance's unchanged embedded math-extension font descriptor (`Ascent 0`,
`Descent -1400`), and reproduced from the original page and both native artwork
crops. All thirty-eight new figures regenerate byte for byte. The explicit
`problem_corpus_diagnostic_recovery.py`
retains both raw reports, rejects unknown/reordered/missing diagnostics, revalidates
all new figures and rehashes current PDF/image payloads before freezing the already
completed check. Four tests pass. The original checker and diagnostic guard remain
unchanged, and no second full export/check was needed.

An additional OCR cache regression is fixed: identical PDF bytes may share a
conversion while each result retains its requested task identity. Three tests
reject stale source/profile/readiness metadata, modified artifacts and path or
symlink escapes. A real local one-page run took 12.07 seconds: one CPU conversion
and one cache hit produce two correctly bound report rows; the second identity
is explicitly synthetic test data. Neither row grants readiness. See the
[cache regression report](benchmarks/problem-corpus-cpu-shared-PDF-cache-regression.json).
The combined focused suite now passes **66 tests**.

### Next staged native-source batch: NEERC2014

The [official archive index](https://nerc.itmo.ru/archive/2014.html) links a
103,263-byte statement-source archive. Twenty original document/style members
are retained without executing the downloaded scripts. All eleven statements
now have local source/render approval and a passing closed-scope export/check:
fifteen native pages and eighteen final preview pages inspected, 274 editable
math expressions, twenty-one sample cases, and ten native SVG groups retaining
forty original graphic references. Formal grammar productions remain editable;
construction labels, paired tank diagrams, both complete Gomoku boards and all
maze median-clue diagrams retain their source arrangement. The interactive
sample preserves column alignment and its final blank output row. All thirteen
existing PDF slots and editorial states remain unchanged.

The initial MathML preview exposed overlapping display-sum limits and prose.
[`problem_corpus_review_mathjax.py`](../../corpus/batches/problem_corpus_review_mathjax.py)
provides an explicit local MathJax review mode, with its driver hash and engine
choice in the stage cache. It changes no candidate math or pinned legacy source.
Two tests verify actual rendered-ink clearance and restoration of the renderer
configuration after failure. Four source-profile fault probes also reject changed
aliases, equation references, foreign figures and intervening prose. The original
PDFs map the printed `ff` ligature to `!` in a few extracted words; exact
source-viewed comparison substitutions retain the correct Markdown spelling.

This batch remains staged for a later accumulated publication. Its source
bindings were explicitly compared across the Warsaw/NEERC2015 global export:
all eleven problem records and the complete contest record are identical. See
the [staging report](benchmarks/problem-corpus-neerc2014-statement-staging.json).
The separate twenty-one-page editorial has 336 ordinary links, native navigation
metadata and continuation headings. The static slide profile correctly refuses
it; a navigation-aware recovery is still required. No editorial nonexistence is
inferred from that exception.

The NEERC2013 CPU run completed eleven PDFs/fourteen pages in **128.56 seconds**,
with no API calls. All eleven statements now have source/render approval and a
passing closed-scope check: fourteen native pages and sixteen rendered pages
inspected, 139 editable math expressions, fifteen exact samples, and six complete
native SVG groups containing eleven diagram panels. Untouched OCR and every
source-bound correction are retained. OCR damaged formulas, samples and artwork;
its outputs alone did not establish readiness. Interactive source/render review
still uses AI tokens. See the [recovery benchmark](benchmarks/problem-corpus-neerc2013-CPU-and-native-recovery.json).

The explicit [native sample extractor](../../corpus/batches/problem_corpus_native_samples.py)
recovers spaces and internal blank rows from glyph coordinates and table borders.
An independent extraction from the already completed NEERC2014 PDFs exactly
matches all twenty-one original-TeX sample cases, including wide stacked tables
and the interactive final blank row. Four tests reject ambiguous glyphs, changed
fonts and grid collisions, and preserve repeated/leading spaces and blank rows.
For NEERC2013 it automatically recovers ten problems/fourteen cases; Join the
Conversation remains an explicit exception because TeX draws underscores as
rules and maps apostrophes to curly glyphs. A bounded source review restores that
one sample under its printed ASCII input constraint. The grid guard is unchanged.

The complete official jury RAR contains test images and one TeX figure wrapper,
with no complete statement units/styles. Those test images are retained
separately. The input guard initially caught archived-slot symlinks resolving
outside the isolated batch; regular copies of the exact verified PDF bytes passed.
The rejected attempt remains retained. See the [acquisition record](benchmarks/problem-corpus-neerc2013-acquisition.json).

The two eleven-role batches passed a fresh combined export/check over their
complete contest memberships, followed by one full global export/check. The
frozen checkpoint is
`2026-12-11-neerc2013-neerc2014-twenty-two-statements-ready`: **2,220/6,133
statements ready (36.2%)**, 1,406 editorials ready and 1,371 problems with both
roles ready. All10,552PDFslots,10,533uniquePDFpayloads, editorial states and root
metadata are retained; 714 PDF transcriptions and1,082activeimages are verified.
The manifest is
`cf0ce5c2b86b5ca80d7b2cfda55e4f13cfc155024b617396ead33aeab4b85ad9`.

### Unattended statement draft queue

`problem_corpus_cpu_queue.py` now schedules
the remaining **3,904 selected PDF statements** from the prepared publication
snapshot. All PDF bytes are copied and SHA-256 verified in an isolated queue;
nine roles with retained native HTML remain in a separate source-review queue.
The scheduler waits for the exact prerequisite checkpoint to pass and pauses
between PDFs while a global writer owns the corpus or available memory is below
1,200 MiB, or free disk space is below 2 GiB. One low-priority CPU worker runs with two numerical threads, the
existing local model cache, offline model mode, a five-minute per-PDF limit,
and no external LLM correction or API credentials.

Each problem has an atomic receipt. Conversion failures remain explicit and
later tasks continue; an identical failed PDF is not retried under another task
identity. Source, profile or cache integrity failures stop the queue for inspection.
Successful cached drafts are rehashed when resuming. Eight scheduler tests cover
these boundaries, including continuation after a conversion exception and refusal
of an unrelated completed checkpoint. The combined focused checks pass twenty
tests. Three real retained conversions also pass task rebinding and resume; a
deliberately changed cached Markdown artifact is rejected and its original bytes
restored. This is draft preparation: formulas, sample layout, diagrams and wording
still require native recovery and source/render validation before readiness.

The live queue is under
`storage/output/problem-corpus-workflow/global-statement-CPU-queue-20261212/`:

- `state.json` records progress, waits and worker PID.
- `items/<problem_id>.json` records each completed draft or conversion exception.
- `drafts/cache/` retains untouched conversion artifacts and per-worker logs.
- Creating `STOP` pauses after the current PDF. Remove it before resuming the
  same command from `launch.json`, after confirming the recorded process exited.

The prerequisite checkpoint passed and the scheduler is processing the queue.
At the latest live inspection it had produced 811 partial drafts, with four
conversion exceptions retained; these drafts are not additional ready statements.
It does not install canonical files, change source selections or approve drafts.
See the [queue preparation report](benchmarks/problem-corpus-global-CPU-queue-20261212.json).

The next twelve NEERC2012 statements have source/render approval and a passing
closed-scope export/check, awaiting accumulated publication. All fourteen native
pages and seventeen final MathJax pages are inspected; the CPU queue supplied all
twelve drafts, now retained locally unchanged. Native glyph geometry
recovers twenty-two sample cases, including all fifteen rows of the snake-cube
grid and the four geometry examples with illustrations inside their output cells.
Nine complete SVG groups preserve the illustrated bubble moves, chemical masses,
both full snake configurations and every sample polygon/axis. The separate official
thirteen-page editorial is also retained and mapped by source-viewed raster
headings: twelve per-problem PDFs with the shared credit cover pass twenty-four
full-page native comparisons, awaiting archival/global integration. Its original
source is the [official NEERC2012 review](https://nerc.itmo.ru/archive/2012/neerc-2012-review.pdf).
See the [statement staging report](benchmarks/problem-corpus-neerc2012-statement-staging.json).

The four observed bulk conversion failures are retained and triaged: two source
PDFs contain blank pages, one ends in an image-only page, and one consists of
small independently clipped regions. All fail inside Marker's section-header
processor on a missing page-child list. Source bytes remain unchanged; no retry,
page deletion, converter patch or readiness claim is inferred from this diagnosis.

### NEERC2012 source addition and editorial Markdown

The [new-source staging report](benchmarks/problem-corpus-neerc2012-source-addition-staging.json)
records a passing isolated export/check containing twelve approved statements,
twelve native per-problem editorial PDFs and the complete thirteen-page original
contest editorial. Twenty-four full-page comparisons preserve every slide and
the shared credit cover. Existing statement PDF slots and source selections remain
unchanged. [`problem_corpus_source_addition.py`](../../corpus/batches/problem_corpus_source_addition.py)
guards this missing-source transition; eight tests reject unrelated metadata,
source/PDF replacement, missing covers, changed order and unapproved readiness.
[`problem_corpus_addition.py`](../../corpus/batches/problem_corpus_addition.py) retains exact
before/after catalog, archive-index, selector and coverage-review bytes and runs
one complete global export/check before freezing. The legacy exporter, checker
and earlier workflow modules are unchanged. The combined focused suite passes
thirty-eight tests. The global export/check completed and the checkpoint is verified: 2,232 ready
statements, 2,692 problem editorial PDFs and 669 contest editorial PDFs. The
freeze guard initially missed the expected one-contest increase in verified
order and coverage. A separate successor validates both complete histograms
against the exact before/after manifests; five focused tests reject unrelated
changes. Original reports and prepared code remain intact, and export/checking
were reused. All 10,552 previous PDF slots remain unchanged; 13 were added.
See the [global result](benchmarks/problem-corpus-neerc2012-global-result.json).

All twelve original editorials also have local source/render approval and a
passing closed-scope check. Native slide text is converted without OCR or model
API calls, preserving the complete nested lists and source errors. Forty-seven
formulas remain editable. The complete native bubble diagram is copied at its
original resolution; embedded alpha handling remains explicit. All thirteen
original pages and four final MathJax preview pages were inspected, including
the printed `Wieght` typo and the exact negative-radix exponents. See the
[editorial staging report](benchmarks/problem-corpus-neerc2012-editorial-markdown-staging.json).

A durable follower waits for the exact new-source checkpoint, then verifies that
all twelve problem records, the complete contest and source-coverage bindings are
identical to the locally reviewed source scope. It creates a new approval envelope
on the verified global baseline and runs a fresh closed-scope export/check; it
does not change approved Markdown/review bytes or grant new approvals. Two tests
reject changed PDF, membership and coverage evidence. The original scope approval
and render reports remain intact. The follower and its pinned dependencies are
under `neerc2012-editorial-native-discovery/markdown-preparation/after-global/`.
The follower has now passed that reconciliation and its fresh closed-scope
export/check. These twelve editorials are combined with the disjoint NEERC2011
statement scope for accumulated publication.

### NEERC2011 native statement review

The official statement-source archive contains a booklet byte-identical to our
selected original. Twelve native TeX units convert without running downloaded
code, OCR, or model APIs. CP1251 decoding retains source bytes and records the
printed-PDF exception where two curly apostrophes are absent in the actual PDF.
All sixteen native pages and seventeen final preview pages were inspected.

The checked batch preserves 292 editable formulas, nineteen exact native sample
pairs, seven complete original graphics, two editable 5-by-53 pixel grids, both
binary tables with leading zeroes, three robot function definitions and every
one of 108 traffic-table cells. The origami diagram remains right of its sample;
the interactive transcript retains its final blank output row. A local preview
adapter expands existing HTML tables before SVG processing and preserves that
blank row through serialization. Its AST guard remains active. Five source-loss
fault probes and two renderer checks pass. The final isolated export/check
preserves all thirteen PDF slots and unrelated editorial roles. See the
[statement staging report](benchmarks/problem-corpus-neerc2011-statement-staging.json).

The combined NEERC2011-statement/NEERC2012-editorial publication passed its
fresh 24-role scope check and entered one global export/check. It retains every
one of 10,565 prior PDF slots. The checkpoint passed with 2,244 ready statements
and 1,418 ready editorials. Its durable follower recorded the verified result and
reconciled the complete next-source baseline. See the [global batch status](benchmarks/problem-corpus-neerc2011-statements-neerc2012-editorials-global-result.json).

### NEERC2011 editorial source and Markdown staging

The previous archive scan missed an explicit **Analysis presentation** link.
The broader retained-snapshot scan now recognizes analysis/review/editorial links
and keeps regional presentations separately for scope review. Original discovery
reports and snapshots remain intact. The recovered [official presentation](https://nerc.itmo.ru/archive/2011/neerc-2011-analysis.pdf)
contains thirteen pages. All were viewed. Twelve problem PDFs retain the shared
Roman Elizarov credit cover and their complete slide; all twenty-four full-page
comparisons pass. A separate isolated source export/check also passes.

All twelve editorials have local source/render approval and a passing isolated
Markdown export/check, with 86 editable formulas and four final preview pages
inspected. Source errors and the lower-case `Kingdom roadmap` heading remain.
WordArt's nonpainted ActualText metadata is preserved in the native PDFs and
excluded from the editable body through an explicit extraction flag. A native
zoom verifies the actual single quotes/apostrophes where the PDF's Unicode map
reports different characters. Every other prose token matches independently.

The checked scope uses its explicitly staged source selectors and coverage
registry. Earlier attempts with global defaults correctly rejected the pending
source provenance or changed coverage metadata. The local successor supplies
those staged inputs to the unchanged preservation guard, records their exact
hashes and passes two configuration/restoration tests. All attempt receipts remain
available; canonical files were not changed by staging.

The native PDF addition and approved editorial integration have now passed one
full global export/check and frozen checkpoint. All 10,565 prior PDF slots are
unchanged; twelve problem PDFs and one contest PDF were added. The exact twelve
editorial sections changed while statement bytes and all unrelated roles remain
unchanged. Totals are 2,244 ready statements and 1,430 ready editorials among
6,133 problems; 1,395 have both sections ready. The source transaction retains
70,793 immutable input pins. See the [verified publication result](benchmarks/problem-corpus-neerc2011-editorial-global-result.json). See the
[PDF staging](benchmarks/problem-corpus-neerc2011-editorial-PDF-staging.json) and
[Markdown staging](benchmarks/problem-corpus-neerc2011-editorial-markdown-staging.json) reports.

### CPU queue exception recovery and next native batches

The original offline CPU queue completed all 3,904 tasks: 3,875 drafts and 29
conversion exceptions, with no model API calls. It keeps drafts and failure
receipts separate from approved material. A separate retry driver waits for that worker to exit,
then tests an unchanged successful control, a blank-page failure and a graphic-page
failure before attempting the remaining known heading-processor exceptions.
Eleven focused tests and the installed processor/metadata probe pass. The real
three-PDF pilot has now passed in 35.3 seconds, preserving the ordinary control
Markdown byte for byte and recovering both original failure cases. Two nonblank
missed pages retain complete native SVG evidence. All 29 known conversion exceptions have now recovered with no retry failures;
all retry artifacts were rehashed. Together with the original 3,875 successes,
all 3,904 queued tasks now have partial drafts. 17 nonblank missed pages retain
complete native SVG evidence. The original queue and failure receipts remain intact.
The guard retains
all original page objects and saves native SVG evidence for nonblank pages missed
by layout detection. No retry grants readiness or calls a model API.

The official NEERC2009 and NEERC2008 TeX source archives are retained. Both
contest baselines match the verified checkpoint. The two bounded reviews passed
with 21 locally approved statements, 406 editable formulas, 41 exact native
sample pairs and eight complete vector illustrations. All 27 source pages and
30 final preview pages were inspected. The 2009 Inspection diagram is absent
from the selected PDF under both MuPDF and Poppler; that role remains partial.

The protected converter successor preserves code before contest layout adaptation.
Three focused tests and six injected semantic-fault probes pass. Four table
roundtrip probes preserve every AST field and literal character; the unchanged
SVG renderer guard remains active. The 2008 robot transcript retains native
output-first order and its blank final response. Its three algorithm listings
remain editable and side by side. Figure-boundary checks also caught and fixed
two label crops before approval.

Both isolated scopes and the fresh 21-role combined scope pass, preserving all
24 scoped PDF slots, unrelated editorials and root metadata. The prepared global
transaction retains 583 input files and 491 source/render evidence records. Its
durable launcher passed both CPU scheduling prerequisites and started one global
export/check. Remaining known failure retries wait for that writer to finish. The global checkpoint
passed with 2,265 ready statements and 1,430 ready editorials among 6,133 problems.
All 10,578 PDF slots remain unchanged, and active image assets increase to 1,107.
The checkpoint retains 71,438 immutable input pins. See the
[publication status](benchmarks/problem-corpus-neerc2008-neerc2009-statements-global-result.json),
[2008 staging](benchmarks/problem-corpus-neerc2008-statement-staging.json) and
[2009 staging](benchmarks/problem-corpus-neerc2009-statement-staging.json).

A read-only check of the existing CPU drafts against these 21 independently
approved references required no new model conversions or API calls. Mean prose
bag-token recall is 99.2%; this does not check order or punctuation. Only 69 of
406 math expressions match under the conservative literal-TeX comparison; some
unmatched expressions may have equivalent formatting. Named sample-column token
sequences match in two problems. All eight reference vector-image placements
are absent from the CPU Markdown. Inspected examples show sample values split
into spurious columns and the robot maze omitted. Drafts and approvals are
unchanged; no readiness is inferred from these metrics. Detailed case hashes,
table shapes and limitations are retained under
`approved-publication-neerc2008-and-neerc2009-statements-20261212/CPU-draft-comparison.json`.

The next native-layout stage generalizes the frozen glyph-grid reader with an
explicit 350-point minimum rule width, title-only source locators, both reviewed
NEERC publication contexts and measured input/output column order. All 21
completed controls still match their 41 native sample pairs. It recovered 200
sample pairs and indexed every page's bitmap placements, vector bounds and
opacity values for 117 unfinished problems; eight source/profile exceptions stay
explicit. The first stricter attempt and its rejection report remain retained.
The source packs are reconciled to the verified checkpoint.

A separate repair stage restores native sample columns in 106 existing OCR
drafts, covering 183 sample pairs with no fresh model calls. All non-sample
prose/math/code/table/image AST nodes are preserved; existing OCR image bytes
and paths stay intact. Its completed-control test repairs 20 of 21 problems and
rejects five injected identity/grid faults. The interleaved six-table control
remains an explicit unsupported case. These drafts remain partial: the stage
does not correct body wording/formulas, recover missing native figures or grant
readiness. See the [native repair report](benchmarks/problem-corpus-native-sample-repair-20261212.json).

A bounded probe of twenty saved editorial source pairs found that the existing
static profiles require a new navigation-aware path. Seventeen sources carry
native document navigation, and two exceed the 150-page probe bound. The NEERC
2013, 2014 and 2015 presentations parse with the existing typed page-navigation
reader; NEERC2016 additionally has an unsupported destination shape. Source
metadata, named destinations, actions and link appearances are retained in the
probe inventory. No PDF slots or source selections changed. The next handler
must preserve cross-slide targets through the retained original, with explicit
source/link validation before publication.

The retained-source named-navigation successor now stages and checks NEERC2013
and NEERC2014 editorial PDFs. Both complete isolated contest scopes passed:
22 new problem PDF candidates, 54 pixel-identical derived pages and 1,080 native
link actions. All 34 original source pages were visually inspected. The exact
full originals remain content-addressed objects; 215 links leaving an excerpt
retain their original named destinations there. Existing navigation policies
remain unchanged. Sixty focused test executions passed.

Their combined global transaction is prepared with all 71,438 previous input
pins checked. Its first export exited on the frozen QOJ math subprocess's
60-second timeout, before a new global checkpoint. The failed process and raw
log are retained; an unchanged native QOJ control passes in 2.28 seconds with
browser work serialized. No readiness or successful-global-update claim is made
before the global export/check/freeze completes.

In parallel, eleven NEERC2013 editorial Markdown candidates retain the native
bullet hierarchy, 88 editable math expressions and three original vector
figures. Native list/heading/figure sequence checks pass and three injected
semantic faults are rejected. The first four-page preview was visually
inspected; a separate preview-only pagination driver addresses an orphaned
heading. These candidates remain partial pending final source/render approval.

The same source-first path now prepares eleven NEERC2014 editorial drafts as
well. Together the two batches retain 166 editable math expressions and 14
native SVG placements, including all eight Gomoku board states. Their native
heading/list/image sequence checks pass and six injected semantic changes are
rejected. All 22 candidates remain partial until final preview review.

An unattended continuation waits for the already running global transaction,
then runs the two preview batches serially and resumes a frozen editorial CPU
queue. That queue contains 1,296 unfinished editorial roles with 1,292 distinct
PDFs (725,245,445 bytes). It uses the already benchmarked guarded offline worker,
keeps per-task atomic receipts and explicit failures, and never installs or
approves Markdown. An owned scheduling stop keeps it behind the global writer
and the serial browser work. The continuation and queue are recorded under
`linked-editorial-post-checkpoint-20261212` and
`global-editorial-CPU-queue-20261212`. The full goal remains active.

The next Markdown review/integration stages use
`scripts/problem_corpus_linked_review.py` to opt into the saved-source link
policy while retaining the frozen scope, composition and preservation helpers.
Its additional original-object closure check passed for both native books and
all 215 named redirects from 22 excerpts. Three focused tests cover missing or
changed original objects, explicit child-driver routing and binding restoration.
The local approval gate requires every final preview page's viewed hash and
reconciles source scopes with the exact verified global records; no new Markdown
approvals have been granted by preparing that gate.

The resumed global export and full checker both completed successfully, with
an exact match to the prepared manifest. The initial publication guard then
rejected the two expected contest order/coverage upgrades: each source now has
complete member locators. A narrow correction requires exactly those two
unverified-to-verified editorial transitions and matches both predecessor/fresh
histograms to their full manifests. Three focused counter tests pass. The
original driver, completed checker output and process receipts remain retained;
payload rehashing precedes checkpoint freeze, with no repeated export/check.

The linked-editorial checkpoint passed at 07:57:43 UTC on 2026-12-12:
2,726 problem editorial PDFs, 10,600 PDF slots and 71,754 immutable input pins.
Every one of the 10,581 unique PDF payloads and 1,107 image payloads was rehashed
before freeze. Ready Markdown counts remain 2,265 statements and 1,430 editorials.
The editorial CPU queue began successfully and produced six drafts without an
exception before an owned scheduling boundary for final preview repair.
The pagination helper now uses parsed stylesheet nodes so its text-preservation
check excludes CSS, matching ordinary HTML parsing. No candidate text changed.

Both eleven-role NEERC editorial scopes and the combined fresh twenty-two-role
scope passed after all 34 source pages and ten final preview pages were viewed.
The global Markdown transaction retains 413 source/render evidence files,
166 editable formulas and 14 native SVG placements. Its exact export, full checker
and checkpoint passed at 08:49:20 UTC. Ready editorials increased from 1,430 to
1,452, both-ready problems to 1,417 and unique Markdown image assets to 1,121.
The checkpoint retains 72,334 immutable input pins and 805 reviewed transcriptions.

For the next source family, the official NWERC2024 packaged problems contain
native editorial TeX for all thirteen problems. The complete 446,143,347-byte
archive is retained with SHA256
`bff8ab65857deb7896c09149d7dc022105baec6219205d9f1c2883e01dc1ad37`.
The initial full response broke partway through; its bytes and failure receipt
remain. Individually verified 16MiB HTTP ranges with the same strong ETag produced
the complete archive. All thirteen nested package sizes, CRCs and SHA values were
checked. No downloaded source was executed. The packaged web PDF differs in hash
but all 34 source pages match the saved original in text, pixels, geometry and
native widget/transition state. The next adapter must preserve three shared
credit pages, the native non-catalog presentation order, per-problem authors,
statistics, figures, code and TeX. No source selections or ready roles changed
from this discovery. See the [native source inventory](benchmarks/problem-corpus-nwerc2024-native-source-discovery.json).

1. Use this runner for offline batch preparation and review reuse. Add additional
   HTML/native Markdown source adapters through the same stage contract and tests.
2. Use the verified heading profile for applicable shared booklets, and add profiles
   for other layouts. Continue testing ambiguous headings, source reprints,
   multi-column pages, shared context and navigation against completed contests.
3. Process pending source batches; prioritize documents shared by many missing
   roles. Preserve all extracted drafts and use only bounded AI requests where the
   deterministic adapters cannot prove equivalence. Never replay gold as evidence
   that fresh PDF transcription works.
4. Integrate accepted batches through the existing exporter/checker. Use affected
   contest/membership closure checks during staging and one full export/check per
   accumulated batch. Keep full global checks as a final gate; do not repeat them
   after each small transcription or replace them with narrow tests.
5. Measure newly validated roles, unresolved causes, manual/AI interventions,
   source-review time, real model usage, cache hits and fidelity failures. Expand
   only after these checks remain reliable on additional source families.

The full corpus goal remains active. This prototype establishes resumable local
processing and a tested AI boundary; it does not complete the remaining PDF
transcription, source discovery, other booklet layouts, or global integration work.
