import { DURABLE_OBJECT_IDS } from '../config/constants.js';

export function getQueueStub(env) {
  const id = env.JOB_QUEUE.idFromName(DURABLE_OBJECT_IDS.GLOBAL_QUEUE);
  return env.JOB_QUEUE.get(id);
}

export function normalizeDir(p) {
  let s = String(p || "");
  if (s.startsWith("./")) s = s.slice(2);
  if (s && !s.endsWith("/")) s += "/";
  return s;
}

export function ensureProblemSlot(arr, idx) {
  while (arr.length <= idx) arr.push({});
}

/**
 * Split a contest id like:
 * "ICPC > Regionals > Europe > Regionals > NWERC > 2020"
 * into parts + derive year if last token looks like YYYY or YYYY-I, YYYY-II, etc.
 */
export function parseContestId(id) {
  const raw = String(id || "").trim();
  if (!raw) return { parts: [], year: null };

  const parts = raw
    .split(">")
    .map((s) => s.trim())
    .filter(Boolean);

  let year = null;
  if (parts.length > 0) {
    const last = parts[parts.length - 1];
    // Match year patterns: 2020, 2020-I, 2020-II, etc.
    if (/^\d{4}(-[IVX]+)?$/.test(last)) year = last;
  }
  return { parts, year };
}

/**
 * Turn a string into a safe path segment.
 * Keep alphanumerics, convert others to "-".
 */
export function slugifyPathSegment(s) {
  return String(s || "")
    .toLowerCase()
    .replace(/&/g, "and")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

/**
 * Derive a deterministic filepath from contest id.
 * Example:
 * id: "ICPC > Regionals > Europe > Regionals > NWERC > 2020"
 * -> "problemlists/icpc/regionals/europe/regionals/nwerc/2020/"
 */
export function deriveFilepathFromId(id) {
  const { parts } = parseContestId(id);
  const segs = parts.map(slugifyPathSegment).filter(Boolean);
  if (!segs.length) return "problemlists/unknown/";
  return normalizeDir(`problemlists/${segs.join("/")}/`);
}
