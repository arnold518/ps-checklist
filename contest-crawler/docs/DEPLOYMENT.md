# Deployment Guide

This guide covers deploying the Contest Crawler to Cloudflare Workers.

## Prerequisites

### Required Accounts

1. **Cloudflare account** with:
   - Workers plan (Free tier sufficient for development)
   - R2 access (included in Free tier)
   - Custom domain (optional, for production)

2. **Wrangler CLI** version 4.54 or higher:
   ```bash
   npm install -g wrangler
   # or
   npx wrangler --version
   ```

### Required Permissions

- Cloudflare account with Workers & Pages access
- R2 bucket creation permissions
- Ability to deploy Workers

## Initial Setup

### 1. Install Dependencies

```bash
cd cloudflare/contest-crawler
npm install
```

This installs only `wrangler` (the Cloudflare Workers CLI).

### 2. Authenticate with Cloudflare

```bash
wrangler login
```

This opens a browser window for OAuth authentication.

**Alternative (headless):**
```bash
export CLOUDFLARE_API_TOKEN=your-api-token
```

Get your API token from: https://dash.cloudflare.com/profile/api-tokens

**Required permissions:**
- Account: Workers Scripts (Edit)
- Account: Account Settings (Read)
- Zone: Workers Routes (Edit)

### 3. Create R2 Bucket

```bash
wrangler r2 bucket create ps-checklist-data
```

**Verify creation:**
```bash
wrangler r2 bucket list
```

### 4. Configure Worker

Edit `wrangler.toml`:

```toml
name = "contest-crawler"
main = "src/index.js"
compatibility_date = "2025-12-25"

[[r2_buckets]]
binding = "CONTEST_BUCKET"
bucket_name = "ps-checklist-data"

[durable_objects]
bindings = [
  { name = "JOB_QUEUE", class_name = "JobQueueDO" }
]

[[migrations]]
tag = "v1"
new_sqlite_classes = ["JobQueueDO"]

[vars]
API_TOKEN = "your-long-random-secure-token-here"
```

**Generate secure API token:**
```bash
# Linux/Mac
openssl rand -base64 32

# Or use any password generator
```

## Local Development

### Start Development Server

```bash
wrangler dev
```

This starts a local server at `http://localhost:8787` with:
- Hot reload on file changes
- R2 bucket simulation
- Durable Objects simulation
- Request proxying through Cloudflare

### Test Endpoints

```bash
# Health check
curl http://localhost:8787/

# Enqueue a job
curl -X POST http://localhost:8787/enqueue/cf \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://codeforces.com/contest/2181",
    "outputKey": "test/cf.json"
  }'

# Check queue status (use your token from wrangler.toml)
curl "http://localhost:8787/queue/status?token=your-token"
```

### Development Tips

**Enable verbose logging:**
```bash
wrangler dev --log-level debug
```

**Use specific port:**
```bash
wrangler dev --port 3000
```

**Remote mode (use production resources):**
```bash
wrangler dev --remote
```

This uses production R2 bucket and Durable Objects (useful for testing).

## Production Deployment

### 1. Deploy Worker

```bash
wrangler deploy
```

**Output:**
```
Total Upload: XX.XX KiB / gzip: XX.XX KiB
Uploaded contest-crawler (X.XX sec)
Published contest-crawler (X.XX sec)
  https://contest-crawler.your-account.workers.dev
Current Deployment ID: abcd1234-5678-90ef-ghij-klmnopqrstuv
```

### 2. Verify Deployment

```bash
# Test health endpoint
curl https://contest-crawler.your-account.workers.dev/

# Expected response:
{
  "service": "Contest Crawler API",
  "status": "ok",
  ...
}
```

### 3. Set Up Custom Domain (Optional)

**Via Cloudflare Dashboard:**
1. Go to Workers & Pages → contest-crawler → Settings → Triggers
2. Add Custom Domain: `api.your-domain.com`
3. Cloudflare automatically provisions SSL certificate

**Via CLI:**
```bash
wrangler domains add api.your-domain.com
```

### 4. Configure Environment Variables

**For production secrets, use:**
```bash
wrangler secret put API_TOKEN
# Enter your token when prompted
```

This stores the secret encrypted (not visible in wrangler.toml).

**Verify secrets:**
```bash
wrangler secret list
```

## Deployment Environments

### Multi-Environment Setup

Create separate `wrangler.toml` files:

**wrangler.toml** (production):
```toml
name = "contest-crawler"
[vars]
API_TOKEN = "production-token"
```

**wrangler.dev.toml** (development):
```toml
name = "contest-crawler-dev"
[vars]
API_TOKEN = "dev-token"
```

**Deploy to development:**
```bash
wrangler deploy --config wrangler.dev.toml
```

### Named Environments

**Alternative approach using environments in single file:**

```toml
name = "contest-crawler"

[env.production]
vars = { API_TOKEN = "prod-token" }

[env.staging]
vars = { API_TOKEN = "staging-token" }
```

**Deploy to staging:**
```bash
wrangler deploy --env staging
```

