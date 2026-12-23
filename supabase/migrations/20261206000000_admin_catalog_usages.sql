BEGIN;

-- Assemble shared-problem usages once rather than running a DISTINCT join for
-- every problem. Preserve invoker visibility and entries for unused problems.
CREATE OR REPLACE FUNCTION catalog.admin_catalog()
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    WITH memberships AS MATERIALIZED (
        SELECT DISTINCT cp.problem_id,c.id,c.payload->>'title' AS title
        FROM catalog.contest_problems cp JOIN catalog.contests c ON c.id=cp.contest_id
    ), uses AS MATERIALIZED (
        SELECT problem_id,jsonb_agg(jsonb_build_object('id',id,'title',title) ORDER BY id) AS items
        FROM memberships GROUP BY problem_id
    )
    SELECT catalog.read_catalog() || jsonb_build_object(
        'refresh', jsonb_build_object(
            'contests', (SELECT COALESCE(jsonb_object_agg(id,refresh_policy),'{}') FROM catalog.contests),
            'problems', (SELECT COALESCE(jsonb_object_agg(id,refresh_policy),'{}') FROM catalog.problems)),
        'versions', jsonb_build_object(
            'contests', (SELECT COALESCE(jsonb_object_agg(id,updated_at::text),'{}') FROM catalog.contests),
            'problems', (SELECT COALESCE(jsonb_object_agg(id,updated_at::text),'{}') FROM catalog.problems)),
        'usages', (SELECT COALESCE(jsonb_object_agg(p.id,COALESCE(u.items,'[]')),'{}')
            FROM catalog.problems p LEFT JOIN uses u ON u.problem_id=p.id));
$$;

NOTIFY pgrst,'reload schema';
COMMIT;
