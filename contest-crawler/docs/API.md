# API Reference

Complete reference for all HTTP endpoints in the Contest Crawler API.

## Base URL

```
Production: https://contest-crawler.{your-account}.workers.dev
Development: http://localhost:8787
```

## Authentication

Admin endpoints require an API token configured in `wrangler.toml`:

```toml
[vars]
API_TOKEN = "your-long-random-token-here"
```

**Token can be provided in two ways:**

1. **Query parameter:**
   ```
   GET /queue/status?token=your-token-here
   ```

2. **Authorization header:**
   ```
   GET /queue/status
   Authorization: Bearer your-token-here
   ```

## Public Endpoints

### Health Check

Get API status and documentation.

**Request:**
```http
GET /
```

**Response:**
```json
{
  "service": "Contest Crawler API",
  "status": "ok",
  "timestamp": "2025-12-26T12:00:00.000Z",
  "endpoints": {
    "POST /enqueue": "Queue a full contest job",
    "POST /enqueue/cf": "Queue a CF-only job",
    "GET /job?id={jobId}": "Get job status",
    "GET /obj/{key}": "Retrieve stored object from R2",
    "GET /queue/status?token=...": "Get queue status (admin)",
    "GET /queue/list?token=...": "List all jobs (admin)"
  }
}
```

---

### Enqueue Contest Job

Queue a full contest processing job (supports multiple judges).

**Request:**
```http
POST /enqueue
Content-Type: application/json

{
  "id": "ICPC > Regionals > NWERC > 2020",
  "name": "2020 ICPC NWERC",
  "cf_url": "https://codeforces.com/gym/102511",
  "qoj_url": "https://qoj.ac/contest/1234",
  "filepath": "problemlists/icpc/regionals/nwerc/2020/"
}
```

**Request Body:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `id` | string | Yes | Contest ID (hierarchical, e.g., "ICPC > Regionals > NWERC > 2020") |
| `name` | string | Yes | Contest name |
| `cf_url` | string | No | Codeforces contest/gym URL |
| `qoj_url` | string | No | QOJ contest URL |
| `boj_url` | string | No | BOJ contest URL (future) |
| `ojuz_url` | string | No | OJ.UZ contest URL (future) |
| `filepath` | string | No | Output path (auto-derived from `id` if omitted) |

**Notes:**
- At least one judge URL must be provided
- `filepath` is optional; if omitted, it will be derived from `id`:
  - "ICPC > Regionals > NWERC > 2020" → "problemlists/icpc/regionals/nwerc/2020/"

**Response (Success):**
```json
{
  "success": true,
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "message": "Full contest job queued",
  "statusUrl": "/job?id=550e8400-e29b-41d4-a716-446655440000"
}
```

**Response (Error):**
```json
{
  "error": "Missing required field: id",
  "success": false
}
```

**HTTP Status Codes:**
- `200` - Job queued successfully
- `400` - Invalid request (missing fields, invalid format)
- `500` - Internal server error

---

### Enqueue Codeforces Job

Queue a Codeforces-only crawling job.

**Request:**
```http
POST /enqueue/cf
Content-Type: application/json

{
  "url": "https://codeforces.com/contest/2181",
  "outputKey": "problemlists/codeforces/contest/2181/cf.json"
}
```

**Request Body:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `url` | string | Yes | Codeforces contest or gym URL |
| `outputKey` | string | Yes | R2 storage key (path where data will be stored) |

**Supported URL formats:**
- `https://codeforces.com/contest/{id}`
- `https://codeforces.com/gym/{id}`
- `http://codeforces.com/contest/{id}` (auto-upgraded to HTTPS)

**Response (Success):**
```json
{
  "success": true,
  "jobId": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "message": "CF job queued",
  "statusUrl": "/job?id=7c9e6679-7425-40de-944b-e07fc1f90ae7"
}
```

**Response (Error):**
```json
{
  "error": "CF job missing payload.url",
  "success": false
}
```

