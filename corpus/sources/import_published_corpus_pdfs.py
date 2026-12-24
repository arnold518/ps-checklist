"""Install pinned native editorial PDFs and their saved publication evidence."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from corpus.export_problem_corpus import DEFAULT_OUTPUT, catalog_records, read_json, write_file, json_text
from corpus.sources.published_corpus_pdfs import (DEFAULT_BINDINGS, bindings, snapshot_directory,
    publication_binding, validate_pdf, validate_review, REVIEWED_FORMATS, presentation_counts)


def import_pdfs(output, source_dir, registry_path, selected):
    contests, problems, memberships = catalog_records(read_json(output / 'inputs/catalog.json'), set(selected))
    registry = bindings(registry_path)
    targets = [source for source in registry.values() if source['contest_id'] in contests]
    if not targets:
        raise ValueError('No reviewed published PDFs belong to the selected contests.')
    for source in targets:
        pid, role = source['problem_id'], source['role']
        if pid not in problems:
            raise ValueError('Published PDF is outside the selected catalog.')
        destination = snapshot_directory(output, source)
        for name in ('readme.md', 'commit.json', 'tree.json'):
            incoming = source_dir / name
            target = destination / name
            if target.exists() and target.read_bytes() != incoming.read_bytes():
                raise ValueError('Published PDF repository snapshot conflicts with existing evidence.')
            write_file(target, incoming.read_bytes(), keep=True)
        publication_binding(output, source, problems[pid], memberships[pid], contests)
        body = (source_dir / source['file']).read_bytes()
        _, links = validate_pdf(body, source)
        prefix = output / 'inputs/published-pdfs' / pid / role
        receipt = {'schema_version': 1, 'binding': source, 'pdf_sha256': source['pdf_sha256'],
                   'navigation_links': links}
        if source['binding_format'] in REVIEWED_FORMATS:
            receipt['presentation'] = presentation_counts(body, source)
        for extension, content in [('pdf', body), ('json', json_text(receipt).encode())]:
            path = prefix.with_suffix('.' + extension)
            if path.exists() and path.read_bytes() != content:
                raise ValueError('Published PDF import conflicts with an existing receipt.')
            write_file(path, content, keep=True)
        validate_review(output, problems[pid], memberships[pid], role, contests, registry)
        print(problems[pid]['title'], source['pages'], 'native pages;', links, 'links retained', flush=True)
    return len(targets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--bindings', type=Path, default=DEFAULT_BINDINGS)
    parser.add_argument('--source-dir', type=Path, required=True,
        help='Saved readme.md, commit.json, tree.json and the registered repository PDF paths.')
    parser.add_argument('--contest', action='append', required=True)
    args = parser.parse_args()
    count = import_pdfs(args.output.resolve(), args.source_dir.resolve(), args.bindings, args.contest)
    print('Checked', count, 'native published PDFs.')


if __name__ == '__main__':
    main()
