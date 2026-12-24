"""Validate and render source-bound partial Markdown for a bounded review batch.

This offline stage never approves a transcription or writes the global corpus.
AI authorship/review happens outside this local renderer and is accounted separately.
"""
from argparse import ArgumentParser
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import fitz
from playwright.sync_api import sync_playwright

from corpus import hand_checked
from corpus.export_problem_corpus import (
    DEFAULT_OUTPUT, Pdf, PdfStore, read_json, reviewed_transcription, write_file,
)
from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc
from corpus.batches.problem_corpus_review_render import render_pdf
from corpus.problem_corpus_pipeline import (
    Cache, environment, find_nodes, save, sha, single_writer,
)
from storage.archive import LOCAL_ROOT


def render_batch(corpus, transcriptions, batch_path, output):
    corpus, transcriptions, output = (Path(p).resolve() for p in (corpus, transcriptions, output))
    if (output.is_relative_to(corpus) or corpus.is_relative_to(output)
            or output.is_relative_to(transcriptions) or transcriptions.is_relative_to(output)
            or hand_checked(output)):
        raise ValueError('Use isolated review output outside corpus and source transcriptions.')
    batch = read_json(batch_path)
    manifest_hash = sha(corpus / 'manifest.json')
    if batch.get('schema_version') != 1 or batch.get('baseline_manifest_sha256') != manifest_hash:
        raise ValueError('The review batch must bind the current frozen export.')
    targets = batch['targets']
    identities = {(t['problem_id'], t['role']) for t in targets}
    if (not targets or len(identities) != len(targets)
            or len(targets) > min(batch.get('max_roles', 20), 20)):
        raise ValueError('A review batch needs unique targets within its role budget.')
    manifest = read_json(corpus / 'manifest.json')
    archives = read_json(corpus / 'inputs/archive-index.json')
    runtime_math = corpus / 'inputs/renderers/mathjax-3.2.2-tex-svg-full.js'
    env = environment()
    env['review_runner_sha256'] = sha(Path(__file__))
    env['review_render_helper_sha256'] = sha(ROOT / 'corpus/batches/problem_corpus_review_render.py')
    env['math_runtime_sha256'] = sha(runtime_math)
    blocked = []
    with single_writer(output), sync_playwright() as playwright, playwright.chromium.launch() as browser:
        env['browser_version'] = browser.version
        cache = Cache(output, env)

        def configure(page):
            page.set_default_timeout(15000)
            def refuse(route):
                blocked.append(route.request.url)
                route.abort()
            page.route('http://**/*', refuse)
            page.route('https://**/*', refuse)

        browser.on('page', configure)
        rows, bodies = [], []
        context = batch.get('shared_preview_context', '')
        for target in targets:
            pid, role = target['problem_id'], target['role']
            if role not in ('statement', 'editorial'):
                raise ValueError('Unknown transcription role.')
            material = manifest['problems'][pid]['materials'][role]
            record = material.get('pdf')
            if not record or not record.get('source'):
                raise ValueError('A review candidate needs a retained native source PDF.')
            pdf = Pdf(record['sha256'], corpus / record['path'], record['kind'])
            if sha(pdf.path) != pdf.digest:
                raise ValueError('The selected native PDF changed.')
            prefix = transcriptions / 'problems' / (pid + '.' + role)
            md_path, review_path = Path(str(prefix)+'.md'), Path(str(prefix)+'.json')
            review = read_json(review_path)
            if review.get('status') != 'partial':
                raise ValueError('This stage renders partial candidates and never grants approval.')
            assets = [{'path':a['path'], 'sha256':sha(transcriptions/'assets'/Path(a['path']).name)}
                      for a in review.get('assets', [])]
            inputs = {'target':target, 'source':record['source'], 'pdf_sha256':pdf.digest,
                      'markdown_sha256':sha(md_path), 'review_sha256':sha(review_path), 'assets':assets}

            def build(folder):
                store = PdfStore(folder, LOCAL_ROOT, archives)
                result = reviewed_transcription(transcriptions, store, pid, role, pdf,
                                                record['source'], install_assets=True)
                if not result or result['status'] != 'partial':
                    raise ValueError('Production validator did not retain the partial status.')
                body = result['body']
                write_file(folder/'problems/candidate.md', body.encode())
                write_file(folder/'partial-review.json', review_path.read_bytes())
                images = {a['path']:{'data':(folder/'assets'/Path(a['path']).name).read_bytes()}
                          for a in result['assets']}
                issues, renderer = [], {}
                rendered = render_pdf(browser, '', body, images, review['language'],
                    mathjax=runtime_math, source_issues=issues, renderer_info=renderer,
                    include_title=False, evidence_dir=folder)
                if issues:
                    raise ValueError('Candidate render issues: ' + '; '.join(issues))
                write_file(folder/'preview.pdf', rendered)
                document = json.loads(pandoc(body, MARKDOWN, 'json'))
                equations = find_nodes(document, 'Math')
                save(folder/'math.json', equations)
                return {'status':'partial', 'markdown_sha256':sha(folder/'problems/candidate.md'),
                        'preview_sha256':sha(folder/'preview.pdf'), 'renderer':renderer,
                        'math_expressions':len(equations), 'assets':result['assets'],
                        'source':record['source'], 'native_pdf_sha256':pdf.digest}

            folder, result = cache.step('partial-review-render', inputs, build)
            body = (folder/'problems/candidate.md').read_text()
            if context and not body.startswith(context):
                raise ValueError('Shared preview context must exactly prefix every candidate.')
            bodies.append(body[len(context):] if context else body)
            rows.append({**target, **result, 'artifact_root':str(folder.relative_to(output))})

        combined = context + '\n\n---\n\n'.join(bodies)
        def preview(folder):
            images = {}
            for row in rows:
                for asset in row['assets']:
                    raw = output/row['artifact_root']/'assets'/Path(asset['path']).name
                    content = raw.read_bytes()
                    if asset['path'] in images and images[asset['path']]['data'] != content:
                        raise ValueError('Conflicting content-addressed artwork in review batch.')
                    images[asset['path']] = {'data':content}
            write_file(folder/'batch.md', combined.encode())
            issues, renderer = [], {}
            rendered = render_pdf(browser, '', combined, images, 'en', mathjax=runtime_math,
                                  source_issues=issues, renderer_info=renderer, include_title=False,
                                  evidence_dir=folder)
            if issues:
                raise ValueError('Combined preview issues: ' + '; '.join(issues))
            write_file(folder/'batch.pdf', rendered)
            with fitz.open(folder/'batch.pdf') as document:
                for i, page in enumerate(document, 1):
                    write_file(folder/('page-%02d.png'%i),
                               page.get_pixmap(matrix=fitz.Matrix(1.6,1.6),alpha=False).tobytes('png'))
                count = len(document)
            return {'pages':count, 'preview_sha256':sha(folder/'batch.pdf'),
                    'combined_markdown_sha256':sha(folder/'batch.md'), 'renderer':renderer}

        folder, preview_result = cache.step('partial-review-batch-preview',
            {'roles':[(r['problem_id'],r['role'],r['markdown_sha256']) for r in rows],
             'shared_context':context}, preview)
        if blocked or sha(corpus/'manifest.json') != manifest_hash:
            raise ValueError('Unexpected network request or changed corpus during review rendering.')
        report = {'status':'partial-candidates-source-bound-and-rendered-awaiting-review',
            'manifest_sha256':manifest_hash, 'roles':len(rows), 'records':rows,
            'combined_preview':{**preview_result,'artifact_root':str(folder.relative_to(output))},
            'cache_hits':sum(e['cached'] for e in cache.events),
            'stages_executed':sum(not e['cached'] for e in cache.events),
            'new_ready_roles':0, 'global_install_performed':False,
            'renderer_model_calls':0, 'renderer_network_requests':0,
            'AI_authorship_and_visual_review_accounted_separately':True}
        save(output/'report.json', report)
        print(json.dumps({k:v for k,v in report.items() if k!='records'},ensure_ascii=False),flush=True)
        return report


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--transcriptions',type=Path,required=True)
    parser.add_argument('--batch',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    render_batch(args.corpus,args.transcriptions,args.batch,args.output)


if __name__=='__main__':
    main()
