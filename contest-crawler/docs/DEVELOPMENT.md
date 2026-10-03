# Development Guide

This guide covers development patterns, code conventions, and best practices for the Contest Crawler.

## Development Setup

### Prerequisites

- Node.js 16+ and npm
- Wrangler CLI 4.54+
- Git
- Code editor (VS Code recommended)

### Initial Setup

```bash
# Clone repository
cd cloudflare/contest-crawler

# Install dependencies
npm install

# Start development server
wrangler dev
```

### Recommended VS Code Extensions

- **Cloudflare Workers** - Syntax highlighting and IntelliSense
- **ESLint** - Code linting
- **Prettier** - Code formatting

### Project Structure

```
cloudflare/contest-crawler/
├── src/
│   ├── index.js                  # Main Worker entry point & router
│   ├── durable/
│   │   └── JobQueueDO.js        # Durable Object for job queue
│   ├── crawlers/
│   │   └── codeforces.js        # Judge-specific crawlers
│   ├── jobs/
│   │   ├── processContestJob.js # Job processors
│   │   ├── processCfJob.js
│   │   └── runCfAndStore.js
│   └── utils/
│       ├── http.js               # HTTP helpers
│       └── misc.js               # Utility functions
├── docs/
│   ├── README.md                 # Overview
│   ├── ARCHITECTURE.md           # Architecture details
│   ├── API.md                    # API reference
│   ├── DEPLOYMENT.md             # Deployment guide
│   └── DEVELOPMENT.md            # This file
├── wrangler.toml                 # Worker configuration
└── package.json                  # Dependencies
```

## Code Conventions

### Module Organization

**Principle:** Separation of concerns

Each module has a single, well-defined responsibility:

| Module | Responsibility | Exports |
|--------|---------------|---------|
| `index.js` | HTTP routing, request/response handling | `default` (Worker fetch handler) |
| `JobQueueDO.js` | Job lifecycle, queue management | `JobQueueDO` class |
| `crawlers/*.js` | Judge-specific scraping logic | `crawl{Judge}Robust()` |
| `jobs/*.js` | Job processing orchestration | `process{Type}Job()` |
| `utils/http.js` | HTTP helpers (CORS, JSON, auth) | `jsonResponse()`, `withCORS()`, etc. |
| `utils/misc.js` | General utilities | `parseContestId()`, `slugifyPathSegment()`, etc. |

### Naming Conventions

**Files:**
- kebab-case for multi-word files: `process-contest-job.js`
- camelCase for class files: `JobQueueDO.js`

**Functions:**
- camelCase: `processContestJob()`, `parseContestId()`
- Descriptive names that indicate action: `fetchCodeforcesAPI()`, `deriveFilepath()`

**Variables:**
- camelCase: `contestId`, `outputKey`
- UPPER_SNAKE_CASE for constants: `API_TOKEN`, `CONTEST_BUCKET`

**Classes:**
- PascalCase: `JobQueueDO`

### Code Style

**ES6 Modules:**
```javascript
// ✅ Good - Named exports for clarity
export async function crawlCodeforces(url) { ... }

// ❌ Avoid - Default exports are less explicit
export default async function(url) { ... }
```

**Async/Await:**
```javascript
// ✅ Good - Use async/await throughout
async function fetchData() {
  const response = await fetch(url);
  const data = await response.json();
  return data;
}

// ❌ Avoid - Callbacks and Promise chains
function fetchData() {
  return fetch(url).then(r => r.json()).then(data => { ... });
}
```

**Error Handling:**
```javascript
// ✅ Good - Graceful degradation with error tracking
const errors = {};
try {
  apiData = await fetchAPI();
} catch (e) {
  errors.api = e.message;
}

// Return partial data with error info
return { ...apiData, errors };
```

**Input Validation:**
```javascript
// ✅ Good - Early validation with clear errors
if (!payload.url) {
  throw new Error("Missing required field: url");
}
if (!url.startsWith('http://') && !url.startsWith('https://')) {
  throw new Error("Invalid URL format");
}
```

## Development Workflow

### 1. Local Development

**Start dev server:**
```bash
wrangler dev
```

