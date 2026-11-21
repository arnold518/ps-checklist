BEGIN;

ALTER TABLE app_private.judge_connections DROP CONSTRAINT judge_connections_judge_check;
ALTER TABLE app_private.judge_connections ADD CHECK (judge IN ('cf','boj','atcoder'));

CREATE TABLE app_private.atcoder_submissions (
    connection_id uuid NOT NULL REFERENCES app_private.judge_connections ON DELETE CASCADE,
    submission_id bigint NOT NULL CHECK (submission_id > 0),
    contest_id text NOT NULL CHECK (contest_id ~ '^[a-zA-Z0-9_-]{1,100}$'),
    task_id text NOT NULL CHECK (task_id ~ '^[a-zA-Z0-9_-]{1,100}$'),
    language text NOT NULL CHECK (char_length(language) BETWEEN 1 AND 128),
    submitted_at timestamptz NOT NULL,
    verdict text NOT NULL CHECK (verdict ~ '^[a-zA-Z0-9_? -]{1,32}$'),
    points double precision NOT NULL CHECK (points BETWEEN -1e12 AND 1e12),
    progress_status integer GENERATED ALWAYS AS (
        CASE
            WHEN verdict='AC' THEN 2
            WHEN verdict IN ('WA','TLE','MLE','RE','CE','OLE','PE','PARTIAL','PAC') THEN 1
            ELSE 0
        END
    ) STORED,
    PRIMARY KEY (connection_id,submission_id)
);
CREATE INDEX atcoder_submissions_by_task ON app_private.atcoder_submissions
    (connection_id,contest_id,task_id,submission_id DESC);
ALTER TABLE app_private.atcoder_submissions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON app_private.atcoder_submissions FROM PUBLIC,anon,authenticated;

CREATE FUNCTION app_private.atcoder_task_url(p_contest text,p_task text)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
    SELECT 'https://atcoder.jp/contests/' || p_contest || '/tasks/' || p_task;
$$;

CREATE FUNCTION app_private.saved_judge_problem(p_owner uuid,p_problem uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM catalog.contest_problems cp
        WHERE cp.problem_id=p_problem AND (
            EXISTS (SELECT 1 FROM user_data.saved_contests s WHERE s.user_id=p_owner AND s.contest_id=cp.contest_id)
            OR EXISTS (SELECT 1 FROM user_data.practice_sessions s WHERE s.user_id=p_owner AND s.contest_id=cp.contest_id)
        )
    );
$$;
REVOKE ALL ON FUNCTION app_private.atcoder_task_url(text,text),
    app_private.saved_judge_problem(uuid,uuid) FROM PUBLIC,anon,authenticated;

CREATE FUNCTION public.atcoder_submissions(p_before bigint DEFAULT NULL,p_problem_id uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH problem AS (
        SELECT p.id,p.payload->'link'->>'atcoder' AS url
        FROM catalog.problems p WHERE p.id=p_problem_id
          AND (p.is_public OR app_private.saved_judge_problem(auth.uid(),p.id))
    ), submissions AS (
        SELECT s.* FROM app_private.atcoder_submissions s
        JOIN app_private.judge_connections c ON c.id=s.connection_id AND c.judge='atcoder'
        WHERE c.user_id=auth.uid() AND (p_before IS NULL OR s.submission_id<p_before)
          AND (p_problem_id IS NULL OR EXISTS (
              SELECT 1 FROM problem p WHERE p.url=app_private.atcoder_task_url(s.contest_id,s.task_id)
          ))
        ORDER BY s.submission_id DESC LIMIT 50
    )
    SELECT jsonb_build_object(
        'problemStatus', (SELECT (g.payload->>'status')::int FROM user_data.problem_progress g
            JOIN problem p ON p.id=g.problem_id WHERE g.user_id=auth.uid()),
        'submissions', COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'id',s.submission_id::text,'contestId',s.contest_id,'name',s.task_id,
            'language',s.language,'submittedAt',s.submitted_at,'verdict',s.verdict,
            'points',s.points,'status',s.progress_status
        ) ORDER BY s.submission_id DESC) FROM submissions s),'[]'::jsonb),
        'boj','[]'::jsonb
    );
$$;
REVOKE ALL ON FUNCTION public.atcoder_submissions(bigint,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.atcoder_submissions(bigint,uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.judge_connections()
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'judge', judge, 'handle', handle, 'lastSyncedAt', last_synced_at,
        'error', last_error, 'pending', COALESCE(lease_until > statement_timestamp(),false)
            OR (next_sync_at <= statement_timestamp() AND last_error IS NULL)
            OR (cursor ? 'page' AND last_error IS NULL),
        'count', CASE judge WHEN 'cf' THEN (SELECT count(*) FROM app_private.cf_submissions WHERE connection_id=c.id)
            WHEN 'atcoder' THEN (SELECT count(*) FROM app_private.atcoder_submissions WHERE connection_id=c.id)
            ELSE (SELECT count(*) FROM app_private.boj_observations WHERE connection_id=c.id) END
    ) ORDER BY judge), '[]'::jsonb)
    FROM app_private.judge_connections c WHERE c.user_id=auth.uid();
