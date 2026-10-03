import { json } from '../utils/http.js';
import { HTTP_STATUS, ROUTES } from '../config/constants.js';

/**
 * Handle R2 object retrieval
 */
export async function handleGetObject(request, env, url, cors) {
  const key = decodeURIComponent(url.pathname.slice(ROUTES.OBJ.length));

  if (!key) {
    return json({ ok: false, error: 'Missing key' }, HTTP_STATUS.BAD_REQUEST, cors);
  }

  const obj = await env.CONTEST_BUCKET.get(key);

  if (!obj) {
    return json({ ok: false, error: 'NotFound', key }, HTTP_STATUS.NOT_FOUND, cors);
  }

  const headers = new Headers(cors);
  headers.set('Content-Type', obj.httpMetadata?.contentType || 'application/octet-stream');
  headers.set('Cache-Control', 'no-store, no-cache, must-revalidate, proxy-revalidate, max-age=0, s-maxage=0');
  headers.set('Pragma', 'no-cache');
  headers.set('Expires', '0');
  headers.set('CDN-Cache-Control', 'no-store');
  headers.set('Cloudflare-CDN-Cache-Control', 'no-store');
  headers.set('Surrogate-Control', 'no-store');
  headers.set('ETag', obj.etag);
  headers.set('X-R2-Size', String(obj.size));
  headers.set('X-R2-Uploaded', obj.uploaded?.toISOString() || 'unknown');
  headers.set('X-R2-Key', key);
  if (obj.customMetadata?.sourceUrl) {
    headers.set('X-Source-Url', obj.customMetadata.sourceUrl);
  }
  if (obj.customMetadata?.savedAt) {
    headers.set('X-Saved-At', obj.customMetadata.savedAt);
  }

  return new Response(obj.body, { headers });
}
