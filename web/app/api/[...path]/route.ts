import { cookies } from "next/headers";

// The browser talks only to this proxy. The token stays in an httpOnly cookie, so no script on the
// page can read it. SameSite=Lax keeps other sites from sending it with a POST.
const API = (process.env.API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const COOKIE = "twiggy_session";
const SIGNS_IN = new Set(["auth/login", "auth/signup"]);

export const maxDuration = 300;

async function handle(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const path = (await params).path.map(encodeURIComponent).join("/");
  if (path.startsWith("eval")) return Response.json({ detail: "Not found" }, { status: 404 });
  const jar = await cookies();
  const token = jar.get(COOKIE)?.value;
  const headers = new Headers({ "Content-Type": "application/json" });
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let reply: Response;
  try {
    reply = await fetch(`${API}/api/${path}${new URL(request.url).search}`, {
      method: request.method,
      headers,
      body: request.method === "GET" ? undefined : await request.text(),
      signal: request.signal,
      cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "The kitchen is waking up. Try again in a moment." }, { status: 502 });
  }

  if (SIGNS_IN.has(path) && reply.ok) {
    const { token: fresh, profile } = await reply.json();
    jar.set(COOKIE, fresh, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      maxAge: 14 * 24 * 3600,
    });
    return Response.json({ profile });
  }
  if (path === "auth/logout" || (reply.status === 401 && token)) jar.delete(COOKIE);

  const out = new Headers({ "Cache-Control": "no-store, no-transform" });
  const type = reply.headers.get("content-type");
  if (type) out.set("Content-Type", type);
  if (type?.startsWith("text/event-stream")) out.set("X-Accel-Buffering", "no");
  return new Response(reply.body, { status: reply.status, headers: out });
}

export { handle as GET, handle as POST, handle as PATCH, handle as DELETE };
