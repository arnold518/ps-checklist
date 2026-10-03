import {
  normalizeDir,
  ensureProblemSlot,
} from "../utils/misc.js";
import { runCfAndStore } from './run-cf-and-store.js';
import { fetchAndSaveFile } from './fetch-and-save-file.js';
import { updateContestList } from './update-contestlist.js';

/**
 * Processes a Codeforces contest load job:
 * - Crawls CF contest
 * - Writes cf.json and contest.json
 * - Downloads statements, editorials, standing files
 * - Updates /contestlist.json
 *
 * INPUT FORMAT:
 * {
 *   id: "Codeforces > Div. 2 > Round 900",
 *   cf_url: "https://codeforces.com/contest/1234",
 *   statements_url: null,  // optional, auto-detect from CF
 *   editorials_url: null,  // optional, auto-detect from CF
 *   standing_url: null     // optional, auto-detect from CF
 * }
 */
export async function processCfLoadJob(contest, env) {
  if (!contest || typeof contest !== "object") {
    throw new Error("processCfLoadJob: contest payload missing or invalid");
  }
  if (!contest.cf_url) {
    throw new Error("processCfLoadJob: cf_url is required");
  }

  // Extract contest number from CF URL
  const contestNumber = extractContestNumber(contest.cf_url);

  // Parse ID or generate from CF data
  const { category, id } = parseOrGenerateId(contest.id, contest.cf_url, contestNumber);

  // Derive filepath from ID
  const filepath = deriveFilepath(category, contestNumber);

  // Crawl CF and store cf.json
  const cfKey = `${filepath}cf.json`;
  const { cfJson } = await runCfAndStore(contest.cf_url, cfKey, env);

  // Build contest.json
  const contestJson = buildContestJson(id, category, contestNumber, filepath, contest, cfJson);

  // Collect detected links from CF crawler
  const detectedLinks = {
    statements: cfJson?.link?.statements || null,
    editorials: cfJson?.link?.editorials || null,
    standings: cfJson?.link?.standings || null,
  };

  // Determine final URLs: input > auto-detected
  const statementsUrl = contest.statements_url || detectedLinks.statements;
  const editorialsUrl = contest.editorials_url || detectedLinks.editorials;
  const standingUrl = contest.standing_url || detectedLinks.standings;

  // Download and save files
  const savedFiles = {};
  contestJson.crawled_data = {};

  if (statementsUrl) {
    const result = await fetchAndSaveFile(statementsUrl, `${filepath}statements`, env);
    if (result) {
      savedFiles.statements = result;
      const filename = result.outputKey.split('/').pop();
      contestJson.link.statements = `./${filename}`;
      contestJson.crawled_data[filename] = statementsUrl;
    }
  }

  if (editorialsUrl) {
    const result = await fetchAndSaveFile(editorialsUrl, `${filepath}editorials`, env);
    if (result) {
      savedFiles.editorials = result;
      const filename = result.outputKey.split('/').pop();
      contestJson.link.editorials = `./${filename}`;
      contestJson.crawled_data[filename] = editorialsUrl;
    }
  }

  if (standingUrl) {
    const result = await fetchAndSaveFile(standingUrl, `${filepath}standing`, env);
    if (result) {
      savedFiles.standing = result;
      const filename = result.outputKey.split('/').pop();
      contestJson.link.standing = `./${filename}`;
      contestJson.crawled_data[filename] = standingUrl;
    }
  }

  // Remove crawled_data if empty
  if (Object.keys(contestJson.crawled_data).length === 0) {
    delete contestJson.crawled_data;
  }

  // Save contest.json
  const contestKey = `${filepath}contest.json`;
  await env.CONTEST_BUCKET.put(contestKey, JSON.stringify(contestJson, null, 4), {
    httpMetadata: { contentType: "application/json; charset=utf-8" },
  });

  // Update /contestlist.json
  // Pass savedFiles so we use internal paths for successfully downloaded files
  const contestListEntry = buildContestListEntry(id, category, contestNumber, filepath, contest, savedFiles);
  await updateContestList(contestListEntry, env);

  return {
    outputKey: contestKey,
    outputUrl: `/obj/${encodeURIComponent(contestKey)}`,
    savedFiles,
  };
}

