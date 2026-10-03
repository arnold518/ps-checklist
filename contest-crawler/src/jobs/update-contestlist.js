/**
 * Contestlist.json management - reusable module
 */

const CONTESTLIST_KEY = "contestlist.json";

/**
 * Build an entry for contestlist.json from contest data
 * @param {Object} contest - Input contest data
 * @param {Array} categoryParts - Parsed category parts from ID
 * @param {string} year - Extracted year
 * @param {string} filepath - Derived filepath
 * @param {Object} savedFiles - Optional: successfully saved files info
 * @returns {Object} - Contestlist entry
 */
export function buildContestListEntry(contest, categoryParts, year, filepath, savedFiles = {}) {
  // category = all parts except year
  const category =
    year && categoryParts.length >= 2
      ? categoryParts.slice(0, categoryParts.length - 1)
      : categoryParts;

  const entry = {
    id: contest.id,
    category,
    year: year || "",
    filepath,
  };

  // Add optional URL fields if provided
  if (contest.official_url) entry.official_url = contest.official_url;
  if (contest.boj_url) entry.boj_url = contest.boj_url;
  if (contest.cf_url) entry.cf_url = contest.cf_url;
  if (contest.qoj_url) entry.qoj_url = contest.qoj_url;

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

/**
 * Read contestlist.json from R2
 * @param {Object} env - Worker environment with R2 binding
 * @returns {Array} - Array of contest entries
 */
export async function readContestList(env) {
  try {
    const existing = await env.CONTEST_BUCKET.get(CONTESTLIST_KEY);
    if (existing) {
      const text = await existing.text();
      const contestList = JSON.parse(text);
      if (Array.isArray(contestList)) {
        return contestList;
      }
    }
  } catch (e) {
    // If file doesn't exist or is invalid, return empty
  }
  return [];
}

/**
 * Write contestlist.json to R2
 * @param {Array} contestList - Array of contest entries
 * @param {Object} env - Worker environment with R2 binding
 */
export async function writeContestList(contestList, env) {
  // Sort by id for consistency
  contestList.sort((a, b) => (a.id || "").localeCompare(b.id || ""));

  await env.CONTEST_BUCKET.put(CONTESTLIST_KEY, JSON.stringify(contestList, null, 4), {
    httpMetadata: { contentType: "application/json; charset=utf-8" },
  });
}

/**
 * Update contestlist.json - add or update a contest entry
 * @param {Object} entry - Contest entry to add/update
 * @param {Object} env - Worker environment with R2 binding
 */
export async function updateContestList(entry, env) {
  const contestList = await readContestList(env);

  // Find existing entry by id
  const existingIndex = contestList.findIndex((c) => c.id === entry.id);

  if (existingIndex >= 0) {
    // Update existing entry (merge to preserve any extra fields)
    contestList[existingIndex] = {
      ...contestList[existingIndex],
      ...entry,
    };
  } else {
    // Add new entry
    contestList.push(entry);
  }

  await writeContestList(contestList, env);
}
