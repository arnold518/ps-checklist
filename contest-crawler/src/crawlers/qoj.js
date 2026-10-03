/**
 * QOJ.ac crawler module
 * Requires authentication to access contest pages
 */

/**
 * Helper: MD5 hash for password
 */
async function md5(text) {
  const encoder = new TextEncoder();
  const data = encoder.encode(text);
  const hashBuffer = await crypto.subtle.digest('MD5', data);
  const hashArray = Array.from(new Uint8Array(hashBuffer));
  return hashArray.map((b) => b.toString(16).padStart(2, '0')).join('');
}

/**
 * Helper: Clean text (remove extra whitespace)
 */
function cleanText(text) {
  if (!text) return '';
  return text.replace(/\s+/g, ' ').trim();
}

/**
 * Login to QOJ and return session cookies
 */
async function loginToQOJ(username, password, errors = {}) {
  try {
    const loginUrl = 'https://qoj.ac/login';

    // Step 1: GET login page to get CSRF token
    const getResp = await fetch(loginUrl, {
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
      },
    });

    if (!getResp.ok) {
      errors.login = `GET login page failed: ${getResp.status}`;
      return null;
    }

    const loginHtml = await getResp.text();

    // Extract CSRF token
    const csrfMatch = loginHtml.match(/_token\s*:\s*"([^"]+)"/);
    if (!csrfMatch) {
      errors.login = 'CSRF token not found in login page';
      return null;
    }

    const csrfToken = csrfMatch[1];
    const getCookies = getResp.headers.get('set-cookie') || '';

    // Step 2: Hash password with MD5
    const hashedPassword = await md5(password);

    // Step 3: POST login request
    const loginData = new URLSearchParams({
      _token: csrfToken,
      login: '',
      username: username,
      password: hashedPassword,
    });

    const postResp = await fetch(loginUrl, {
      method: 'POST',
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Content-Type': 'application/x-www-form-urlencoded',
        'X-Requested-With': 'XMLHttpRequest',
        Origin: 'https://qoj.ac',
        Referer: loginUrl,
        Accept: 'application/json, text/javascript, */*; q=0.01',
        Cookie: getCookies,
      },
      body: loginData.toString(),
    });

    if (!postResp.ok) {
      errors.login = `POST login failed: ${postResp.status}`;
      return null;
    }

    const loginResult = await postResp.text();

    if (loginResult.trim().toLowerCase() !== 'ok') {
      errors.login = `Login failed: ${loginResult}`;
      return null;
    }

    // Collect all cookies
    const postCookies = postResp.headers.get('set-cookie') || '';
    const allCookies = [getCookies, postCookies].filter((c) => c).join('; ');

    return allCookies;
  } catch (error) {
    errors.login = error.message;
    return null;
  }
}

/**
 * Fetch authenticated page from QOJ
 */
