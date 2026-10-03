import { crawlBOJRobust, bojUrlNormalizeRoot } from '../crawlers/boj.js';

/**
 * Shared helper: crawl BOJ and store boj.json into R2
 * No authentication required for BOJ
 */
export async function runBojAndStore(bojUrl, outputKey, env) {
  if (!bojUrl) {
    throw new Error('runBojAndStore: missing bojUrl');
  }

  if (!outputKey) {
    throw new Error('runBojAndStore: missing outputKey');
  }

  const errors = {};
  const normalized = bojUrlNormalizeRoot(bojUrl);
  const bojJson = await crawlBOJRobust(normalized, errors);

  await env.CONTEST_BUCKET.put(outputKey, JSON.stringify(bojJson, null, 2), {
    httpMetadata: { contentType: 'application/json; charset=utf-8' },
  });

  return {
    bojJson,
    outputKey,
    outputUrl: `/obj/${encodeURIComponent(outputKey)}`,
    errors,
  };
}