**In another terminal:**
```bash
# Test health endpoint
curl http://localhost:8787/

# Test job enqueueing
curl -X POST http://localhost:8787/enqueue/cf \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://codeforces.com/contest/2181",
    "outputKey": "test/cf.json"
  }'
```

### 2. Testing Changes

**Unit testing pattern (manual):**
```bash
# Create test file: tests/test-my-feature.js
node tests/test-my-feature.js
```

**Example test file:**
```javascript
// tests/test-crawler.js
import { crawlCodeforcesRobust } from '../src/crawlers/codeforces.js';

async function testCrawler() {
  console.log('Testing Codeforces crawler...');

  const url = 'https://codeforces.com/contest/2181';
  const result = await crawlCodeforcesRobust(url);

  console.log('Contest name:', result.name);
  console.log('Problems:', result.problems.length);
  console.log('Success:', result.problems.length > 0);
}

testCrawler().catch(console.error);
```

**Run test:**
```bash
node tests/test-crawler.js
```

### 3. Integration Testing

**Test full workflow:**
```bash
# 1. Enqueue job
JOB_ID=$(curl -X POST http://localhost:8787/enqueue/cf \
  -H "Content-Type: application/json" \
  -d '{"url": "https://codeforces.com/contest/2181", "outputKey": "test/cf.json"}' \
  | jq -r '.jobId')

echo "Job ID: $JOB_ID"

# 2. Poll until done
while true; do
  STATUS=$(curl -s "http://localhost:8787/job?id=$JOB_ID" | jq -r '.status')
  echo "Status: $STATUS"
  if [ "$STATUS" = "DONE" ] || [ "$STATUS" = "FAILED" ]; then
    break
  fi
  sleep 2
done

# 3. Fetch result
curl "http://localhost:8787/job?id=$JOB_ID" | jq .

# 4. Get crawled data
curl "http://localhost:8787/obj/test%2Fcf.json" | jq .
```

### 4. Debugging

**Console logging:**
```javascript
// In worker code
console.log('Processing job:', jobId);
console.error('Failed to fetch:', error);

// View in terminal running `wrangler dev`
```

**Wrangler tail (production):**
```bash
# View live logs from deployed worker
wrangler tail

# Filter by status
wrangler tail --status error

# Filter by method
wrangler tail --method POST
```

**Inspect Durable Object state:**
```javascript
// In JobQueueDO.js
async fetch(request) {
  const url = new URL(request.url);

  // Debug endpoint
  if (url.pathname === '/debug') {
    const jobs = await this.ctx.storage.get('jobs') || new Map();
    const queue = await this.ctx.storage.get('queue') || [];
    return jsonResponse({
      queueLength: queue.length,
      totalJobs: jobs.size,
      jobs: Array.from(jobs.values())
    });
  }
  // ...
}
```

## Adding New Features

### Example: Add QOJ Crawler

**1. Create crawler file:**
```javascript
// src/crawlers/qoj.js

/**
 * Crawl QOJ contest and return structured data
 * @param {string} url - QOJ contest URL (https://qoj.ac/contest/{id})
 * @param {object} credentials - {username, password} for authentication
 * @returns {Promise<object>} Contest data
 */
export async function crawlQOJRobust(url, credentials) {
  const errors = {};
  const contestId = extractContestId(url);

  let contestData = {
    id: `QOJ > Contest > ${contestId}`,
    category: ['QOJ', 'Contest'],
    contestNum: contestId,
    problems: [],
    link: {},
    errors
  };

  try {
    // Authenticate
    const session = await authenticateQOJ(credentials);

    // Fetch contest page
    const html = await fetch(url, {
      headers: { Cookie: session.cookie }
    }).then(r => r.text());

    // Parse contest data
    const parsed = parseQOJContest(html);
    contestData = { ...contestData, ...parsed };

  } catch (e) {
    errors.qoj = e.message;
  }

  return contestData;
}

function extractContestId(url) {
  const match = url.match(/\/contest\/(\d+)/);
  if (!match) throw new Error('Invalid QOJ URL');
  return match[1];
}

function parseQOJContest(html) {
  // Parse HTML and extract contest data
  // ...
}

async function authenticateQOJ(credentials) {
  // Authenticate with QOJ
  // ...
}
```

