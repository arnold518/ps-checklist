import { corsHeaders, json } from './utils/http.js';
import { HTTP_STATUS, ROUTES } from './config/constants.js';

// Route handlers
import { handleHealth } from './routes/health.js';
import { handleGetObject } from './routes/storage.js';
import { handleJobStatus } from './routes/job.js';
import { handleQueueStatus, handleQueueList } from './routes/queue.js';
import { handleEnqueueCf, handleEnqueueIcpc, handleEnqueueLoadCf, handleEnqueueQoj, handleEnqueueBoj, handleEnqueueSave } from './routes/enqueue.js';

// Export Durable Object class for wrangler binding
export { JobQueueDO } from './durable/job-queue.js';

/**
 * Main Worker entry point
 */
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = corsHeaders();

    // Handle CORS preflight
    if (request.method === 'OPTIONS') {
      return new Response(null, {
        status: HTTP_STATUS.NO_CONTENT,
        headers: cors,
      });
    }

    try {
      // Route to appropriate handler
      const handler = getRouteHandler(url.pathname);

      if (handler) {
        return await handler(request, env, url, cors);
      }

      // No matching route
      return json(
        { ok: false, error: 'NotFound' },
        HTTP_STATUS.NOT_FOUND,
        cors
      );
    } catch (e) {
      // Centralized error handling
      const status = e?.status || HTTP_STATUS.INTERNAL_SERVER_ERROR;
      return json(
        {
          ok: false,
          error: e?.message || String(e),
          stack: e?.stack,
        },
        status,
        cors
      );
    }
  },
};

/**
 * Map routes to handlers
 */
function getRouteHandler(pathname) {
  // Health check
  if (pathname === ROUTES.ROOT || pathname === ROUTES.HEALTH) {
    return handleHealth;
  }

  // R2 object retrieval
  if (pathname.startsWith(ROUTES.OBJ)) {
    return handleGetObject;
  }

  // Job status
  if (pathname === ROUTES.JOB) {
    return handleJobStatus;
  }

  // Queue management (admin)
  if (pathname === ROUTES.QUEUE_STATUS) {
    return handleQueueStatus;
  }

  if (pathname === ROUTES.QUEUE_LIST) {
    return handleQueueList;
  }

  // Job enqueueing (admin)
  if (pathname === ROUTES.ENQUEUE_CF) {
    return handleEnqueueCf;
  }

  if (pathname === ROUTES.ENQUEUE_QOJ) {
    return handleEnqueueQoj;
  }

  if (pathname === ROUTES.ENQUEUE_BOJ) {
    return handleEnqueueBoj;
  }

  if (pathname === ROUTES.ENQUEUE_LOAD_ICPC) {
    return handleEnqueueIcpc;
  }

  if (pathname === ROUTES.ENQUEUE_LOAD_CF) {
    return handleEnqueueLoadCf;
  }

  if (pathname === ROUTES.ENQUEUE_SAVE) {
    return handleEnqueueSave;
  }

  // No matching route
  return null;
}
