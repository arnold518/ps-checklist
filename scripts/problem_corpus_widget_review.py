"""Use the explicit linked-PDF runtime throughout existing Markdown review gates.

Frozen scope/composition/integration helpers retain their original policies and
preservation checks. This driver supplies the opted-in navigation runtime and
checks the local original objects referenced by cross-excerpt links.
"""
from contextlib import contextmanager
from pathlib import Path
import sys
from urllib.parse import unquote

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import fitz

from scripts import problem_corpus_widget_runtime as native
from scripts import problem_corpus_review_scope as scope
from scripts import problem_corpus_publication as publication
from scripts import problem_corpus_integrate as integration
from scripts.export_problem_corpus import read_json
from scripts.problem_corpus_pipeline import save,sha


def retained_originals(output):
    output=Path(output).resolve();manifest=read_json(output/'manifest.json')
    originals={};references=0;redirects=0
    for problem in manifest['problems'].values():
        for material in problem['materials'].values():
            pdf=material.get('pdf') or {};locator=(pdf.get('source') or {}).get('locator') or {}
            policies={native.linked.POLICY:native.linked, native.legacy.linked.POLICY:native.legacy.linked}
            policy=policies.get(locator.get('navigation'))
            if policy is None:continue
            digest=locator['navigation_original_sha256'];path=output/'objects'/(digest+'.pdf')
            if (not path.is_file() or not path.resolve().is_relative_to(output/'objects') or sha(path)!=digest):
                raise ValueError('A linked editorial lost its exact retained original corpus object.')
            if digest not in originals:
                with fitz.open(path) as original:originals[digest]=set(original.resolve_names())
            with fitz.open(output/pdf['path']) as document:
                if policy.marked_original(document)!=digest:
                    raise ValueError('A linked editorial changed its retained-original binding.')
                for page in document:
                    for link in policy.page_navigation(page):
                        if link['target']['type']!='uri':continue
                        name=unquote(link['target']['uri'].split('#nameddest=',1)[1])
                        if name not in originals[digest]:raise ValueError('A retained native named destination is missing.')
                        redirects+=1
            references+=1
    return {'retained_linked_original_objects':len(originals),
        'retained_linked_original_reference_checks':references,
        'retained_linked_original_named_redirects':redirects,
        'retained_linked_original_SHA256':sorted(originals)}


def routed_command(command):
    command=list(command)
    mapping={'scripts/export_problem_corpus.py':'export','scripts/check_problem_corpus.py':'check'}
    if len(command)>1 and command[1] in mapping:
        return [command[0],'scripts/problem_corpus_widget_review.py',mapping[command[1]],*command[2:]]
    raise ValueError('A Markdown integration child needs an explicitly recognized corpus driver.')


@contextmanager
def enabled():
    check=native.checker.check_corpus;scoped=scope.check_corpus;child=integration.child
    def guarded_check(args):
        result=check(args)
        return {**result,**retained_originals(args.output)}
    def routed_child(work,label,command,report=None):
        return child(work,label,routed_command(command),report)
    with native.enabled():
        native.checker.check_corpus=guarded_check
        scope.check_corpus=guarded_check
        integration.child=routed_child
        try:yield
        finally:
            native.checker.check_corpus=check
            scope.check_corpus=scoped
            integration.child=child


def option(name):
    try:return Path(sys.argv[sys.argv.index('--'+name)+1]).resolve()
    except (ValueError,IndexError):raise ValueError('Missing --'+name)


def binding():
    return {'driver_sha256':sha(Path(__file__)),
        'native_runtime_sha256':sha(ROOT/'scripts/problem_corpus_widget_runtime.py'),
        'native_policy_sha256':sha(ROOT/'scripts/problem_corpus_widget_slides.py'),
        'legacy_scope_helper_unchanged':True,'explicit_navigation_policy':native.linked.POLICY}


def main():
    if len(sys.argv)<2 or sys.argv[1] not in ('scope','combine','prepare','run','export','check'):
        raise SystemExit('Usage: problem_corpus_linked_review.py {scope|combine|prepare|run|export|check} [options]')
    operation=sys.argv[1]
    if operation not in ('prepare','run'):sys.argv.pop(1)
    with enabled():
        if operation=='scope':
            scope.main();save(option('output')/'linked-driver-binding.json',binding())
        elif operation=='combine':
            publication.main();save(option('output')/'linked-driver-binding.json',binding())
        elif operation=='prepare':
            integration.main()
            work=option('work');plan=read_json(work/'plan.json')
            if plan.get('mode')!='markdown-only' and not plan.get('review_after_native'):
                raise ValueError('This driver requires approved Markdown or a checked native-first dependency.')
            for name in ('scripts/problem_corpus_widget_review.py','tests/test_problem_corpus_widget_review.py',
                         'scripts/problem_corpus_widget_runtime.py','scripts/problem_corpus_widget_slides.py',
                         'scripts/problem_corpus_widget_scope.py','scripts/problem_corpus_widget_stage.py',
                         'scripts/nwerc2024_corpus_editorials.py','scripts/nwerc2024_native_markdown.py',
                         'tests/test_problem_corpus_widget_slides.py','tests/test_nwerc2024_native_markdown.py'):
                plan['script_sha256'][name]=sha(ROOT/name)
            plan['linked_driver_binding']=binding();save(work/'plan.json',plan)
        elif operation=='run':
            if read_json(option('work')/'plan.json').get('linked_driver_binding')!=binding():
                raise ValueError('The linked Markdown publication driver changed after preparation.')
            integration.main()
        elif operation=='export':native.exporter.main()
        elif operation=='check':native.checker.main()


if __name__=='__main__':main()
