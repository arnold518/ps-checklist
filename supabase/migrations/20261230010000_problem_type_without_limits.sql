-- psh runs with its own time and memory limits, so a problem's type no longer has them.
-- Deploy the API first: the earlier one still sends them.
BEGIN;

CREATE OR REPLACE FUNCTION app_private.valid_problem_type(info jsonb)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE item record;
BEGIN
    IF jsonb_typeof(info) IS DISTINCT FROM 'object' OR info='{}'::jsonb
        OR info - 'kind' - 'specialJudge' - 'tolerance' <> '{}'::jsonb THEN RETURN false; END IF;
    FOR item IN SELECT key,value FROM jsonb_each(info) LOOP
        IF item.key='kind' THEN
            IF item.value NOT IN ('"batch"','"grader"','"interactive"','"communication"','"output_only"') THEN RETURN false; END IF;
        ELSIF item.key='specialJudge' THEN
            IF jsonb_typeof(item.value)<>'boolean' THEN RETURN false; END IF;
        ELSIF jsonb_typeof(item.value)<>'number' THEN RETURN false;
        ELSIF (item.value#>>'{}')::numeric NOT BETWEEN 1e-15 AND 1 THEN RETURN false;
        END IF;
    END LOOP;
    RETURN true;
END;
$$;

-- A type that had only limits says nothing now.
DELETE FROM catalog.problem_testing WHERE part='type' AND data - 'timeMs' - 'memoryMb'='{}'::jsonb;
UPDATE catalog.problem_testing SET data=data - 'timeMs' - 'memoryMb'
    WHERE part='type' AND data ?| ARRAY['timeMs','memoryMb'];
COMMIT;
