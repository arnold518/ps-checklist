import { json } from '../utils/http.js';
import { HTTP_STATUS } from '../config/constants.js';
import { getQueueStub } from '../utils/misc.js';

/**
 * Handle job status check
 */
export async function handleJobStatus(request, env, url, cors) {
  const jobId = url.searchParams.get('id');

  if (!jobId) {
    return json({ ok: false, error: 'Missing id' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const stub = getQueueStub(env);
  const resp = await stub.fetch(`https://do/job?id=${encodeURIComponent(jobId)}`);
  const data = await resp.json();

  // Add full URL to outputUrl if present
  if (data?.outputUrl && data.outputUrl.startsWith('/obj/')) {
    data.outputUrl = `${url.origin}${data.outputUrl}`;
  }

  return json(data, resp.status, cors);
}
