# Architecture Documentation

## Overview

The Contest Crawler is built on Cloudflare's serverless infrastructure, leveraging Workers, Durable Objects, and R2 Storage to create a fast, scalable, and cost-effective crawling system.

## Core Technologies

### Cloudflare Workers

**Serverless JavaScript runtime** that runs on Cloudflare's global edge network.

- Executes code close to users (low latency)
- Auto-scales based on demand
- Zero cold start times
- V8 isolates (faster than containers)
- No server management required

### Cloudflare Durable Objects

**Persistent, strongly-consistent storage** for stateful applications.

- Each Durable Object is a single instance (no race conditions)
- SQLite-backed storage (transactional)
- Alarm API for scheduled execution
- Perfect for job queues

### Cloudflare R2

**S3-compatible object storage** without egress fees.

- Zero-cost data transfer within Cloudflare network
- Global replication
- S3-compatible API
- Ideal for storing crawled contest data

## System Architecture

### High-Level Data Flow

```
┌─────────────────┐
│   HTTP Client   │
│  (POST /enqueue)│
└────────┬────────┘
         │
         ▼
┌─────────────────────────────────┐
│  Worker (index.js)              │
│  ┌───────────────────────────┐  │
│  │  Router & Auth Middleware │  │
│  └───────────┬───────────────┘  │
│              │                   │
│              ▼                   │
│  ┌───────────────────────────┐  │
│  │  JOB_QUEUE (Binding)      │  │
│  │  → Durable Object ID      │  │
│  └───────────┬───────────────┘  │
└──────────────┼───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  JobQueueDO (Durable Object)     │
│  ┌────────────────────────────┐  │
│  │  SQLite Storage            │  │
│  │  - jobs map                │  │
│  │  - queue array             │  │
│  │  - running flag            │  │
│  └────────────────────────────┘  │
│  ┌────────────────────────────┐  │
│  │  Alarm API                 │  │
│  │  - Sequential processing   │  │
│  └────────────────────────────┘  │
└──────────────┬───────────────────┘
               │
               ▼
┌──────────────────────────────────┐
│  Job Processors (jobs/)          │
│  ┌────────────────────────────┐  │
│  │  processContestJob.js      │  │
│  │  processCfJob.js           │  │
│  │  runCfAndStore.js          │  │
│  └────────────┬───────────────┘  │
└────────────────┼───────────────────┘
                 │
                 ▼
┌──────────────────────────────────┐
│  Crawlers (crawlers/)            │
│  ┌────────────────────────────┐  │
│  │  codeforces.js             │  │
│  │  - API fetch               │  │
│  │  - HTML scraping           │  │
│  │  - Data merging            │  │
│  └────────────┬───────────────┘  │
└────────────────┼───────────────────┘
                 │
                 ▼
┌──────────────────────────────────┐
│  R2 Storage (CONTEST_BUCKET)     │
│  - problemlists/.../cf.json      │
│  - problemlists/.../contest.json │
└──────────────────────────────────┘
```

### Component Responsibilities

#### 1. Worker Router (src/index.js)

**Responsibilities:**
- HTTP request routing
- Authentication (API token validation)
- CORS handling
- Response formatting

**Routes:**
- `POST /enqueue` → Full contest job
- `POST /enqueue/cf` → Codeforces-only job
- `GET /job?id={jobId}` → Job status check
- `GET /obj/{key}` → R2 object retrieval
- `GET /queue/status` → Admin: queue status
- `GET /queue/list` → Admin: list jobs

**Key Pattern:**
```javascript
// Route to Durable Object
const id = env.JOB_QUEUE.idFromName("main-queue");
const stub = env.JOB_QUEUE.get(id);
const response = await stub.fetch(request);
```

#### 2. Job Queue (src/durable/JobQueueDO.js)

**Responsibilities:**
- Job lifecycle management (QUEUED → RUNNING → DONE/FAILED)
- Sequential job execution
- Persistent state storage
- Alarm-based processing

**Storage Schema:**
```javascript
{
  jobs: Map<jobId, Job>,
  queue: Array<jobId>,
  running: boolean
}

Job = {
  jobId: string,
  type: "CONTEST" | "CF",
  status: "QUEUED" | "RUNNING" | "DONE" | "FAILED",
  createdAt: ISO timestamp,
  startedAt: ISO timestamp,
  finishedAt: ISO timestamp,
  outputKey: string,
  outputUrl: string,
  error: string,
  payload: object
}
```

