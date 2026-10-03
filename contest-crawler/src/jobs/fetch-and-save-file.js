/**
 * Helper module for fetching and saving files to R2
 * Reusable by both /enqueue/save and /enqueue/load/icpc
 */

/**
 * Fetch file from URL with browser-like headers
 */
async function fetchFile(url) {
  const headers = {
    'User-Agent':
      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Accept-Encoding': 'gzip, deflate, br',
    'Cache-Control': 'no-cache',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Upgrade-Insecure-Requests': '1',
  };

  // Add referer based on domain
  if (url.includes('codeforces.com')) {
    headers['Referer'] = 'https://codeforces.com/';
    headers['Sec-Fetch-Site'] = 'same-origin';
  } else if (url.includes('qoj.ac')) {
    headers['Referer'] = 'https://qoj.ac/';
  } else if (url.includes('acmicpc.net')) {
    headers['Referer'] = 'https://www.acmicpc.net/';
  }

  const response = await fetch(url, {
    headers,
    redirect: 'follow',
  });

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
  }

  const contentType = response.headers.get('content-type') || '';
  const data = await response.arrayBuffer();

  if (!data || data.byteLength < 10) {
    throw new Error('File too small or empty');
  }

  return { data, contentType };
}

/**
 * Detect content type from magic bytes, URL, or provided content type
 */
function detectContentType(data, url, providedContentType) {
  const header = new Uint8Array(data.slice(0, 16));

  // Check PDF magic bytes (%PDF-)
  const pdfMagic = String.fromCharCode(...header.slice(0, 5));
  if (pdfMagic.startsWith('%PDF')) {
    return 'application/pdf';
  }

  // Check HTML
  const textStart = String.fromCharCode(...header).toLowerCase().trim();
  if (textStart.startsWith('<!doc') || textStart.startsWith('<html') || textStart.startsWith('<head')) {
    return 'text/html';
  }

  // Check PNG magic bytes
  if (header[0] === 0x89 && header[1] === 0x50 && header[2] === 0x4E && header[3] === 0x47) {
    return 'image/png';
  }

  // Check JPEG magic bytes
  if (header[0] === 0xFF && header[1] === 0xD8 && header[2] === 0xFF) {
    return 'image/jpeg';
  }

  // Use provided content type
  if (providedContentType && !providedContentType.includes('octet-stream')) {
    return providedContentType.split(';')[0].trim();
  }

  // Guess from URL extension
  const urlLower = url.toLowerCase();
  if (urlLower.includes('.pdf')) return 'application/pdf';
  if (urlLower.includes('.html') || urlLower.includes('.htm')) return 'text/html';
  if (urlLower.includes('.png')) return 'image/png';
  if (urlLower.includes('.jpg') || urlLower.includes('.jpeg')) return 'image/jpeg';

  return 'application/octet-stream';
}

/**
 * Get file extension from content type
 */
function getExtension(contentType) {
  const map = {
    'application/pdf': '.pdf',
    'text/html': '.html',
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/gif': '.gif',
    'text/plain': '.txt',
  };
  return map[contentType] || '';
}

/**
 * Fetch a file from URL and save to R2
 * @param {string} url - Source URL
 * @param {string} outputKeyBase - Base output key (without extension)
 * @param {Object} env - Worker environment with R2 binding
 * @returns {Object} - { outputKey, contentType, size } or null if failed
 */
export async function fetchAndSaveFile(url, outputKeyBase, env) {
  try {
    const { data, contentType: fetchedContentType } = await fetchFile(url);

    // Detect content type
    const contentType = detectContentType(data, url, fetchedContentType);

    // Add extension to output key
    const ext = getExtension(contentType);
    const outputKey = ext ? `${outputKeyBase}${ext}` : outputKeyBase;

    // Delete existing file first (for overwrite)
    const existing = await env.CONTEST_BUCKET.head(outputKey);
    if (existing) {
      await env.CONTEST_BUCKET.delete(outputKey);
    }

    // Write file
    await env.CONTEST_BUCKET.put(outputKey, data, {
      httpMetadata: {
        contentType,
        cacheControl: 'no-store, no-cache, must-revalidate',
      },
      customMetadata: {
        sourceUrl: url,
        savedAt: new Date().toISOString(),
      },
    });

    return {
      outputKey,
      contentType,
      size: data.byteLength,
      sourceUrl: url,
    };
  } catch (error) {
    // Return null on failure - caller decides how to handle
    console.error(`Failed to fetch ${url}: ${error.message}`);
    return null;
  }
}
