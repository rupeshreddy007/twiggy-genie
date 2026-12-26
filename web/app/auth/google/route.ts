import { createHash, randomBytes } from "node:crypto";
import { API, keep, OAUTH, origin } from "@/lib/session";

/** Sends the visitor to Google. state, nonce and PKCE tie the answer to this browser. */
export async function GET(request: Request) {
  const home = origin(request);
  const back = (why: string) => new Response(null, { status: 302, headers: { Location: `${home}/?signin=${why}` } });
  let client = "";
  try {
    client = (await (await fetch(`${API}/api/auth/options`, { cache: "no-store" })).json()).google_client_id;
  } catch {
    return back("failed");
  }
  if (!client) return back("unavailable");

  const random = () => randomBytes(32).toString("base64url");
  const [state, nonce, verifier] = [random(), random(), random()];
  await keep(request, OAUTH, JSON.stringify({ state, nonce, verifier }), 600);
  const to = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  to.search = new URLSearchParams({
    client_id: client, redirect_uri: `${home}/auth/google/callback`, response_type: "code",
    scope: "openid email", state, nonce, prompt: "select_account",
    code_challenge: createHash("sha256").update(verifier).digest("base64url"), code_challenge_method: "S256",
  }).toString();
  return new Response(null, { status: 302, headers: { Location: to.href, "Cache-Control": "no-store" } });
}
