import { auth, currentUser } from "@clerk/nextjs/server";
import { clerkEnabled, DEMO_USER_ID } from "@/lib/auth-config";

// Backend-for-frontend: the browser only ever talks to this route. It resolves the signed-in Clerk
// user on the server and forwards the request to the Python engine with that identity and the
// shared INTERNAL_API_KEY, so the engine never trusts identity sent by a browser.
//
// Where the engine lives, in order:
//  1. BACKEND_URL, injected at runtime by the service binding in vercel.json (do not set it by hand);
//  2. on Vercel, the project's production domain: vercel.json rewrites /api/* (except /api/engine/*) to the
//     FastAPI service, so https://<domain>/api/... reaches the engine. VERCEL_PROJECT_PRODUCTION_URL is used,
//     never VERCEL_URL: that per-deployment alias sits behind Vercel Deployment Protection (401 "Protected
//     deployment") and would look like an auth failure;
//  3. locally, the engine on port 8000.
function engineBase(): string {
  if (process.env.BACKEND_URL) return process.env.BACKEND_URL;
  if (process.env.VERCEL_PROJECT_PRODUCTION_URL) return `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`;
  return "http://127.0.0.1:8000";
}

function engineUrl(sub: string, search: string): URL {
  const base = engineBase();
  return new URL(`api/${sub}${search}`, base.endsWith("/") ? base : `${base}/`);
}
// "mcp" is deliberately absent: the MCP endpoint is for internal clients only, never the browser.
const ALLOWED = /^(health|properties|assess|whatif|portfolio|retrofits|methodology|metrics|me|db|chat)(\/|$)/;

async function identity(): Promise<{ id: string | null; email?: string }> {
  if (!clerkEnabled) return { id: DEMO_USER_ID };
  const { userId } = await auth();
  if (!userId) return { id: null };
  const user = await currentUser();
  return { id: userId, email: user?.primaryEmailAddress?.emailAddress };
}

async function forward(req: Request, ctx: RouteContext<"/api/engine/[...path]">) {
  const { path } = await ctx.params;
  const sub = path.join("/");
  if (!ALLOWED.test(sub)) {
    return Response.json({ detail: "Not found" }, { status: 404 });
  }
  const who = await identity();
  if (sub.startsWith("me/") && !who.id) {
    return Response.json({ detail: "Sign in required" }, { status: 401 });
  }
  const url = new URL(req.url);
  const headers: Record<string, string> = {
    "content-type": "application/json",
    "x-internal-key": process.env.INTERNAL_API_KEY ?? "",
  };
  if (who.id) headers["x-user-id"] = who.id;
  if (who.email) headers["x-user-email"] = who.email;
  try {
    const res = await fetch(engineUrl(sub, url.search), {
      method: req.method,
      headers,
      body: req.method === "GET" || req.method === "DELETE" ? undefined : await req.text(),
      cache: "no-store",
    });
    const type = res.headers.get("content-type") ?? "application/json";
    const text = await res.text();
    if (!type.includes("application/json")) {
      // An HTML page here means the request reached a website (e.g. this app's own 404 page, or Vercel's
      // Deployment Protection page) instead of the FastAPI engine: report that instead of passing HTML on.
      return Response.json(
        {
          detail: `The engine address returned a web page (HTTP ${res.status}) instead of the API. Check that /api/* is routed to the backend service.`,
          cause: "not_the_engine",
          target: engineUrl("", "").host,
          base: process.env.BACKEND_URL ? "binding" : process.env.VERCEL_PROJECT_PRODUCTION_URL ? "production_domain" : "localhost",
        },
        { status: 502 },
      );
    }
    return new Response(text, { status: res.status, headers: { "content-type": type } });
  } catch (err) {
    // no secrets here: only which host was tried and the low-level reason (ECONNREFUSED, ENOTFOUND, timeout...)
    const cause = (err as { cause?: { code?: string; message?: string } })?.cause;
    const target = engineUrl("", "");
    const code = cause?.code ?? "";
    // only a refused connection means the engine is not running; a timeout or dropped connection means it was
    // busy or restarted mid-request (the work may still have completed, e.g. a saved preference)
    const refused = code === "ECONNREFUSED" || code === "ENOTFOUND";
    return Response.json(
      {
        detail: !refused
          ? "The Green Home engine took too long or restarted while answering. Your change may still have been saved; please try again."
          : process.env.BACKEND_URL
            ? `The Green Home engine at ${target.host} did not answer.`
            : "The Green Home engine is not running. Start it locally on port 8000.",
        cause: cause?.code ?? cause?.message ?? (err as Error)?.message ?? "fetch_failed",
        base: process.env.BACKEND_URL ? "binding" : process.env.VERCEL_PROJECT_PRODUCTION_URL ? "production_domain" : "localhost",
      },
      { status: 503 },
    );
  }
}

export const GET = forward;
export const POST = forward;
export const DELETE = forward;