**Processing Flow:**
```javascript
// 1. enqueue() adds job to queue
jobs.set(jobId, {status: "QUEUED", ...});
queue.push(jobId);

// 2. setAlarm(Date.now()) schedules processing
await this.ctx.storage.setAlarm(Date.now());

// 3. alarm() triggered automatically
async alarm() {
  const jobId = queue.shift();
  await processJob(jobId);
  if (queue.length > 0) {
    await this.ctx.storage.setAlarm(Date.now());
  }
}
```

**Concurrency Control:**
- Only one job runs at a time (`running` flag)
- Prevents race conditions in external APIs
- Ensures predictable resource usage

#### 3. Job Processors (src/jobs/)

**processContestJob.js** - Full contest processing

**Input:**
```javascript
{
  id: "ICPC > Regionals > NWERC > 2020",  // Contest ID
  name: "2020 NWERC",                      // Contest name
  cf_url: "https://codeforces.com/gym/...",
  qoj_url: "https://qoj.ac/contest/...",
  filepath: "problemlists/icpc/regionals/nwerc/2020/"  // optional
}
```

**Flow:**
1. Derive filepath from ID if not provided
2. Build skeleton `contest.json`
3. If `cf_url`: crawl CF and merge data
4. If `qoj_url`: crawl QOJ and merge data (future)
5. Store merged `contest.json` in R2

**processCfJob.js** - Codeforces-only job

**Input:**
```javascript
{
  url: "https://codeforces.com/contest/2181",
  outputKey: "problemlists/codeforces/contest/2181/cf.json"
}
```

**Flow:**
1. Normalize CF URL
2. Call `runCfAndStore()`
3. Store `cf.json` in R2

**runCfAndStore.js** - Shared CF crawler helper

Shared logic for CF crawling + R2 storage.

#### 4. Codeforces Crawler (src/crawlers/codeforces.js)

**Dual-source data aggregation:**

**Source 1: Codeforces API**
```
GET https://codeforces.com/api/contest.standings?contestId={id}&from=1&count=1
```

Returns:
- Contest name
- Problem list (IDs, titles)
- Contest phase/duration

**Source 2: HTML Scraping**
```
GET https://codeforces.com/contest/{id}
```

Extracts:
- Time/memory limits (from problem table)
- Solved counts
- Contest materials (PDFs, editorials)
- Questions section

**Merge Strategy:**
```javascript
// API data (base)
{
  id, contestNum, name, problems: [{id, title}]
}

// + HTML data (enhancement)
{
  problems: [{timeLimit, memoryLimit, solvedCount}],
  materials: [...],
  crawled_data: {pdf_key: url},
  questions: [...]
}

// = Complete contest data
```

**Robustness:**
- Works with API-only if HTML fails
- Graceful error handling (`errors.api`, `errors.html`)
- URL normalization (protocol-relative URLs)

**Output Format:**
```json
{
  "id": "Codeforces > Contest > 2181",
  "category": ["Codeforces", "Contest"],
  "contestNum": "2181",
  "name": "Contest Name",
  "problems": [
    {
      "id": "A",
      "title": "Problem Title",
      "CF": "https://codeforces.com/contest/2181/problem/A",
      "statementUrl": "...",
      "submitUrl": "...",
      "statusUrl": "...",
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
  "materials": [/* raw material objects */],
  "crawled_data": {
    "cf-problem-statements.pdf": "https://...",
    "cf-editorial.pdf": "https://..."
  },
  "questions": [/* Q&A array */]
}
```

## Key Design Decisions

### 1. Why Durable Objects for Queue?

**Alternatives considered:**
- Cloudflare Queues (producer/consumer model)
- External queue service (AWS SQS, RabbitMQ)
- Simple in-memory queue

**Why Durable Objects:**
- ✅ Persistent storage (survives Worker restarts)
- ✅ Strong consistency (single instance, no race conditions)
- ✅ Alarm API (automatic job processing)
- ✅ No external dependencies
- ✅ Free tier generous (1M requests/day)

### 2. Why R2 for Storage?

**Alternatives considered:**
- Cloudflare KV (key-value store)
- External storage (AWS S3, Google Cloud Storage)
- Durable Object storage

**Why R2:**
- ✅ Zero egress fees within Cloudflare network
- ✅ S3-compatible API (familiar, well-documented)
- ✅ No size limits (KV has 25MB limit)
- ✅ Perfect for large JSON files
- ✅ Public read access via Worker

### 3. Why Sequential Job Processing?

**Alternatives considered:**
- Parallel job execution
- Batch processing