**HTTP Status Codes:**
- `200` - Job queued successfully
- `400` - Invalid request (missing URL or outputKey)
- `500` - Internal server error

---

### Get Job Status

Check the status of a queued or completed job.

**Request:**
```http
GET /job?id=550e8400-e29b-41d4-a716-446655440000
```

**Query Parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `id` | string | Yes | Job ID (returned from `/enqueue` endpoints) |

**Response (Queued):**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "QUEUED",
  "type": "CONTEST",
  "createdAt": "2025-12-26T12:00:00.000Z",
  "message": "Job is queued and waiting to be processed"
}
```

**Response (Running):**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "RUNNING",
  "type": "CF",
  "createdAt": "2025-12-26T12:00:00.000Z",
  "startedAt": "2025-12-26T12:00:05.123Z",
  "message": "Job is currently being processed"
}
```

**Response (Done):**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "DONE",
  "type": "CF",
  "createdAt": "2025-12-26T12:00:00.000Z",
  "startedAt": "2025-12-26T12:00:05.123Z",
  "finishedAt": "2025-12-26T12:00:08.456Z",
  "outputKey": "problemlists/codeforces/contest/2181/cf.json",
  "outputUrl": "/obj/problemlists%2Fcodeforces%2Fcontest%2F2181%2Fcf.json"
}
```

**Response (Failed):**
```json
{
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "FAILED",
  "type": "CF",
  "createdAt": "2025-12-26T12:00:00.000Z",
  "startedAt": "2025-12-26T12:00:05.123Z",
  "finishedAt": "2025-12-26T12:00:08.456Z",
  "error": "Failed to fetch contest data: Network timeout"
}
```

**Response (Not Found):**
```json
{
  "error": "Job not found",
  "jobId": "invalid-job-id"
}
```

**Job Status Values:**

| Status | Description |
|--------|-------------|
| `QUEUED` | Job is in queue, waiting to be processed |
| `RUNNING` | Job is currently being executed |
| `DONE` | Job completed successfully |
| `FAILED` | Job failed with error |

**HTTP Status Codes:**
- `200` - Job found (check `status` field)
- `404` - Job not found
- `500` - Internal server error

---

### Retrieve Stored Object

Retrieve crawled contest data from R2 storage.

**Request:**
```http
GET /obj/problemlists%2Fcodeforces%2Fcontest%2F2181%2Fcf.json
```

**Path Parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `key` | string | Yes | URL-encoded R2 object key |

**Notes:**
- The `key` must be URL-encoded (e.g., `/` → `%2F`)
- The `outputUrl` from job status is already URL-encoded

**Response (Success):**
```json
{
  "id": "Codeforces > Contest > 2181",
  "category": ["Codeforces", "Contest"],
  "contestNum": "2181",
  "name": "2025-2026 ICPC, NERC, Northern Eurasia Finals",
  "problems": [
    {
      "id": "A",
      "title": "Alphabet City",
      "CF": "https://codeforces.com/contest/2181/problem/A",
      "statementUrl": "https://codeforces.com/contest/2181/problem/A",
      "submitUrl": "https://codeforces.com/contest/2181/submit",
      "statusUrl": "https://codeforces.com/contest/2181/my",
      "timeLimit": "2 seconds",
      "memoryLimit": "256 megabytes",
      "solvedCount": "x1234"
    }
  ],
  "link": {
    "statements": "https://codeforces.com/contest/2181/problems",
    "standing": "https://codeforces.com/contest/2181/standings",
    "CF": "https://codeforces.com/contest/2181"
  },
  "materials": [],
  "crawled_data": {},
  "questions": []
}
```

**Response (Not Found):**
```json
{
  "error": "Object not found in R2"
}
```

**HTTP Status Codes:**
- `200` - Object found and returned
- `404` - Object not found
- `500` - Internal server error

---

## Admin Endpoints

These endpoints require authentication via API token.

### Get Queue Status

Get current queue status and statistics.

**Request:**
```http
GET /queue/status?token=your-api-token
```

**Alternative (Bearer token):**
```http
GET /queue/status
Authorization: Bearer your-api-token
```

**Response:**
```json
{
  "queueLength": 5,
  "running": true,
  "totalJobs": 42,
  "stats": {
    "QUEUED": 5,
    "RUNNING": 1,
    "DONE": 30,
    "FAILED": 6
  }
}
```

**Response Fields:**

| Field | Type | Description |
|-------|------|-------------|
| `queueLength` | number | Number of jobs waiting in queue |
| `running` | boolean | Whether a job is currently executing |
| `totalJobs` | number | Total jobs (queued + running + completed) |
| `stats` | object | Job count by status |

**HTTP Status Codes:**
- `200` - Success
- `401` - Unauthorized (invalid or missing token)
- `500` - Internal server error

---

### List All Jobs

Get a list of all jobs (queued, running, completed, failed).

**Request:**
```http
GET /queue/list?token=your-api-token
```

**Alternative (Bearer token):**
```http
GET /queue/list
Authorization: Bearer your-api-token
```

**Response:**
```json
{
  "jobs": [
    {
      "jobId": "550e8400-e29b-41d4-a716-446655440000",
      "type": "CF",
      "status": "DONE",
      "createdAt": "2025-12-26T11:00:00.000Z",
      "startedAt": "2025-12-26T11:00:05.123Z",
      "finishedAt": "2025-12-26T11:00:08.456Z",
      "outputKey": "problemlists/codeforces/contest/2181/cf.json",
      "outputUrl": "/obj/problemlists%2Fcodeforces%2Fcontest%2F2181%2Fcf.json"
    },
    {
      "jobId": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
      "type": "CONTEST",
      "status": "RUNNING",
      "createdAt": "2025-12-26T12:00:00.000Z",
      "startedAt": "2025-12-26T12:00:05.123Z"
    },
    {
      "jobId": "a1b2c3d4-e5f6-4789-g0h1-i2j3k4l5m6n7",
      "type": "CF",
      "status": "QUEUED",
      "createdAt": "2025-12-26T12:05:00.000Z"
    }
  ],
  "total": 3
}
```

**Response Fields:**

| Field | Type | Description |
|-------|------|-------------|
| `jobs` | array | Array of job objects (all jobs) |
| `total` | number | Total number of jobs |

**Job Object Fields:**

See [Get Job Status](#get-job-status) for full job object schema.

**HTTP Status Codes:**
- `200` - Success
- `401` - Unauthorized (invalid or missing token)
- `500` - Internal server error

---

## Error Responses

All error responses follow this format:

```json
{
  "error": "Error message describing what went wrong",
  "success": false
}
```

**Common HTTP Status Codes:**

| Code | Meaning | Common Causes |
|------|---------|---------------|
| `400` | Bad Request | Missing required fields, invalid URL format |
| `401` | Unauthorized | Missing or invalid API token |
| `404` | Not Found | Job ID doesn't exist, R2 object not found |
| `500` | Internal Server Error | Unexpected error, R2 connection failure |

---

## Rate Limiting

**Current:** No rate limiting implemented.

**Future plans:**
- 100 requests/minute per IP for public endpoints
- 1000 requests/minute for admin endpoints (authenticated)
- 10,000 queued jobs maximum

---

## CORS

All endpoints support CORS with permissive settings:

```http
Access-Control-Allow-Origin: *
Access-Control-Allow-Methods: GET, POST, OPTIONS
Access-Control-Allow-Headers: Content-Type, Authorization
```

**Preflight requests:**
```http
OPTIONS /enqueue
```

Response:
```http
HTTP/1.1 204 No Content
Access-Control-Allow-Origin: *
Access-Control-Allow-Methods: GET, POST, OPTIONS
Access-Control-Allow-Headers: Content-Type, Authorization
Access-Control-Max-Age: 86400
```

---

## Usage Examples

### Example 1: Enqueue and Poll for Completion

**1. Enqueue job:**
```bash
curl -X POST https://your-worker.workers.dev/enqueue/cf \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://codeforces.com/contest/2181",
    "outputKey": "problemlists/codeforces/contest/2181/cf.json"
  }'
