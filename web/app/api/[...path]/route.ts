import { cookies } from "next/headers";
import { API, JOIN, keepSession, origin, SESSION, visitor } from "@/lib/session";

// The browser talks only to this proxy, which adds the token from its httpOnly cookie.
export const maxDuration = 300;

const HIDDEN = [/^eval/, /^auth\/google$/]; // the callback route calls auth/google itself

async function handle(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const path = (await params).path.map(encodeURIComponent).join("/");
  if (HIDDEN.some((p) => p.test(path))) return Response.json({ detail: "Not found" }, { status: 404 });
  const from = request.headers.get("origin");
  if (request.method !== "GET" && from && new URL(from).host !== new URL(origin(request)).host) {
    return Response.json({ detail: "That request came from another site." }, { status: 403 });
  }
  const jar = await cookies();
  const token = jar.get(SESSION)?.value;
  const headers = new Headers({ "Content-Type": "application/json", ...visitor(request) });
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let body = request.method === "GET" ? undefined : await request.text();
  if (path === "auth/google/finish") {
    body = JSON.stringify({ ...JSON.parse(body || "{}"), challenge: jar.get(JOIN)?.value });
  }

  let reply: Response;
  try {
    reply = await fetch(`${API}/api/${path}${new URL(request.url).search}`, {
      method: request.method, headers, body, signal: request.signal, cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "The kitchen is waking up. Try again in a moment." }, { status: 502 });
  }

  // Every way of signing in answers with a token. It goes in the cookie and no further.
  if (path.startsWith("auth/") && reply.ok && reply.status !== 204 && reply.headers.get("content-type")?.includes("json")) {
    const { token: fresh, ...rest } = await reply.json();
    if (fresh) {
      await keepSession(request, fresh);
      jar.delete(JOIN);
    }
    return Response.json(rest, { status: reply.status, headers: { "Cache-Control": "no-store" } });
  }
  const ended = reply.ok && ["auth/logout", "auth/logout-everywhere", "auth/close"].includes(path);
  if (ended || path === "auth/logout" || (reply.status === 401 && token && path !== "auth/login")) jar.delete(SESSION);

  const out = new Headers({ "Cache-Control": "no-store, no-transform" });
  const type = reply.headers.get("content-type");
  if (type) out.set("Content-Type", type);
  if (type?.startsWith("text/event-stream")) out.set("X-Accel-Buffering", "no");
  return new Response(reply.body, { status: reply.status, headers: out });
}

export { handle as GET, handle as POST, handle as PATCH, handle as DELETE };
