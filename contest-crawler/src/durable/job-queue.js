import { processICPCJob } from '../jobs/process-icpc-job.js';
import { processCfLoadJob } from '../jobs/process-cf-load-job.js';
import { processCfJob } from '../jobs/process-cf-job.js';
import { processQojJob } from '../jobs/process-qoj-job.js';
import { processBojJob } from '../jobs/process-boj-job.js';
import { processSaveFileJob } from '../jobs/process-save-file-job.js';
import {
  JOB_TYPES,
  JOB_STATUS,
  STORAGE_KEYS,
  DEFAULTS,
  HTTP_STATUS,
} from '../config/constants.js';

/**
 * Durable Object for managing the job queue
 * Handles job lifecycle: QUEUED → RUNNING → DONE/FAILED
 */
export class JobQueueDO {
  constructor(state, env) {
    this.state = state;
    this.env = env;
  }

  /**
   * Handle requests to the Durable Object
   */
  async fetch(request) {
    const url = new URL(request.url);

    // Route to appropriate handler
    if (url.pathname === '/enqueue') {
      return this.handleEnqueue(request);
    }

    if (url.pathname === '/job') {
      return this.handleGetJob(url);
    }

    if (url.pathname === '/queue/status') {
      return this.handleQueueStatus();
    }

    if (url.pathname === '/queue/list') {
      return this.handleQueueList(url);
    }

    return new Response('Not found', { status: HTTP_STATUS.NOT_FOUND });
  }

  /**
   * Enqueue a new job
   */
  async handleEnqueue(request) {
    const { jobId, type, payload } = await request.json();
    const nowIso = new Date().toISOString();

    const job = {
      ok: true,
      jobId,
      type: type || JOB_TYPES.CONTEST,
      status: JOB_STATUS.QUEUED,
      createdAt: nowIso,
      startedAt: null,
      finishedAt: null,
      outputKey: null,
      outputUrl: null,
      error: null,
      payload,
    };

    // Add to queue
    const queue = (await this.state.storage.get(STORAGE_KEYS.QUEUE)) || [];
    queue.push(jobId);

    // Save job and queue
    await this.state.storage.put(STORAGE_KEYS.jobKey(jobId), job);
    await this.state.storage.put(STORAGE_KEYS.QUEUE, queue);

    // Schedule processing
    await this.state.storage.setAlarm(Date.now() + DEFAULTS.ALARM_DELAY_MS);

    return this.jsonResponse({
      ok: true,
      jobId,
      status: JOB_STATUS.QUEUED,
      createdAt: nowIso,
    });
  }

  /**
   * Get job status (public - hides payload)
   */
  async handleGetJob(url) {
    const jobId = url.searchParams.get('id');
    const job = jobId ? await this.state.storage.get(STORAGE_KEYS.jobKey(jobId)) : null;

    if (!job) {
      return this.jsonResponse(
        { ok: false, error: 'NotFound', jobId },
        HTTP_STATUS.NOT_FOUND
      );
    }

    // Remove payload from public response
    const { payload, ...publicJob } = job;
    return this.jsonResponse(publicJob);
  }

  /**
   * Get queue status
   */
  async handleQueueStatus() {
    const queue = (await this.state.storage.get(STORAGE_KEYS.QUEUE)) || [];
    const running = (await this.state.storage.get(STORAGE_KEYS.RUNNING)) || false;

    return this.jsonResponse({
      ok: true,
      running,
      queued: queue.length,
      next: queue.slice(0, 10),
      now: new Date().toISOString(),
    });
  }

  /**
   * List queued jobs
   */
  async handleQueueList(url) {
    const limit = Math.min(
      parseInt(url.searchParams.get('limit') || String(DEFAULTS.QUEUE_LIST_LIMIT), 10),
      DEFAULTS.MAX_QUEUE_LIST_LIMIT
    );

    const queue = (await this.state.storage.get(STORAGE_KEYS.QUEUE)) || [];

    return this.jsonResponse({
      ok: true,
      queued: queue.length,
      items: queue.slice(0, limit),
      now: new Date().toISOString(),
    });
  }

  /**
   * Process jobs sequentially when alarm triggers
   */
  async alarm() {
    const running = (await this.state.storage.get(STORAGE_KEYS.RUNNING)) || false;

    // Don't process if already running
    if (running) {
      return;
    }

    await this.state.storage.put(STORAGE_KEYS.RUNNING, true);

    try {
      let queue = (await this.state.storage.get(STORAGE_KEYS.QUEUE)) || [];

      if (!queue.length) {
        return;
      }

      // Dequeue next job
      const jobId = queue.shift();
      await this.state.storage.put(STORAGE_KEYS.QUEUE, queue);

      // Get job data
      let job = await this.state.storage.get(STORAGE_KEYS.jobKey(jobId));

      if (!job) {
        return;
      }

      // Mark as running
      job.status = JOB_STATUS.RUNNING;
      job.startedAt = new Date().toISOString();
      await this.state.storage.put(STORAGE_KEYS.jobKey(jobId), job);

      // Process job
      try {
        const result = await this.processJob(job);

        // Mark as done
        job.status = JOB_STATUS.DONE;
        job.finishedAt = new Date().toISOString();
        job.outputKey = result.outputKey;
        job.outputUrl = result.outputUrl;
        job.result = result;
        job.error = null;
      } catch (e) {
        // Mark as failed
        job.status = JOB_STATUS.FAILED;
        job.finishedAt = new Date().toISOString();
        job.error = e?.stack || e?.message || String(e);
      }

      // Save updated job
      await this.state.storage.put(STORAGE_KEYS.jobKey(jobId), job);

      // Schedule next job if queue not empty
      queue = (await this.state.storage.get(STORAGE_KEYS.QUEUE)) || [];
      if (queue.length) {
        await this.state.storage.setAlarm(Date.now() + DEFAULTS.ALARM_DELAY_MS);
      }
    } finally {
      await this.state.storage.put(STORAGE_KEYS.RUNNING, false);
    }
  }

  /**
   * Process a single job based on its type
   */
  async processJob(job) {
    switch (job.type) {
      case JOB_TYPES.CONTEST:
        return await processICPCJob(job.payload?.contest, this.env);

      case JOB_TYPES.LOAD_CF:
        return await processCfLoadJob(job.payload?.contest, this.env);

      case JOB_TYPES.CF:
        return await processCfJob(job.payload, this.env);

      case JOB_TYPES.QOJ:
        return await processQojJob(job.payload, this.env);

      case JOB_TYPES.BOJ:
        return await processBojJob(job.payload, this.env);

      case JOB_TYPES.SAVE_PDF:
        return await processSaveFileJob(job.payload, this.env);

      default:
        throw new Error(`Unknown job type: ${job.type}`);
    }
  }

  /**
   * Helper to create JSON responses
   */
  jsonResponse(obj, status = HTTP_STATUS.OK) {
    return new Response(JSON.stringify(obj, null, 2), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }
}
