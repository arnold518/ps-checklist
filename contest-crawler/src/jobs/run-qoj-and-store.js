import { crawlQOJRobust, qojUrlNormalizeRoot } from '../crawlers/qoj.js';

/**
 * Shared helper: crawl QOJ and store qoj.json into R2
 * Reuses QOJ crawler logic, similar to runCfAndStore
 */
export async function runQojAndStore(qojUrl, outputKey, credentials, env) {
  if (!qojUrl) {
    throw new Error('runQojAndStore: missing qojUrl');
  }

  if (!outputKey) {
    throw new Error('runQojAndStore: missing outputKey');
  }

  if (!credentials?.username || !credentials?.password) {
    throw new Error('runQojAndStore: missing QOJ credentials');
  }

  const errors = {};
  const normalized = qojUrlNormalizeRoot(qojUrl);
  const qojJson = await crawlQOJRobust(normalized, credentials, errors);

  await env.CONTEST_BUCKET.put(outputKey, JSON.stringify(qojJson, null, 2), {
    httpMetadata: { contentType: 'application/json; charset=utf-8' },
  });

  return {
    qojJson,
    outputKey,
    outputUrl: `/obj/${encodeURIComponent(outputKey)}`,
    errors,
  };
}
