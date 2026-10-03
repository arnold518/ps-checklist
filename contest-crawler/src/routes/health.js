import { json } from '../utils/http.js';
import { HTTP_STATUS } from '../config/constants.js';

/**
 * Health check endpoint
 * Returns service status and available routes
 */
export async function handleHealth(request, env, url, cors) {
  return json(
    {
      ok: true,
      service: 'contest-crawler',
      now: new Date().toISOString(),
      routes: {
        enqueueContest: 'POST /enqueue?token=... (body: contest object; only id required)',
        enqueueCF: 'POST /enqueue/cf?token=... (body: {url, outputKey})',
        job: 'GET /job?id=<jobId>',
        queueStatus: 'GET /queue/status?token=...',
        queueList: 'GET /queue/list?token=...&limit=50',
        obj: 'GET /obj/<urlencoded-r2-key>',
      },
      expectedContestBody: {
        id: 'ICPC > Regionals > Europe > Regionals > NWERC > 2020',
        official_url: 'https://2020.nwerc.eu/',
        standing_url: 'https://2020.nwerc.eu/standings/',
        boj_url: 'https://www.acmicpc.net/category/detail/2488',
        cf_url: 'https://codeforces.com/gym/103049',
        qoj_url: 'https://qoj.ac/contest/561',
        statements_url: 'https://2020.nwerc.eu/files/nwerc2020practice.pdf',
        editorials_url: 'https://2020.nwerc.eu/files/nwerc2020practice-slides.pdf',
        filepath: '(optional override) problembase/.../2020/',
      },
    },
    HTTP_STATUS.OK,
    cors
  );
}
