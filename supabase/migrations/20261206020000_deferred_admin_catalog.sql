BEGIN;

-- Defer full-catalog rendering inside an explicit maintenance transaction.
-- All publication functions still execute their validation, locks and writes.
CREATE OR REPLACE FUNCTION catalog.admin_catalog()
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog
SET statement_timeout='20s' AS $$
BEGIN
    -- Privileged maintenance renders only the changed records after publication.
    IF current_setting('ps_checklist.defer_admin_catalog',true)='on' THEN
        RETURN '{}'::jsonb;
    END IF;
    RETURN (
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
            FROM catalog.problems p LEFT JOIN uses u ON u.problem_id=p.id))
    );
END;
$$;

NOTIFY pgrst,'reload schema';
COMMIT;
