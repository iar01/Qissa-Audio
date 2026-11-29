import { connection } from "next/server";

// Where the FastAPI backend listens (the same value next.config.ts uses for its rewrites).
const API_URL = process.env.API_URL ?? "http://localhost:8000";

/**
 * Passes the live event stream through from FastAPI. The /api rewrite in
 * next.config.ts would work too, but a route handler streams each event the
 * moment it arrives, with no proxy buffering or compression in between.
 */
export async function GET(request: Request): Promise<Response> {
  await connection(); // never prerender: this is a live stream
  let upstream: Response;
  try {
    // The API checks the session cookie on this stream like on every other route.
    const cookie = request.headers.get("cookie");
    upstream = await fetch(`${API_URL}/api/events`, {
      headers: { Accept: "text/event-stream", ...(cookie ? { Cookie: cookie } : {}) },
      signal: request.signal,
      cache: "no-store",
    });
  } catch {
    return new Response("The API is not reachable.", { status: 503 });
  }
  if (upstream.status === 401) {
    // Signed out: EventSource stops retrying on a non-200 answer.
    return new Response("Sign in to continue.", { status: 401 });
  }
  if (!upstream.ok || !upstream.body) {
    return new Response("The API refused the event stream.", { status: 502 });
  }
  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
