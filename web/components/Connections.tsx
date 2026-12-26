"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Icon } from "./ui";

const AFTER = "twiggy.after";
/** After logging in, go back to the page that sent the person to log in. */
export function resumeAfterLogin() {
  try {
    const to = sessionStorage.getItem(AFTER);
    if (to && to.startsWith(location.origin)) { sessionStorage.removeItem(AFTER); location.href = to; }
  } catch { /* private mode */ }
}

/** The page another app (such as ChatGPT) sends a person to, to ask if it may order for them. */
export function Connect() {
  const id = useSearchParams().get("request") ?? "";
  const [ask, setAsk] = useState<{ app: string; goes_to: string } | null>(null);
  const [state, setState] = useState<"loading" | "login" | "ask" | "gone" | "busy">("loading");
  const [error, setError] = useState("");

  useEffect(() => {
    api<{ app: string; goes_to: string }>(`oauth/requests/${encodeURIComponent(id)}`).then(
      (a) => { setAsk(a); setState("ask"); },
      (e: ApiError) => { setState(e.status === 401 ? "login" : "gone"); setError(e.message); },
    );
  }, [id]);

  async function answer(what: "approve" | "deny") {
    setState("busy");
    try { location.href = (await api<{ redirect: string }>(`oauth/requests/${encodeURIComponent(id)}/${what}`, "POST")).redirect; }
    catch (e) { setError((e as Error).message); setState("gone"); }
  }
  function login() {
    try { sessionStorage.setItem(AFTER, location.href); } catch { /* private mode */ }
    location.href = "/";
  }

  return (
    <div className="shell" style={{ gridTemplateRows: "auto minmax(0, 1fr)" }}>
      <header className="top"><div className="between"><span className="logo">twiggy</span><span className="mut small">Connect an app</span></div></header>
      <main className="scroll">
        <div className="page stack" style={{ gap: 18, maxWidth: 520 }}>
          {state === "loading" && <div className="bone" style={{ height: 240 }} />}
          {state === "login" && (
            <>
              <h1 style={{ fontSize: 28 }}>Log in to continue</h1>
              <p className="mut">An app wants to order food for you through Twiggy. Log in first, and you&apos;ll come back here to decide.</p>
              <button className="primary" onClick={login}>Log in to Twiggy</button>
            </>
          )}
          {state === "gone" && <><h1 style={{ fontSize: 28 }}>This request can&apos;t be used</h1><p className="warn">{error}</p></>}
          {(state === "ask" || state === "busy") && ask && (
            <>
              <div>
                <p className="eyebrow">Needs your approval</p>
                <h1 style={{ fontSize: 28 }}>Let {ask.app} order food for you?</h1>
                <p className="mut" style={{ marginTop: 6 }}>The app gave this name itself. You&apos;ll be sent back to <b>{ask.goes_to}</b>. Allow it only if you started this from that app.</p>
              </div>
              <div className="card stack" style={{ gap: 10 }}>
                {[["Search restaurants and read menus", true], ["Fill and change your cart", true], ["Place, track and cancel orders, under the same checks as the app", true], ["Change your food rules, address or password", false], ["See your payment details", false]].map(([what, yes]) => (
                  <div key={what as string} className="row small">
                    <span className="tick" style={yes ? undefined : { background: "var(--soft)", color: "var(--softfg)" }}><Icon name={yes ? "check" : "cross"} size={12} /></span>
                    <span>{yes ? "" : "Can't: "}{what}</span>
                  </div>
                ))}
              </div>
              <p className="small">Your diet and allergies apply to everything it orders, and orders over ₹2,000 or over your budget still need a second confirmation. You can disconnect it any time under You.</p>
              <button className="primary" disabled={state === "busy"} onClick={() => answer("approve")}>Allow {ask.app}</button>
              <button className="pill" disabled={state === "busy"} onClick={() => answer("deny")}>Don&apos;t allow</button>
            </>
          )}
        </div>
      </main>
    </div>
  );
}

type Apps = { mcp_url: string; apps: { id: string; app: string; since: string }[] };
type Wa = { enabled: boolean; number: string | null; linked: string | null };

/** On the profile page: apps connected through OAuth, and the WhatsApp number. */
export function Connections() {
  const [apps, setApps] = useState<Apps | null>(null);
  const [wa, setWa] = useState<Wa | null>(null);
  const [code, setCode] = useState("");
  const [note, setNote] = useState("");
  const load = useCallback(() => {
    api<Apps>("oauth/grants").then(setApps).catch(() => {});
    api<Wa>("whatsapp").then(setWa).catch(() => {});
  }, []);
  useEffect(load, [load]);

  return (
    <div className="stack">
      <h2 style={{ fontSize: 20 }}>ChatGPT and other apps</h2>
      <p className="mut small">Apps that sign in with Twiggy, such as ChatGPT, connect to this address and then ask for your permission:</p>
      {apps && <code className="field small" style={{ display: "block", padding: 14, overflowWrap: "anywhere" }}>{apps.mcp_url}</code>}
      {apps?.apps.map((a) => (
        <div key={a.id} className="between">
          <span><b>{a.app}</b><span className="mut small" style={{ display: "block" }}>Connected {new Date(a.since).toLocaleDateString("en-IN", { dateStyle: "medium" })}</span></span>
          <button className="pill" onClick={async () => { await api(`oauth/grants/${a.id}`, "DELETE").catch(() => {}); load(); }}>Disconnect</button>
        </div>
      ))}
      {apps && !apps.apps.length && <p className="mut small">No apps are connected.</p>}

      <hr className="rule" />
      <h2 style={{ fontSize: 20 }}>WhatsApp</h2>
      {wa && !wa.enabled && <p className="mut small">Ordering by WhatsApp isn&apos;t switched on for this Twiggy yet.</p>}
      {wa?.enabled && wa.linked && (
        <div className="between">
          <span className="small">Linked to the {wa.linked}. Message Genie there to order.</span>
          <button className="pill" onClick={async () => { await api("whatsapp/link", "DELETE").catch(() => {}); setCode(""); load(); }}>Unlink</button>
        </div>
      )}
      {wa?.enabled && !wa.linked && (
        <>
          <p className="mut small">Order by chatting with Genie on WhatsApp. Your food rules and address apply there too.</p>
          {code ? (
            <div className="card stack" style={{ gap: 8 }}>
              <span className="small">Send this code to Twiggy on WhatsApp within 10 minutes:</span>
              <b style={{ fontSize: 32, letterSpacing: "0.12em" }} aria-live="polite">{code}</b>
              {wa.number && <a className="pill" href={`https://wa.me/${wa.number}?text=${encodeURIComponent(`link ${code}`)}`} target="_blank" rel="noreferrer">Open WhatsApp</a>}
              <button className="pill" onClick={load}>I&apos;ve sent it</button>
            </div>
          ) : (
            <button className="pill" onClick={async () => { try { setCode((await api<{ code: string }>("whatsapp/link", "POST")).code); setNote(""); } catch (e) { setNote((e as Error).message); } }}>Connect WhatsApp</button>
          )}
          {note && <p className="err" role="alert">{note}</p>}
        </>
      )}
    </div>
  );
}
