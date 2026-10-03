/**
 * BOJ (Baekjoon Online Judge) crawler module
 * No authentication required - public data
 */

/**
 * Helper: Clean text (remove extra whitespace)
 */
function cleanText(text) {
  if (!text) return '';
  return text.replace(/\s+/g, ' ').trim();
}

/**
 * Englify BOJ URL - forces English language
 */
function englifyUrl(url) {
  if (url.startsWith('https://www.acmicpc.net/')) {
    return url.replace(
      'https://www.acmicpc.net/',
      'https://www.acmicpc.net/lang?lang=1&next=/'
    );
  }
  return url;
}

/**
 * Fetch BOJ page with proper headers
 */
async function fetchBojPage(url, errors = {}) {
  try {
    const response = await fetch(url, {
      headers: {
        'User-Agent':
          'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept-Language': 'en-US,en;q=0.9',
        Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
      },
    });

    if (!response.ok) {
      errors.fetch = `HTTP ${response.status}: ${response.statusText}`;
      return null;
    }

    const html = await response.text();

    if (!html || html.length < 1000) {
      errors.fetch = 'HTML too short or empty';
      return null;
    }

    return html;
  } catch (error) {
    errors.fetch = error.message;
    return null;
  }
}

/**
 * Extract category name from HTML
 */
function extractCategoryName(html) {
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Look for <h1 class="pull-left">Category Name</h1>
  // The name may be followed by <small><code>shortcode</code></small>
  const match = cleaned.match(/<h1[^>]*class="pull-left"[^>]*>([^<]+)/i);
  if (match) {
    return cleanText(match[1]);
  }

  return null;
}

/**
 * Extract short code from HTML (e.g., "snu2023")
 */
function extractShortCode(html) {
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Look for <small><code>shortcode</code></small> in header
  const match = cleaned.match(/<h1[^>]*class="pull-left"[^>]*>[\s\S]*?<small>\s*<code>([^<]+)<\/code>\s*<\/small>/i);
  if (match) {
    return cleanText(match[1]);
  }

  return null;
}

/**
 * Extract category breadcrumb path from HTML
 * Returns array like ["출처", "University", "서울대학교", "서울대학교 프로그래밍 경시대회"]
 */
function extractCategoryPath(html) {
  const path = [];
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Find breadcrumb section: <ul class="pull-right breadcrumb">...</ul>
  const breadcrumbMatch = cleaned.match(/<ul[^>]*class="[^"]*breadcrumb[^"]*"[^>]*>([\s\S]*?)<\/ul>/i);
  if (!breadcrumbMatch) return path;

  const breadcrumb = breadcrumbMatch[1];

  // Extract each <li><a href="...">Name</a></li>
  const liRegex = /<li[^>]*>\s*<a[^>]*href="[^"]*\/category[^"]*"[^>]*>([^<]+)<\/a>\s*<\/li>/gi;
  let match;

  while ((match = liRegex.exec(breadcrumb)) !== null) {
    const name = cleanText(match[1]);
    if (name) {
      path.push(name);
    }
  }

  return path;
}

/**
 * Extract external links from HTML (official website, etc.)
 */
function extractExternalLinks(html) {
  const links = [];
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Look for links in list items after the tables section
  // These are typically in <ul><li><a href="...">...</a></li></ul> format
  // outside of navigation/footer areas

  // Find content area and look for standalone link lists
  const contentMatch = cleaned.match(/class="container content"([\s\S]*?)(?:<div class="footer|$)/i);
  if (!contentMatch) return links;

  const content = contentMatch[1];

  // Find <ul> with <li><a href="http..."> pattern
  const ulRegex = /<ul>[\s\S]*?<\/ul>/gi;
  let ulMatch;

  while ((ulMatch = ulRegex.exec(content)) !== null) {
    const ul = ulMatch[0];
    // Skip if it looks like navigation (has many items or specific classes)
    if (ul.includes('nav-pills') || ul.includes('breadcrumb')) continue;

    // Extract all links (including acmicpc.net)
    const linkRegex = /<li>\s*<a[^>]*href="(https?:\/\/[^"]+)"[^>]*>([^<]*)<\/a>\s*<\/li>/gi;
    let linkMatch;

    while ((linkMatch = linkRegex.exec(ul)) !== null) {
      const url = linkMatch[1].trim();
      const text = cleanText(linkMatch[2]) || url;
      links.push({ url, text });
    }
  }

  return links;
}

/**
 * Extract problems from a single table HTML
 */
