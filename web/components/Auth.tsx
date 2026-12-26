"use client";

import { useCallback, useEffect, useId, useState } from "react";
import { ALLERGENS, api, CITIES, DIETS, type Profile, rs } from "@/lib/api";
import { photo } from "@/lib/dishes";
import { Connections } from "./Connections";
import { Knows } from "./Genie";
import { PinMap } from "./Map";
import { Icon, Orb } from "./ui";

type Rules = Pick<Profile, "diet" | "allergens" | "city" | "address" | "budget"> & { lat?: number; lng?: number };

/** Finds the person with the browser's location and fills in their city and street. */
function LocateButton({ onFound }: { onFound: (r: Partial<Rules>) => void }) {
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [note, setNote] = useState("");
  function locate() {
    if (!navigator.geolocation) return setNote("This browser can't share a location. Choose your city below.");
    setState("busy");
    setNote("");
    navigator.geolocation.getCurrentPosition(async (at) => {
      const { latitude: lat, longitude: lng } = at.coords;
      try {
        const r = await api<{ serviceable: boolean; city: string | null; area: string | null; message?: string }>("location", "POST", { lat, lng });
        if (!r.serviceable || !r.city) { setState("idle"); return setNote(r.message ?? "We don't deliver there yet."); }
        onFound({ city: r.city, lat, lng, ...(r.area ? { address: r.area } : {}) });
        setState("done");
        setNote(r.area ? `Found you near ${r.area}, ${r.city}. Add your flat or house number below.` : `Found you in ${r.city}. Type your address below.`);
      } catch (e) { setState("idle"); setNote((e as Error).message); }
    }, (no) => {
      setState("idle");
      setNote(no.code === no.PERMISSION_DENIED ? "Location is blocked for this site. Allow it in your browser, or choose your city below." : "Couldn't find your location. Choose your city below.");
    }, { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }
  return (
    <div>
      <button type="button" className="pill" style={{ width: "100%" }} disabled={state === "busy"} onClick={locate}>
        <Icon name="pin" size={18} />{state === "busy" ? "Finding you…" : state === "done" ? "Location set. Update it" : "Use my current location"}
      </button>
      <p className="mut small" role="status" style={{ marginTop: 6, minHeight: 18 }}>{note || "Distances and delivery times are worked out from here."}</p>
    </div>
  );
}

function RulesForm({ value, onChange }: { value: Rules; onChange: (r: Rules) => void }) {
  const set = (part: Partial<Rules>) => onChange({ ...value, ...part });
  const other = value.allergens.filter((a) => !ALLERGENS.some(([k]) => k === a));
  const toggle = (a: string) =>
    set({ allergens: value.allergens.includes(a) ? value.allergens.filter((x) => x !== a) : [...value.allergens, a] });
  const budget = value.budget ?? 0;
  const [pinNote, setPinNote] = useState("");
  // A moved pin is checked the same way as "use my location": it must fall in a city we serve.
  async function movePin(p: { lat: number; lng: number }) {
    try {
      const r = await api<{ serviceable: boolean; city: string | null; message?: string }>("location", "POST", p);
      if (r.serviceable && r.city) { set({ city: r.city, lat: p.lat, lng: p.lng }); setPinNote("Pin moved. Check the address below still matches."); }
      else { set({ lat: value.lat, lng: value.lng }); setPinNote(r.message ?? "We don't deliver there yet."); }
    } catch (e) { setPinNote((e as Error).message); }
  }
  return (
    <>
      <div role="group" aria-label="I eat">
        <span className="label">I eat</span>
        <div className="wrap">
          {DIETS.map(([k, name]) => (
            <button key={k} type="button" className="pill" aria-pressed={value.diet === k} onClick={() => set({ diet: k })}>{name}</button>
          ))}
        </div>
      </div>
      <div role="group" aria-label="I am allergic to">
        <span className="label">I am allergic to</span>
        <div className="wrap">
          {[...ALLERGENS, ...other.map((a) => [a, a])].map(([k, name]) => (
            <button key={k} type="button" className="pill" aria-pressed={value.allergens.includes(k)} onClick={() => toggle(k)}>{name}</button>
          ))}
        </div>
      </div>
      <div role="group" aria-label="Usual budget">
        <span className="label">I usually spend up to</span>
        <div className="card between" style={{ padding: 8 }}>
          <button type="button" className="pill icon" aria-label="Lower budget" disabled={!budget} onClick={() => set({ budget: budget - 100 || null })}>−</button>
          <b style={{ fontSize: 24 }} aria-live="polite">{budget ? rs(budget) : "No limit"}</b>
          <button type="button" className="pill icon" aria-label="Raise budget" onClick={() => set({ budget: budget + 100 })}>+</button>
        </div>
      </div>
      <div>
        <span className="label">Where to deliver</span>
        <LocateButton onFound={set} />
        {value.lat !== undefined && value.lng !== undefined && (
          <>
            <PinMap at={{ lat: value.lat, lng: value.lng }} onMove={movePin} />
            <p className="mut small" role="status" style={{ marginTop: 6 }}>{pinNote || "Drag the pin, or tap the map, to the exact spot."}</p>
          </>
        )}
      </div>
      <div>
        <label className="label" htmlFor="city">City</label>
        <select id="city" className="field" value={value.city} onChange={(e) => set({ city: e.target.value, lat: undefined, lng: undefined })}>
          {CITIES.map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
      <div>
        <label className="label" htmlFor="address">Deliver to</label>
        <input id="address" className="field" maxLength={200} autoComplete="street-address" placeholder="Flat, street, area"
          value={value.address} onChange={(e) => set({ address: e.target.value })} />
      </div>
    </>
  );
}

const WALL = ["Masala Dosa", "Pav Bhaji", "Gulab Jamun", "Butter Chicken", "Veg Hakka Noodles", "Chole Bhature", "Idli Sambar", "Hyderabadi Chicken Biryani", "Paneer Butter Masala", "Quinoa Salad", "Prawn Curry", "Vada Pav"];

type Mode = "login" | "signup" | "code" | "forgot" | "reset" | "join";
const FROM_GOOGLE: Record<string, string> = {
  failed: "Google sign-in didn't work. Please try again.",
  password: "This email already has an account. Log in with your password.",
  unavailable: "Google sign-in isn't set up yet. Use your email instead.",
};

function GoogleButton() {
  return (
    <a className="pill" style={{ minHeight: 54, borderRadius: 27, textDecoration: "none", color: "inherit" }} href="/auth/google">
      <svg aria-hidden width={20} height={20} viewBox="0 0 48 48">
        <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.2C12.4 13.7 17.7 9.5 24 9.5z" />
        <path fill="#4285F4" d="M47 24.6c0-1.6-.2-3.1-.4-4.6H24v9h12.9c-.6 3-2.2 5.5-4.8 7.2l7.7 6C44.4 38 47 32 47 24.6z" />
        <path fill="#FBBC05" d="M10.5 28.6a14.5 14.5 0 010-9.2l-7.9-6.2a24 24 0 000 21.6l7.9-6.2z" />
        <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.7-6c-2.2 1.5-4.9 2.3-8.2 2.3-6.3 0-11.6-4.2-13.5-9.9l-7.9 6.2C6.5 42.6 14.6 48 24 48z" />
      </svg>
      Continue with Google
    </a>
  );
}

function PasswordField({ value, onChange, fresh, label }: { value: string; onChange: (v: string) => void; fresh?: boolean; label: string }) {
  const [shown, setShown] = useState(false);
  const id = useId();
  return (
    <div>
      <label className="label" htmlFor={id}>{label}</label>
      <div className="row">
        <input id={id} className="field" type={shown ? "text" : "password"} required minLength={fresh ? 10 : undefined} maxLength={128}
          autoComplete={fresh ? "new-password" : "current-password"} value={value} onChange={(e) => onChange(e.target.value)} />
        <button type="button" className="pill" style={{ minHeight: 54 }} aria-pressed={shown} onClick={() => setShown(!shown)}>{shown ? "Hide" : "Show"}<span className="sr"> password</span></button>
      </div>
      {fresh && <p className="mut small" style={{ marginTop: 6 }}>10 characters or more. A few words together work well.</p>}
    </div>
  );
}

export function SignIn({ onDone }: { onDone: (p: Profile) => void }) {
  const [from] = useState(() => new URLSearchParams(location.search).get("signin") ?? "");
  const [mode, setMode] = useState<Mode>(from === "join" ? "join" : "login");
  const [google, setGoogle] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState("");
  const [rules, setRules] = useState<Rules>({ diet: "veg", allergens: [], city: "Bengaluru", address: "", budget: 500 });
  const [error, setError] = useState(FROM_GOOGLE[from] ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (from) history.replaceState(null, "", "/");
    api<{ google_client_id: string }>("auth/options").then((o) => setGoogle(!!o.google_client_id)).catch(() => {});
  }, [from]);

  function go(to: Mode) {
    setMode(to); setError(""); setNote(""); setCode("");
    if (to === "reset" || to === "login") setPassword("");
  }
  const done = (r: { profile: Profile }) => onDone(r.profile);
  async function sendCode(to: "code" | "reset") {
    const path = to === "code" ? "auth/signup" : "auth/forgot";
    const r = await api<{ challenge: string }>(path, "POST", to === "code" ? { email, password, ...rules } : { email });
    setChallenge(r.challenge);
  }
  async function attempt(work: () => Promise<void>) {
    setBusy(true); setError(""); setNote("");
    try { await work(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  const submit = () => attempt(async () => {
    if (mode === "login") done(await api("auth/login", "POST", { email, password }));
    if (mode === "join") done(await api("auth/google/finish", "POST", rules));
    if (mode === "code") done(await api("auth/verify", "POST", { challenge, code }));
    if (mode === "reset") done(await api("auth/reset", "POST", { challenge, code, password }));
    if (mode === "signup") { await sendCode("code"); go("code"); }
    if (mode === "forgot") { await sendCode("reset"); go("reset"); }
  });

  const TITLE: Record<Mode, React.ReactNode> = {
    login: <>Don&apos;t browse. Just ask Genie.</>,
    signup: <>Create your <span className="serif">account</span></>,
    join: <>Last step: your <span className="serif">food rules</span></>,
    code: <>Check your <span className="serif">email</span></>,
    forgot: <>Forgot your <span className="serif">password?</span></>,
    reset: <>Choose a new <span className="serif">password</span></>,
  };
  const HELP: Record<Mode, string> = {
    login: "He searches, compares and builds your order around your diet, allergies and budget. You approve it with one tap.",
    signup: "Genie can never break your food rules, whatever anyone asks.",
    join: "Google confirmed your email. Genie can never break these rules, whatever anyone asks.",
    code: `We sent a 6-digit code to ${email}. It works for 15 minutes.`,
    forgot: "Enter your email and we'll send you a code.",
    reset: `If ${email} has an account, we've sent it a 6-digit code.`,
  };
  const ACTION: Record<Mode, string> = {
    login: "Log in", signup: "Send my code", join: "Start ordering", code: "Create account", forgot: "Send a code", reset: "Save and log in",
  };
  const asksEmail = mode === "login" || mode === "signup" || mode === "forgot";
  const asksCode = mode === "code" || mode === "reset";

  return (
    <div className="auth">
    <div className="wall" aria-hidden>{WALL.map((n) => <img key={n} src={photo(n)} alt="" />)}</div>
    <div className="scroll">
      <form className="page stack" style={{ maxWidth: 440, gap: 18 }} onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="home" style={{ minHeight: 0, paddingTop: mode === "login" ? 24 : 8 }}>
          {mode === "login" ? <div className="lampart"><img src="/genie/lamp.webp" alt="" width={360} height={169} /></div> : <Orb size={56} />}
          <h1>{TITLE[mode]}</h1>
          <p className="mut" style={{ overflowWrap: "anywhere" }}>{HELP[mode]}</p>
        </div>
        {google && (mode === "login" || mode === "signup") && (
          <>
            <GoogleButton />
            <div className="row mut small" aria-hidden><hr className="rule" style={{ flex: 1 }} />or use email<hr className="rule" style={{ flex: 1 }} /></div>
          </>
        )}
        {asksEmail && (
          <div>
            <label className="label" htmlFor="email">Email</label>
            <input id="email" className="field" type="email" required maxLength={254} autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
        )}
        {asksCode && (
          <div>
            <label className="label" htmlFor="code">6-digit code</label>
            <input key={mode} id="code" className="field" style={{ fontSize: 24, letterSpacing: 8 }} required autoFocus inputMode="numeric" autoComplete="one-time-code"
              pattern="[0-9]{6}" title="The 6 digits from the email" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          </div>
        )}
        {(mode === "login" || mode === "signup") && <PasswordField key={mode} label="Password" fresh={mode === "signup"} value={password} onChange={setPassword} />}
        {mode === "reset" && <PasswordField label="New password" fresh value={password} onChange={setPassword} />}
        {(mode === "signup" || mode === "join") && <RulesForm value={rules} onChange={setRules} />}
        {error && <p className="err" role="alert">{error}</p>}
        {note && <p className="mut" role="status">{note}</p>}
        <button className="primary" disabled={busy}>{busy ? "One moment" : ACTION[mode]}</button>
        {mode === "login" && <button type="button" className="pill" onClick={() => go("signup")}>New here? Create an account</button>}
        {mode === "login" && <button type="button" className="mut" style={{ minHeight: 44, textDecoration: "underline" }} onClick={() => go("forgot")}>Forgot password?</button>}
        {asksCode && (
          <button type="button" className="pill" disabled={busy} onClick={() => attempt(async () => {
            await sendCode(mode === "code" ? "code" : "reset");
            setCode("");
            setNote("Sent. Use the newest code. Check spam if you don't see it.");
          })}>Send a new code</button>
        )}
        {mode !== "login" && <button type="button" className="pill" onClick={() => go(mode === "code" ? "signup" : "login")}>{mode === "code" ? "Change my details" : "Back to log in"}</button>}
        <p className="mut small" style={{ textAlign: "center" }}><a href="/privacy">How we handle your data</a></p>
      </form>
    </div>
    </div>
  );
}

function Security({ profile, onLogout }: { profile: Profile; onLogout: () => void }) {
  const [open, setOpen] = useState<"" | "password" | "close">("");
  const [current, setCurrent] = useState("");
  const [fresh, setFresh] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  async function attempt(work: () => Promise<void>) {
    setError("");
    try { await work(); } catch (e) { setError((e as Error).message); }
  }
  const show = (what: typeof open) => { setOpen(open === what ? "" : what); setCurrent(""); setFresh(""); setNote(""); setError(""); };
  return (
    <div className="stack">
      <h2 style={{ fontSize: 20 }}>Your account</h2>
      <p className="mut small" style={{ overflowWrap: "anywhere" }}>{profile.email}. You sign in with {[profile.has_google && "Google", profile.has_password && "a password"].filter(Boolean).join(" or ")}.</p>
      {profile.has_password && <button className="pill" aria-expanded={open === "password"} onClick={() => show("password")}>Change password</button>}
      {open === "password" && (
        <form className="card stack" onSubmit={(e) => { e.preventDefault(); attempt(async () => {
          await api("auth/password", "POST", { current, password: fresh });
          show("");
          setNote("Password changed. Other devices are logged out.");
        }); }}>
          <PasswordField label="Current password" value={current} onChange={setCurrent} />
          <PasswordField label="New password" fresh value={fresh} onChange={setFresh} />
          <button className="primary">Save new password</button>
        </form>
      )}
      {note && <p role="status">{note}</p>}
      {error && <p className="err" role="alert">{error}</p>}
      <button className="pill" onClick={onLogout}>Log out</button>
      <button className="pill" onClick={() => attempt(async () => { await api("auth/logout-everywhere", "POST"); location.reload(); })}>Log out on every device</button>
      <button className="pill" aria-expanded={open === "close"} onClick={() => show("close")}>Delete my account</button>
      {open === "close" && (
        <form className="card stack" onSubmit={(e) => { e.preventDefault(); attempt(async () => { await api("auth/close", "POST", { confirm: current }); location.reload(); }); }}>
          <p>This deletes your profile, cart, orders, chats and tokens. It can&apos;t be undone.</p>
          {profile.has_password ? <PasswordField label="Your password" value={current} onChange={setCurrent} /> : (
            <div>
              <label className="label" htmlFor="confirm">Type your email to confirm</label>
              <input id="confirm" className="field" required autoComplete="off" value={current} onChange={(e) => setCurrent(e.target.value)} />
            </div>
          )}
          <button className="primary" style={{ background: "var(--stop-bg)", color: "#fff" }}>Delete forever</button>
        </form>
      )}
      <a className="mut small" href="/privacy">How we handle your data</a>
    </div>
  );
}

export function ProfilePage({ profile, onSaved, onLogout, onLanguage, onTheme, onHelp }: {
  profile: Profile; onSaved: (p: Profile) => void; onLogout: () => void; onLanguage: () => void; onTheme: () => void; onHelp: () => void;
}) {
  const [rules, setRules] = useState<Rules>(profile);
  const [message, setMessage] = useState("");
  const [token, setToken] = useState("");
  const [copied, setCopied] = useState(false);
  const [tokens, setTokens] = useState<{ id: string; created_at: string }[]>([]);
  const loadTokens = useCallback(() => api<typeof tokens>("tokens").then(setTokens).catch(() => {}), []);
  useEffect(() => { loadTokens(); }, [loadTokens]);

  async function attempt(work: () => Promise<void>) {
    setMessage("");
    try { await work(); } catch (e) { setMessage((e as Error).message); }
  }

  return (
    <div className="scroll">
      <div className="page stack" style={{ gap: 20 }}>
        <div data-spot="profile">
          <h1 style={{ fontSize: 30 }}>Your food rules</h1>
          <p className="mut">Genie can never break these, whatever anyone asks.</p>
        </div>
        <RulesForm value={rules} onChange={setRules} />
        {message && <p className="err" role="alert">{message}</p>}
        <button className="primary" onClick={() => attempt(async () => {
          const { diet, allergens, city, address, budget, lat, lng } = rules;
          onSaved(await api<Profile>("profile", "PATCH", { diet, allergens, city, address, budget, ...(lat !== undefined && lng !== undefined ? { lat, lng } : {}) }));
        })}>Save my rules</button>
        <hr className="rule" />
        <div className="between"><span>Genie speaks</span><button className="pill" onClick={onLanguage}>{profile.language === "en" ? "English" : "Hinglish"}</button></div>
        <div className="between"><span>Light or dark</span><button className="pill" onClick={onTheme}>Switch</button></div>
        <div className="between"><span>Problem with an order, or a question?</span><button className="pill" onClick={onHelp}>Help and support</button></div>
        <hr className="rule" />
        <div className="stack">
          <h2 style={{ fontSize: 20 }}>What Genie may do</h2>
          <p className="mut small">You stay in charge of anything that costs money. These limits are built in and can&apos;t be talked around.</p>
          {[["Search and suggest", "Always"], ["Fill your cart", "Always"], ["Place an order", "Only with your yes"], ["Break your food rules", "Never"]].map(([what, when]) => (
            <div key={what} className="between may"><span>{what}</span><b>{when}</b></div>
          ))}
        </div>
        <hr className="rule" />
        <Knows />
        <hr className="rule" />
        <Connections />
        <hr className="rule" />
        <div className="stack">
          <h2 style={{ fontSize: 20 }}>Use Twiggy from another assistant</h2>
          <p className="mut small">Claude Desktop, Cursor and other MCP apps can order for you with a private token. The same rules apply there.</p>
          {token ? (
            <>
              <code className="field small" style={{ display: "block", padding: 16, overflowWrap: "anywhere" }}>{token}</code>
              <p className="small">Copy it now. It won&apos;t be shown again.</p>
              <button className="pill" onClick={async () => { await navigator.clipboard.writeText(token); setCopied(true); }}>
                {copied ? <><Icon name="check" size={16} />Copied</> : "Copy token"}
              </button>
            </>
          ) : (
            <button className="pill" onClick={() => attempt(async () => { setToken((await api<{ token: string }>("tokens", "POST")).token); loadTokens(); })}>Create a token</button>
          )}
          {tokens.map((t) => (
            <div key={t.id} className="between">
              <span className="small">Token made {new Date(t.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</span>
              <button className="pill" onClick={() => attempt(async () => { await api(`tokens/${t.id}`, "DELETE"); setToken(""); loadTokens(); })}>Turn off</button>
            </div>
          ))}
        </div>
        <hr className="rule" />
        <Security profile={profile} onLogout={onLogout} />
      </div>
    </div>
  );
}
