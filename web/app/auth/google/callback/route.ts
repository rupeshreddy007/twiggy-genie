import { cookies } from "next/headers";
import { API, JOIN, keep, keepSession, OAUTH, origin, visitor } from "@/lib/session";

export async function GET(request: Request) {
  const home = origin(request);
  const go = (query = "") => new Response(null, { status: 302, headers: { Location: `${home}/${query}`, "Cache-Control": "no-store" } });
  const query = new URL(request.url).searchParams;
  const jar = await cookies();
  const saved = jar.get(OAUTH)?.value;
  jar.delete(OAUTH);
  if (query.get("error")) return go("?signin=cancelled");
  try {
    const { state, nonce, verifier } = JSON.parse(saved ?? "{}");
    const code = query.get("code");
    if (!state || !code || query.get("state") !== state) return go("?signin=failed");
    const reply = await fetch(`${API}/api/auth/google`, {
      method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json", ...visitor(request) },
      body: JSON.stringify({ code, nonce, verifier, redirect_uri: `${home}/auth/google/callback` }),
    });
    if (reply.status === 409) return go("?signin=password");
    if (!reply.ok) return go("?signin=failed");
    const { token, challenge } = await reply.json();
    if (token) {
      await keepSession(request, token);
      return go();
    }
    await keep(request, JOIN, challenge, 900);
    return go("?signin=join");
  } catch {
    return go("?signin=failed");
  }
}
