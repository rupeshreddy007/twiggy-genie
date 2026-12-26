import { cookies } from "next/headers";

// Server only. The browser never holds a token where a script on the page could read it.
export const API = (process.env.API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
export const SESSION = "twiggy_session";
export const JOIN = "twiggy_join"; // a Google sign-in waiting for its food rules
export const OAUTH = "twiggy_oauth";

/** The address the visitor sees, which differs from request.url behind a host's proxy. */
export function origin(request: Request): string {
  const h = request.headers;
  const url = new URL(request.url);
  const host = h.get("x-forwarded-host") ?? h.get("host") ?? url.host;
  const scheme = h.get("x-forwarded-proto")?.split(",")[0] ?? url.protocol.replace(":", "");
  return `${scheme}://${host}`;
}

export async function keep(request: Request, name: string, value: string, maxAge: number) {
  (await cookies()).set(name, value, {
    // Lax still sends the cookie when Google redirects back here, but not with another site's POST.
    httpOnly: true, sameSite: "lax", secure: origin(request).startsWith("https:"), maxAge,
  });
}

export const keepSession = (request: Request, token: string) => keep(request, SESSION, token, 14 * 24 * 3600);

/** Lets the API limit each visitor, not everyone on the site together. */
export function visitor(request: Request): Record<string, string> {
  const secret = process.env.PROXY_SECRET;
  const ip = request.headers.get("x-real-ip") ?? request.headers.get("x-forwarded-for")?.split(",")[0].trim();
  return secret && ip ? { "X-Twiggy-Proxy": secret, "X-Client-IP": ip } : {};
}