**2. Create job processor:**
```javascript
// src/jobs/processQojJob.js
import { runQojAndStore } from './runQojAndStore.js';

/**
 * QOJ-only queued job
 * payload: { url: "<qoj url>", outputKey: "<r2 key>", credentials: {...} }
 */
export async function processQojJob(payload, env) {
  const url = payload?.url;
  const outputKey = payload?.outputKey;
  const credentials = payload?.credentials;

  if (!url) throw new Error("QOJ job missing payload.url");
  if (!outputKey) throw new Error("QOJ job missing payload.outputKey");
  if (!credentials) throw new Error("QOJ job missing credentials");

  const { outputUrl } = await runQojAndStore(url, outputKey, credentials, env);
  return { outputKey, outputUrl };
}
```

**3. Add route in index.js:**
```javascript
// src/index.js

// In router
if (url.pathname === '/enqueue/qoj' && request.method === 'POST') {
  const payload = await request.json();
  const jobId = crypto.randomUUID();

  await queue.enqueue(jobId, 'QOJ', payload);

  return jsonResponse({
    success: true,
    jobId,
    message: 'QOJ job queued',
    statusUrl: `/job?id=${jobId}`
  });
}
```

**4. Update job processor dispatcher:**
```javascript
// src/durable/JobQueueDO.js

async processJob(jobId) {
  const job = this.jobs.get(jobId);

  try {
    job.status = 'RUNNING';
    job.startedAt = new Date().toISOString();

    let result;
    if (job.type === 'CONTEST') {
      result = await processContestJob(job.payload, this.env);
    } else if (job.type === 'CF') {
      result = await processCfJob(job.payload, this.env);
    } else if (job.type === 'QOJ') {
      result = await processQojJob(job.payload, this.env);  // Add this
    }

    // ...
  }
}
```

**5. Test:**
```bash
curl -X POST http://localhost:8787/enqueue/qoj \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://qoj.ac/contest/1234",
    "outputKey": "test/qoj.json",
    "credentials": {
      "username": "test",
      "password": "test123"
    }
  }'
```

## Working with Durable Objects

### Understanding Durable Objects

**Key concepts:**
- **Single instance** - Only one instance exists globally for a given ID
- **Strong consistency** - All operations are serialized
- **Persistent storage** - SQLite-backed, survives Worker restarts
- **Alarm API** - Scheduled execution for background tasks

### Storage Operations

**Basic storage API:**
```javascript
// Write
await this.ctx.storage.put('key', value);
await this.ctx.storage.put({ key1: value1, key2: value2 });

// Read
const value = await this.ctx.storage.get('key');
const values = await this.ctx.storage.get(['key1', 'key2']);

// Delete
await this.ctx.storage.delete('key');

// List keys
const keys = await this.ctx.storage.list();
```

**Working with Maps:**
```javascript
// JobQueueDO pattern
async enqueue(jobId, type, payload) {
  const jobs = await this.ctx.storage.get('jobs') || new Map();
  const queue = await this.ctx.storage.get('queue') || [];

  jobs.set(jobId, { jobId, type, status: 'QUEUED', payload });
  queue.push(jobId);

  await this.ctx.storage.put('jobs', jobs);
  await this.ctx.storage.put('queue', queue);
}
```

**Alarm API:**
```javascript
// Schedule alarm
await this.ctx.storage.setAlarm(Date.now() + 1000);  // 1 second from now

// Handle alarm
async alarm() {
  console.log('Alarm triggered!');
  await this.processNextJob();

  // Schedule next alarm if needed
  if (this.queue.length > 0) {
    await this.ctx.storage.setAlarm(Date.now());
  }
}
```

### Best Practices

**1. Minimize storage operations:**
```javascript
// ❌ Bad - Multiple storage writes
await this.ctx.storage.put('job1', data1);
await this.ctx.storage.put('job2', data2);
await this.ctx.storage.put('job3', data3);

// ✅ Good - Batch write
await this.ctx.storage.put({
  job1: data1,
  job2: data2,
  job3: data3
});
```

