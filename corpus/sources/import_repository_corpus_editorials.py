"""Import pinned repository editorials with their native sources and derived PDFs."""

import argparse
from collections import Counter
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import DEFAULT_OUTPUT, catalog_records, json_text, read_json, write_file  # noqa: E402
from corpus.sources.import_codeforces_corpus_html import Sources  # noqa: E402
from corpus.sources.import_usaco_corpus_html import RENDER_VERSION, render_pdf  # noqa: E402
from corpus.sources.repository_corpus_editorials import (  # noqa: E402
    CONVERTER_VERSION, DEFAULT_BINDINGS, bindings, digest, markdown, publication_binding, source_urls, validate_review,
)
from corpus.sources.published_corpus_pdfs import LINKED_MARKDOWN_FORMAT, NATIVE_TEXT_FORMATS  # noqa: E402


def import_editorial(output, source_dir, source, problem, memberships, browser, registry):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if prefix.with_suffix('.json').is_file():
        validate_review(output, problem, memberships, registry)
        return 'cached'
    if (output / 'inputs/html' / problem['id'] / 'editorial.json').is_file():
        raise ValueError('This task already has a native editorial; choose its source explicitly before importing another.')
    source_urls(source)
    member = (source_dir / source['file']).resolve()
    if not member.is_relative_to(source_dir.resolve()):
        raise ValueError('The repository source member escapes its saved snapshot.')
    cpp = member.read_bytes()
    readme = (source_dir / 'README.md').read_bytes()
    body = markdown(source, cpp, readme)
    publication = publication_binding(output, source, judge_url=problem['link']['cf'])
    issues = []
    pdf = render_pdf(browser, problem['title'], body, {}, 'en', source_issues=issues, include_title=False)
    if issues:
        raise ValueError('The repository editorial PDF has unresolved rendering issues: ' + str(issues))
    parts = {'cpp': cpp, 'readme.md': readme, 'md': body.encode(), 'pdf': pdf}
    review = {'binding': source, 'kind': 'community', 'converter_version': CONVERTER_VERSION,
              'render_version': RENDER_VERSION, 'publication': publication, 'assets': [], 'issues': [],
              **{ext + '_sha256': digest(data) for ext, data in parts.items()}}
    for extension, data in parts.items():
        write_file(prefix.with_suffix('.' + extension), data)
    write_file(prefix.with_suffix('.json'), json_text(review).encode())
    validate_review(output, problem, memberships, registry)
    return 'checked'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--bindings', type=Path, default=DEFAULT_BINDINGS)
    parser.add_argument('--source-dir', type=Path, required=True,
                        help='Saved repository snapshot with the registered source paths and publication metadata.')
    parser.add_argument('--contest', action='append', required=True)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--font-dir', type=Path,
                        help='Reviewed Latin Modern Math font, GUST license and provenance for native Markdown sources.')
    parser.add_argument('--retained-renderings', type=Path,
                        help='Completed, identical native HTML render probes to adopt after independent source/PDF checks.')
    args = parser.parse_args()
    output = args.output.resolve()
    contests, problems, memberships = catalog_records(read_json(output / 'inputs/catalog.json'), set(args.contest))
    selected = [source for source in bindings(args.bindings).values() if source['contest_id'] in contests]
    if not selected:
        parser.error('No reviewed repository editorials belong to the selected contests.')
    counts = Counter()
    publication_urls = sorted({source['publication_url'] for source in selected
                               if source.get('binding_format') not in (*NATIVE_TEXT_FORMATS, LINKED_MARKDOWN_FORMAT, 'archived-usaco-html-v1', 'usaco-release-zip-v1', 'usaco-original-snapshot-html-v1', 'atcoder-native-editorial-html-v1', 'atcoder-linked-editorial-html-v1', 'qoj-discussion-editorial-html-v1')})
    sources = Sources(output) if publication_urls else None
    try:
        for url in publication_urls:
            sources.page(url)
        with sync_playwright() as runtime, runtime.chromium.launch() as browser:
            for source in selected:
                pid = source['problem_id']
                if pid not in problems:
                    raise ValueError('The registered repository editorial is outside the selected published lineup.')
                if source.get('binding_format') == 'qoj-discussion-editorial-html-v1':
                    from corpus.sources.qoj_discussion_editorials import import_editorial as import_qoj_discussion
                    status = import_qoj_discussion(output, source, problems[pid], memberships[pid], contests)['status']
                elif source.get('binding_format') == 'atcoder-linked-editorial-html-v1':
                    from corpus.sources.atcoder_linked_editorials import import_editorial as import_linked_atcoder
                    status = import_linked_atcoder(output, source, problems[pid], memberships[pid], contests,
                        retained_renderings=args.retained_renderings)['status']
                elif source.get('binding_format') == 'atcoder-native-editorial-html-v1':
                    from corpus.sources.atcoder_corpus_editorials import import_editorial as import_atcoder
                    status = import_atcoder(output, source, problems[pid], memberships[pid], contests,
                        retained_renderings=args.retained_renderings)['status']
                elif source.get('binding_format') in ('archived-usaco-html-v1', 'usaco-release-zip-v1', 'usaco-original-snapshot-html-v1'):
                    from corpus.sources.archived_usaco_editorials import import_editorial as import_archived
                    status = import_archived(output,args.source_dir,source,problems[pid],memberships[pid],
                        contests,problems,browser,retained_renderings=args.retained_renderings)['status']
                elif source.get('binding_format') == LINKED_MARKDOWN_FORMAT:
                    from corpus.sources.linked_corpus_markdown import import_editorial as import_linked
                    status = import_linked(output,args.source_dir,source,problems[pid],memberships[pid],
                                           contests,browser,args.font_dir)
                elif source.get('binding_format') in NATIVE_TEXT_FORMATS:
                    from corpus.sources.boi_corpus_markdown import import_editorial as import_markdown
                    status = import_markdown(output,args.source_dir,source,problems[pid],memberships[pid],
                                             contests,browser,args.font_dir)
                else:
                    status = import_editorial(output, args.source_dir, source, problems[pid], memberships[pid],
                                              browser, args.bindings)
                counts[status] += 1
                print(problems[pid]['title'], status, flush=True)
    finally:
        if sources is not None:
            sources.close()
    report = args.report or output / 'inputs/repository-editorial-import-report.json'
    write_file(report, json_text({'counts': counts, 'problems': len(selected)}).encode())
    print(dict(counts), flush=True)


if __name__ == '__main__':
    main()
