import { runCfAndStore } from './run-cf-and-store.js';

/**
 * CF-only queued job.
 * payload: { url: "<cf url>", outputKey: "<r2 key>" }
 */
export async function processCfJob(payload, env) {
  const url = payload?.url;
  const outputKey = payload?.outputKey;

  if (!url) throw new Error("CF job missing payload.url");
  if (!outputKey) throw new Error("CF job missing payload.outputKey");

  const { outputUrl } = await runCfAndStore(url, outputKey, env);
  return { outputKey, outputUrl };
}
