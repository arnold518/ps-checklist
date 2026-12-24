# Build the Markdown library

The library is `outputs/markdown-library`: one Markdown file per problem with its
statement and editorial, plus the pictures and attachments they use. The folder needs
nothing else, so it can be copied anywhere.

```
outputs/archive          original PDFs of the site
data/corpus              reviewed transcriptions and source lists
        ↓  convert, export, check
outputs/problem-corpus   every problem, with sources and review status
        ↓  export_markdown_library
outputs/markdown-library finished English statements and editorials only
```

## Set up once

Install [pandoc](https://pandoc.org) 3.8, then:

```bash
uv venv --python 3.13 ~/.venvs/ps-checklist-corpus
VIRTUAL_ENV=~/.venvs/ps-checklist-corpus uv pip install -r requirements-corpus.txt
~/.venvs/ps-checklist-corpus/bin/python -m playwright install chromium
```

## Rebuild

```bash
PY=~/.venvs/ps-checklist-corpus/bin/python
W=$PWD/outputs/problem-corpus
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

## What is left

`outputs/problem-corpus/conversions/report.json` lists every PDF the converter did not
accept, with the reason. Those need a reviewed transcription in `data/corpus/transcriptions`,
which always takes precedence over an automatic conversion.

The rules for sources, figures and review are in the [corpus reference](../reference/problem-corpus.md).
