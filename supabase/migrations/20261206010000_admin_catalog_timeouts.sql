BEGIN;

-- PostgREST otherwise applies the authenticator's 8s statement budget to the
-- full admin catalog, including publication's response. Bulk maintenance calls
-- include private records, versions and usages as well as the public catalog.
ALTER FUNCTION catalog.admin_catalog() SET statement_timeout TO '20s';
ALTER FUNCTION catalog.admin_publish_archived(jsonb,jsonb,jsonb,jsonb,jsonb)
    SET statement_timeout TO '40s';

NOTIFY pgrst,'reload schema';
COMMIT;
