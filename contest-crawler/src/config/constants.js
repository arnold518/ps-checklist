/**
 * Application constants
 */

// Job types
export const JOB_TYPES = {
  CONTEST: 'CONTEST',
  LOAD_CF: 'LOAD_CF',
  CF: 'CF',
  QOJ: 'QOJ',
  BOJ: 'BOJ',
  SAVE_PDF: 'SAVE_PDF',
};

// Job statuses
export const JOB_STATUS = {
  QUEUED: 'QUEUED',
  RUNNING: 'RUNNING',
  DONE: 'DONE',
  FAILED: 'FAILED',
};

// Storage keys
export const STORAGE_KEYS = {
  QUEUE: 'queue',
  RUNNING: 'running',
  jobKey: (jobId) => `job:${jobId}`,
};

// Durable Object IDs
export const DURABLE_OBJECT_IDS = {
  GLOBAL_QUEUE: 'global-queue',
};

// HTTP Status codes
export const HTTP_STATUS = {
  OK: 200,
  NO_CONTENT: 204,
  BAD_REQUEST: 400,
  UNAUTHORIZED: 401,
  NOT_FOUND: 404,
  METHOD_NOT_ALLOWED: 405,
  INTERNAL_SERVER_ERROR: 500,
};

// Routes
export const ROUTES = {
  ROOT: '/',
  HEALTH: '/health',
  JOB: '/job',
  QUEUE_STATUS: '/queue/status',
  QUEUE_LIST: '/queue/list',
  ENQUEUE_LOAD_ICPC: '/enqueue/load/icpc',
  ENQUEUE_LOAD_CF: '/enqueue/load/cf',
  ENQUEUE_CF: '/enqueue/fetch/cf',
  ENQUEUE_QOJ: '/enqueue/fetch/qoj',
  ENQUEUE_BOJ: '/enqueue/fetch/boj',
  ENQUEUE_SAVE: '/enqueue/save',
  OBJ: '/obj/',
};

// Default values
export const DEFAULTS = {
  QUEUE_LIST_LIMIT: 50,
  MAX_QUEUE_LIST_LIMIT: 200,
  ALARM_DELAY_MS: 100,
};