$$;

CREATE OR REPLACE FUNCTION public.set_judge_connection(p_judge text, p_handle text, p_run boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE owner uuid := auth.uid();
BEGIN
    IF owner IS NULL THEN RAISE EXCEPTION 'Sign in to sync submissions' USING ERRCODE='42501'; END IF;
    IF p_judge IS NULL OR p_judge NOT IN ('cf','boj','atcoder') OR p_run IS NULL
       OR (p_handle IS NOT NULL AND (p_run OR
           (CASE WHEN p_judge='cf' THEN p_handle !~ '^[a-zA-Z0-9_.-]{1,40}$'
                 WHEN p_judge='atcoder' THEN p_handle !~ '^[a-zA-Z0-9_]{1,40}$'
                 ELSE p_handle !~ '^[a-zA-Z0-9_-]{1,40}$' END))) THEN
        RAISE EXCEPTION 'Invalid judge connection or handle' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(owner::text || ':' || p_judge, 0));
    IF p_run THEN
        UPDATE app_private.judge_connections
        SET next_sync_at=LEAST(next_sync_at, statement_timestamp())
        WHERE user_id=owner AND judge=p_judge
          AND (lease_until IS NULL OR lease_until < statement_timestamp());
    ELSE
        DELETE FROM app_private.judge_connections WHERE user_id=owner AND judge=p_judge
            AND (p_handle IS NULL OR lower(handle) <> lower(p_handle));
        IF p_handle IS NOT NULL THEN
            INSERT INTO app_private.judge_connections (user_id,judge,handle)
            VALUES (owner,p_judge,p_handle) ON CONFLICT (user_id,judge) DO NOTHING;
        END IF;
    END IF;
    RETURN public.judge_connections();
END;
$$;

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
    ELSIF connection.judge='boj' THEN
        INSERT INTO app_private.boj_observations AS stored (connection_id,boj_id,status)
        SELECT p_id,r.id,r.status FROM jsonb_to_recordset(p_records) AS r(id bigint,status integer)
        ON CONFLICT (connection_id,boj_id) DO UPDATE SET status=EXCLUDED.status
        WHERE stored.status < EXCLUDED.status;
    ELSE
        INSERT INTO app_private.atcoder_submissions AS stored
            (connection_id,submission_id,contest_id,task_id,language,submitted_at,verdict,points)
        SELECT p_id,r.id,r.contest,r.problem,r.language,to_timestamp(r.epoch),r.verdict,r.points
        FROM jsonb_to_recordset(p_records) AS r(id bigint,contest text,problem text,language text,
            epoch bigint,verdict text,points double precision)
        ON CONFLICT (connection_id,submission_id) DO UPDATE SET
            contest_id=EXCLUDED.contest_id, task_id=EXCLUDED.task_id, language=EXCLUDED.language,
            submitted_at=EXCLUDED.submitted_at, verdict=EXCLUDED.verdict, points=EXCLUDED.points
        WHERE (stored.contest_id,stored.task_id,stored.language,stored.submitted_at,stored.verdict,stored.points)
            IS DISTINCT FROM (EXCLUDED.contest_id,EXCLUDED.task_id,EXCLUDED.language,EXCLUDED.submitted_at,
                              EXCLUDED.verdict,EXCLUDED.points);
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
        ), atcoder_matches AS (
            SELECT p.id AS problem_id,max(s.progress_status) AS status
            FROM app_private.atcoder_submissions s
            JOIN catalog.problems p ON p.payload->'link'->>'atcoder'=app_private.atcoder_task_url(s.contest_id,s.task_id)
            WHERE connection.judge='atcoder' AND s.connection_id=p_id AND s.progress_status>0
                AND (p.is_public OR app_private.saved_judge_problem(connection.user_id,p.id))
            GROUP BY p.id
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
        FROM (SELECT * FROM cf_matches UNION ALL SELECT * FROM atcoder_matches UNION ALL SELECT * FROM boj_matches) matched
        ORDER BY problem_id
        ON CONFLICT (user_id,problem_id) DO UPDATE SET payload=EXCLUDED.payload
        WHERE (user_data.problem_progress.payload->>'status')::int < (EXCLUDED.payload->>'status')::int;
    END IF;

    UPDATE app_private.judge_connections SET cursor=p_cursor, last_error=NULL, lease=NULL, lease_until=NULL,
        last_synced_at=CASE WHEN p_done THEN clock_timestamp() ELSE last_synced_at END,
        next_sync_at=clock_timestamp()+CASE WHEN NOT p_done THEN interval '5 seconds'
            WHEN judge IN ('cf','atcoder') THEN interval '1 hour' ELSE interval '6 hours' END
    WHERE id=p_id;
    RETURN true;
END;
$$;

NOTIFY pgrst,'reload schema';
COMMIT;