## Monitoring

### View Real-Time Logs

```bash
wrangler tail
```

**Filter logs:**
```bash
wrangler tail --status error  # Only errors
wrangler tail --method POST   # Only POST requests
```

**Sample output:**
```
[2025-12-26 12:00:00] POST https://contest-crawler.workers.dev/enqueue/cf 200 OK
  Request ID: abcd1234-5678-90ef-ghij-klmnopqrstuv
  Duration: 123ms

[2025-12-26 12:00:05] GET https://contest-crawler.workers.dev/job?id=abc123 200 OK
  Request ID: 1234abcd-5678-90ef-ghij-klmnopqrstuv
  Duration: 45ms
```

### Analytics Dashboard

**Cloudflare Dashboard:**
1. Go to Workers & Pages → contest-crawler → Metrics
2. View:
   - Requests per second
   - CPU time
   - Error rate
   - Request duration

**Via CLI:**
```bash
wrangler metrics --format json
```

### Durable Object Metrics

**Check Durable Object activity:**
```bash
wrangler durable-objects list --class-name JobQueueDO
```

**View specific Durable Object:**
```bash
wrangler durable-objects get --class-name JobQueueDO --id main-queue
```

## R2 Bucket Management

### View Bucket Contents

```bash
wrangler r2 object list ps-checklist-data
```

**With prefix:**
```bash
wrangler r2 object list ps-checklist-data --prefix "problemlists/codeforces/"
```

### Download Object

```bash
wrangler r2 object get ps-checklist-data/problemlists/codeforces/contest/2181/cf.json
```

**Save to file:**
```bash
wrangler r2 object get ps-checklist-data/problemlists/codeforces/contest/2181/cf.json > cf.json
```

### Upload Object (Manual)

```bash
wrangler r2 object put ps-checklist-data/test/data.json --file ./local-data.json
```

### Delete Object

```bash
wrangler r2 object delete ps-checklist-data/test/data.json
```

## Rollback and Versioning

### View Deployment History

```bash
wrangler deployments list
```

**Output:**
```
Created       Deployment ID                          Version ID
2025-12-26    abcd1234-5678-90ef-ghij-klmnopqrstuv  v1.0.2
2025-12-25    1234abcd-5678-90ef-ghij-klmnopqrstuv  v1.0.1
2025-12-24    5678abcd-1234-90ef-ghij-klmnopqrstuv  v1.0.0
```

### Rollback to Previous Version

```bash
wrangler rollback --version-id 1234abcd-5678-90ef-ghij-klmnopqrstuv
```

**Confirm rollback:**
```bash
wrangler deployments list
```

## Troubleshooting

### Common Issues

#### Issue: "Error: Could not find R2 bucket"

**Solution:**
```bash
# Verify bucket exists
wrangler r2 bucket list

# Create if missing
wrangler r2 bucket create ps-checklist-data

# Check wrangler.toml binding
[[r2_buckets]]
binding = "CONTEST_BUCKET"
bucket_name = "ps-checklist-data"
```

#### Issue: "Error: Durable Object migration required"

**Solution:**
Add migration to `wrangler.toml`:
```toml
[[migrations]]
tag = "v1"
new_sqlite_classes = ["JobQueueDO"]
```

Then deploy:
```bash
wrangler deploy
```

#### Issue: "Unauthorized" on admin endpoints

**Solution:**
1. Verify API_TOKEN in wrangler.toml
2. Use correct token in request:
   ```bash
   curl "https://your-worker.workers.dev/queue/status?token=correct-token"
   ```

#### Issue: "Script not found" during deployment

**Solution:**
Verify `main` field in wrangler.toml:
```toml
main = "src/index.js"  # Must point to entry file
```

#### Issue: Jobs stuck in RUNNING state

**Solution:**
1. Check logs: `wrangler tail`
2. View Durable Object state:
   ```bash
   wrangler durable-objects list --class-name JobQueueDO
   ```
3. If stuck, reset queue (admin endpoint):
   ```bash
   # Future feature: POST /queue/reset?token=...
   ```

### Debug Mode

**Enable detailed error messages:**

In `src/index.js`, set:
```javascript
const DEBUG = true;

// In error handlers:
if (DEBUG) {
  return jsonResponse({
    error: e.message,
    stack: e.stack,
    details: {...}
  }, 500);
}
```

**For production, always set `DEBUG = false`** to avoid leaking internal details.

## Performance Optimization

### Enable Edge Caching

**For R2 objects (already enabled):**
```javascript
// In src/index.js
const obj = await env.CONTEST_BUCKET.get(key);
if (obj === null) {
  return jsonResponse({error: 'Object not found'}, 404);
}

// Add cache headers
return new Response(obj.body, {
  headers: {
    'Content-Type': 'application/json',
    'Cache-Control': 'public, max-age=3600'  // Cache for 1 hour
  }
});
```

### Workers Analytics Engine

**Track custom metrics:**
```toml
# Add to wrangler.toml
[[analytics_engine_datasets]]
binding = "ANALYTICS"
```

