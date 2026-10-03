import {
  normalizeDir,
  ensureProblemSlot,
  parseContestId,
  deriveFilepathFromId,
} from "../utils/misc.js";
import { runCfAndStore } from './run-cf-and-store.js';
import { runQojAndStore } from './run-qoj-and-store.js';
import { runBojAndStore } from './run-boj-and-store.js';
import { fetchAndSaveFile } from './fetch-and-save-file.js';
import { buildContestListEntry, updateContestList } from './update-contestlist.js';
import { updateContestTree } from './update-contesttree.js';

/**
 * Processes an ICPC contest job:
 * - Writes contest.json
 * - If cf_url exists: writes cf.json and merges into contest.json
 * - If qoj_url exists: writes qoj.json and merges into contest.json
 * - If boj_url exists: writes boj.json and merges into contest.json
 * - Downloads statements, editorials, standing files
 * - Updates /contestlist.json
 *
 * INPUT FORMAT (enqueue body):
 * {
 *   id,
 *   official_url, standing_url,
 *   boj_url, cf_url, qoj_url,
 *   statements_url, editorials_url,
 *   (optional) filepath
 * }
 *
 * Note: QOJ credentials are read from environment secrets (QOJ_USERNAME, QOJ_PASSWORD)
 */
export async function processICPCJob(contest, env) {
  if (!contest || typeof contest !== "object") {
    throw new Error("processICPCJob: contest payload missing or invalid");
  }
  if (!contest.id) {
    throw new Error("processICPCJob: contest.id is required");
  }

  // Derive category/year/filepath from id unless filepath is explicitly provided
  const { parts, year } = parseContestId(contest.id);

  const filepath = normalizeDir(contest.filepath || deriveFilepathFromId(contest.id));

  // contest.json default skeleton (keeps old output style)
  const contestJson = buildContestJsonDefault(contest, parts, year, filepath);

  // Track auto-detected links from crawlers (for fallback)
  // Priority: QOJ > CF > BOJ (QOJ processed last, overwrites others)
  const detectedLinks = {
    statements: null,
    editorials: null,
    standings: null,
  };

  // Track crawler errors (non-fatal)
  const crawlerErrors = {};

  // BOJ step: store boj.json + merge into contest.json (lowest priority)
  let bojJson = null;
  if (contest.boj_url) {
    try {
      const bojKey = `${filepath}boj.json`;
      const result = await runBojAndStore(contest.boj_url, bojKey, env);
      bojJson = result.bojJson;
      applyUpdateByBOJ(contestJson, contest.boj_url, bojJson);
      // BOJ doesn't typically have statements/editorials links
    } catch (e) {
      crawlerErrors.boj = e.message;
      // Still add BOJ link even if crawling failed
      contestJson.link.BOJ = contest.boj_url;
    }
  }

  // CF step: store cf.json + merge into contest.json (medium priority)
  let cfJson = null;
  if (contest.cf_url) {
    try {
      const cfKey = `${filepath}cf.json`;
      const result = await runCfAndStore(contest.cf_url, cfKey, env);
      cfJson = result.cfJson;
      applyUpdateByCF(contestJson, contest.cf_url, cfJson);
      // Collect detected links
      if (cfJson?.link?.statements) detectedLinks.statements = cfJson.link.statements;
      if (cfJson?.link?.editorials) detectedLinks.editorials = cfJson.link.editorials;
      if (cfJson?.link?.standings) detectedLinks.standings = cfJson.link.standings;
    } catch (e) {
      crawlerErrors.cf = e.message;
      // Still add CF link even if crawling failed
      contestJson.link.CF = contest.cf_url;
    }
  }

  // QOJ step: store qoj.json + merge into contest.json (highest priority)
  let qojJson = null;
  if (contest.qoj_url) {
    try {
      const qojKey = `${filepath}qoj.json`;
      const credentials = {
        username: env.QOJ_USERNAME,
        password: env.QOJ_PASSWORD,
      };
      const result = await runQojAndStore(contest.qoj_url, qojKey, credentials, env);
      qojJson = result.qojJson;
      applyUpdateByQOJ(contestJson, contest.qoj_url, qojJson);
      // Collect detected links (highest priority - overwrites CF)
      if (qojJson?.link?.statements) detectedLinks.statements = qojJson.link.statements;
      if (qojJson?.link?.editorials) detectedLinks.editorials = qojJson.link.editorials;
      if (qojJson?.link?.standings) detectedLinks.standings = qojJson.link.standings;
    } catch (e) {
      crawlerErrors.qoj = e.message;
      // Still add QOJ link even if crawling failed
      contestJson.link.QOJ = contest.qoj_url;
    }
  }

  // Determine final URLs: input > QOJ > CF > BOJ (QOJ already overwrote CF above)
  const statementsUrl = contest.statements_url || detectedLinks.statements;
  const editorialsUrl = contest.editorials_url || detectedLinks.editorials;
  const standingUrl = contest.standing_url || detectedLinks.standings;

  // Download and save statements, editorials, standing files
  // Track actually crawled/saved files in crawled_data
  const savedFiles = {};
  contestJson.crawled_data = {};

  if (statementsUrl) {
    const result = await fetchAndSaveFile(statementsUrl, `${filepath}statements`, env);
    if (result) {
      savedFiles.statements = result;
      const filename = result.outputKey.split('/').pop();
      // Update link to local file
      contestJson.link.statements = `./${filename}`;
      // Record in crawled_data: filename -> source URL
      contestJson.crawled_data[filename] = statementsUrl;
    }
  }

  if (editorialsUrl) {
    const result = await fetchAndSaveFile(editorialsUrl, `${filepath}editorials`, env);
    if (result) {
      savedFiles.editorials = result;
      const filename = result.outputKey.split('/').pop();
      // Update link to local file
      contestJson.link.editorials = `./${filename}`;
      // Record in crawled_data
      contestJson.crawled_data[filename] = editorialsUrl;
    }
  }

  if (standingUrl) {
    const result = await fetchAndSaveFile(standingUrl, `${filepath}standing`, env);
    if (result) {
      savedFiles.standing = result;
      const filename = result.outputKey.split('/').pop();
      // Update link to local file
      contestJson.link.standing = `./${filename}`;
      // Record in crawled_data
      contestJson.crawled_data[filename] = standingUrl;
    }
  }

  // Remove crawled_data if empty
  if (Object.keys(contestJson.crawled_data).length === 0) {
    delete contestJson.crawled_data;
  }

  const contestKey = `${filepath}contest.json`;
  await env.CONTEST_BUCKET.put(contestKey, JSON.stringify(contestJson, null, 4), {
    httpMetadata: { contentType: "application/json; charset=utf-8" },
  });

  // Update /contestlist.json with this contest entry
  // Pass savedFiles so we use internal paths for successfully downloaded files
  const contestListEntry = buildContestListEntry(contest, parts, year, filepath, savedFiles);
  await updateContestList(contestListEntry, env);

  // Update /icpc/contesttree.json with this contest entry
  await updateContestTree(contest.id, env);

  const result = {
    outputKey: contestKey,
    outputUrl: `/obj/${encodeURIComponent(contestKey)}`,
    savedFiles,
  };

  // Include crawler errors if any (non-fatal warnings)
  if (Object.keys(crawlerErrors).length > 0) {
    result.crawlerErrors = crawlerErrors;
  }

  return result;
}