**Why Sequential:**
- ✅ Avoids rate limiting (CF API has limits)
- ✅ Predictable resource usage
- ✅ Simpler error handling
- ✅ Easier debugging (linear execution)
- ❌ Slower overall throughput (acceptable trade-off)

**Future optimization:** Add concurrency limit (e.g., 3 parallel jobs)

### 4. Filepath Derivation Strategy

**Problem:** How to map contest ID to filesystem path?

**Solution:** Automatic derivation from contest ID

```javascript
// ID: "ICPC > Regionals > NWERC > 2020"
// 1. Split by " > " → ["ICPC", "Regionals", "NWERC", "2020"]
// 2. Detect year (4-digit number) → "2020"
// 3. Slugify parts → ["icpc", "regionals", "nwerc"]
// 4. Build path → "problemlists/icpc/regionals/nwerc/2020/"
```

**Benefits:**
- ✅ No manual filepath input required
- ✅ Consistent naming convention
- ✅ Supports hierarchical contest trees
- ✅ Manual override still possible

## The Cloudflare Moat Advantage

### Problem: Bot Detection

Codeforces (and many competitive programming sites) use Cloudflare's anti-bot protection:
- Challenge pages (CAPTCHA)
- JavaScript challenges
- Fingerprinting
- IP reputation checks

Traditional solutions (Selenium, Puppeteer) are:
- ❌ Slow (30-60 seconds per contest)
- ❌ Unreliable (~80% success rate)
- ❌ Resource-intensive (full Chrome browser)
- ❌ Fragile (frequent breakage)

### Solution: Cloudflare-to-Cloudflare Trust

**When Cloudflare Workers make requests to Cloudflare-protected sites:**

```
Cloudflare Worker (your code)
      ↓
CF Edge Network (internal routing)
      ↓
CF Edge Network (Codeforces' edge)
      ↓
Codeforces Origin Server
```

**Key advantages:**
- ✅ Requests route through CF internal network (edge-to-edge)
- ✅ CF recognizes traffic as **trusted** (same infrastructure)
- ✅ Bypasses bot detection automatically
- ✅ **100% success rate** without browser automation
- ✅ **2-5 second response times** (vs 30-60 seconds)

**Cannot be replicated on:**
- AWS Lambda → Cloudflare (different infrastructure)
- Google Cloud Functions → Cloudflare (different infrastructure)
- Traditional servers → Cloudflare (untrusted IPs)

### Verification

See `/workers/CLOUDFLARE-ADVANTAGE-ANALYSIS.md` for:
- Detailed technical analysis
- Performance benchmarks
- Success rate comparisons
- Network routing diagrams

## Scalability Considerations

### Current Architecture

- **Single Durable Object instance** for job queue
- **Sequential job processing** (one at a time)
- **No rate limiting** on job submission

### Scaling Limits

**Durable Object limits:**
- 1,000 requests/second per object
- 128 MB memory per object
- 10,000 stored keys per object

**Current capacity:**
- ~10,000 queued jobs (1 job ≈ 1KB stored state)
- ~720 jobs/hour (5 sec/job × 3600 sec)
- ~17,000 jobs/day

### Scaling Strategies

**Horizontal scaling (multiple queues):**
```javascript
// Partition by judge type
const queueId = env.JOB_QUEUE.idFromName(`queue-${judgeType}`);
```

**Parallel processing:**
```javascript
// Run N jobs concurrently
const maxConcurrency = 3;
const runningJobs = new Set();
```

**Rate limiting:**
```javascript
// Limit job submission
if (queue.length > 10000) {
  return jsonResponse({error: "Queue full"}, 429);
}
```

## Error Handling Strategy

### Graceful Degradation

**Codeforces crawler:**
- API fails → Continue with HTML-only data
- HTML fails → Continue with API-only data
- Both fail → Return error with partial data

**Job processing:**
- Job fails → Mark as FAILED, store error message
- Job queue continues → Next job starts automatically
- No cascading failures → Each job isolated

### Error Tracking

**Per-source error tracking:**
```javascript
const errors = {};
try {
  // Fetch API data
} catch (e) {
  errors.api = e.message;
}
```

**Job-level error storage:**
```javascript
{
  jobId: "...",
  status: "FAILED",
  error: "Failed to fetch contest data: Network timeout",
  finishedAt: "2025-12-26T12:00:03.456Z"
}
```

### Retry Strategy

**Current:** No automatic retries (fail fast)