function extractProblemsFromTable(tableHtml) {
  const problems = [];

  // Find tbody
  const tbodyMatch = tableHtml.match(/<tbody>([\s\S]*?)<\/tbody>/i);
  if (!tbodyMatch) {
    return problems;
  }

  const tbody = tbodyMatch[1];
  const rows = tbody.split(/<\/?tr[^>]*>/i);

  for (const row of rows) {
    if (!row.trim() || !row.includes('<td')) continue;

    // Extract cells
    const cells = [];
    const cellRegex = /<td[^>]*>([\s\S]*?)<\/td>/gi;
    let cellMatch;

    while ((cellMatch = cellRegex.exec(row)) !== null) {
      cells.push(cellMatch[1]);
    }

    if (cells.length !== 7) continue; // Skip malformed rows

    // Extract problem data
    const number = cleanText(cells[0].replace(/<[^>]*>/g, ''));
    const letter = cleanText(cells[1].replace(/<[^>]*>/g, ''));

    // Extract title and link
    const titleMatch = cells[2].match(/<a[^>]*href="([^"]+)"[^>]*>([^<]+)<\/a>/i);
    if (!titleMatch) continue;

    const problemPath = titleMatch[1];
    const title = cleanText(titleMatch[2]);

    // Build full URL
    const link = problemPath.startsWith('http')
      ? problemPath
      : `https://www.acmicpc.net${problemPath}`;

    problems.push({
      number,
      letter,
      title,
      link,
    });
  }

  return problems;
}

/**
 * Extract all divisions with their problems
 * Returns array of { name, problems } objects
 */
function extractDivisions(html) {
  const divisions = [];
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Find all headline + table pairs
  // Pattern: <div class="headline"><h2>Division Name</h2></div> ... <table>...</table>
  const divisionRegex = /<div[^>]*class="headline"[^>]*>\s*<h2>([^<]+)<\/h2>\s*<\/div>[\s\S]*?<table[^>]*class="[^"]*table table-striped table-bordered clickable-table[^"]*"[^>]*>([\s\S]*?)<\/table>/gi;

  let match;
  while ((match = divisionRegex.exec(cleaned)) !== null) {
    const divisionName = cleanText(match[1]);
    const tableHtml = match[2];
    const problems = extractProblemsFromTable(tableHtml);

    if (problems.length > 0) {
      divisions.push({
        name: divisionName,
        problems,
      });
    }
  }

  // Fallback: if no divisions found, try to extract from any table
  if (divisions.length === 0) {
    const tableMatch = cleaned.match(/<table[^>]*class="[^"]*table table-striped table-bordered clickable-table[^"]*"[^>]*>([\s\S]*?)<\/table>/i);
    if (tableMatch) {
      const problems = extractProblemsFromTable(tableMatch[1]);
      if (problems.length > 0) {
        divisions.push({
          name: 'Problems',
          problems,
        });
      }
    }
  }

  return divisions;
}

/**
 * Main BOJ crawler function
 * Returns boj.json structure
 */
export async function crawlBOJRobust(categoryUrl, errors = {}) {
  // Englify URL to get English version
  const englishUrl = englifyUrl(categoryUrl);

  // Fetch page
  const html = await fetchBojPage(englishUrl, errors);

  if (!html) {
    throw new Error(`Failed to fetch BOJ page: ${errors.fetch || 'Unknown error'}`);
  }

  // Extract data
  const categoryName = extractCategoryName(html);
  const shortCode = extractShortCode(html);
  const categoryPath = extractCategoryPath(html);
  const divisions = extractDivisions(html);
  const externalLinks = extractExternalLinks(html);

  // Extract category ID from URL
  const categoryIdMatch = categoryUrl.match(/\/category\/(?:detail\/)?(\d+)/);
  const categoryId = categoryIdMatch ? categoryIdMatch[1] : null;

  // Build result
  const result = {
    categoryId: categoryId || null,
    name: categoryName || `BOJ Category ${categoryId || 'unknown'}`,
    source: 'boj',
    sourceUrl: categoryUrl,
  };

  // Use flat "problems" for single table without division headers,
  // otherwise use "divisions" array
  if (divisions.length === 1 && divisions[0].name === 'Problems') {
    result.problems = divisions[0].problems;
  } else {
    result.divisions = divisions;
  }

  // Add short code if found
  if (shortCode) {
    result.shortCode = shortCode;
  }

  // Add category path if found
  if (categoryPath.length > 0) {
    result.categoryPath = categoryPath;
  }

  // Add external links if found
  if (externalLinks.length > 0) {
    result.externalLinks = externalLinks;
  }

  return result;
}

/**
 * Normalize BOJ URL
 */
export function bojUrlNormalizeRoot(url) {
  const u = String(url || '').trim();
  if (!u) return u;

  // Allow passing /category/detail/ID or full URL
  if (u.startsWith('http')) {
    return u.replace(/\/+$/, '');
  }

  return `https://www.acmicpc.net/${u.replace(/^\/+/, '').replace(/\/+$/, '')}`;
}