**2. Handle concurrent requests:**
```javascript
// ✅ Good - Use flags to prevent race conditions
async enqueue(jobId, type, payload) {
  const running = await this.ctx.storage.get('running');
  if (!running) {
    // Start processing immediately
    await this.ctx.storage.setAlarm(Date.now());
  }
  // Queue is handled automatically
}
```

**3. Error recovery:**
```javascript
async processJob(jobId) {
  try {
    // Process job
  } catch (e) {
    // Mark as failed, continue with next job
    job.status = 'FAILED';
    job.error = e.message;
    await this.ctx.storage.put('jobs', this.jobs);

    // Don't let one failure stop the queue
    await this.processNextJob();
  }
}
```

## Working with R2

### Basic Operations

**Put object:**
```javascript
await env.CONTEST_BUCKET.put(key, JSON.stringify(data), {
  httpMetadata: {
    contentType: 'application/json'
  }
});
```

**Get object:**
```javascript
const obj = await env.CONTEST_BUCKET.get(key);
if (obj === null) {
  throw new Error('Object not found');
}
const data = await obj.json();
```

**List objects:**
```javascript
const list = await env.CONTEST_BUCKET.list({
  prefix: 'problemlists/codeforces/',
  limit: 1000
});

for (const object of list.objects) {
  console.log(object.key, object.size);
}
```

**Delete object:**
```javascript
await env.CONTEST_BUCKET.delete(key);
```

### Best Practices

**1. Use consistent key naming:**
```javascript
// ✅ Good - Hierarchical, predictable
const key = `problemlists/${category}/${year}/contest.json`;

// ❌ Bad - Flat, unpredictable
const key = `${contestId}_${Date.now()}.json`;
```

**2. Set appropriate metadata:**
```javascript
await env.CONTEST_BUCKET.put(key, data, {
  httpMetadata: {
    contentType: 'application/json',
    cacheControl: 'public, max-age=3600'
  },
  customMetadata: {
    contestId: 'ICPC > World Finals > 2023',
    crawledAt: new Date().toISOString()
  }
});
```

**3. Handle large objects:**
```javascript
// For large JSON files
const chunks = [];
const reader = obj.body.getReader();

while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  chunks.push(value);
}

const data = JSON.parse(Buffer.concat(chunks).toString());
```

## Performance Optimization

### 1. Parallel Requests

**Fetch multiple sources concurrently:**
```javascript
// ✅ Good - Parallel
const [apiData, htmlData] = await Promise.all([
  fetchAPI(url),
  fetchHTML(url)
]);

// ❌ Bad - Sequential
const apiData = await fetchAPI(url);
const htmlData = await fetchHTML(url);
```

### 2. Minimize CPU Time

**Cloudflare Workers bill by CPU time, not wall time.**

```javascript
// ✅ Good - Lazy parsing
let parsedHTML;
if (needHTMLData) {
  parsedHTML = parseHTML(html);
}

// ❌ Bad - Parse everything upfront
const parsedHTML = parseHTML(html);
```

### 3. Use Edge Caching

**Cache R2 responses:**
```javascript
const cacheKey = new Request(url, { method: 'GET' });
const cache = caches.default;

// Check cache first
let response = await cache.match(cacheKey);
if (response) {
  return response;
}

// Fetch from R2
const obj = await env.CONTEST_BUCKET.get(key);
response = new Response(obj.body, {
  headers: {
    'Content-Type': 'application/json',
    'Cache-Control': 'public, max-age=3600'
  }
});

// Store in cache
await cache.put(cacheKey, response.clone());
return response;
```

### 4. Optimize Data Structures

**Store only essential data in Durable Object:**
```javascript
// ✅ Good - Minimal metadata
{
  jobId: '...',
  status: 'DONE',
  outputKey: 'problemlists/cf/2181/cf.json'
}

// ❌ Bad - Duplicate large data
{
  jobId: '...',
  status: 'DONE',
  outputKey: '...',
  contestData: { /* 500KB JSON */ }
}
```

## Error Handling Patterns

### Graceful Degradation

