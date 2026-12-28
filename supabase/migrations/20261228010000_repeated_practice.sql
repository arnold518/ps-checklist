-- One practice record per contest and date, so a contest can be repeated.
BEGIN;

ALTER TABLE user_data.practice_sessions DROP CONSTRAINT one_practice_per_contest;
CREATE UNIQUE INDEX one_practice_per_contest_date
    ON user_data.practice_sessions(user_id,contest_id,(payload->>'date'));

CREATE OR REPLACE FUNCTION public.import_judge_participation(
    p_account_id uuid,p_lease uuid,p_url text,p_native jsonb DEFAULT NULL,p_retry boolean DEFAULT false,
    p_verified_start timestamptz DEFAULT NULL
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE participation app_private.judge_contest_imports; contest uuid;
BEGIN
    IF NOT app_private.lock_judge_job(p_account_id,'contests',p_lease) THEN RETURN false; END IF;
    SELECT * INTO participation FROM app_private.judge_contest_imports
    WHERE account_id=p_account_id AND contest_url=p_url AND imported_at IS NULL FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    IF p_retry THEN
        UPDATE app_private.judge_contest_imports SET retry_at=clock_timestamp()
            +CASE WHEN participation.needs_confirmation THEN interval '1 day' ELSE interval '1 hour' END
        WHERE user_id=participation.user_id AND judge=participation.judge AND contest_url=p_url;
        RETURN false;
    END IF;
    IF (participation.needs_confirmation OR participation.started_at IS NULL)
        AND NOT COALESCE(isfinite(p_verified_start),false) THEN RETURN false; END IF;
    SELECT c.id INTO contest FROM catalog.contests c
    WHERE c.is_public AND c.payload->'link'->>participation.judge=p_url AND c.problem_count>0;
    IF contest IS NULL THEN
        IF p_native->>'url' IS DISTINCT FROM p_url
            OR p_native->>'source' IS DISTINCT FROM participation.judge
        THEN RAISE EXCEPTION 'Invalid participation contest' USING ERRCODE='22023'; END IF;
        contest := (catalog.import_round(participation.judge,p_native,participation.user_id)->'contest'->>'id')::uuid;
    ELSE
        INSERT INTO user_data.saved_contests AS saved(user_id,contest_id,payload)
        VALUES(participation.user_id,contest,jsonb_build_object('platforms',jsonb_build_array(participation.judge)))
        ON CONFLICT (user_id,contest_id) DO UPDATE SET payload=jsonb_build_object(
            'platforms',(saved.payload->'platforms')||jsonb_build_array(participation.judge))
        WHERE NOT (saved.payload->'platforms' ? participation.judge);
    END IF;
    -- A contest that already has a record on any date keeps it.
    INSERT INTO user_data.practice_sessions(user_id,contest_id,payload)
    SELECT participation.user_id,contest,jsonb_build_object('date',
        to_char(COALESCE(p_verified_start,participation.started_at) AT TIME ZONE 'UTC','YYYY-MM-DD'))
    WHERE NOT EXISTS(SELECT 1 FROM user_data.practice_sessions s
        WHERE s.user_id=participation.user_id AND s.contest_id=contest)
    ON CONFLICT DO NOTHING;
    UPDATE app_private.judge_contest_imports SET imported_at=clock_timestamp()
    WHERE user_id=participation.user_id AND judge=participation.judge AND contest_url=p_url;
    RETURN true;
END;
$$;

NOTIFY pgrst,'reload schema';
COMMIT;
