BEGIN;

CREATE TABLE app_private.judge_connections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    judge text NOT NULL CHECK (judge IN ('cf', 'boj')),
    handle text NOT NULL,
    cursor jsonb NOT NULL DEFAULT '{}',
    next_sync_at timestamptz NOT NULL DEFAULT now(),
    last_synced_at timestamptz,
    last_error text,
    lease uuid,
    lease_until timestamptz,
    UNIQUE (user_id, judge)
);
CREATE INDEX judge_connections_due ON app_private.judge_connections (next_sync_at);

CREATE TABLE app_private.cf_acceptances (
    connection_id uuid NOT NULL REFERENCES app_private.judge_connections ON DELETE CASCADE,
    submission_id bigint NOT NULL CHECK (submission_id > 0),
    contest_id bigint CHECK (contest_id > 0),
    problem_key text,
    problem_name text NOT NULL,
    language text NOT NULL,
    submitted_at timestamptz NOT NULL,
    PRIMARY KEY (connection_id, submission_id)
);

CREATE TABLE app_private.boj_solved_observations (
    connection_id uuid NOT NULL REFERENCES app_private.judge_connections ON DELETE CASCADE,
    boj_id bigint NOT NULL CHECK (boj_id > 0),
    PRIMARY KEY (connection_id, boj_id)
);

CREATE FUNCTION public.judge_connections()
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'judge', judge, 'handle', handle, 'lastSyncedAt', last_synced_at,
        'error', last_error, 'pending', COALESCE(lease_until > statement_timestamp(),false)
            OR (next_sync_at <= statement_timestamp() AND last_error IS NULL)
            OR (cursor ? 'page' AND last_error IS NULL),
        'count', CASE judge WHEN 'cf' THEN (SELECT count(*) FROM app_private.cf_acceptances WHERE connection_id=c.id)
            ELSE (SELECT count(*) FROM app_private.boj_solved_observations WHERE connection_id=c.id) END
    ) ORDER BY judge), '[]'::jsonb)
    FROM app_private.judge_connections c WHERE c.user_id=auth.uid();
$$;

CREATE FUNCTION public.set_judge_connection(p_judge text, p_handle text, p_run boolean DEFAULT false)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE owner uuid := auth.uid();
BEGIN
    IF owner IS NULL THEN RAISE EXCEPTION 'Sign in to sync submissions' USING ERRCODE='42501'; END IF;
    IF p_judge IS NULL OR p_judge NOT IN ('cf','boj') OR p_run IS NULL
       OR (p_handle IS NOT NULL AND (p_run OR
           (CASE WHEN p_judge='cf' THEN p_handle !~ '^[a-zA-Z0-9_.-]{1,40}$'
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

CREATE FUNCTION public.judge_accepted_submissions(p_before bigint DEFAULT NULL)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'id', s.submission_id::text, 'contestId', s.contest_id,
        'name', s.problem_name, 'language', s.language, 'submittedAt', s.submitted_at
    ) ORDER BY s.submission_id DESC), '[]'::jsonb)
    FROM (
        SELECT a.* FROM app_private.cf_acceptances a
        JOIN app_private.judge_connections c ON c.id=a.connection_id
        WHERE c.user_id=auth.uid() AND (p_before IS NULL OR a.submission_id < p_before)
        ORDER BY a.submission_id DESC LIMIT 50
    ) s;
$$;

