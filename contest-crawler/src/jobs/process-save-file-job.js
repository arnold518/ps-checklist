/**
 * Process SAVE_FILE job - fetch a file from URL and save to R2
 * Supports any file type (PDF, HTML, etc.)
 */

/**
 * Fetch file from URL with browser-like headers
 */
async function fetchFile(url, errors = {}) {
  try {
    const urlObj = new URL(url);
    const origin = urlObj.origin;

    // Build headers based on URL type
    const headers = {
      'User-Agent':
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
      'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
      'Accept-Language': 'en-US,en;q=0.9',
      'Accept-Encoding': 'gzip, deflate, br, zstd',
      'Cache-Control': 'no-cache',
      'Pragma': 'no-cache',
      'Sec-Ch-Ua': '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
      'Sec-Ch-Ua-Mobile': '?0',
      'Sec-Ch-Ua-Platform': '"Windows"',
      'Sec-Fetch-Dest': 'document',
      'Sec-Fetch-Mode': 'navigate',
      'Sec-Fetch-Site': 'none',
      'Sec-Fetch-User': '?1',
      'Upgrade-Insecure-Requests': '1',
    };

    // For codeforces, try using their specific patterns
    if (url.includes('codeforces.com')) {
      headers['Referer'] = 'https://codeforces.com/';
      headers['Origin'] = 'https://codeforces.com';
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

    errors.status = response.status;
    errors.statusText = response.statusText;

    if (!response.ok) {
      errors.fetch = `HTTP ${response.status}: ${response.statusText}`;
      return null;
    }

    const contentType = response.headers.get('content-type') || '';
    errors.contentType = contentType;

    const arrayBuffer = await response.arrayBuffer();

    if (!arrayBuffer || arrayBuffer.byteLength < 10) {
      errors.fetch = 'File too small or empty';
      return null;
    }

    return { data: arrayBuffer, contentType };
  } catch (error) {
    errors.fetch = error.message;
    return null;
  }
}

/**
 * Detect content type from magic bytes or URL
 */
function detectContentType(data, url, providedContentType) {
  const header = new Uint8Array(data.slice(0, 16));

  // Check PDF magic bytes (%PDF-)
  const pdfMagic = String.fromCharCode(...header.slice(0, 5));
  if (pdfMagic.startsWith('%PDF')) {
    return 'application/pdf';
  }

  // Check HTML (starts with <!DOCTYPE or <html or whitespace + <)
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

  // Use provided content type or guess from URL
  if (providedContentType && !providedContentType.includes('octet-stream')) {
    return providedContentType.split(';')[0].trim();
  }

  // Guess from URL extension
  const urlLower = url.toLowerCase();
  if (urlLower.includes('.pdf')) return 'application/pdf';
  if (urlLower.includes('.html') || urlLower.includes('.htm')) return 'text/html';
  if (urlLower.includes('.png')) return 'image/png';
  if (urlLower.includes('.jpg') || urlLower.includes('.jpeg')) return 'image/jpeg';
  if (urlLower.includes('.gif')) return 'image/gif';
  if (urlLower.includes('.svg')) return 'image/svg+xml';
  if (urlLower.includes('.css')) return 'text/css';
  if (urlLower.includes('.js')) return 'application/javascript';
  if (urlLower.includes('.json')) return 'application/json';
  if (urlLower.includes('.xml')) return 'application/xml';
  if (urlLower.includes('.txt')) return 'text/plain';

  return 'application/octet-stream';
}

/**
 * Get appropriate file extension from content type
 */
function getExtension(contentType) {
  const map = {
    'application/pdf': '.pdf',
    'text/html': '.html',
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/gif': '.gif',
    'image/svg+xml': '.svg',
    'text/css': '.css',
    'application/javascript': '.js',
    'application/json': '.json',
    'application/xml': '.xml',
    'text/plain': '.txt',
  };
  return map[contentType] || '';
}

/**
 * Process a save file job
 * @param {Object} payload - { url, outputKey }
 * @param {Object} env - Worker environment with R2 binding
 * @returns {Object} - { outputKey, outputUrl, contentType, size }
 */
export async function processSaveFileJob(payload, env) {
  const { url, outputKey } = payload;

  if (!url) {
    throw new Error('Missing required field: url');
  }

  if (!outputKey) {
    throw new Error('Missing required field: outputKey');
  }

  const errors = {};

  // Fetch the file
  const fetchResult = await fetchFile(url, errors);

  if (!fetchResult) {
    throw new Error(`Failed to fetch file from ${url}: ${errors.fetch || 'Unknown error'}`);
  }

  const { data, contentType: fetchedContentType } = fetchResult;

  // Detect actual content type
  const contentType = detectContentType(data, url, fetchedContentType);

  // Add extension if outputKey doesn't have one
  let r2Key = outputKey;
  const hasExtension = /\.[a-zA-Z0-9]+$/.test(outputKey);
  if (!hasExtension) {
    const ext = getExtension(contentType);
    if (ext) {
      r2Key = `${outputKey}${ext}`;
    }
  }

  // Check if file exists and delete it first (for overwrite)
  const existingFile = await env.CONTEST_BUCKET.head(r2Key);
  if (existingFile) {
    await env.CONTEST_BUCKET.delete(r2Key);
    // Verify deletion
    const checkDeleted = await env.CONTEST_BUCKET.head(r2Key);
    if (checkDeleted) {
      throw new Error(`Failed to delete existing file: ${r2Key}`);
    }
  }

  // Write new file
  await env.CONTEST_BUCKET.put(r2Key, data, {
    httpMetadata: {
      contentType: contentType,
      cacheControl: 'no-store, no-cache, must-revalidate',
    },
    customMetadata: {
      sourceUrl: url,
      savedAt: new Date().toISOString(),
    },
  });

  // Verify the write
  const written = await env.CONTEST_BUCKET.head(r2Key);
  if (!written) {
    throw new Error(`Failed to write file: ${r2Key}`);
  }

  return {
    outputKey: r2Key,
    outputUrl: `/obj/${r2Key}`,
    contentType,
    size: data.byteLength,
    writtenSize: written.size,
    writtenEtag: written.etag,
    sourceUrl: url,
    existedBefore: !!existingFile,
    previousSize: existingFile?.size || null,
    previousEtag: existingFile?.etag || null,
  };
}