**Future improvements:**
- Retry on transient errors (network timeout)
- Exponential backoff
- Max retry count (3)
- Different strategies per error type

## Security Considerations

### Authentication

**Admin endpoints** require API token:
- `/queue/status?token=...`
- `/queue/list?token=...`

**Token validation:**
```javascript
const token = url.searchParams.get('token') ||
              request.headers.get('Authorization')?.replace('Bearer ', '');

if (token !== env.API_TOKEN) {
  return jsonResponse({error: 'Unauthorized'}, 401);
}
```

**Best practices:**
- ✅ Long random token (32+ characters)
- ✅ Stored in environment variable (not code)
- ✅ Support both query param and Bearer token
- ❌ No token rotation (future improvement)

### CORS

**Permissive CORS** for public endpoints:
```javascript
{
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization'
}
```

**Rationale:**
- Public API for reading contest data
- No sensitive user data
- Authentication for write operations only

### Input Validation

**URL validation:**
```javascript
if (!url.startsWith('http://') && !url.startsWith('https://')) {
  throw new Error('Invalid URL');
}
```

**Required field checks:**
```javascript
if (!payload.url) throw new Error("Missing required field: url");
if (!payload.outputKey) throw new Error("Missing required field: outputKey");
```

**Future improvements:**
- URL allowlist (only known judges)
- Path traversal prevention
- Rate limiting per IP

## Performance Optimization

### 1. Parallel Requests

**Codeforces crawler:**
```javascript
// Fetch API and HTML in parallel
const [apiData, htmlData] = await Promise.all([
  fetchCodeforcesAPI(contestId),
  fetchCodeforcesHTML(url)
]);
```

**Benefit:** 2x faster than sequential (1-2s vs 2-4s)

### 2. Minimal Data Transfer

**Store only essential data in Durable Object:**
```javascript
// Store job metadata only (not full contest data)
{
  jobId, status, createdAt, outputKey, outputUrl
}
```

**Benefit:** Reduces storage I/O, faster queue operations

### 3. Edge Caching

**R2 object retrieval** automatically cached at edge:
```javascript
// First request: fetch from R2 (slow)
// Subsequent requests: serve from edge cache (fast)
return env.CONTEST_BUCKET.get(key);
```

**Benefit:** Sub-100ms response times for cached objects

### 4. Lazy HTML Parsing

**Parse HTML only when needed:**
```javascript
// Only parse if materials/questions needed
if (needMaterials || needQuestions) {
  const $ = parseHTML(html);
  // Extract data
}
```

**Benefit:** Saves CPU time for API-only requests

## Future Architecture Plans

### 1. Multi-Judge Support

**Add QOJ, BOJ, OJ.UZ crawlers:**
```javascript
// src/crawlers/qoj.js
export async function crawlQOJ(url, credentials) { ... }

// src/crawlers/boj.js
export async function crawlBOJ(url) { ... }
```

**processContestJob.js orchestrates:**
```javascript
if (payload.cf_url) await crawlCF(payload.cf_url);
if (payload.qoj_url) await crawlQOJ(payload.qoj_url);
if (payload.boj_url) await crawlBOJ(payload.boj_url);

// Merge all sources into contest.json
const merged = mergeSources(cfData, qojData, bojData);
```

### 2. PDF Download Support

**Challenge:** Cloudflare Workers can't run Chrome/Puppeteer

**Solutions:**
- **Cloudflare Browser Rendering API** (paid service)
- **External service** (AWS Lambda with Puppeteer)
- **Hybrid approach** (Worker for data, Lambda for PDFs)

### 3. Contest Tree Updates

**Integrate with existing workflow:**
```javascript
// After successful contest job
await updateContestTree(contestId, category, year);
await updateContestListJson(contestMetadata);
```

**Storage:**
- `contestlist.json` in R2
- `contesttree.json` in R2
- Merge back to git repository (via GitHub API)

### 4. Webhook Integration

**Notify external systems:**
```javascript
// After job completion
await fetch(env.WEBHOOK_URL, {
  method: 'POST',
  body: JSON.stringify({
    jobId, status, outputUrl
  })
});
```

**Use cases:**
- Trigger frontend rebuild
- Send Slack notification
- Update monitoring dashboard

## Related Documentation

- [README.md](./README.md) - Overview and quick start
- [API.md](./API.md) - API endpoint reference
- [DEPLOYMENT.md](./DEPLOYMENT.md) - Deployment guide
- [DEVELOPMENT.md](./DEVELOPMENT.md) - Development patterns
