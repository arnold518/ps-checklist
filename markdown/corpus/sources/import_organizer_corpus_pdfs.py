"""Install reviewed organizer publication receipts from already retained sources."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from corpus.export_problem_corpus import DEFAULT_OUTPUT, catalog_records, json_text, read_json, write_file
from corpus.sources.organizer_corpus_pdfs import FORMAT, validate_binding
from corpus.sources.published_corpus_pdfs import DEFAULT_BINDINGS, bindings, validate_review


def import_pdfs(output, registry_path, selected):
    contests, problems, memberships = catalog_records(read_json(output / 'inputs/catalog.json'), set(selected))
    registry = bindings(registry_path)
    sources = [source for source in registry.values()
        if source['contest_id'] in contests and source['binding_format'] == FORMAT]
    if not sources:
        raise ValueError('No reviewed organizer PDFs belong to the selected contests.')
    for source in sources:
        pid, role = source['problem_id'], source['role']
        if pid not in problems:
            raise ValueError('Organizer PDF is outside the selected catalog.')
        checked = validate_binding(output, source, problems[pid], memberships[pid], contests)
        receipt = {'schema_version': 1, 'binding': source, 'pdf_sha256': source['pdf_sha256'],
            'excerpt_sha256': source['excerpt']['sha256'], 'navigation_links': checked['navigation_links']}
        path = output / 'inputs/published-pdfs' / pid / (role + '.json')
        content = json_text(receipt).encode()
        if path.exists() and path.read_bytes() != content:
            raise ValueError('Organizer PDF import conflicts with an existing publication receipt.')
        write_file(path, content, keep=True)
        validate_review(output, problems[pid], memberships[pid], role, contests, registry)
        print(problems[pid]['title'], 'original packet and reviewed native excerpt retained', flush=True)
    return len(sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--bindings', type=Path, default=DEFAULT_BINDINGS)
    parser.add_argument('--contest', action='append', required=True)
    args = parser.parse_args()
    count = import_pdfs(args.output.resolve(), args.bindings.resolve(), args.contest)
    print('Checked', count, 'native organizer publication sources.')


if __name__ == '__main__':
    main()