```

Response:
```json
{
  "success": true,
  "jobId": "abc123",
  "statusUrl": "/job?id=abc123"
}
```

**2. Poll job status (every 2 seconds):**
```bash
while true; do
  curl https://your-worker.workers.dev/job?id=abc123
  sleep 2
done
```

**3. When status is "DONE", fetch result:**
```bash
curl https://your-worker.workers.dev/obj/problemlists%2Fcodeforces%2Fcontest%2F2181%2Fcf.json
```

### Example 2: Full Contest Job

```bash
curl -X POST https://your-worker.workers.dev/enqueue \
  -H "Content-Type: application/json" \
  -d '{
    "id": "ICPC > World Finals > 2023",
    "name": "2023 ICPC World Finals",
    "cf_url": "https://codeforces.com/gym/104270"
  }'
```

### Example 3: Admin - Check Queue Status

```bash
curl "https://your-worker.workers.dev/queue/status?token=your-token"
```

Or with Bearer token:
```bash
curl https://your-worker.workers.dev/queue/status \
  -H "Authorization: Bearer your-token"
```

### Example 4: JavaScript Client

```javascript
class ContestCrawlerClient {
  constructor(baseUrl, apiToken = null) {
    this.baseUrl = baseUrl;
    this.apiToken = apiToken;
  }

