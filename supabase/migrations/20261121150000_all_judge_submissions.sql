BEGIN;

ALTER TABLE app_private.cf_acceptances RENAME TO cf_submissions;
ALTER TABLE app_private.cf_submissions
    ADD COLUMN verdict text DEFAULT 'OK',
    ADD COLUMN testset text DEFAULT 'TESTS',
    ADD COLUMN points double precision,
    ADD COLUMN max_points double precision,
    ADD COLUMN progress_status integer GENERATED ALWAYS AS (
        CASE
            WHEN verdict='OK' AND testset ~ '^TESTS[0-9]*$'
                 AND (points IS NULL OR max_points IS NULL OR points >= max_points) THEN 2
            WHEN verdict IN ('OK','PARTIAL','WRONG_ANSWER','COMPILATION_ERROR','RUNTIME_ERROR',
                             'TIME_LIMIT_EXCEEDED','MEMORY_LIMIT_EXCEEDED','IDLENESS_LIMIT_EXCEEDED',
                             'SECURITY_VIOLATED','CRASHED','INPUT_PREPARATION_CRASHED','CHALLENGED') THEN 1
            ELSE 0
        END
    ) STORED;
ALTER TABLE app_private.cf_submissions
    ALTER COLUMN verdict DROP DEFAULT, ALTER COLUMN testset DROP DEFAULT;
CREATE INDEX cf_submissions_by_problem ON app_private.cf_submissions
    (connection_id,problem_key,submission_id DESC);

ALTER TABLE app_private.boj_solved_observations RENAME TO boj_observations;
ALTER TABLE app_private.boj_observations
    ADD COLUMN status integer NOT NULL DEFAULT 2 CHECK (status IN (1,2));

CREATE FUNCTION app_private.cf_submission_problem_key(p_url text)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
    SELECT COALESCE(parts[1],parts[3]) || '/' || COALESCE(parts[2],parts[4])
    FROM (SELECT regexp_match(p_url,
        '^https://codeforces[.]com/(?:(?:contest|gym)/([1-9][0-9]*)/problem/([A-Za-z0-9]+)|problemset/problem/([1-9][0-9]*)/([A-Za-z0-9]+))/?$'
    ) AS parts) matched;
$$;
REVOKE ALL ON FUNCTION app_private.cf_submission_problem_key(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.judge_connections()
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'judge', judge, 'handle', handle, 'lastSyncedAt', last_synced_at,
        'error', last_error, 'pending', COALESCE(lease_until > statement_timestamp(),false)
            OR (next_sync_at <= statement_timestamp() AND last_error IS NULL)
            OR (cursor ? 'page' AND last_error IS NULL),
        'count', CASE judge WHEN 'cf' THEN (SELECT count(*) FROM app_private.cf_submissions WHERE connection_id=c.id)
            ELSE (SELECT count(*) FROM app_private.boj_observations WHERE connection_id=c.id) END
    ) ORDER BY judge), '[]'::jsonb)
    FROM app_private.judge_connections c WHERE c.user_id=auth.uid();
$$;

