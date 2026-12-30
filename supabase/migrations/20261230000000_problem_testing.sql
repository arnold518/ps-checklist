-- What psh needs to test a solution: samples, the problem's type and its grader. No user owns them.
BEGIN;

CREATE FUNCTION app_private.valid_samples(samples jsonb)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE item jsonb;
BEGIN
    IF jsonb_typeof(samples) IS DISTINCT FROM 'array' THEN RETURN false; END IF;
    IF jsonb_array_length(samples) NOT BETWEEN 1 AND 50 THEN RETURN false; END IF;
    FOR item IN SELECT value FROM jsonb_array_elements(samples) LOOP
        IF jsonb_typeof(item) <> 'object' THEN RETURN false; END IF;
        -- Output is null when only an input is published.
        IF item - 'input' - 'output' <> '{}'::jsonb OR jsonb_typeof(item->'input') IS DISTINCT FROM 'string'
            OR COALESCE(jsonb_typeof(item->'output'),'missing') NOT IN ('string','null') THEN RETURN false; END IF;
    END LOOP;
    RETURN octet_length(samples::text) <= 1048576;
END;
$$;

-- An unknown field is left out, never null.
CREATE FUNCTION app_private.valid_problem_type(info jsonb)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE item record;
BEGIN
    IF jsonb_typeof(info) IS DISTINCT FROM 'object' OR info='{}'::jsonb
        OR info - 'kind' - 'specialJudge' - 'tolerance' - 'timeMs' - 'memoryMb' <> '{}'::jsonb THEN RETURN false; END IF;
    FOR item IN SELECT key,value FROM jsonb_each(info) LOOP
        IF item.key='kind' THEN
            IF item.value NOT IN ('"batch"','"grader"','"interactive"','"communication"','"output_only"') THEN RETURN false; END IF;
        ELSIF item.key='specialJudge' THEN
            IF jsonb_typeof(item.value)<>'boolean' THEN RETURN false; END IF;
        ELSIF jsonb_typeof(item.value)<>'number' THEN RETURN false;
        ELSIF item.key='tolerance' THEN
            IF (item.value#>>'{}')::numeric NOT BETWEEN 1e-15 AND 1 THEN RETURN false; END IF;
        ELSIF (item.value#>>'{}')::numeric NOT BETWEEN 1 AND 10000000 OR (item.value#>>'{}')::numeric%1<>0 THEN RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END;
$$;

CREATE TABLE catalog.problem_testing (
    problem_id uuid NOT NULL REFERENCES catalog.problems(id) ON DELETE CASCADE,
    part text NOT NULL,
    data jsonb NOT NULL,
    -- From most to least trusted. Collected data comes from scripts/upload_testing.py.
    source text NOT NULL CHECK (source IN ('manual','collected','judge')),
    source_url text CHECK (length(source_url) <= 2048),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (problem_id,part),
    CONSTRAINT valid_testing_part CHECK (CASE part WHEN 'samples' THEN app_private.valid_samples(data)
        WHEN 'type' THEN app_private.valid_problem_type(data)
        WHEN 'grader' THEN app_private.valid_solution_files(data) ELSE false END)
);

ALTER TABLE catalog.problem_testing ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalog.problem_testing FORCE ROW LEVEL SECURITY;
CREATE POLICY published_testing ON catalog.problem_testing FOR SELECT TO authenticated
    USING(EXISTS(SELECT 1 FROM catalog.problems WHERE id=problem_id AND is_public));
CREATE POLICY service_testing ON catalog.problem_testing TO service_role USING(true) WITH CHECK(true);
REVOKE ALL ON catalog.problem_testing FROM PUBLIC,anon,authenticated;
GRANT SELECT ON catalog.problem_testing TO authenticated;
GRANT ALL ON catalog.problem_testing TO service_role;

CREATE FUNCTION public.problem_testing(p_problem_ids uuid[])
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    IF p_problem_ids IS NULL OR cardinality(p_problem_ids) NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'Provide one to one hundred problem IDs' USING ERRCODE='22023';
    END IF;
    RETURN (SELECT COALESCE(jsonb_object_agg(problem_id,parts),'{}') FROM (
        SELECT problem_id,jsonb_object_agg(part,jsonb_build_object('data',data,'source',source,
            'sourceUrl',source_url,'updatedAt',updated_at)) AS parts
        FROM catalog.problem_testing WHERE problem_id=ANY(p_problem_ids) GROUP BY problem_id) found);
END;
$$;

-- The judge pages that may be read for a problem. The API never takes them from a caller.
CREATE FUNCTION public.problem_judge_links(p_problem_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
    SELECT payload->'link' FROM catalog.problems WHERE id=p_problem_id AND is_public;
$$;

-- Data never replaces data from a more trusted source.
CREATE FUNCTION public.save_problem_testing(p_problem_id uuid,p_part text,p_data jsonb,p_source text,p_source_url text DEFAULT NULL)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
DECLARE ranks CONSTANT text[] := ARRAY['judge','collected','manual'];
BEGIN
    INSERT INTO catalog.problem_testing AS old(problem_id,part,data,source,source_url)
        VALUES(p_problem_id,p_part,p_data,p_source,p_source_url)
        ON CONFLICT(problem_id,part) DO UPDATE SET data=EXCLUDED.data,source=EXCLUDED.source,
            source_url=EXCLUDED.source_url,updated_at=clock_timestamp()
        WHERE array_position(ranks,EXCLUDED.source)>=array_position(ranks,old.source)
            AND (old.data,old.source,old.source_url) IS DISTINCT FROM (EXCLUDED.data,EXCLUDED.source,EXCLUDED.source_url);
    RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION app_private.valid_samples(jsonb),app_private.valid_problem_type(jsonb),public.problem_testing(uuid[]),
    public.problem_judge_links(uuid),public.save_problem_testing(uuid,text,jsonb,text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.problem_testing(uuid[]) TO authenticated,service_role;
GRANT EXECUTE ON FUNCTION app_private.valid_samples(jsonb),app_private.valid_problem_type(jsonb),public.problem_judge_links(uuid),
    public.save_problem_testing(uuid,text,jsonb,text,text) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