  async enqueueCfJob(url, outputKey) {
    const response = await fetch(`${this.baseUrl}/enqueue/cf`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, outputKey })
    });
    return response.json();
  }

  async getJobStatus(jobId) {
    const response = await fetch(`${this.baseUrl}/job?id=${jobId}`);
    return response.json();
  }

  async pollUntilDone(jobId, intervalMs = 2000) {
    while (true) {
      const job = await this.getJobStatus(jobId);
      if (job.status === 'DONE' || job.status === 'FAILED') {
        return job;
      }
      await new Promise(resolve => setTimeout(resolve, intervalMs));
    }
  }

  async getObject(key) {
    const encodedKey = encodeURIComponent(key);
    const response = await fetch(`${this.baseUrl}/obj/${encodedKey}`);
    return response.json();
  }

  async getQueueStatus() {
    const headers = {};
    if (this.apiToken) {
      headers['Authorization'] = `Bearer ${this.apiToken}`;
    }
    const response = await fetch(`${this.baseUrl}/queue/status`, { headers });
    return response.json();
  }
}

// Usage
const client = new ContestCrawlerClient('https://your-worker.workers.dev');

const { jobId } = await client.enqueueCfJob(
  'https://codeforces.com/contest/2181',
  'problemlists/codeforces/contest/2181/cf.json'
);

const job = await client.pollUntilDone(jobId);
if (job.status === 'DONE') {
  const data = await client.getObject(job.outputKey);
  console.log(data);
}
```

---

## Changelog

### v1.0.0 (Current)

**Implemented:**
- POST /enqueue - Full contest job
- POST /enqueue/cf - Codeforces job
- GET /job - Job status
- GET /obj - R2 object retrieval
- GET /queue/status - Admin queue status
- GET /queue/list - Admin job list

**Planned for v1.1.0:**
- Rate limiting
- Webhook notifications
- Batch job submission
- Job cancellation endpoint

---

## Related Documentation

- [README.md](./README.md) - Overview and quick start
- [ARCHITECTURE.md](./ARCHITECTURE.md) - Architecture details
- [DEPLOYMENT.md](./DEPLOYMENT.md) - Deployment guide
- [DEVELOPMENT.md](./DEVELOPMENT.md) - Development patterns
