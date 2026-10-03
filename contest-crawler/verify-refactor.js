/**
 * Simple verification script to check if refactored code has no import/syntax errors
 * This doesn't test runtime behavior, just module loading
 */

async function verify() {
  console.log('Verifying refactored code...\n');

  const modules = [
    // Config
    { path: './src/config/constants.js', name: 'Constants' },

    // Middleware
    { path: './src/middleware/auth.js', name: 'Auth Middleware' },

    // Utils
    { path: './src/utils/http.js', name: 'HTTP Utils' },
    { path: './src/utils/misc.js', name: 'Misc Utils' },

    // Routes
    { path: './src/routes/health.js', name: 'Health Route' },
    { path: './src/routes/storage.js', name: 'Storage Route' },
    { path: './src/routes/job.js', name: 'Job Route' },
    { path: './src/routes/queue.js', name: 'Queue Route' },
    { path: './src/routes/enqueue.js', name: 'Enqueue Route' },

    // Crawlers
    { path: './src/crawlers/codeforces.js', name: 'Codeforces Crawler' },
    { path: './src/crawlers/qoj.js', name: 'QOJ Crawler' },
    { path: './src/crawlers/boj.js', name: 'BOJ Crawler' },

    // Jobs
    { path: './src/jobs/run-cf-and-store.js', name: 'Run CF and Store' },
    { path: './src/jobs/run-qoj-and-store.js', name: 'Run QOJ and Store' },
    { path: './src/jobs/run-boj-and-store.js', name: 'Run BOJ and Store' },
    { path: './src/jobs/process-cf-job.js', name: 'Process CF Job' },
    { path: './src/jobs/process-qoj-job.js', name: 'Process QOJ Job' },
    { path: './src/jobs/process-boj-job.js', name: 'Process BOJ Job' },
    { path: './src/jobs/process-contest-job.js', name: 'Process Contest Job' },

    // Durable Object
    { path: './src/durable/job-queue.js', name: 'Job Queue DO' },

    // Main entry
    { path: './src/index.js', name: 'Main Worker' },
  ];

  let passed = 0;
  let failed = 0;

  for (const module of modules) {
    try {
      await import(module.path);
      console.log(`✅ ${module.name.padEnd(30)} - OK`);
      passed++;
    } catch (e) {
      console.error(`❌ ${module.name.padEnd(30)} - ERROR:`);
      console.error(`   ${e.message}`);
      if (e.stack) {
        console.error(`   ${e.stack.split('\n')[1]?.trim()}`);
      }
      failed++;
    }
  }

  console.log(`\n${'='.repeat(50)}`);
  console.log(`Total: ${modules.length} modules`);
  console.log(`Passed: ${passed}`);
  console.log(`Failed: ${failed}`);
  console.log(`${'='.repeat(50)}\n`);

  if (failed === 0) {
    console.log('✨ All modules loaded successfully!');
    console.log('Refactoring appears to be successful.\n');
    return 0;
  } else {
    console.log('❌ Some modules failed to load.');
    console.log('Please fix the errors above.\n');
    return 1;
  }
}

verify()
  .then((code) => process.exit(code))
  .catch((e) => {
    console.error('Verification script failed:', e);
    process.exit(1);
  });