**Crawlers should work with partial data:**
```javascript
const errors = {};
let apiData = null;
let htmlData = null;

// Try API
try {
  apiData = await fetchAPI(url);
} catch (e) {
  errors.api = e.message;
}

// Try HTML (even if API failed)
try {
  htmlData = await fetchHTML(url);
} catch (e) {
  errors.html = e.message;
}

// Merge available data
const result = mergeData(apiData, htmlData);
result.errors = errors;

// Fail only if both sources failed
if (!apiData && !htmlData) {
  throw new Error('All sources failed');
}

return result;
```

### User-Friendly Errors

**Provide actionable error messages:**
```javascript
// ✅ Good - Clear, actionable
if (!url.startsWith('https://codeforces.com/')) {
  throw new Error('Invalid Codeforces URL. Expected format: https://codeforces.com/contest/{id}');
}

// ❌ Bad - Vague
if (invalid) {
  throw new Error('Invalid input');
}
```

## Testing Guidelines

### Manual Testing Checklist

Before deploying:

- [ ] Test health endpoint (`GET /`)
- [ ] Test enqueueing jobs (`POST /enqueue/cf`)
- [ ] Test job status (`GET /job?id=...`)
- [ ] Test R2 retrieval (`GET /obj/...`)
- [ ] Test admin endpoints (`GET /queue/status`)
- [ ] Test error cases (invalid URL, missing fields)
- [ ] Test with real contest URLs
- [ ] Check logs for errors (`wrangler tail`)

### Integration Testing

**Test full workflow:**
```bash
# See cloudflare/contest-crawler/docs/DEVELOPMENT.md → Integration Testing
```

### Load Testing

**Simple load test:**
```bash
# Enqueue 100 jobs
for i in {1..100}; do
  curl -X POST http://localhost:8787/enqueue/cf \
    -H "Content-Type: application/json" \
    -d "{\"url\": \"https://codeforces.com/contest/$i\", \"outputKey\": \"test/$i.json\"}" &
done
wait

# Check queue status
curl "http://localhost:8787/queue/status?token=your-token"
```

## Debugging Tips

### Common Issues

**Issue: "Internal error: worker does not export a Durable Object class named 'JobQueueDO'"**

**Solution:**
Ensure `JobQueueDO` is exported in `src/durable/JobQueueDO.js`:
```javascript
export class JobQueueDO { ... }
```

**Issue: Jobs stuck in RUNNING**

**Debug:**
```javascript
// Add logging in JobQueueDO.processJob()
console.log('Processing job:', jobId);
console.log('Job payload:', job.payload);

// Check if processJob completes
console.log('Job completed:', jobId);
```

**Issue: R2 object not found**

**Debug:**
```bash
# List R2 objects
wrangler r2 object list ps-checklist-data

# Check exact key
wrangler r2 object get ps-checklist-data/your-key
```

### Debugging Workflow

1. **Check logs:**
   ```bash
   wrangler tail --status error
   ```

2. **Add debug endpoints:**
   ```javascript
   if (url.pathname === '/debug/jobs') {
     return jsonResponse({ jobs: Array.from(this.jobs.values()) });
   }
   ```

3. **Test in isolation:**
   ```javascript
   // Test crawler separately
   node tests/test-cf-crawler.js
   ```

4. **Use wrangler dev --remote:**
   ```bash
   # Test against production R2/DO
   wrangler dev --remote
   ```

## Contributing Guidelines

### Pull Request Checklist

- [ ] Code follows existing conventions
- [ ] Added JSDoc comments for new functions
- [ ] Tested locally with `wrangler dev`
- [ ] No hardcoded secrets (use environment variables)
- [ ] Updated documentation if adding new features
- [ ] Error handling implemented
- [ ] Logs added for debugging

### Code Review Focus

When reviewing:
- Check for proper error handling
- Verify input validation
- Ensure no blocking operations in hot path
- Check for proper resource cleanup
- Verify CORS headers on new endpoints

## Related Documentation

- [README.md](./README.md) - Overview and quick start
- [ARCHITECTURE.md](./ARCHITECTURE.md) - Architecture details
- [API.md](./API.md) - API reference
- [DEPLOYMENT.md](./DEPLOYMENT.md) - Deployment guide
