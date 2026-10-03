// src/crawlers/codeforces.js
// Codeforces crawler module (HTML+API merge)

function cleanText(value) {
  if (!value) return "";
  return value.replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
}

function resolveHref(href, base = "https://codeforces.com") {
  if (!href) return null;
  if (href.startsWith("//")) return `https:${href}`;
  if (/^https?:\/\//i.test(href)) return href;
  try {
    return new URL(href, base).toString();
  } catch {
    return href;
  }
}

/**
 * Normalize to Codeforces contest root (contest or gym).
 * If you already have this in your repo, keep your existing one.
 */
export function cfUrlNormalizeRoot(url) {
  const u = String(url || "").trim();
  if (!u) return u;
  // allow passing /contest/ID or /gym/ID or full URL
  if (u.startsWith("http")) return u.replace(/\/+$/, "");
  return `https://codeforces.com/${u.replace(/^\/+/, "").replace(/\/+$/, "")}`;
}

// -------------------- fetch helpers --------------------

async function fetchFromAPI(contestId, errors) {
  try {
    const apiUrl = `https://codeforces.com/api/contest.standings?contestId=${contestId}&from=1&count=1`;
    const response = await fetch(apiUrl, {
      headers: { "User-Agent": "Mozilla/5.0 (compatible; CFWorker/1.0)" },
    });

    if (!response.ok) {
      errors.api = `HTTP ${response.status}: ${response.statusText}`;
      return null;
    }
    const data = await response.json();
    if (data.status !== "OK") {
      errors.api = `API error: ${data.comment || "Unknown error"}`;
      return null;
    }
    return { contest: data.result.contest, problems: data.result.problems };
  } catch (e) {
    errors.api = e.message;
    return null;
  }
}

async function fetchFromHTML(contestId, contestType, errors) {
  try {
    const contestUrl = `https://codeforces.com/${contestType}/${contestId}`;
    const response = await fetch(contestUrl, {
      headers: {
        "User-Agent":
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        Accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        Referer: "https://codeforces.com/",
        "Cache-Control": "no-cache",
      },
    });

    if (!response.ok) {
      errors.html = `HTTP ${response.status}: ${response.statusText}`;
      return null;
    }

    const html = await response.text();
    if (!html || html.length < 1000) {
      errors.html = "HTML too short or empty";
      return null;
    }

    const problems = extractProblemsFromHTML(html, contestType, contestId);
    const materials = extractMaterialsFromHTML(html);
    const contestName = extractContestName(html);

    return { problems, materials, contestName };
  } catch (e) {
    errors.html = e.message;
    return null;
  }
}

// -------------------- extractors --------------------

function extractContestName(html) {
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, "");
  let match = cleaned.match(/Dashboard\s*-\s*([^<]+?)\s*-\s*Codeforces/i);
  if (match) return cleanText(match[1]);

  match = cleaned.match(/<title>([^<]+?)\s*-\s*Codeforces<\/title>/i);
  if (match) return cleanText(match[1].replace(/^Dashboard\s*-\s*/i, ""));
  return null;
}

function extractProblemsFromHTML(html, contestType, contestId) {
  const problems = [];
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, "");
  const tableMatch = cleaned.match(/<table[^>]*class="problems"[^>]*>([\s\S]*?)<\/table>/i);
  if (!tableMatch) return problems;

  const tableHtml = tableMatch[1];
  const rows = tableHtml.split(/<\/?tr[^>]*>/i);

  const toAbs = (href) => resolveHref(href);

  for (const row of rows) {
    if (!row.trim() || !row.includes('class="id')) continue;

    const indexMatch = row.match(/\/problem\/([A-Z]\d*)/i);
    if (!indexMatch) continue;

    const index = indexMatch[1].trim();
    const nameMatches = Array.from(row.matchAll(new RegExp(`/problem/${index}[^>]*>([^<]+)<\\/a>`, "gi")));
    const nameCandidate = nameMatches.length ? nameMatches[nameMatches.length - 1][1] : "";
    const name = cleanText(nameCandidate) || `Problem ${index}`;

    const statementMatch = row.match(/href=["']([^"']*\/problem\/[A-Z]\d*)["']/i);
    const submitMatch = row.match(/href=["']([^"']*\/submit\/[A-Z]\d*)["']/i);
    const statusMatch = row.match(/href=["']([^"']*\/status\/[A-Z]\d*)["']/i);

    problems.push({
      index,
      name,
      statementUrl: toAbs(statementMatch?.[1]) || `https://codeforces.com/${contestType}/${contestId}/problem/${index}`,
      submitUrl: toAbs(submitMatch?.[1]) || null,
      statusUrl: toAbs(statusMatch?.[1]) || null,
    });
  }

  return problems;
}