CREATE FUNCTION public.judge_submissions(p_before bigint DEFAULT NULL,p_problem_id uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH selected_problem AS (
        SELECT p.id, app_private.cf_submission_problem_key(p.payload->'link'->>'cf') AS native
        FROM catalog.problems p WHERE p.id=p_problem_id AND p.is_public
    ), unique_cf_key AS (
        SELECT p.native FROM selected_problem p WHERE p.native IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog.problems other WHERE other.is_public AND other.id<>p.id
                AND app_private.cf_submission_problem_key(other.payload->'link'->>'cf')=p.native
        )
    ), submissions AS (
        SELECT s.* FROM app_private.cf_submissions s
        JOIN app_private.judge_connections c ON c.id=s.connection_id
        WHERE c.user_id=auth.uid() AND (p_before IS NULL OR s.submission_id < p_before)
          AND (p_problem_id IS NULL OR s.problem_key=(SELECT native FROM unique_cf_key))
        ORDER BY s.submission_id DESC LIMIT 50
    ), boj AS (
        SELECT b.boj_id,r.part_order,b.status FROM selected_problem p
        JOIN app_private.catalog_boj_problems r ON r.catalog_problem_id=p.id
        JOIN app_private.boj_observations b ON b.boj_id=r.boj_problem_id
        JOIN app_private.judge_connections c ON c.id=b.connection_id AND c.user_id=auth.uid()
    )
    SELECT jsonb_build_object(
        'problemStatus', (SELECT (g.payload->>'status')::int FROM user_data.problem_progress g
            JOIN selected_problem p ON p.id=g.problem_id WHERE g.user_id=auth.uid()),
        'submissions', COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'id',s.submission_id::text, 'contestId',s.contest_id, 'name',s.problem_name,
            'language',s.language, 'submittedAt',s.submitted_at, 'verdict',s.verdict, 'testset',s.testset,
            'points',s.points, 'maxPoints',s.max_points, 'status',s.progress_status
        ) ORDER BY s.submission_id DESC) FROM submissions s),'[]'::jsonb),
        'boj', COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'nativeId',b.boj_id::text, 'partOrder',b.part_order, 'status',b.status
        ) ORDER BY b.part_order NULLS FIRST,b.boj_id) FROM boj b),'[]'::jsonb)
    );
