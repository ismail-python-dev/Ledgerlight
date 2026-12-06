/**
 * Server-side pass-through to the FastAPI backend.
 * The browser never sees the API key: it is added here from the server environment.
 * Bodies are streamed in both directions, so 200 MB uploads are not buffered.
 */
const ALLOWED_ROOTS = new Set(["documents", "invoices", "search", "jobs", "stats"]);
const PASS_RESPONSE_HEADERS = ["content-type", "content-disposition", "cache-control", "retry-after", "content-length"];
const UNREACHABLE = "The processing service is not reachable. Check that the backend is running.";

type Ctx = { params: Promise<{ path?: string[] }> };

function notFound() {
  return Response.json({ detail: "Not found" }, { status: 404 });
}

async function forward(request: Request, ctx: Ctx): Promise<Response> {
  const { path = [] } = await ctx.params;
  if (path.length === 0 || !ALLOWED_ROOTS.has(path[0]) || path.some((p) => p === ".." || p === "." || p === "")) {
    return notFound();
  }
  const backend = process.env.BACKEND_URL ?? "http://localhost:8000";
  const target = `${backend}/api/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`;

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const contentLength = request.headers.get("content-length");
  if (contentLength) headers.set("content-length", contentLength);
  headers.set("x-api-key", process.env.API_KEY ?? "");

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? request.body : undefined,
      // required by Node's fetch for streamed request bodies
      ...(hasBody ? { duplex: "half" } : {}),
      cache: "no-store",
      redirect: "manual",
    } as RequestInit);
  } catch {
    return Response.json({ detail: UNREACHABLE }, { status: 502 });
  }

  const out = new Headers();
  for (const name of PASS_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export const GET = forward;
export const POST = forward;
export const PATCH = forward;