function extractMaterialsFromHTML(html) {
  const materials = { announcement: null, editorial: null, statements: null, contestMaterials: [] };
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, "");

  const contestMaterialsMatch = cleaned.match(/Contest materials[\s\S]*?<ul>([\s\S]*?)<\/ul>/i);
  if (contestMaterialsMatch) {
    const section = contestMaterialsMatch[1];
    const liRegex = /<li>([\s\S]*?)<\/li>/gi;
    let liMatch;

    while ((liMatch = liRegex.exec(section)) !== null) {
      const liContent = liMatch[1];
      const aMatch = liContent.match(
        /<a[^>]*href=["']([^"']+)["'][^>]*title=["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/i
      );
      if (!aMatch) continue;

      const href = aMatch[1];
      const title = aMatch[2];
      const innerHtml = aMatch[3];
      const text = cleanText(innerHtml.replace(/<[^>]*>/g, ""));

      const material = {
        url: resolveHref(href),
        title: cleanText(title),
        text,
      };
      materials.contestMaterials.push(material);

      const titleLower = material.title.toLowerCase();
      const textLower = (material.text || "").toLowerCase();

      if (
        !materials.announcement &&
        (titleLower.includes("announcement") ||
          titleLower.includes("анонс") ||
          textLower.includes("announcement") ||
          textLower.includes("анонс") ||
          (material.url || "").includes("/blog/entry/"))
      ) {
        materials.announcement = material.url;
      }

      // Look for editorial/tutorial links - prefer English "(en)" version
      // Russian: разбор, туториал
      const isEditorialLink =
        titleLower.includes("tutorial") ||
        titleLower.includes("editorial") ||
        titleLower.includes("разбор") ||
        titleLower.includes("туториал") ||
        textLower.includes("tutorial") ||
        textLower.includes("editorial") ||
        textLower.includes("разбор") ||
        textLower.includes("туториал");

      if (isEditorialLink) {
        const isEnglish = textLower.includes("(en)") || titleLower.includes("(en)");
        // Only set if: no editorial yet, OR this is English (overwrites non-English)
        if (!materials.editorial || isEnglish) {
          materials.editorial = material.url;
        }
      }

      // Look for statement links - prefer English "(en)" version
      // Russian: условия, условие
      const isStatementLink =
        titleLower.includes("statement") ||
        titleLower.includes("условия") ||
        titleLower.includes("условие") ||
        textLower.includes("statement") ||
        textLower.includes("условия") ||
        textLower.includes("условие");

      if (isStatementLink) {
        const isEnglish = textLower.includes("(en)") || titleLower.includes("(en)");
        // Only set if: no statements yet, OR this is English (overwrites non-English)
        if (!materials.statements || isEnglish) {
          materials.statements = material.url;
        }
      }
    }
  }

  return materials;
}

// -------------------- public entry --------------------

/**
 * Main crawler called by runCfAndStore() in jobs.
 * It must return the cf.json structure.
 */
export async function crawlCodeforcesRobust(rootUrl, errors = {}) {
  // Derive contestType + contestId from rootUrl
  const m = String(rootUrl).match(/codeforces\.com\/(contest|gym)\/(\d+)/i);
  if (!m) throw new Error(`Invalid Codeforces URL: ${rootUrl}`);

  const contestType = m[1].toLowerCase();
  const contestId = m[2];

  const apiData = await fetchFromAPI(contestId, errors);
  const htmlData = await fetchFromHTML(contestId, contestType, errors);

  const result = mergeContestData(apiData, htmlData, contestId, contestType, rootUrl);

  // Fail explicitly if no problems extracted
  if (!result.problems || result.problems.length === 0) {
    const errorDetails = [];
    if (errors.api) errorDetails.push(`API: ${errors.api}`);
    if (errors.html) errorDetails.push(`HTML: ${errors.html}`);
    throw new Error(`No problems extracted from CF ${contestId}. ${errorDetails.join('; ') || 'Unknown error'}`);
  }

  return result;
}

function mergeContestData(apiData, htmlData, contestId, contestType, rootUrl) {
  const contestName =
    apiData?.contest?.name || htmlData?.contestName || `${contestType === "gym" ? "Gym" : "Contest"} ${contestId}`;

  let problems = [];
  if (apiData?.problems?.length) {
    problems = apiData.problems.map((apiP) => {
      const htmlP = htmlData?.problems?.find((p) => p.index === apiP.index);
      return {
        id: apiP.index,
        title: apiP.name,
        statementUrl: htmlP?.statementUrl || `https://codeforces.com/${contestType}/${contestId}/problem/${apiP.index}`,
        submitUrl: htmlP?.submitUrl || null,
        statusUrl: htmlP?.statusUrl || null,
      };
    });
  } else if (htmlData?.problems?.length) {
    problems = htmlData.problems.map((p) => ({
      id: p.index,
      title: p.name,
      CF: p.statementUrl || `https://codeforces.com/${contestType}/${contestId}/problem/${p.index}`,
      statementUrl: p.statementUrl || null,
      submitUrl: p.submitUrl || null,
      statusUrl: p.statusUrl || null,
    }));
  }

  const problemsPageUrl = `https://codeforces.com/${contestType}/${contestId}/problems`;

  const links = {
    contest: `https://codeforces.com/${contestType}/${contestId}`,
    standings: `https://codeforces.com/${contestType}/${contestId}/standings`,
    // Use dedicated statements link if found, otherwise fall back to problems page
    statements: htmlData?.materials?.statements || problemsPageUrl,
  };

  if (htmlData?.materials?.announcement) links.announcement = htmlData.materials.announcement;
  if (htmlData?.materials?.editorial) links.editorials = htmlData.materials.editorial;

  const result = {
    contestId,
    contestType,
    name: contestName,
    problems,
    link: links,
    source: "codeforces",
    sourceUrl: rootUrl || links.CF,
  };

  if (htmlData?.materials?.contestMaterials?.length) {
    result.materials = htmlData.materials.contestMaterials;
  }

  return result;
}
