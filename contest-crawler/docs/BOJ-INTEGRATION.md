# BOJ (Baekjoon Online Judge) Integration

This document describes the BOJ crawler integration in the contest-crawler system.

## Overview

The BOJ integration crawls contest/category data from [Baekjoon Online Judge](https://www.acmicpc.net), a popular competitive programming platform in South Korea. Unlike QOJ, BOJ requires **no authentication** - all contest data is publicly accessible.

## Features

- ✅ **No authentication required** - Public data access
- ✅ **English language forcing** - Automatically requests English version of pages
- ✅ **Category/Contest crawling** - Extracts problem sets from category pages
- ✅ **Problem metadata** - Extracts letter, number, title, and link for each problem
- ✅ **PDF attachment detection** - Finds and stores PDF links (statements, editorials)
- ✅ **Error handling** - Graceful degradation with error reporting

## BOJ URL Patterns

### Category Detail Pages
```
https://www.acmicpc.net/category/detail/{categoryId}
```

Examples:
- `https://www.acmicpc.net/category/detail/1161` - ICPC Asia Jakarta Regional 2024
- `https://www.acmicpc.net/category/detail/3001` - Example category

### English Language Forcing

The crawler automatically converts URLs to request English content:
```
Original: https://www.acmicpc.net/category/detail/1161
Englified: https://www.acmicpc.net/lang?lang=1&next=/category/detail/1161
```

This ensures consistent English-language output even when the page defaults to Korean.

## Data Flow

### 1. Standalone BOJ Job

```
POST /enqueue/boj
{
  "url": "https://www.acmicpc.net/category/detail/1161",
  "outputKey": "test/boj.json"
}
```

**Process:**
1. Job queued in Durable Object
2. `processBojJob()` called when job runs
3. `runBojAndStore()` executes crawler
4. `crawlBOJRobust()` fetches and parses HTML
5. `boj.json` stored in R2 bucket

**Output (`boj.json`):**
```json
{
  "id": "BOJ > Category > 1161",
  "category": ["BOJ", "Category"],
  "categoryId": "1161",
  "name": "BOJ Category 1161",
  "problems": [
    {
      "number": "9377",
      "letter": "A",
      "title": "String LD",
      "link": "https://www.acmicpc.net/problem/9377",
      "BOJ": "https://www.acmicpc.net/problem/9377"
    }
    // ... more problems
  ],
  "link": {
    "BOJ": "https://www.acmicpc.net/category/detail/1161"
  },
  "crawled_data": {
    "boj-statements.pdf": "https://www.acmicpc.net/...",
    "boj-editorials.pdf": "https://www.acmicpc.net/..."
  },
  "source": "boj",
  "sourceUrl": "https://www.acmicpc.net/category/detail/1161"
}
```

### 2. Contest Job with BOJ

```
POST /enqueue
{
  "id": "ICPC > Asia Jakarta > 2024",
  "boj_url": "https://www.acmicpc.net/category/detail/1161",
  "official_url": "...",
  "statements_url": "...",
  "editorials_url": "..."
}
```

**Process:**
1. Contest job queued
2. `processContestJob()` runs
3. BOJ crawler stores `boj.json`
4. `applyUpdateByBOJ()` merges data into `contest.json`

**Merge Behavior (from Python `update_by_boj`):**
- `name`: **Overwrite** with BOJ contest name
- `link.BOJ`: Add BOJ category URL
- `crawled_data`: Merge PDF links from BOJ
- `problems[i].id`: **Overwrite** with BOJ letter (A, B, C, ...)
- `problems[i].title`: **Overwrite** with BOJ title
- `problems[i].link.BOJ`: Add BOJ problem URL

**Note:** BOJ overwrites both `id` and `title` for problems, unlike QOJ which conditionally updates `title`.

## API Endpoints

### Enqueue BOJ-only Job

**Endpoint:** `POST /enqueue/boj`

**Authentication:** Required (`?token=API_TOKEN` or `Authorization: Bearer API_TOKEN`)

**Request Body:**
```json
{
  "url": "https://www.acmicpc.net/category/detail/1161",
  "outputKey": "icpc/asia-jakarta/2024/boj.json"
}
```

**Response:**
```json
{
  "ok": true,
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "status": "QUEUED",
  "createdAt": "2025-12-26T10:30:00.000Z",
  "statusUrl": "https://your-worker.workers.dev/job?id=550e8400-e29b-41d4-a716-446655440000"
}
```

### Check Job Status

**Endpoint:** `GET /job?id={jobId}`

**Authentication:** Not required (job IDs are UUIDs)

**Response (Running):**
```json
{
  "ok": true,
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "type": "BOJ",
  "status": "RUNNING",
  "createdAt": "2025-12-26T10:30:00.000Z",
  "startedAt": "2025-12-26T10:30:01.000Z",
  "finishedAt": null,
  "outputKey": null,
  "outputUrl": null,
  "error": null
}
```

**Response (Done):**
```json
{
  "ok": true,
  "jobId": "550e8400-e29b-41d4-a716-446655440000",
  "type": "BOJ",
  "status": "DONE",
  "createdAt": "2025-12-26T10:30:00.000Z",
  "startedAt": "2025-12-26T10:30:01.000Z",
  "finishedAt": "2025-12-26T10:30:02.000Z",
  "outputKey": "icpc/asia-jakarta/2024/boj.json",
  "outputUrl": "/obj/icpc%2Fasia-jakarta%2F2024%2Fboj.json",
  "error": null
}
```

### Retrieve Result

**Endpoint:** `GET /obj/{outputKey}`

**Example:** `GET /obj/icpc%2Fasia-jakarta%2F2024%2Fboj.json`

**Response:** JSON file from R2 bucket

## Implementation Details

### File Structure

```
src/
├── crawlers/
│   └── boj.js              # BOJ HTML parser
├── jobs/
│   ├── process-boj-job.js  # BOJ job processor
│   └── run-boj-and-store.js  # BOJ crawler + R2 storage
├── routes/
│   └── enqueue.js          # handleEnqueueBoj()
└── durable/
    └── job-queue.js        # Job type routing
```

### Key Functions

#### `crawlBOJRobust(categoryUrl, errors)` (src/crawlers/boj.js)

Main crawler function:
1. Englifies URL for English content
2. Fetches HTML with proper headers
3. Extracts category name from `<h1 class="pull-left">`
4. Parses problem table (first table by default)
5. Extracts PDF links
6. Returns structured JSON

**HTML Parsing:**
- Removes HTML comments for cleaner parsing
- Finds tables with class `table table-striped table-bordered clickable-table`
- Processes first table (can be extended with `tableidx` parameter)
- Extracts 7-column rows: number, letter, title+link, ...(other columns)

#### `runBojAndStore(bojUrl, outputKey, env)` (src/jobs/run-boj-and-store.js)

Shared helper that:
1. Normalizes BOJ URL
2. Calls crawler
3. Stores JSON in R2
4. Returns output metadata

#### `processBojJob(payload, env)` (src/jobs/process-boj-job.js)

Job processor for BOJ-only jobs:
- Validates payload (`url`, `outputKey`)
- Calls `runBojAndStore()`
- Returns output location

#### `applyUpdateByBOJ(contestJson, bojUrl, bojJson)` (src/jobs/process-contest-job.js)

Contest merge function:
- Overwrites `name` from BOJ
- Adds `link.BOJ`
- Merges `crawled_data` PDFs
- Overwrites problem `id` and `title` (both fields!)
- Adds `link.BOJ` for each problem

## Differences from QOJ Integration

| Feature | BOJ | QOJ |
|---------|-----|-----|
| **Authentication** | None required | MD5 + CSRF + cookies |
| **Credentials** | N/A | `QOJ_USERNAME`, `QOJ_PASSWORD` secrets |
| **Language** | English via URL param | Auto-detect |
| **Problem Title Merge** | Always overwrite | Don't overwrite if exists |
| **Problem ID Merge** | Always overwrite | Always overwrite |
| **Name Merge** | Always overwrite | Always overwrite |
| **Category Merge** | N/A (not extracted) | Don't overwrite if set |

## Testing

### Local Testing

```bash
cd workers
node test-boj-crawler.js [categoryId]
```

**Example:**
```bash
# Test with default category (1161)
node test-boj-crawler.js

# Test with specific category
node test-boj-crawler.js 3001
```

**Output:**
```
================================================================================
Testing BOJ Crawler
Category ID: 1161
================================================================================

📡 Fetching BOJ category page...
   URL: https://www.acmicpc.net/category/detail/1161
   ✓ Fetch completed in 499ms

Problems:
  1. A. String LD (9377)
  2. B. Painting (9378)
  ...
```

### Deployment Testing

```bash
# Deploy to Cloudflare
npx wrangler deploy

# Test BOJ endpoint
curl -X POST "https://your-worker.workers.dev/enqueue/boj?token=YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.acmicpc.net/category/detail/1161",
    "outputKey": "test/boj.json"
  }'

# Check job status
curl "https://your-worker.workers.dev/job?id=JOB_ID"

# Retrieve result
curl "https://your-worker.workers.dev/obj/test%2Fboj.json"
```

## Performance

**Typical Performance Metrics:**
- Fetch time: ~500ms (fast!)
- No rate limiting concerns (public data)
- No login overhead (unlike QOJ)
- Single HTTP request per category

**Comparison:**
- CF: ~300-500ms (API + HTML, 100% success rate)
- QOJ: ~1-2s (login + fetch)
- BOJ: ~500ms (simple fetch)

## Error Handling

The crawler handles errors gracefully:

```javascript
const errors = {};
const bojJson = await crawlBOJRobust(url, errors);

// errors object populated with any issues:
// { fetch: "HTTP 404: Not Found" }
// { fetch: "HTML too short or empty" }
```

Errors are logged but don't stop the job - partial data is returned when possible.

## Known Limitations

1. **Category Name Extraction:**
   - May not always find full contest name
   - Falls back to "BOJ Category {id}"
   - BOJ pages don't always have clear contest names in H1

2. **Table Selection:**
   - Currently processes first table only
   - Can be extended with `tableidx` parameter if needed

3. **PDF Downloads:**
   - URLs stored, not downloaded (worker filesystem limitation)
   - Actual PDFs must be downloaded separately if needed

## Future Enhancements

Potential improvements:
- [ ] Support multiple tables per category (tableidx parameter)
- [ ] Extract contest date/metadata if available
- [ ] Support contest pages (`/contest/{id}`) in addition to categories
- [ ] Cache category names for faster lookups
- [ ] Add support for BOJ user profile crawling (solved problem lists)

## References

- Original Python implementation: `crawler/getBOJ.py`
- BOJ website: https://www.acmicpc.net
- Test results: `workers/BOJ-CRAWLER-TEST-RESULTS.md`
- Integration code: `src/crawlers/boj.js`, `src/jobs/process-boj-job.js`
