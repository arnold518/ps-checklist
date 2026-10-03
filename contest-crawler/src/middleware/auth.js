import { bearerToken } from '../utils/http.js';
import { HTTP_STATUS } from '../config/constants.js';

/**
 * Create an authentication error
 */
function createAuthError() {
  const error = new Error('Unauthorized');
  error.status = HTTP_STATUS.UNAUTHORIZED;
  return error;
}

/**
 * Extract token from request (query param or Authorization header)
 */
export function extractToken(url, request) {
  return url.searchParams.get('token') || bearerToken(request);
}

/**
 * Require authentication middleware
 * Throws error if token is missing or invalid
 */
export function requireAuth(url, request, env) {
  const token = extractToken(url, request);

  if (!env.API_TOKEN || token !== env.API_TOKEN) {
    throw createAuthError();
  }
}

/**
 * Check if request is authenticated (returns boolean)
 */
export function isAuthenticated(url, request, env) {
  const token = extractToken(url, request);
  return env.API_TOKEN && token === env.API_TOKEN;
}
