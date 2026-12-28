-- Solution code saved by its owner. Versions are only added or deleted.
BEGIN;

CREATE FUNCTION app_private.valid_solution_files(files jsonb)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE item jsonb; names text[] := '{}'; total bigint := 0;
BEGIN
    IF jsonb_typeof(files) IS DISTINCT FROM 'array' THEN RETURN false; END IF;
    IF jsonb_array_length(files) NOT BETWEEN 1 AND 10 THEN RETURN false; END IF;
    FOR item IN SELECT value FROM jsonb_array_elements(files) LOOP
        IF jsonb_typeof(item) <> 'object' THEN RETURN false; END IF;
        IF item - 'name' - 'text' <> '{}'::jsonb OR jsonb_typeof(item->'name') IS DISTINCT FROM 'string'
            OR jsonb_typeof(item->'text') IS DISTINCT FROM 'string'
            OR item->>'name' !~ '^[A-Za-z0-9_][A-Za-z0-9_.+-]{0,99}$'
            OR item->>'name' = ANY(names) THEN RETURN false; END IF;
        names := names || (item->>'name');
        total := total + octet_length(item->>'text');
    END LOOP;
    RETURN total <= 262144;
END;
$$;

CREATE TABLE user_data.solutions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL DEFAULT auth.uid() REFERENCES auth.users(id) ON DELETE CASCADE,
    problem_id uuid NOT NULL REFERENCES catalog.problems(id),
    contest_id uuid REFERENCES catalog.contests(id) ON DELETE SET NULL,
    practice_id uuid,
    version integer NOT NULL CHECK (version > 0),
    files jsonb NOT NULL CHECK (app_private.valid_solution_files(files)),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (user_id,problem_id,version),
    -- Deleting a practice record keeps the code.
    CONSTRAINT solution_practice_owner FOREIGN KEY (practice_id,user_id)
        REFERENCES user_data.practice_sessions(id,user_id) ON DELETE SET NULL (practice_id)
);
CREATE INDEX solutions_practice ON user_data.solutions(practice_id) WHERE practice_id IS NOT NULL;
CREATE INDEX solutions_contest ON user_data.solutions(contest_id) WHERE contest_id IS NOT NULL;

ALTER TABLE user_data.solutions ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_data.solutions FORCE ROW LEVEL SECURITY;
CREATE POLICY own_solution ON user_data.solutions TO authenticated USING(user_id=(SELECT auth.uid()))
    WITH CHECK(user_id=(SELECT auth.uid()) AND EXISTS(SELECT 1 FROM catalog.problems WHERE id=problem_id AND is_public));
REVOKE ALL ON user_data.solutions FROM PUBLIC,anon,authenticated;
GRANT SELECT,INSERT,DELETE ON user_data.solutions TO authenticated;
GRANT ALL ON user_data.solutions TO service_role;

-- Sending the same files as the latest version adds nothing, so a retry is safe.
CREATE FUNCTION public.save_solution(p_problem_id uuid,p_files jsonb,p_contest_id uuid DEFAULT NULL,
    p_practice_id uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE latest user_data.solutions; saved user_data.solutions; next_version integer;
BEGIN
    IF auth.uid() IS NULL THEN RAISE EXCEPTION 'Login required' USING ERRCODE='42501'; END IF;
    IF p_contest_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM catalog.contest_problems
        WHERE contest_id=p_contest_id AND problem_id=p_problem_id) THEN
        RAISE EXCEPTION 'The problem is not in this contest' USING ERRCODE='22023';
    END IF;
    IF p_practice_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM user_data.practice_sessions
        WHERE id=p_practice_id AND user_id=auth.uid() AND contest_id=p_contest_id) THEN
        RAISE EXCEPTION 'The practice record is not for this contest' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('solution:'||auth.uid()::text||':'||p_problem_id::text,0));
    SELECT * INTO latest FROM user_data.solutions WHERE user_id=auth.uid() AND problem_id=p_problem_id
        ORDER BY version DESC LIMIT 1;
    IF latest.files = p_files THEN
        RETURN jsonb_build_object('id',latest.id,'version',latest.version,'created',false,'createdAt',latest.created_at);
    END IF;
    next_version := COALESCE(latest.version,0)+1;
    INSERT INTO user_data.solutions(problem_id,contest_id,practice_id,version,files)
        VALUES(p_problem_id,p_contest_id,p_practice_id,next_version,p_files) RETURNING * INTO saved;
    RETURN jsonb_build_object('id',saved.id,'version',saved.version,'created',true,'createdAt',saved.created_at);
END;
$$;

CREATE FUNCTION public.problem_solutions(p_problem_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object('id',id,'version',version,'contestId',contest_id,
        'practiceId',practice_id,'createdAt',created_at,'files',(
            SELECT jsonb_agg(jsonb_build_object('name',file->>'name','size',octet_length(file->>'text')) ORDER BY n)
            FROM jsonb_array_elements(files) WITH ORDINALITY AS list(file,n))) ORDER BY version DESC),'[]')
    FROM user_data.solutions WHERE user_id=auth.uid() AND problem_id=p_problem_id;
$$;

CREATE FUNCTION public.solution(p_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT jsonb_build_object('id',id,'problemId',problem_id,'version',version,'contestId',contest_id,
        'practiceId',practice_id,'createdAt',created_at,'files',files)
    FROM user_data.solutions WHERE user_id=auth.uid() AND id=p_id;
$$;

CREATE FUNCTION public.delete_solution(p_id uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    IF auth.uid() IS NULL THEN RAISE EXCEPTION 'Login required' USING ERRCODE='42501'; END IF;
    DELETE FROM user_data.solutions WHERE user_id=auth.uid() AND id=p_id;
    RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION app_private.valid_solution_files(jsonb),public.save_solution(uuid,jsonb,uuid,uuid),
    public.problem_solutions(uuid),public.solution(uuid),public.delete_solution(uuid) FROM PUBLIC,anon;
GRANT EXECUTE ON FUNCTION app_private.valid_solution_files(jsonb),public.save_solution(uuid,jsonb,uuid,uuid),
    public.problem_solutions(uuid),public.solution(uuid),public.delete_solution(uuid) TO authenticated,service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