function buildContestJsonDefault(contest, categoryParts, year, filepath) {
  // category in output = all id tokens except year (if detected)
  const category =
    year && categoryParts.length >= 2
      ? categoryParts.slice(0, categoryParts.length - 1)
      : categoryParts;

  return {
    id: contest.id,
    category,
    year: year || "",
    filepath,
    name: "",
    link: {
      statements: contest.statements_url ?? null,
      editorials: contest.editorials_url ?? null,
      official: contest.official_url ?? null,
      standing: contest.standing_url ?? null,

      // These weren't always present before, but safe to include:
      BOJ: contest.boj_url ?? null,
      QOJ: contest.qoj_url ?? null,
    },
  };
}

/**
 * Mirrors python update_by_cf behavior for contest.json:
 * - link.CF
 * - problems list filled by index
 */
function applyUpdateByCF(contestJson, cfUrl, cfJson) {
  contestJson.link = contestJson.link || {};
  contestJson.link.CF = cfUrl;

  const src = Array.isArray(cfJson?.problems) ? cfJson.problems : [];
  const simplified = [];

  for (const p of src) {
    const id = p?.id ?? p?.index ?? null;
    const name = p?.title ?? p?.name ?? null;
    const link = p?.CF ?? p?.statementUrl ?? null;
    if (!id) continue;
    simplified.push({ id, name, link });
  }

  contestJson.problems = contestJson.problems || [];
  for (let i = 0; i < simplified.length; i++) {
    ensureProblemSlot(contestJson.problems, i);
    contestJson.problems[i].id = simplified[i].id;
    contestJson.problems[i].title = simplified[i].name;
    // Use flat structure: problem.CF instead of problem.link.CF
    contestJson.problems[i].CF = simplified[i].link;
  }
}