$$;
REVOKE ALL ON FUNCTION public.judge_submissions(bigint,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.judge_submissions(bigint,uuid) TO authenticated;
DROP FUNCTION public.judge_accepted_submissions(bigint);

CREATE OR REPLACE FUNCTION public.finish_judge_sync(
    p_id uuid, p_lease uuid, p_cursor jsonb, p_records jsonb, p_done boolean,
    p_error text DEFAULT NULL, p_retry_after integer DEFAULT 600
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE connection app_private.judge_connections;
BEGIN
    SELECT * INTO connection FROM app_private.judge_connections WHERE id=p_id AND lease=p_lease
        AND lease_until > clock_timestamp() FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    IF p_error IS NOT NULL THEN
        UPDATE app_private.judge_connections SET last_error=left(p_error,300), lease=NULL, lease_until=NULL,
            next_sync_at=clock_timestamp()+make_interval(secs=>GREATEST(60,LEAST(p_retry_after,21600)))
        WHERE id=p_id;
        RETURN true;
    END IF;

    IF jsonb_typeof(p_cursor) IS DISTINCT FROM 'object' OR jsonb_typeof(p_records) IS DISTINCT FROM 'array'
       OR jsonb_array_length(p_records)>500 OR p_done IS NULL THEN
        RAISE EXCEPTION 'Invalid submission batch' USING ERRCODE='22023';
    END IF;

    IF connection.judge='cf' THEN
        INSERT INTO app_private.cf_submissions AS stored
            (connection_id,submission_id,contest_id,problem_key,problem_name,language,submitted_at,
             verdict,testset,points,max_points)
        SELECT p_id,r.id,r.contest,r.problem,r.name,r.language,to_timestamp(r.epoch),
            r.verdict,r.testset,r.points,r.max_points
        FROM jsonb_to_recordset(p_records) AS r(id bigint,contest bigint,problem text,name text,language text,
            epoch bigint,verdict text,testset text,points double precision,max_points double precision)
        ON CONFLICT (connection_id,submission_id) DO UPDATE SET
            contest_id=EXCLUDED.contest_id, problem_key=EXCLUDED.problem_key, problem_name=EXCLUDED.problem_name,
            language=EXCLUDED.language, submitted_at=EXCLUDED.submitted_at, verdict=EXCLUDED.verdict,
            testset=EXCLUDED.testset, points=EXCLUDED.points, max_points=EXCLUDED.max_points
        WHERE (stored.contest_id,stored.problem_key,stored.problem_name,stored.language,stored.submitted_at,
               stored.verdict,stored.testset,stored.points,stored.max_points)
           IS DISTINCT FROM (EXCLUDED.contest_id,EXCLUDED.problem_key,EXCLUDED.problem_name,EXCLUDED.language,
                             EXCLUDED.submitted_at,EXCLUDED.verdict,EXCLUDED.testset,EXCLUDED.points,EXCLUDED.max_points);
    ELSE
        INSERT INTO app_private.boj_observations AS stored (connection_id,boj_id,status)
        SELECT p_id,r.id,r.status FROM jsonb_to_recordset(p_records) AS r(id bigint,status integer)
        ON CONFLICT (connection_id,boj_id) DO UPDATE SET status=EXCLUDED.status
        WHERE stored.status < EXCLUDED.status;
    END IF;

    -- Recheck verified catalog links during a backfill and on each completed sweep.
    IF jsonb_array_length(p_records)>0 OR p_done THEN
        WITH cf_links AS (
            SELECT p.id, app_private.cf_submission_problem_key(p.payload->'link'->>'cf') AS native
            FROM catalog.problems p WHERE p.is_public AND connection.judge='cf'
        ), cf_scores AS (
            SELECT problem_key,max(progress_status) AS status FROM app_private.cf_submissions
            WHERE connection_id=p_id AND problem_key IS NOT NULL AND progress_status > 0
            GROUP BY problem_key
        ), cf_matches AS (
            SELECT min(p.id::text)::uuid AS problem_id,max(s.status) AS status FROM cf_links p
            JOIN cf_scores s ON s.problem_key=p.native
            GROUP BY p.native HAVING count(*)=1
        ), boj_matches AS (
            SELECT b.catalog_problem_id AS problem_id,
                CASE WHEN bool_or(b.part_order IS NULL AND s.status=2)
                    OR (count(*) FILTER (WHERE b.part_order IS NOT NULL)>0
                        AND bool_and(COALESCE(s.status=2,false)) FILTER (WHERE b.part_order IS NOT NULL))
                    THEN 2 ELSE 1 END AS status
            FROM app_private.catalog_boj_problems b
            JOIN catalog.problems p ON p.id=b.catalog_problem_id AND p.is_public
            LEFT JOIN app_private.boj_observations s ON s.connection_id=p_id AND s.boj_id=b.boj_problem_id
            WHERE connection.judge='boj'
            GROUP BY b.catalog_problem_id HAVING count(s.boj_id)>0
        )
        INSERT INTO user_data.problem_progress (user_id,problem_id,payload)
        SELECT connection.user_id,problem_id,jsonb_build_object('status',status)
        FROM (SELECT * FROM cf_matches UNION ALL SELECT * FROM boj_matches) matched
        ORDER BY problem_id
        ON CONFLICT (user_id,problem_id) DO UPDATE SET payload=EXCLUDED.payload
        WHERE (user_data.problem_progress.payload->>'status')::int < (EXCLUDED.payload->>'status')::int;
    END IF;

    UPDATE app_private.judge_connections SET cursor=p_cursor, last_error=NULL, lease=NULL, lease_until=NULL,
        last_synced_at=CASE WHEN p_done THEN clock_timestamp() ELSE last_synced_at END,
        next_sync_at=clock_timestamp()+CASE WHEN NOT p_done THEN interval '5 seconds'
            WHEN judge='cf' THEN interval '1 hour' ELSE interval '6 hours' END
    WHERE id=p_id;
    RETURN true;
END;
$$;

-- Revisit old pages for all verdicts and start the attempted-problem sweep.
UPDATE app_private.judge_connections SET cursor='{}',next_sync_at=statement_timestamp(),
    lease=NULL,lease_until=NULL,last_error=NULL
WHERE judge IN ('cf','boj');

NOTIFY pgrst,'reload schema';
COMMIT;