async function fetchAuthenticatedPage(url, cookies, errors = {}) {
  try {
    const response = await fetch(url, {
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        Referer: 'https://qoj.ac/',
        Cookie: cookies,
        'Cache-Control': 'no-cache',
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
 * Extract contest name from HTML
 */
function extractContestName(html) {
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Look for <div class="text-center"><h1>Contest Name</h1></div>
  const match = cleaned.match(/<div class="text-center">[\s\S]*?<h1>([\s\S]*?)<\/h1>/i);
  if (match) {
    return cleanText(match[1].replace(/<[^>]*>/g, ''));
  }

  // Fallback: extract from title
  const titleMatch = cleaned.match(/<title>([^<]+?)\s*-.*?QOJ\.ac<\/title>/i);
  if (titleMatch) {
    return cleanText(titleMatch[1]);
  }

  return null;
}

/**
 * Extract category breadcrumb from HTML
 */
function extractCategory(html) {
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Look for breadcrumb in alert div
  const breadcrumbMatch = cleaned.match(
    /<div class="alert alert-secondary[^>]*>([\s\S]*?)<\/div>/i
  );
  if (!breadcrumbMatch) {
    return null;
  }

  const breadcrumb = breadcrumbMatch[1];
  const category = [];
  const linkRegex = /<a[^>]*>([^<]+)<\/a>/g;
  let match;

  while ((match = linkRegex.exec(breadcrumb)) !== null) {
    category.push(cleanText(match[1]));
  }

  return category.length > 0 ? category : null;
}

/**
 * Extract problems from HTML table
 */
function extractProblems(html, contestId) {
  const problems = [];
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Find problems table - match any table with table-bordered and table-hover classes
  const tableMatch = cleaned.match(
    /<table[^>]*class="[^"]*table[^"]*table-bordered[^"]*table-hover[^"]*"[^>]*>[\s\S]*?<thead>[\s\S]*?<\/thead>[\s\S]*?<tbody>([\s\S]*?)<\/tbody>[\s\S]*?<\/table>/i
  );

  if (!tableMatch) {
    return problems;
  }

  const tbody = tableMatch[1];
  const rows = tbody.split(/<\/?tr[^>]*>/i);

  for (const row of rows) {
    if (!row.trim() || !row.includes('<td')) continue;

    // Extract letter/index
    const letterMatch = row.match(/<td[^>]*>([A-Z]\d*)<\/td>/i);
    if (!letterMatch) continue;

    const letter = letterMatch[1].trim();

    // Extract problem link and title - support both relative and absolute URLs
    const linkMatch = row.match(
      /<a href="(?:https?:\/\/qoj\.ac)?\/contest\/\d+\/problem\/(\d+)"[^>]*>([^<]+)<\/a>/i
    );
    if (!linkMatch) continue;

    const problemId = linkMatch[1];
    const title = cleanText(linkMatch[2]);

    problems.push({
      id: letter,
      title,
      problemId,
      link: `https://qoj.ac/contest/${contestId}/problem/${problemId}`,
    });
  }

  return problems;
}

/**
 * Extract attachments (PDFs) from HTML
 * Also identifies statements and tutorials links
 */
function extractAttachments(html) {
  const attachments = [];
  let statements = null;
  let editorials = null;
  const cleaned = html.replace(/<!--[\s\S]*?-->/g, '');

  // Look for Attachments section
  const attachmentsMatch = cleaned.match(
    /<h4>[\s\S]*?Attachments[\s\S]*?<\/h4>([\s\S]*?)(?=<h[34]|<\/div>)/i
  );

  if (!attachmentsMatch) {
    return { attachments, statements, editorials };
  }

  const attachmentsSection = attachmentsMatch[1];
  // Match links with list-group-item class or download.php URLs
  const linkRegex = /<a[^>]*href="([^"]*(?:download\.php[^"]*|\.pdf[^"]*)?)"[^>]*class="[^"]*list-group-item[^"]*"[^>]*>([^<]+)<\/a>/gi;
  let match;

  while ((match = linkRegex.exec(attachmentsSection)) !== null) {
    let url = match[1].trim();
    const text = cleanText(match[2]);
    const textLower = text.toLowerCase();

    // Fix HTML entities
    url = url.replace(/&amp;/g, '&');

    // Convert relative URLs to absolute
    if (!url.startsWith('http')) {
      url = `https://qoj.ac${url}`;
    }

    attachments.push({
      url,
      text,
    });

    // Identify statements - prefer English "(en)"
    if (textLower.includes('statement')) {
      const isEnglish = textLower.includes('(en)');
      if (!statements || isEnglish) {
        statements = url;
      }
    }

    // Identify tutorials/editorials - prefer English "(en)"
    if (textLower.includes('tutorial') || textLower.includes('editorial')) {
      const isEnglish = textLower.includes('(en)');
      if (!editorials || isEnglish) {
        editorials = url;
      }
    }
  }

  return { attachments, statements, editorials };
}

/**
 * Main QOJ crawler function
 * Returns qoj.json structure
 */
export async function crawlQOJRobust(contestUrl, credentials, errors = {}) {
  // Extract contest ID from URL
  const contestIdMatch = contestUrl.match(/\/contest\/(\d+)/);
  if (!contestIdMatch) {
    throw new Error(`Invalid QOJ URL: ${contestUrl}`);
  }

  const contestId = contestIdMatch[1];

  // Validate credentials
  if (!credentials?.username || !credentials?.password) {
    throw new Error('QOJ credentials required (username and password)');
  }

  // Login to QOJ
  const cookies = await loginToQOJ(
    credentials.username,
    credentials.password,
    errors
  );

  if (!cookies) {
    throw new Error(`QOJ login failed: ${errors.login || 'Unknown error'}`);
  }

  // Fetch contest page
  const html = await fetchAuthenticatedPage(contestUrl, cookies, errors);

  if (!html) {
    throw new Error(
      `Failed to fetch QOJ contest page: ${errors.fetch || 'Unknown error'}`
    );
  }

  // Extract data
  const contestName = extractContestName(html);
  const category = extractCategory(html);
  const problems = extractProblems(html, contestId);
  const { attachments, statements, editorials } = extractAttachments(html);

  // Build link object
  const link = {
    contest: contestUrl,
    standings: `${contestUrl}/standings`,
  };

  // Add statements link if found
  if (statements) {
    link.statements = statements;
  }

  // Add editorials link if found
  if (editorials) {
    link.editorials = editorials;
  }

  // Build result
  const result = {
    contestId,
    name: contestName || `QOJ Contest ${contestId}`,
    problems,
    link,
    source: 'qoj',
    sourceUrl: contestUrl,
  };

  // Add category if found
  if (category && category.length > 0) {
    result.category = category;
  }

  // Add attachments if found
  if (attachments && attachments.length > 0) {
    result.attachments = attachments;
  }

  return result;
}

/**
 * Normalize QOJ URL to contest root
 */
export function qojUrlNormalizeRoot(url) {
  const u = String(url || '').trim();
  if (!u) return u;

  // Allow passing /contest/ID or full URL
  if (u.startsWith('http')) {
    return u.replace(/\/+$/, '');
  }

  return `https://qoj.ac/${u.replace(/^\/+/, '').replace(/\/+$/, '')}`;
}
