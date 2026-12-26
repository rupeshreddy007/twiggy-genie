"use client";

import { useState } from "react";
import { ALLERGENS, api, CITIES, DIETS, type Profile, rs } from "@/lib/api";
import { Icon, Orb } from "./ui";

type Rules = Pick<Profile, "diet" | "allergens" | "city" | "address" | "budget">;

function RulesForm({ value, onChange }: { value: Rules; onChange: (r: Rules) => void }) {
  const set = (part: Partial<Rules>) => onChange({ ...value, ...part });
  const other = value.allergens.filter((a) => !ALLERGENS.some(([k]) => k === a));
  const toggle = (a: string) =>
    set({ allergens: value.allergens.includes(a) ? value.allergens.filter((x) => x !== a) : [...value.allergens, a] });
  const budget = value.budget ?? 0;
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
        <label className="label" htmlFor="city">City</label>
        <select id="city" className="field" value={value.city} onChange={(e) => set({ city: e.target.value })}>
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

export function SignIn({ onDone }: { onDone: (p: Profile) => void }) {
  const [joining, setJoining] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rules, setRules] = useState<Rules>({ diet: "veg", allergens: [], city: "Bengaluru", address: "", budget: 500 });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = joining ? { email, password, ...rules } : { email, password };
      const { profile } = await api<{ profile: Profile }>(joining ? "auth/signup" : "auth/login", "POST", body);
      onDone(profile);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="scroll">
      <form className="page stack" style={{ maxWidth: 440, gap: 18 }} onSubmit={submit}>
        <div className="home" style={{ minHeight: 0, paddingTop: joining ? 8 : 48 }}>
          <Orb size={joining ? 72 : 168} />
          <h1>{joining ? <>Your <span className="serif">food rules</span></> : <>Hungry? <span className="serif">Just say it.</span></>}</h1>
          <p className="mut">
            {joining
              ? "Genie can never break these, whatever anyone asks."
              : "Genie finds food that fits your diet, allergies and budget, and orders only when you say yes."}
          </p>
        </div>
        <div>
          <label className="label" htmlFor="email">Email</label>
          <input id="email" className="field" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="password">Password{joining && " (8 characters or more)"}</label>
          <input id="password" className="field" type="password" required minLength={joining ? 8 : undefined}
            autoComplete={joining ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {joining && <RulesForm value={rules} onChange={setRules} />}
        {error && <p className="err" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "One moment" : joining ? "Create account" : "Log in"}</button>
        <button type="button" className="pill" onClick={() => { setJoining(!joining); setError(""); }}>
          {joining ? "I already have an account" : "New here? Create an account"}
        </button>
      </form>
    </div>
  );
}

export function ProfilePage({ profile, onSaved, onLogout, onLanguage, onTheme }: {
  profile: Profile; onSaved: (p: Profile) => void; onLogout: () => void; onLanguage: () => void; onTheme: () => void;
}) {
  const [rules, setRules] = useState<Rules>(profile);
  const [message, setMessage] = useState("");
  const [token, setToken] = useState("");
  const [copied, setCopied] = useState(false);

  async function attempt(work: () => Promise<void>) {
    setMessage("");
    try { await work(); } catch (e) { setMessage((e as Error).message); }
  }

  return (
    <div className="scroll">
      <div className="page stack" style={{ gap: 20 }}>
        <div>
          <h1 className="serif" style={{ fontSize: 40 }}>Your food rules</h1>
          <p className="mut">Genie can never break these, whatever anyone asks.</p>
        </div>
        <RulesForm value={rules} onChange={setRules} />
        {message && <p className="err" role="alert">{message}</p>}
        <button className="primary" onClick={() => attempt(async () => {
          const { diet, allergens, city, address, budget } = rules;
          onSaved(await api<Profile>("profile", "PATCH", { diet, allergens, city, address, budget }));
        })}>Save my rules</button>
        <hr className="rule" />
        <div className="between"><span>Genie speaks</span><button className="pill" onClick={onLanguage}>{profile.language === "en" ? "English" : "Hinglish"}</button></div>
        <div className="between"><span>Light or dark</span><button className="pill" onClick={onTheme}>Switch</button></div>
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
            <button className="pill" onClick={() => attempt(async () => setToken((await api<{ token: string }>("tokens", "POST")).token))}>Create a token</button>
          )}
        </div>
        <hr className="rule" />
        <div className="between"><span className="mut small">{profile.email}</span><button className="pill" onClick={onLogout}>Log out</button></div>
      </div>
    </div>
  );
}
