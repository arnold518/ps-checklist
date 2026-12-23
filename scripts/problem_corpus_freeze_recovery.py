"""Freeze an already checked corpus after audited ingestion-CLI-only edits.

Keep the original checkpoint and prepared plan immutable. A clearly labelled
predecessor-ledger view changes only reviewed unused-script fingerprints, with
both byte versions retained. Export and checking are never repeated here.
"""
from argparse import ArgumentParser
import ast
import copy
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.export_problem_corpus import read_json, write_file
from scripts.problem_corpus_checkpoint import freeze
from scripts.problem_corpus_merge import (
    compare_diagnostics, counts, global_writer, process_alive, runtime, slots, state,
)
from scripts.problem_corpus_pipeline import save, sha


def import_closure(root, entries):
    root = Path(root).resolve()
    found, pending = {}, [Path(name) for name in entries]

    def module_path(name):
        base = root.joinpath(*name.split('.'))
        return next((p for p in (base.with_suffix('.py'), base/'__init__.py') if p.is_file()), None)

    while pending:
        relative = pending.pop()
        path = (root/relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Execution imports escape the repository.')
        name = str(path.relative_to(root))
        if name in found:
            continue
        source = path.read_text()
        tree = ast.parse(source, filename=name)
        package = list(Path(name).parts[:-1])
        dependencies = set()
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = package[:len(package)-node.level+1] if node.level else []
                base = prefix+(node.module.split('.') if node.module else [])
                names = ['.'.join(base), *['.'.join([*base, item.name]) for item in node.names]]
            elif isinstance(node, ast.Call) and (
                    isinstance(node.func, ast.Name) and node.func.id == '__import__'
                    or isinstance(node.func, ast.Attribute) and node.func.attr == 'import_module'):
                if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                    raise ValueError('Dynamic imports prevent an unused-script audit.')
                names = [node.args[0].value]
            for imported in names:
                candidate = module_path(imported) if imported else None
                if candidate:
                    dependencies.add(str(candidate.relative_to(root)))
        found[name] = {'sha256': sha(path), 'imports': sorted(dependencies)}
        pending.extend(Path(p) for p in dependencies)
    return found


def reviewed_ledger(root, work, pins, records, entries):
    root, work = Path(root).resolve(), Path(work).resolve()
    graph = import_closure(root, entries)
    result, seen = dict(pins), set()
    for row in records:
        name = row['path']
        path = Path(name)
        if (path.is_absolute() or '..' in path.parts or len(path.parts) != 2
                or path.parts[0] != 'scripts' or path.suffix != '.py'
                or name in seen or not row.get('reason')):
            raise ValueError('Only explicitly reviewed ingestion-script revisions are eligible.')
        if pins.get(name) != row['before_sha256']:
            raise ValueError('The revision does not match its predecessor pin.')
        for key, fingerprint in [('before_bytes', row['before_sha256']), ('after_bytes', row['after_sha256'])]:
            retained = (work/row[key]).resolve()
            if not retained.is_relative_to(work) or sha(retained) != fingerprint:
                raise ValueError('Both exact source-code byte versions must be retained.')
        if sha(root/path) != row['after_sha256']:
            raise ValueError('The reviewed unrelated script changed again.')
        if name in graph:
            if name in entries:
                raise ValueError('A revised script is used or referenced by corpus execution.')
            guarded_main_only(root, work/row['before_bytes'], root/path, graph)
            row['review_scope'] = 'only-the-guarded-CLI-main-body-changed-imported-helpers-identical'
        elif any(path.stem in (root/p).read_text() for p in graph):
            raise ValueError('A revised script is used or referenced by corpus execution.')
        else:
            row['review_scope'] = 'script-unreferenced-by-corpus-execution'
        result[name] = row['after_sha256']
        seen.add(name)
    if not seen:
        raise ValueError('A freeze recovery needs an explicit reviewed revision.')
    return result, graph


def guarded_main_only(root, before_path, current_path, graph):
    """Permit an imported helper module only if its unreachable CLI body changed."""
    before, after = (ast.parse(p.read_text()) for p in (before_path, current_path))
    definitions = [[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main']
                   for tree in (before, after)]
    if any(len(nodes) != 1 for nodes in definitions):
        raise ValueError('A revised script is used or referenced by corpus execution.')
    signature = []
    for nodes in definitions:
        node = copy.deepcopy(nodes[0]);node.body = []
        signature.append(ast.dump(node))
    outer = [ast.dump(ast.Module(body=[n for n in tree.body if n not in nodes], type_ignores=[]))
             for tree, nodes in zip((before, after), definitions)]
    if signature[0] != signature[1] or outer[0] != outer[1]:
        raise ValueError('Imported helper functions or module initialization changed.')
    guard = ast.parse('if __name__ == "__main__":\n    main()\n').body[0]
    guards = [n for n in after.body if ast.dump(n) == ast.dump(guard)]
    if len(guards) != 1:
        raise ValueError('The CLI main lacks an exclusive module-execution guard.')
    outside = ast.Module(body=[n for n in after.body if n is not definitions[1][0] and n is not guards[0]],
                         type_ignores=[])
    if any(isinstance(n, ast.Name) and n.id == 'main' or
           isinstance(n, ast.Constant) and n.value == 'main' for n in ast.walk(outside)):
        raise ValueError('An imported helper can reach the changed CLI main.')
    module = '.'.join(current_path.relative_to(root).with_suffix('').parts)
    for name in graph:
        if root/name == current_path:
            continue
        tree = ast.parse((root/name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == module:
                if any(alias.name in ('main', '*') for alias in node.names):
                    raise ValueError('Corpus execution imports the changed CLI main.')
                node.module = 'audited_unchanged_helpers'
        if current_path.stem in ast.dump(tree):
            raise ValueError('Corpus execution may invoke the changed CLI main.')


def predecessor_bytes(name, expected, pins):
    for retained, fingerprint in pins.items():
        if retained != name and fingerprint == expected and (ROOT/retained).is_file():
            if sha(ROOT/retained) == expected:
                return (ROOT/retained).read_bytes()
    result = subprocess.run(['git', 'show', 'HEAD:'+name], cwd=ROOT, capture_output=True, check=True)
    import hashlib
    if hashlib.sha256(result.stdout).hexdigest() != expected:
        raise ValueError('The exact predecessor script needs a retained source snapshot: '+name)
    return result.stdout


def refresh_payload_hashes(corpus, manifest):
    checked = set()
    for record in slots(manifest).values():
        path = (corpus/record['path']).resolve()
        pair = path, record['sha256']
        if pair not in checked:
            if sha(path) != record['sha256']:
                raise ValueError('A checked PDF payload changed before freeze recovery.')
            checked.add(pair)
    assets = set()
    for problem in manifest['problems'].values():
        for material in problem['materials'].values():
            for asset in material['assets']:
                path = (corpus/'problems'/asset['path']).resolve()
                pair = path, asset['sha256']
                if pair not in assets:
                    if sha(path) != asset['sha256']:
                        raise ValueError('A checked image payload changed before freeze recovery.')
                    assets.add(pair)
    return {'status':'passed','unique_PDF_payloads_rehashed':len(checked),
            'unique_image_payloads_rehashed':len(assets),'semantic_full_check_repeated':False}


def recover(work):
    work = Path(work).resolve()
    plan = read_json(work/'plan.json')
    corpus, previous = Path(plan['corpus']), Path(plan['previous_checkpoint'])
    with global_writer(work, corpus):
        checkpoint = corpus/'checkpoints'/plan['checkpoint_name']
        if checkpoint.exists():
            summary = read_json(checkpoint/'batch-summary.json')
            if (summary['status'] != 'passed' or summary['manifest_sha256'] != plan['expected_manifest_sha256']
                    or sha(corpus/'manifest.json') != summary['manifest_sha256']
                    or sha(checkpoint/'verification.json') != summary['verification_report_sha256']):
                raise ValueError('Existing recovered checkpoint changed.')
            state(work, 'complete', 'combined-integration-verified-and-frozen', checkpoint=str(checkpoint))
            print('Verified recovered checkpoint already exists:', checkpoint, flush=True)
            return
        state(work, 'running', 'verify-completed-check-and-audit-input-revisions')
        for label in ('export', 'check'):
            process = read_json(runtime(work)/(label+'-process.json'))
            if process['status'] != 'complete' or process_alive(process['pid']):
                raise ValueError('Export and check must be complete with their workers absent.')
        if sha(corpus/'manifest.json') != plan['expected_manifest_sha256']:
            raise ValueError('The completed global export changed.')
        for name, fingerprint in plan['script_sha256'].items():
            if sha(ROOT/name) != fingerprint:
                raise ValueError('Prepared corpus execution changed: '+name)
        proof = read_json(work/'global-verification.json')
        completed = read_json(work/'check-completed.json')
        if (completed['manifest_sha256'] != plan['expected_manifest_sha256']
                or completed['report_sha256'] != sha(work/'global-verification.json')
                or proof['counts'] != plan['counts']):
            raise ValueError('The successful full check no longer binds this export.')
        baseline_hashes = read_json(work/'baseline-markdown-sha256.json')
        changed = {Path(name).stem for name, h in baseline_hashes.items()
                   if sha(corpus/'problems'/name) != h}
        if changed != set(plan['target_ids']) or any(
                (corpus/'problems'/(pid+'.md')).read_bytes()
                != (work/'expected-markdown'/(pid+'.md')).read_bytes() for pid in changed):
            raise ValueError('Canonical Markdown changed after the scoped/global checks.')
        old = read_json(previous/'verification.json')
        compare_diagnostics(old, proof)
        manifest = read_json(corpus/'manifest.json')
        if counts(manifest) != proof['counts']:
            raise ValueError('Manifest counts differ from the completed global check.')
        save(work/'freeze-recovery/current-output-payload-hash-refresh.json',
             refresh_payload_hashes(corpus, manifest))
        pins = read_json(previous/'review-input-sha256.json')
        audit = read_json(runtime(work)/'concurrent-input-drift-audit.json')
        if audit['previous_checkpoint'] != str(previous.relative_to(ROOT)):
            raise ValueError('Drift audit belongs to another predecessor.')
        records = []
        for item in audit['changed']:
            name, before = item['path'], item['expected_sha256']
            before_path = Path('freeze-recovery/before')/name
            after_path = Path('freeze-recovery/after')/name
            write_file(work/before_path, predecessor_bytes(name, before, pins), keep=True)
            write_file(work/after_path, (ROOT/name).read_bytes(), keep=True)
            records.append({'path': name, 'before_sha256': before, 'after_sha256': item['current_sha256'],
                'before_bytes': str(before_path), 'after_bytes': str(after_path),
                'reason': 'Concurrent ingestion CLI edit; require either an unreferenced module or an exact guarded-main-only delta with unchanged imported helpers.'})
        ledger, graph = reviewed_ledger(ROOT, work, pins, records, plan['script_sha256'])
        save(work/'freeze-recovery/reviewed-unused-input-revisions.json', {'revisions': records})
        save(work/'freeze-recovery/execution-import-closure.json', graph)
        write_file(work/'freeze-recovery/implementation/problem_corpus_freeze_recovery.py', Path(__file__).read_bytes(), keep=True)
        test = ROOT/'tests/test_problem_corpus_freeze_recovery.py'
        write_file(work/'freeze-recovery/implementation/test_problem_corpus_freeze_recovery.py', test.read_bytes(), keep=True)
        view = work/'freeze-recovery/audited-predecessor-ledger-view'
        write_file(view/'verification.json', (previous/'verification.json').read_bytes(), keep=True)
        save(view/'review-input-sha256.json', ledger)
        save(view/'VIEW.json', {'kind': 'audited-input-ledger-view-not-a-checkpoint',
            'original_checkpoint': str(previous), 'original_verification_sha256': sha(previous/'verification.json'),
            'original_input_ledger_sha256': sha(previous/'review-input-sha256.json'),
            'only_ledger_revisions': records, 'original_checkpoint_unchanged': True})
        effective = {**plan, 'previous_checkpoint': str(view)}
        save(work/'freeze-recovery/effective-freeze-plan.json', effective)
        augmented = copy.deepcopy(proof)
        augmented['audited_unused_input_revision_preservation_evidence'] = {
            'original_checkpoint': str(previous.relative_to(corpus)),
            'original_input_ledger_sha256': sha(previous/'review-input-sha256.json'),
            'original_completed_check_sha256': completed['report_sha256'],
            'prepared_plan_sha256': sha(work/'plan.json'),
            'revisions': records, 'execution_import_closure_sha256': sha(work/'freeze-recovery/execution-import-closure.json'),
            'changed_CLI_bodies_executed_by_corpus': False,
            'imported_helper_functions_and_module_initialization_unchanged': True,
            'export_or_full_check_repeated': False,
            'no_quality_claim_for_unrelated_ingestion_code': True}
        state(work, 'running', 'freeze-reviewed-unrelated-CLI-revisions')
        checkpoint = freeze(work, effective, augmented)
        state(work, 'complete', 'combined-integration-verified-and-frozen', checkpoint=str(checkpoint))
        print('Recovered verified checkpoint:', checkpoint, flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    recover(parser.parse_args().work)


if __name__ == '__main__':
    main()
