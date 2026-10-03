export function corsHeaders() {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
  };
}

export function bearerToken(request) {
  const auth = request.headers.get("Authorization") || "";
  const m = auth.match(/^Bearer\s+(.+)$/i);
  return m ? m[1] : null;
}

export async function readJson(request) {
  return await request.json();
}

export function json(obj, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(obj, null, 2), {
    status: statusFromError(status),
    headers: { ...extraHeaders, "Content-Type": "application/json; charset=utf-8" },
  });
}

function statusFromError(status) {
  // allow throwing Error with status
  if (typeof status === "number") return status;
  return 200;
}