/**
 * Extract contest number from CF URL
 * e.g., "https://codeforces.com/contest/1234" -> "1234"
 *       "https://codeforces.com/gym/105255" -> "105255"
 */
function extractContestNumber(cfUrl) {
  const match = cfUrl.match(/\/(contest|gym)\/(\d+)/i);
  return match ? match[2] : null;
}

/**
 * Extract contest type from CF URL (contest or gym)
 */
function extractContestType(cfUrl) {
  const match = cfUrl.match(/\/(contest|gym)\//i);
  return match ? match[1].toLowerCase() : 'contest';
}

/**
 * Parse provided ID or generate from CF URL
 */
function parseOrGenerateId(providedId, cfUrl, contestNumber) {
  if (providedId) {
    // Parse provided ID: "Codeforces > Div. 2 > Round 900"
    const parts = providedId.split('>').map(s => s.trim()).filter(Boolean);
    const category = parts.length > 1 ? parts.slice(0, -1) : parts;
    return { category, id: providedId };
  }

  // Generate ID from CF URL
  const contestType = extractContestType(cfUrl);
  if (contestType === 'gym') {
    const category = ['Codeforces', 'Gym'];
    const id = `Codeforces > Gym > ${contestNumber}`;
    return { category, id };
  } else {
    const category = ['Codeforces'];
    const id = `Codeforces > ${contestNumber}`;
    return { category, id };
  }
}

/**
 * Derive filepath from category and contest number
 */
function deriveFilepath(category, contestNumber) {
  const slugify = (s) => String(s || "")
    .toLowerCase()
    .replace(/&/g, "and")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");

  const segments = category.map(slugify).filter(Boolean);
  segments.push(contestNumber || 'unknown');

  return normalizeDir(`problemlists/${segments.join("/")}/`);
}

/**
 * Build contest.json structure
 */
function buildContestJson(id, category, number, filepath, contest, cfJson) {
  const contestJson = {
    id,
    category,
    number: number || "",
    filepath,
    name: cfJson?.name || "",
    link: {
      statements: contest.statements_url || null,
      editorials: contest.editorials_url || null,
      standing: contest.standing_url || cfJson?.link?.standings || null,
      CF: contest.cf_url,
    },
    problems: [],
  };

  // Add problems from CF
  const src = Array.isArray(cfJson?.problems) ? cfJson.problems : [];
  for (let i = 0; i < src.length; i++) {
    const p = src[i];
    const id = p?.id ?? p?.index ?? null;
    const title = p?.title ?? p?.name ?? null;
    const link = p?.CF ?? p?.statementUrl ?? null;

    if (!id) continue;

    ensureProblemSlot(contestJson.problems, i);
    // Use flat structure: problem.CF instead of problem.link.CF
    contestJson.problems[i] = {
      id,
      title,
      CF: link,
    };
  }

  return contestJson;
}

/**
 * Build contestlist.json entry for CF contest
 */
function buildContestListEntry(id, category, number, filepath, contest, savedFiles = {}) {
  const entry = {
    id,
    category,
    number: number || "",
    filepath,
    cf_url: contest.cf_url,
  };

  // For statements/editorials: use internal full URL if PDF was saved, otherwise external URL
  // Only PDFs get internal links, other formats (HTML) keep external URLs
  const BASE_URL = 'https://contest-crawler.arnoldpark03.workers.dev/obj/';

  if (savedFiles.statements?.contentType === 'application/pdf') {
    entry.statements_url = BASE_URL + savedFiles.statements.outputKey;
  } else if (contest.statements_url) {
    entry.statements_url = contest.statements_url;
  }

  if (savedFiles.editorials?.contentType === 'application/pdf') {
    entry.editorials_url = BASE_URL + savedFiles.editorials.outputKey;
  } else if (contest.editorials_url) {
    entry.editorials_url = contest.editorials_url;
  }

  // Standing always uses external URL (typically HTML)
  if (contest.standing_url) {
    entry.standing_url = contest.standing_url;
  }

  return entry;
}
