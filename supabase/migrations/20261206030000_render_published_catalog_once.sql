-- Preserve the normal editor response while avoiding two discarded full-catalog
-- reads inside the nested publication functions. Maintenance can defer all three.
BEGIN;

CREATE OR REPLACE FUNCTION catalog.admin_publish_archived(p_contest jsonb,p_problems jsonb,p_versions jsonb,
    p_refresh jsonb,p_archives jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog SET statement_timeout='40s' AS $$
DECLARE item jsonb; material jsonb; archive_id uuid; previous_render_mode text;
BEGIN
    IF jsonb_typeof(p_archives) IS DISTINCT FROM 'array' OR jsonb_array_length(p_archives)>200 THEN
        RAISE EXCEPTION 'Invalid selected archive manifest' USING ERRCODE='22023';
    END IF;
    FOR item IN SELECT value FROM jsonb_array_elements(p_archives) LOOP
        IF NOT app_private.has_json_fields(item,ARRAY['id','sourceUrl','finalUrl','key','sha256','contentType','size','backend'])
            OR NOT app_private.https_json_url(item->'sourceUrl')
            OR NOT app_private.https_json_url(item->'finalUrl')
            OR item->>'key' !~ '^[a-f0-9]{64}$' OR item->>'sha256' IS DISTINCT FROM item->>'key'
            OR item->>'backend' NOT IN ('local','r2')
            OR jsonb_typeof(item->'size') IS DISTINCT FROM 'number'
            OR (item->>'size')::bigint NOT BETWEEN 1 AND 67108864
            OR NOT app_private.nonempty_json_string(item->'contentType') THEN
            RAISE EXCEPTION 'Invalid selected archive object' USING ERRCODE='22023';
        END IF;
        archive_id:=(item->>'id')::uuid;
        IF NOT EXISTS (
            SELECT 1 FROM jsonb_array_elements(COALESCE(NULLIF(p_contest->'materials','null'::jsonb),'[]'::jsonb)) m
                WHERE m->>'url'=item->>'sourceUrl' AND m->>'archiveId'=item->>'id'
            UNION ALL SELECT 1 FROM jsonb_array_elements(COALESCE(p_contest->'groups','[]'::jsonb)) g,
                LATERAL jsonb_array_elements(g->'materials') m
                WHERE m->>'url'=item->>'sourceUrl' AND m->>'archiveId'=item->>'id'
            UNION ALL SELECT 1 FROM jsonb_array_elements(COALESCE(p_contest->'problemMaterials','[]'::jsonb)) m
                WHERE m->>'url'=item->>'sourceUrl' AND m->>'archiveId'=item->>'id'
        ) THEN
            RAISE EXCEPTION 'Archive object is not linked to a selected material' USING ERRCODE='22023';
        END IF;
        INSERT INTO archive.objects(id,owner_id,is_public,payload)
            VALUES(archive_id,NULL,true,item-'id'-'finalUrl');
    END LOOP;
    FOR material IN
        SELECT value FROM jsonb_array_elements(COALESCE(NULLIF(p_contest->'materials','null'::jsonb),'[]'::jsonb))
        UNION ALL SELECT m.value FROM jsonb_array_elements(COALESCE(p_contest->'groups','[]'::jsonb)) g,
            LATERAL jsonb_array_elements(g->'materials') m
        UNION ALL SELECT value FROM jsonb_array_elements(COALESCE(p_contest->'problemMaterials','[]'::jsonb))
    LOOP
        IF material ? 'archiveId' AND NOT EXISTS (
            SELECT 1 FROM archive.objects o WHERE o.id=(material->>'archiveId')::uuid
                AND o.is_public AND o.payload->>'sourceUrl'=material->>'url') THEN
            RAISE EXCEPTION 'Archive reference does not match the selected material' USING ERRCODE='22023';
        END IF;
    END LOOP;
    previous_render_mode:=current_setting('ps_checklist.defer_admin_catalog',true);
    PERFORM set_config('ps_checklist.defer_admin_catalog','on',true);
    PERFORM catalog.admin_publish_with_refresh(p_contest,p_problems,p_versions,p_refresh);
    PERFORM set_config('ps_checklist.defer_admin_catalog',COALESCE(previous_render_mode,''),true);
    RETURN catalog.admin_catalog();
END;
$$;

NOTIFY pgrst,'reload schema';
COMMIT;
