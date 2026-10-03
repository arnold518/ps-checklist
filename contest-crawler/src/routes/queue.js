import { json } from '../utils/http.js';
import { HTTP_STATUS, DEFAULTS } from '../config/constants.js';
import { requireAuth } from '../middleware/auth.js';
import { getQueueStub } from '../utils/misc.js';

/**
 * Handle queue status (admin only)
 */
export async function handleQueueStatus(request, env, url, cors) {
  requireAuth(url, request, env);

  const stub = getQueueStub(env);
  const resp = await stub.fetch('https://do/queue/status');

  return json(await resp.json(), resp.status, cors);
}

/**
 * Handle queue list (admin only)
 */
export async function handleQueueList(request, env, url, cors) {
  requireAuth(url, request, env);

  const limit = Math.min(
    parseInt(url.searchParams.get('limit') || String(DEFAULTS.QUEUE_LIST_LIMIT), 10),
    DEFAULTS.MAX_QUEUE_LIST_LIMIT
  );

  const stub = getQueueStub(env);
  const resp = await stub.fetch(`https://do/queue/list?limit=${limit}`);

  return json(await resp.json(), resp.status, cors);
}
