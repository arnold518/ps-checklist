"""Verify an approved source scope remains identical on a newer global baseline."""
def unchanged_scope(global_manifest,source_scope):
    ids=set(source_scope['problems']);contests=set(source_scope['contests'])
    if (not ids or not contests or not ids<=global_manifest['problems'].keys()
            or not contests<=global_manifest['contests'].keys()
            or any(global_manifest['problems'][p]!=source_scope['problems'][p] for p in ids)
            or any(global_manifest['contests'][c]!=source_scope['contests'][c] for c in contests)):
        raise ValueError('Approved source records or complete contest metadata changed.')
    if ({m['problemId'] for c in contests for m in global_manifest['contests'][c]['problems']}!=ids
            or any({m['contest_id'] for m in global_manifest['problems'][p]['memberships']}-contests for p in ids)):
        raise ValueError('Approval baseline reconciliation must close over complete memberships.')
    for field in ('source_coverage_reviews','packet_equivalence_reviews'):
        if any(r not in global_manifest.get(field,[]) for r in source_scope.get(field,[])):
            raise ValueError('An approved source coverage/equivalence review changed.')
    return {'all_problem_source_records_identical':True,'all_complete_contest_records_identical':True,
            'problems':len(ids),'contests':len(contests),'new_source_or_render_approvals_granted':0}