CREATE FUNCTION public.claim_judge_sync()
RETURNS jsonb LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $$
    WITH due AS (
        SELECT id FROM app_private.judge_connections
        WHERE next_sync_at <= statement_timestamp()
            AND (lease_until IS NULL OR lease_until <= statement_timestamp())
        ORDER BY next_sync_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    UPDATE app_private.judge_connections c
    SET lease=gen_random_uuid(), lease_until=statement_timestamp()+interval '2 minutes'
    FROM due WHERE c.id=due.id
    RETURNING jsonb_build_object('id',c.id,'lease',c.lease,'judge',c.judge,'handle',c.handle,'cursor',c.cursor);
$$;

CREATE FUNCTION public.finish_judge_sync(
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
        INSERT INTO app_private.cf_acceptances
            (connection_id,submission_id,contest_id,problem_key,problem_name,language,submitted_at)
        SELECT p_id,r.id,r.contest,r.problem,r.name,r.language,to_timestamp(r.epoch)
        FROM jsonb_to_recordset(p_records) AS r(id bigint,contest bigint,problem text,name text,language text,epoch bigint)
        ON CONFLICT DO NOTHING;
    ELSE
        INSERT INTO app_private.boj_solved_observations (connection_id,boj_id)
        SELECT p_id, value::bigint FROM jsonb_array_elements_text(p_records)
        ON CONFLICT DO NOTHING;
    END IF;

    -- New evidence updates progress during a backfill. Finishing a sweep
    -- also matches older accepted records against newly added catalog links.
    IF jsonb_array_length(p_records)>0 OR p_done THEN
        WITH cf_links AS (
            SELECT p.id, substring(p.payload->'link'->>'cf' from
                '^https://codeforces[.]com/(?:contest/|gym/|problemset/problem/)([0-9]+)(?:/problem)?/[A-Za-z0-9]+/?$')
                || '/' || substring(p.payload->'link'->>'cf' from '/([A-Za-z0-9]+)/?$') AS native
            FROM catalog.problems p WHERE p.is_public AND connection.judge='cf'
        ), cf_matches AS (
            SELECT min(p.id::text)::uuid AS problem_id FROM cf_links p
            JOIN (SELECT DISTINCT problem_key FROM app_private.cf_acceptances WHERE connection_id=p_id) s
                 ON s.problem_key=p.native
            GROUP BY p.native HAVING count(*)=1
        ), boj_matches AS (
            SELECT b.catalog_problem_id AS problem_id FROM app_private.catalog_boj_problems b
            JOIN catalog.problems p ON p.id=b.catalog_problem_id AND p.is_public
            LEFT JOIN app_private.boj_solved_observations s ON s.connection_id=p_id AND s.boj_id=b.boj_problem_id
            WHERE connection.judge='boj'
            GROUP BY b.catalog_problem_id
            HAVING bool_or(b.part_order IS NULL AND s.boj_id IS NOT NULL)
                OR (count(*) FILTER (WHERE b.part_order IS NOT NULL) > 0
                    AND bool_and(s.boj_id IS NOT NULL) FILTER (WHERE b.part_order IS NOT NULL))
        )
        INSERT INTO user_data.problem_progress (user_id,problem_id,payload)
        SELECT connection.user_id,problem_id,'{"status":2}'::jsonb
        FROM (SELECT problem_id FROM cf_matches UNION SELECT problem_id FROM boj_matches) matched
        ORDER BY problem_id
        ON CONFLICT (user_id,problem_id) DO UPDATE SET payload=EXCLUDED.payload
        WHERE (user_data.problem_progress.payload->>'status')::int < 2;
    END IF;

    UPDATE app_private.judge_connections SET cursor=p_cursor, last_error=NULL, lease=NULL, lease_until=NULL,
        last_synced_at=CASE WHEN p_done THEN clock_timestamp() ELSE last_synced_at END,
        next_sync_at=clock_timestamp()+CASE WHEN NOT p_done THEN interval '5 seconds'
            WHEN judge='cf' THEN interval '1 hour' ELSE interval '6 hours' END
    WHERE id=p_id;
    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION public.judge_connections(),public.set_judge_connection(text,text,boolean),
    public.judge_accepted_submissions(bigint),public.claim_judge_sync(),
    public.finish_judge_sync(uuid,uuid,jsonb,jsonb,boolean,text,integer) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.judge_connections(),public.set_judge_connection(text,text,boolean),
    public.judge_accepted_submissions(bigint) TO authenticated;
GRANT EXECUTE ON FUNCTION public.claim_judge_sync(),
    public.finish_judge_sync(uuid,uuid,jsonb,jsonb,boolean,text,integer) TO service_role;
NOTIFY pgrst,'reload schema';
COMMIT;
