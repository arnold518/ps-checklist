import { crawlCodeforcesRobust, cfUrlNormalizeRoot } from "../crawlers/codeforces.js";

/**
 * Shared helper: crawl Codeforces and store cf.json into R2.
 * No parsing logic duplicated; reuses crawlers/codeforces.js.
 */
export async function runCfAndStore(cfUrl, outputKey, env) {
  if (!cfUrl) throw new Error("runCfAndStore: missing cfUrl");
  if (!outputKey) throw new Error("runCfAndStore: missing outputKey");

  const errors = {};
  const normalized = cfUrlNormalizeRoot(cfUrl);
  const cfJson = await crawlCodeforcesRobust(normalized, errors);

  await env.CONTEST_BUCKET.put(outputKey, JSON.stringify(cfJson, null, 2), {
    httpMetadata: { contentType: "application/json; charset=utf-8" },
  });

  return {
    cfJson,
    outputKey,
    outputUrl: `/obj/${encodeURIComponent(outputKey)}`,
    errors,
  };
}
