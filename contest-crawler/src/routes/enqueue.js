import { json, readJson } from '../utils/http.js';
import { HTTP_STATUS, JOB_TYPES } from '../config/constants.js';
import { requireAuth } from '../middleware/auth.js';
import { getQueueStub } from '../utils/misc.js';

/**
 * Helper to get QOJ credentials from environment secrets
 */
function getQojCredentials(env) {
  if (env.QOJ_USERNAME && env.QOJ_PASSWORD) {
    return {
      username: env.QOJ_USERNAME,
      password: env.QOJ_PASSWORD,
    };
  }
  return null;
}

/**
 * Handle CF-only job enqueueing (admin only)
 */
export async function handleEnqueueCf(request, env, url, cors) {
  requireAuth(url, request, env);

  if (request.method !== 'POST') {
    return json({ ok: false, error: 'Use POST' }, HTTP_STATUS.METHOD_NOT_ALLOWED, cors);
  }

  const body = await readJson(request);
  const cfUrl = body?.url;
  const outputKey = body?.outputKey;

  if (!cfUrl) {
    return json({ ok: false, error: 'Missing body.url' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  if (!outputKey) {
    return json({ ok: false, error: 'Missing body.outputKey' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const jobId = crypto.randomUUID();
  const stub = getQueueStub(env);

  const resp = await stub.fetch('https://do/enqueue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jobId,
      type: JOB_TYPES.CF,
      payload: { url: cfUrl, outputKey },
    }),
  });

  const data = await resp.json();

  if (data?.ok && data?.jobId) {
    data.statusUrl = `${url.origin}/job?id=${encodeURIComponent(data.jobId)}`;
  }

  return json(data, resp.status, cors);
}

/**
 * Handle QOJ-only job enqueueing (admin only)
 */
export async function handleEnqueueQoj(request, env, url, cors) {
  requireAuth(url, request, env);

  if (request.method !== 'POST') {
    return json({ ok: false, error: 'Use POST' }, HTTP_STATUS.METHOD_NOT_ALLOWED, cors);
  }

  const body = await readJson(request);
  const qojUrl = body?.url;
  const outputKey = body?.outputKey;

  if (!qojUrl) {
    return json({ ok: false, error: 'Missing body.url' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  if (!outputKey) {
    return json({ ok: false, error: 'Missing body.outputKey' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  // Get QOJ credentials from environment secrets
  const credentials = getQojCredentials(env);

  if (!credentials) {
    return json(
      {
        ok: false,
        error: 'Missing QOJ credentials',
        message: 'Set QOJ_USERNAME and QOJ_PASSWORD secrets using: wrangler secret put QOJ_USERNAME',
      },
      HTTP_STATUS.BAD_REQUEST,
      cors
    );
  }

  const jobId = crypto.randomUUID();
  const stub = getQueueStub(env);

  const resp = await stub.fetch('https://do/enqueue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jobId,
      type: JOB_TYPES.QOJ,
      payload: { url: qojUrl, outputKey, credentials },
    }),
  });

  const data = await resp.json();

  if (data?.ok && data?.jobId) {
    data.statusUrl = `${url.origin}/job?id=${encodeURIComponent(data.jobId)}`;
  }

  return json(data, resp.status, cors);
}

/**
 * Handle BOJ-only job enqueueing (admin only)
 */
export async function handleEnqueueBoj(request, env, url, cors) {
  requireAuth(url, request, env);

  if (request.method !== 'POST') {
    return json({ ok: false, error: 'Use POST' }, HTTP_STATUS.METHOD_NOT_ALLOWED, cors);
  }

  const body = await readJson(request);
  const bojUrl = body?.url;
  const outputKey = body?.outputKey;

  if (!bojUrl) {
    return json({ ok: false, error: 'Missing body.url' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  if (!outputKey) {
    return json({ ok: false, error: 'Missing body.outputKey' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const jobId = crypto.randomUUID();
  const stub = getQueueStub(env);

  const resp = await stub.fetch('https://do/enqueue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jobId,
      type: JOB_TYPES.BOJ,
      payload: { url: bojUrl, outputKey },
    }),
  });

  const data = await resp.json();

  if (data?.ok && data?.jobId) {
    data.statusUrl = `${url.origin}/job?id=${encodeURIComponent(data.jobId)}`;
  }

  return json(data, resp.status, cors);
}

/**
 * Handle ICPC contest job enqueueing (admin only)
 */
export async function handleEnqueueIcpc(request, env, url, cors) {
  requireAuth(url, request, env);

  if (request.method !== 'POST') {
    return json({ ok: false, error: 'Use POST' }, HTTP_STATUS.METHOD_NOT_ALLOWED, cors);
  }

  const contest = await readJson(request);

  if (!contest || typeof contest !== 'object') {
    return json({ ok: false, error: 'Invalid JSON body' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  if (!contest.id) {
    return json({ ok: false, error: 'Missing field: id' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const jobId = crypto.randomUUID();
  const stub = getQueueStub(env);

  const resp = await stub.fetch('https://do/enqueue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jobId,
      type: JOB_TYPES.CONTEST,
      payload: { contest },
    }),
  });

  const data = await resp.json();

  if (data?.ok && data?.jobId) {
    data.statusUrl = `${url.origin}/job?id=${encodeURIComponent(data.jobId)}`;
  }

  return json(data, resp.status, cors);
}

/**
 * Handle Codeforces contest load job enqueueing (admin only)
 */
export async function handleEnqueueLoadCf(request, env, url, cors) {
  requireAuth(url, request, env);

  if (request.method !== 'POST') {
    return json({ ok: false, error: 'Use POST' }, HTTP_STATUS.METHOD_NOT_ALLOWED, cors);
  }

  const contest = await readJson(request);

  if (!contest || typeof contest !== 'object') {
    return json({ ok: false, error: 'Invalid JSON body' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  if (!contest.cf_url) {
    return json({ ok: false, error: 'Missing field: cf_url' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const jobId = crypto.randomUUID();
  const stub = getQueueStub(env);

  const resp = await stub.fetch('https://do/enqueue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jobId,
      type: JOB_TYPES.LOAD_CF,
      payload: { contest },
    }),
  });

  const data = await resp.json();

  if (data?.ok && data?.jobId) {
    data.statusUrl = `${url.origin}/job?id=${encodeURIComponent(data.jobId)}`;
  }

  return json(data, resp.status, cors);
}

/**
 * Handle file save job enqueueing (admin only)
 * Saves any file type (PDF, HTML, images, etc.) from URL to R2
 */
export async function handleEnqueueSave(request, env, url, cors) {
  requireAuth(url, request, env);

  if (request.method !== 'POST') {
    return json({ ok: false, error: 'Use POST' }, HTTP_STATUS.METHOD_NOT_ALLOWED, cors);
  }

  const body = await readJson(request);
  const fileUrl = body?.url;
  const outputKey = body?.outputKey;

  if (!fileUrl) {
    return json({ ok: false, error: 'Missing body.url' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  if (!outputKey) {
    return json({ ok: false, error: 'Missing body.outputKey' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const jobId = crypto.randomUUID();
  const stub = getQueueStub(env);

  const resp = await stub.fetch('https://do/enqueue', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      jobId,
      type: JOB_TYPES.SAVE_PDF, // Job type name kept for backward compatibility
      payload: { url: fileUrl, outputKey },
    }),
  });

  const data = await resp.json();

  if (data?.ok && data?.jobId) {
    data.statusUrl = `${url.origin}/job?id=${encodeURIComponent(data.jobId)}`;
  }

  return json(data, resp.status, cors);
}