```javascript
// In worker code
env.ANALYTICS.writeDataPoint({
  blobs: ['job-completed'],
  doubles: [duration],
  indexes: [jobType]
});
```

### Reduce Cold Start Time

**Current bundle size:**
```bash
wrangler deploy --dry-run --outdir ./dist
ls -lh dist/
```

**Optimization tips:**
- ✅ Already minimal (no external dependencies)
- ✅ Pure ES modules (tree-shakeable)
- ❌ Avoid large JSON files in code
- ❌ Avoid importing entire libraries

## Security Best Practices

### 1. Secure API Tokens

**Never commit tokens to git:**
```bash
# .gitignore
wrangler.toml  # If it contains secrets
.dev.vars
```

**Use environment-specific configs:**
```bash
# Development (gitignored)
wrangler.dev.toml

# Production (use secrets)
wrangler secret put API_TOKEN
```

### 2. Rate Limiting (Future)

**Planned implementation:**
```javascript
// Per-IP rate limiting using Durable Objects
const limiter = env.RATE_LIMITER.get(id);
const allowed = await limiter.checkLimit(clientIP);
if (!allowed) {
  return jsonResponse({error: 'Rate limit exceeded'}, 429);
}
```

### 3. Input Validation

**Already implemented:**
- URL format validation
- Required field checks
- Output key path validation

**Future improvements:**
- URL allowlist (only known judges)
- Path traversal prevention
- Max payload size limits

### 4. CORS Configuration

**For production, consider restricting origins:**
```javascript
// Current (permissive)
'Access-Control-Allow-Origin': '*'

// Production (restrictive)
'Access-Control-Allow-Origin': 'https://ps-checklist.your-domain.com'
```

## Scaling Considerations

### Current Limits

**Workers Free Tier:**
- 100,000 requests/day
- 10ms CPU time/request
- 128 MB memory/request

**Workers Paid ($5/month):**
- 10 million requests/month (included)
- $0.30/million requests after
- 30s CPU time/request
- 128 MB memory/request

**R2 Free Tier:**
- 10 GB storage
- 1 million Class A operations/month (PUT, LIST)
- 10 million Class B operations/month (GET, HEAD)

**Durable Objects Free Tier:**
- 1 million requests/month
- 400,000 GB-seconds duration/month

### Scaling Strategy

**For 10,000+ contests:**
- ✅ Free tier sufficient for R2 storage (10GB covers ~100K contests)
- ✅ Free tier sufficient for read-heavy workloads (10M GET requests)
- ⚠️ May need paid tier for write-heavy crawling (1M PUT limit)

**Optimization:**
- Batch R2 writes (merge multiple contests)
- Cache R2 objects at edge (reduce Class B operations)
- Use Cloudflare Cache API for frequently accessed data

## CI/CD Integration

### GitHub Actions

Create `.github/workflows/deploy.yml`:

```yaml
name: Deploy to Cloudflare Workers

on:
  push:
    branches: [main]

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3

      - name: Setup Node.js
        uses: actions/setup-node@v3
        with:
          node-version: '18'

      - name: Install dependencies
        run: |
          cd cloudflare/contest-crawler
          npm install

      - name: Deploy to Cloudflare Workers
        uses: cloudflare/wrangler-action@v3
        with:
          apiToken: ${{ secrets.CLOUDFLARE_API_TOKEN }}
          workingDirectory: cloudflare/contest-crawler
          command: deploy
```

**Setup GitHub secrets:**
1. Go to repository Settings → Secrets → Actions
2. Add `CLOUDFLARE_API_TOKEN` with your CF API token

### Manual CI/CD

```bash
# Build and deploy script
#!/bin/bash
cd cloudflare/contest-crawler
npm install
wrangler deploy --env production
```

## Maintenance

### Regular Tasks

**Weekly:**
- Review error logs: `wrangler tail --status error`
- Check R2 storage usage: `wrangler r2 bucket list`
- Monitor job queue length: `GET /queue/status`

**Monthly:**
- Review analytics (Cloudflare Dashboard)
- Update dependencies: `npm update wrangler`
- Clean up old test data in R2

**Quarterly:**
- Rotate API tokens
- Review and optimize R2 storage costs
- Update compatibility_date in wrangler.toml

### Backup Strategy

**R2 Bucket Backup:**
```bash
# Sync R2 to local backup
wrangler r2 object list ps-checklist-data --prefix "problemlists/" | \
  xargs -I {} wrangler r2 object get ps-checklist-data/{} > backup/{}
```

**Durable Object Backup:**
- Durable Objects have automatic replication
- No manual backup needed (Cloudflare handles durability)
- Consider exporting job history periodically (via `/queue/list`)

## Related Documentation

- [README.md](./README.md) - Overview and quick start
- [ARCHITECTURE.md](./ARCHITECTURE.md) - Architecture details
- [API.md](./API.md) - API reference
- [DEVELOPMENT.md](./DEVELOPMENT.md) - Development guide