/**
 * Mirrors Python update_by_qoj behavior for contest.json:
 * - Update category (don't overwrite if already set)
 * - Update name (overwrite)
 * - link.QOJ
 * - problems list filled by index
 */
function applyUpdateByQOJ(contestJson, qojUrl, qojJson) {
  contestJson.link = contestJson.link || {};
  contestJson.link.QOJ = qojUrl;

  // Update category only if not already set (don't overwrite)
  if (!contestJson.category || contestJson.category.length === 0) {
    if (qojJson?.category && Array.isArray(qojJson.category)) {
      contestJson.category = qojJson.category;
    }
  }

  // Update name (overwrite)
  if (qojJson?.name) {
    contestJson.name = qojJson.name;
  }

  // Update problems by index
  const src = Array.isArray(qojJson?.problems) ? qojJson.problems : [];
  const simplified = [];

  for (const p of src) {
    const id = p?.id ?? null;
    const title = p?.title ?? null;
    // QOJ crawler returns 'link', not 'QOJ'
    const link = p?.link ?? p?.QOJ ?? null;
    if (!id) continue;
    simplified.push({ id, title, link });
  }

  contestJson.problems = contestJson.problems || [];
  for (let i = 0; i < simplified.length; i++) {
    ensureProblemSlot(contestJson.problems, i);

    // Overwrite id (QOJ has highest priority)
    contestJson.problems[i].id = simplified[i].id;

    // Overwrite title (QOJ has highest priority)
    if (simplified[i].title) {
      contestJson.problems[i].title = simplified[i].title;
    }

    // Use flat structure: problem.QOJ instead of problem.link.QOJ
    contestJson.problems[i].QOJ = simplified[i].link;
  }
}

/**
 * Mirrors Python update_by_boj behavior for contest.json:
 * - Update name (overwrite)
 * - link.BOJ
 * - problems list filled by index
 */
function applyUpdateByBOJ(contestJson, bojUrl, bojJson) {
  contestJson.link = contestJson.link || {};
  contestJson.link.BOJ = bojUrl;

  // Update name (overwrite)
  if (bojJson?.name) {
    contestJson.name = bojJson.name;
  }

  // Update problems by index
  // BOJ returns either flat 'problems' or 'divisions' array - use first division if multiple
  let src = [];
  if (Array.isArray(bojJson?.problems)) {
    src = bojJson.problems;
  } else if (Array.isArray(bojJson?.divisions) && bojJson.divisions.length > 0) {
    src = bojJson.divisions[0].problems || [];
  }
  const simplified = [];

  for (const p of src) {
    const id = p?.letter ?? null;
    const title = p?.title ?? null;
    const link = p?.BOJ ?? p?.link ?? null;
    if (!id) continue;
    simplified.push({ id, title, link });
  }

  contestJson.problems = contestJson.problems || [];
  for (let i = 0; i < simplified.length; i++) {
    ensureProblemSlot(contestJson.problems, i);

    // Overwrite id and title (BOJ behavior)
    contestJson.problems[i].id = simplified[i].id;
    contestJson.problems[i].title = simplified[i].title;

    // Use flat structure: problem.BOJ instead of problem.link.BOJ
    contestJson.problems[i].BOJ = simplified[i].link;
  }
}
