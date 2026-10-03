import { runBojAndStore } from './run-boj-and-store.js';

/**
 * BOJ-only queued job
 * payload: { url: "<boj url>", outputKey: "<r2 key>" }
 * No authentication required for BOJ
 */
export async function processBojJob(payload, env) {
  const url = payload?.url;
  const outputKey = payload?.outputKey;

  if (!url) {
    throw new Error('BOJ job missing payload.url');
  }

  if (!outputKey) {
    throw new Error('BOJ job missing payload.outputKey');
  }

  const { outputUrl } = await runBojAndStore(url, outputKey, env);
  return { outputKey, outputUrl };
}
