"""Optional direct connection for large, privileged catalog maintenance RPCs."""

import json
import uuid

from scripts.deploy_database import psql
from storage.app import StorageApp, StorageError


class MaintenanceApp(StorageApp):
    def __init__(self, config, *, direct_db=False):
        super().__init__(config, request_timeout=60)
        self.direct_db = direct_db
        self._catalog = None

    def rpc(self, schema, name, body, token=None, privileged=False):
        arguments = {'admin_catalog': (), 'admin_publish_archived': (
            'p_contest', 'p_problems', 'p_versions', 'p_refresh', 'p_archives')}
        if not (self.direct_db and privileged and schema == 'catalog' and name in arguments):
            return super().rpc(schema, name, body, token, privileged)
        if set(body) != set(arguments[name]):
            raise StorageError('Invalid maintenance RPC arguments.')
        if name == 'admin_catalog':
            try:
                self._catalog = super().rpc(schema, name, body, token, privileged)
                return self._catalog
            except StorageError:
                pass
        values = []
        for key in arguments[name]:
            encoded = json.dumps(body[key], ensure_ascii=False)
            tag = '$maintenance_' + uuid.uuid4().hex + '$'
            while tag in encoded:
                tag = '$maintenance_' + uuid.uuid4().hex + '$'
            values.append(tag + encoded + tag + '::jsonb')
        query = f"""SET statement_timeout='120s';
            WITH snapshot AS MATERIALIZED (
                SELECT catalog.{name}({','.join(values)}) AS data
            ) """
        if name == 'admin_catalog':
            # Keep a full response in ordered, bounded rows without altering
            # its JSON text or repeatedly serializing the whole catalog.
            query += """, serialized AS MATERIALIZED (SELECT data::text AS data FROM snapshot)
                SELECT substr(data,position,65536) FROM serialized
                CROSS JOIN LATERAL generate_series(1,length(data),65536) position
                ORDER BY position;"""
        else:
            if self._catalog is None:
                raise StorageError('Read the maintenance catalog before publishing.')
            cid = str(uuid.UUID(body['p_contest']['id']))
            wanted = {str(uuid.UUID(p['id'])) for p in body['p_problems']}
            old = next((c for c in self._catalog['contests'] if c['id'] == cid), None)
            affected = wanted | {p['problemId'] for p in (old or {}).get('problems') or []}
            ids = ','.join("'" + str(uuid.UUID(pid)) + "'" for pid in sorted(affected)) or 'NULL'
            query = f"""BEGIN; SET LOCAL statement_timeout='120s';
                SET LOCAL ps_checklist.defer_admin_catalog='on';
                SELECT catalog.{name}({','.join(values)});
                SELECT jsonb_build_object(
                'contests',jsonb_build_array(catalog.contest_json('{cid}'::uuid)),
                'problems',(SELECT jsonb_agg(catalog.problem_json(id)) FROM catalog.problems WHERE id::text IN ({ids})),
                'versions',jsonb_build_object(
                    'contests',(SELECT jsonb_object_agg(id,updated_at::text) FROM catalog.contests WHERE id='{cid}'),
                    'problems',(SELECT jsonb_object_agg(id,updated_at::text) FROM catalog.problems WHERE id::text IN ({ids}))),
                'refresh',jsonb_build_object(
                    'contests',(SELECT jsonb_object_agg(id,refresh_policy) FROM catalog.contests WHERE id='{cid}'),
                    'problems',(SELECT jsonb_object_agg(id,refresh_policy) FROM catalog.problems WHERE id::text IN ({ids}))),
                'usages',(SELECT jsonb_object_agg(p.id,(SELECT COALESCE(jsonb_agg(item ORDER BY item),'[]')
                    FROM (SELECT DISTINCT jsonb_build_object('id',c.id,'title',c.payload->>'title') AS item
                        FROM catalog.contest_problems cp JOIN catalog.contests c ON c.id=cp.contest_id
                        WHERE cp.problem_id=p.id) uses)) FROM catalog.problems p WHERE p.id::text IN ({ids})));
                COMMIT;"""
        try:
            output = psql(self.config, query)
            rows = output.split('\n')
            if name == 'admin_catalog':
                result = json.loads(''.join(rows[1:] if rows[0] == 'SET' else rows))
            else:
                result = json.loads(next(row for row in reversed(rows) if row.startswith('{')))
            if name == 'admin_catalog':
                self._catalog = result
            else:
                if (not result['contests'] or not isinstance(result['contests'][0], dict)
                        or result['contests'][0]['id'] != cid):
                    raise ValueError('The published contest was not returned.')
                for kind in ('contests', 'problems'):
                    updated = {record['id']: record for record in self._catalog[kind]}
                    updated.update({record['id']: record for record in result[kind] or []})
                    self._catalog[kind] = list(updated.values())
                    for field in ('versions', 'refresh'):
                        self._catalog[field][kind].update(result[field][kind] or {})
                self._catalog['usages'].update(result['usages'] or {})
            return self._catalog
        except (ValueError, KeyError):
            raise StorageError('The database maintenance RPC failed; check the private database log.',
                503, 'STORAGE_UNAVAILABLE') from None
