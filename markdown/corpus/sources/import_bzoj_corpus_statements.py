"""Import reviewed native USACO text from retained BZOJ mirror pages."""

import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.sources.bzoj_corpus_statements import digest, source_statement, validate_review
from corpus.export_problem_corpus import catalog_records, json_text, read_json, write_file
from corpus.sources.import_usaco_corpus_html import RENDER_VERSION, render_pdf
from corpus.sources.tjsct_corpus_statements import literal_markdown


def import_task(output, browser, spec, contests, problems):
    problem = problems[spec['problem_id']]
    contest = contests[spec['contest_id']]
    source_path = (output / spec['source_path']).resolve()
    if not source_path.is_relative_to((output / 'inputs').resolve()):
        raise ValueError('The retained BZOJ source must stay inside corpus inputs.')
    body = source_path.read_bytes()
    if digest(body) != spec['source_sha256']:
        raise ValueError('The retained historical source differs from its review.')
    text, binding = source_statement(body, spec['url'], problem, contest, spec['review_note'])
    prefix = output / 'inputs/judge-statements' / problem['id'] / 'statement'
    receipt = prefix.with_suffix('.json')
    if receipt.exists():
        prior = read_json(receipt)
        if prior.get('source_family') != 'usaco-bzoj':
            raise ValueError('A different native statement already occupies this task.')
        for extension in ('html', 'md', 'pdf'):
            if digest(prefix.with_suffix('.' + extension).read_bytes()) != prior[extension + '_sha256']:
                raise ValueError('A saved historical statement was edited; reconcile before reimport.')
        validate_review(output, prefix, prior, problem, contests, problems)
        if prior['source_binding'] != binding:
            raise ValueError('A changed source binding needs a separate reconciliation.')
        return 'cached'
    markdown = literal_markdown(text)
    language = binding.get('language', 'en')
    options = {'include_title': False, 'preserve_preformatted': True}
    try:
        pdf = render_pdf(browser, problem['title'], markdown, {}, language, **options)
    except ValueError as error:
        if 'exceeds the printable page width' not in str(error):
            raise
        options['allow_wide_preformatted'] = True
        pdf = render_pdf(browser, problem['title'], markdown, {}, language, **options)
    parts = {'html': body, 'md': markdown.encode(), 'pdf': pdf}
    review = {'contest_id': contest['id'], 'url': spec['url'], 'judge': 'qoj',
        'judge_url': problem['link']['qoj'], 'method': 'markdown', 'language': language,
        'source_family': 'usaco-bzoj', 'source_binding': binding,
        'locator': {'selector': 'window.UiContextNew.pdoc.content',
                    'description_sha256': binding['description_sha256'], 'source_text_sha256': binding['source_text_sha256']},
        'assets': [], 'issues': [], 'render_version': RENDER_VERSION, 'render_options': options,
        **{extension + '_sha256': digest(data) for extension, data in parts.items()}}
    with tempfile.TemporaryDirectory(dir=output / 'inputs') as directory:
        staged = Path(directory) / 'statement'
        for extension, data in parts.items():
            staged.with_suffix('.' + extension).write_bytes(data)
        geometry = validate_review(output, staged, review, problem, contests, problems)
    for extension, data in parts.items():
        write_file(prefix.with_suffix('.' + extension), data)
    write_file(receipt, json_text(review).encode())
    return {'status': 'checked', 'geometry': geometry, 'pdf_sha256': review['pdf_sha256']}


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--bindings', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    (output / 'inputs').mkdir(parents=True, exist_ok=True)
    contests, problems, _ = catalog_records(read_json(args.catalog), set())
    results = []
    with sync_playwright() as runtime, runtime.chromium.launch() as browser:
        for spec in read_json(args.bindings):
            result = import_task(output, browser, spec, contests, problems)
            results.append({'problem_id': spec['problem_id'], 'result': result})
            print(spec['problem_id'], result, flush=True)
    print(json.dumps({'processed': len(results), 'results': results}, ensure_ascii=False, indent=4))


if __name__ == '__main__':
    main()
