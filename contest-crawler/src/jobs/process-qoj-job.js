import { runQojAndStore } from './run-qoj-and-store.js';

/**
 * QOJ-only queued job
 * payload: { url: "<qoj url>", outputKey: "<r2 key>" }
 * Credentials are read from environment secrets (QOJ_USERNAME, QOJ_PASSWORD)
 */
export async function processQojJob(payload, env) {
  const url = payload?.url;
  const outputKey = payload?.outputKey;

  if (!url) {
    throw new Error('QOJ job missing payload.url');
  }

  if (!outputKey) {
    throw new Error('QOJ job missing payload.outputKey');
  }

  // Get credentials from environment secrets
  const credentials = {
    username: env.QOJ_USERNAME,
    password: env.QOJ_PASSWORD,
  };

  if (!credentials.username || !credentials.password) {
    throw new Error('QOJ credentials not configured. Set QOJ_USERNAME and QOJ_PASSWORD secrets.');
  }

  const { outputUrl } = await runQojAndStore(url, outputKey, credentials, env);
  return { outputKey, outputUrl };
}
