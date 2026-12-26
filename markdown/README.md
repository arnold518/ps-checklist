# Markdown library

Turns contest statements and editorials into Markdown that works offline. This is a
separate subproject of PS Checklist. Run its commands from this folder.

**To read the library, open `library/README.md`.** `library/` has one file per problem and
every picture it uses, and can be copied anywhere.

## Folders

| Folder | Contents | In Git |
|---|---|---|
| `library/` | The finished library. Each rebuild replaces it | No |
| `transcriptions/` | Statements and editorials written out one at a time, with pictures | Yes |
| `source-lists/` | Which PDF or web page to use for each problem | Yes |
| `corpus/` | The programs. `sources/` reads each kind of source, `batches/` handles reviewed batches | Yes |
| `work/current/` | The working copy: every problem, saved sources, automatic conversions, checkpoints. **Cannot be fully rebuilt** | No |
| `work/history/` | Drafts and records of past batches. Tests and transcriptions refer to them | No |
| `docs/`, `tests/` | Rules, history and tests | Yes |

To correct a page, edit it in `transcriptions/` and rebuild.

From the website it uses the PDFs in `../local/files/` and a few modules in `../storage/`,
`../crawler/` and `../catalog/`.

## Set up once

Install [pandoc](https://pandoc.org) 3.8, then:

```bash
uv venv --python 3.13 ~/.venvs/ps-checklist-corpus
VIRTUAL_ENV=~/.venvs/ps-checklist-corpus uv pip install -r requirements.txt
~/.venvs/ps-checklist-corpus/bin/python -m playwright install chromium
```

## Rebuild

```bash
PY=~/.venvs/ps-checklist-corpus/bin/python
W=$PWD/work/current
$PY corpus/convert_corpus_pdfs.py --output $W --role statement --role editorial
$PY corpus/problem_corpus_linked_review.py export --output $W --catalog $W/inputs/catalog.json \
    --archive-index $W/inputs/archive-index.json --extract --assemble --scan-visuals
$PY corpus/problem_corpus_linked_review.py check --output $W --progress
$PY corpus/export_markdown_library.py
```

Large runs need a memory limit. Put this in front of a command to cap it at 12 GB:

```bash
systemd-run --user --scope -p MemoryMax=12G -p MemorySwapMax=0
```

`work/current/conversions/report.json` lists every PDF the converter did not accept, with
the reason. Those need a page in `transcriptions/`, which always takes precedence.

## Write the pages the converter rejects

One batch at a time, with `corpus/transcribe.py`. Its files are in `work/transcribe/<batch>/`,
one folder per page.

| Step | Who | What happens |
|---|---|---|
| `prepare <batch> --count 50` | Program | Saves pictures of the PDF pages and a rough draft |
| Write | AI or person | Corrects `page.md` against the pictures, following the [template](docs/problem-markdown-template.md) |
| `compare <batch>` | Program | Lists every letter, number, sign and sample line that differs from the PDF. Each one is fixed, or explained in `notes.json` |
| `look <batch>` | Program | Draws the PDF beside the finished page |
| Second reading | AI or person | Compares the two sides and writes `second.json`. This finds wrong layout, which `compare` cannot see |
| `accept <batch>` | Program | Copies the pages that passed both checks to `transcriptions/`. The rest stay behind with a reason |

To rewrite chosen pages, such as damaged ones that `audit --converted` found, use
`prepare <batch> --list <file.json>` with a list of `problem_id` and `faults`.

Then rebuild as above. `audit` runs the same comparison on pages that are already in
`transcriptions/`, or with `--converted` on the converter's pages, and changes nothing.

## Test

```bash
$PY -m unittest discover -s tests
```

Most tests read `work/`.

## More

- [Rules for sources, figures and review](docs/problem-corpus.md) and the [page template](docs/problem-markdown-template.md)
- [History of the batches](docs/history/problem-corpus-workflow.md). Older records use old names;
  `corpus/recorded.py` finds the files they mean.
