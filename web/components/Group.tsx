"use client";

import { useCallback, useEffect, useState } from "react";
import { ALLERGENS, allergenName, api, ApiError, DIETS, type GroupState, type MemberView, rs, why } from "@/lib/api";
import { photo } from "@/lib/dishes";
import { Icon, Sheet, Stepper } from "./ui";

const LINK = "twiggy.group";
export const savedLink = () => { try { return localStorage.getItem(LINK) ?? ""; } catch { return ""; } };
export const saveLink = (token: string) => { try { if (token) localStorage.setItem(LINK, token); else localStorage.removeItem(LINK); } catch { /* private mode */ } };

const CLOSED: Record<string, string> = {
  placed: "The host has placed this order. Nothing more can be added.",
  ended: "The host ended this group order.",
  expired: "This link has run out. Ask the host for a new one.",
};
const left = (until: string) => {
  const min = Math.max(0, Math.round((new Date(until).getTime() - Date.now()) / 60000));
  return min >= 60 ? `${Math.floor(min / 60)} h ${min % 60} min` : `${min} min`;
};

/** Keeps a group's state fresh from the server's event stream, and stops when the group closes. */
function useLive(path: string | null, on: (g: GroupState) => void) {
  useEffect(() => {
    if (!path) return;
    const source = new EventSource(`/api/${path}`);
    source.addEventListener("group", (e) => {
      const g = JSON.parse((e as MessageEvent).data) as GroupState | null;
      if (!g || g.status !== "open") source.close();
      if (g) on(g);
    });
    return () => source.close();
  }, [path, on]);
}

function People({ group }: { group: GroupState }) {
  return (
    <div className="stack" style={{ gap: 10 }}>
      {group.people.map((p, n) => (
        <div key={n} className="card" style={{ padding: 14 }}>
          <div className="between"><b>{p.you ? "You" : p.name}{p.host && !p.you && <span className="tag" style={{ marginLeft: 8 }}>Places the order</span>}</b><b>{rs(p.share)}</b></div>
          {p.items.length
            ? <p className="mut small" style={{ marginTop: 4 }}>{p.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</p>
            : <p className="mut small" style={{ marginTop: 4 }}>Nothing added yet</p>}
        </div>
      ))}
      <div className="between"><span>Total so far</span><b style={{ fontSize: 22 }}>{rs(group.total)}</b></div>
    </div>
  );
}

/** The host's side: the link to share, who has joined and what each person owes. */
export function HostGroup({ group, onChange, onClose, onRenew }: {
  group: GroupState; onChange: (g: GroupState | null) => void; onClose: () => void; onRenew: () => Promise<void>;
}) {
  const [token, setToken] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => setToken(savedLink()), [group]);
  const link = token ? `${location.origin}/g/${token}` : "";
  const friends = group.people.length - 1;

  async function share() {
    try {
      if (navigator.share) await navigator.share({ title: "Twiggy group order", text: `Add what you want from ${group.restaurant_name}`, url: link });
      else { await navigator.clipboard.writeText(link); setNote("Link copied"); }
    } catch { /* the person closed the share sheet */ }
  }
  async function end() {
    setBusy(true);
    try { await api("group", "DELETE"); saveLink(""); onChange(null); onClose(); }
    catch (e) { setNote((e as Error).message); }
    setBusy(false);
  }

  return (
    <Sheet title="Order with friends" onClose={onClose}>
      <div className="stack" style={{ gap: 14 }}>
        <p className="mut">Friends open your link and add their own dishes from {group.restaurant_name}. Each friend sets their own diet and allergies. Only you can place the order.</p>
        {link ? (
          <>
            <label className="sr" htmlFor="grouplink">Link to share</label>
            <input id="grouplink" className="field" readOnly value={link} onFocus={(e) => e.target.select()} />
            <div className="wrap">
              <button className="primary" style={{ flex: 1 }} onClick={share}><Icon name="go" size={18} />Share link</button>
              <button className="pill" onClick={async () => { await navigator.clipboard.writeText(link).then(() => setNote("Link copied"), () => setNote("Copy the link from the box above.")); }}>Copy</button>
            </div>
            <a className="pill" href={link} target="_blank" rel="noreferrer">Add dishes for someone who is with you</a>
            <p className="mut small">Ordering for a parent or a guest? Open the link yourself, enter their name and what they eat, and pick their dishes. Your own food rules stay as they are.</p>
            <p className="mut small">Works for {left(group.expires_at)} more. Anyone with the link can add dishes, so send it only to people you trust.</p>
          </>
        ) : (
          <p className="warn">The link is shown only on the device where you made it. Make a new link to invite people from here.</p>
        )}
        <p className="small" role="status" style={{ minHeight: 20, color: "var(--good)", fontWeight: 600 }}>{note}</p>
        <h3 style={{ fontSize: 18 }}>{friends === 0 ? "Nobody has joined yet" : `${friends} ${friends === 1 ? "friend has" : "friends have"} joined`}</h3>
        <People group={group} />
        <button className="pill" disabled={busy} onClick={async () => { setBusy(true); await onRenew(); setBusy(false); setNote("New link made. The old one no longer works."); }}>Make a new link</button>
        <p className="mut small">A new link starts again: friends who joined with the old link are removed with their dishes.</p>
        <button className="pill" disabled={busy} style={{ color: "var(--solid)" }} onClick={end}>End group order</button>
      </div>
    </Sheet>
  );
}

/** The page a friend lands on from the shared link. No account needed. */
export function Friend({ token }: { token: string }) {
  const key = `twiggy.gm.${token.slice(0, 24)}`;
  const [invite, setInvite] = useState<{ restaurant_name: string; status: string; expires_at: string } | null>(null);
  const [pass, setPass] = useState<string | null>(null);
  const [view, setView] = useState<MemberView | null>(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ name: "", diet: "veg", allergens: [] as string[] });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<typeof invite>(`g/${token}`).then(setInvite, (e) => setError(e.message));
    try { setPass(localStorage.getItem(key) ?? ""); } catch { setPass(""); }
  }, [token, key]);
  useEffect(() => {
    if (!pass) return;
    api<MemberView>(`gm/${pass}`).then(setView, () => { setPass(""); try { localStorage.removeItem(key); } catch { /* private mode */ } });
  }, [pass, key]);
  const fresh = useCallback((g: GroupState) => setView((v) => (v ? { ...v, ...g } : v)), []);
  useLive(pass && view ? `gm/${pass}/events` : null, fresh);

  async function join(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api<{ member_token: string }>(`g/${token}/join`, "POST", form);
      try { localStorage.setItem(key, r.member_token); } catch { /* private mode: works until the tab closes */ }
      setPass(r.member_token);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  async function set(dish_id: string, quantity: number) {
    setError("");
    try { setView(await api<MemberView>(`gm/${pass}/items`, "POST", { dish_id, quantity })); }
    catch (e) {
      setError((e as Error).message);
      if ((e as ApiError).status === 410) api<MemberView>(`gm/${pass}`).then(setView, () => {});
    }
  }

  const status = view?.status ?? invite?.status;
  const place = view?.restaurant_name ?? invite?.restaurant_name;
  const me = view?.people.find((p) => p.you);
  const count = (id: string) => me?.items.find((i) => i.dish_id === id)?.quantity ?? 0;
  const toggle = (a: string) => setForm((f) => ({ ...f, allergens: f.allergens.includes(a) ? f.allergens.filter((x) => x !== a) : [...f.allergens, a] }));

  return (
    <div className="shell" style={{ gridTemplateRows: "auto minmax(0, 1fr)" }}>
      <header className="top"><div className="between"><span className="logo">twiggy</span><span className="mut small">Group order</span></div></header>
      <main className="scroll">
        <div className="page stack" style={{ gap: 18 }}>
          {!invite && !error && <div className="bone" style={{ height: 220 }} />}
          {!invite && error && <><h1 style={{ fontSize: 28 }}>This link doesn&apos;t work</h1><p className="mut">{error}</p></>}
          {invite && status !== "open" && (
            <><h1 style={{ fontSize: 28 }}>Group order at {place}</h1><p className="warn">{CLOSED[status ?? "ended"]}</p></>
          )}
          {invite && status === "open" && !view && pass === "" && (
            <form className="stack" style={{ gap: 16 }} onSubmit={join}>
              <div>
                <p className="eyebrow">You&apos;re invited</p>
                <h1 style={{ fontSize: 30 }}>Add your food from {place}</h1>
                <p className="mut" style={{ marginTop: 6 }}>Your friend is ordering and will place the order for everyone. Tell us your food rules and we&apos;ll hide what you can&apos;t eat.</p>
              </div>
              <div>
                <label htmlFor="who" style={{ fontWeight: 600, display: "block", marginBottom: 6 }}>Your name</label>
                <input id="who" className="field" required maxLength={30} autoComplete="given-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </div>
              <fieldset style={{ border: 0, padding: 0 }}>
                <legend style={{ fontWeight: 600, marginBottom: 6 }}>What you eat</legend>
                <div className="wrap">{DIETS.map(([k, name]) => <button key={k} type="button" className="pill" aria-pressed={form.diet === k} onClick={() => setForm({ ...form, diet: k })}>{name}</button>)}</div>
              </fieldset>
              <fieldset style={{ border: 0, padding: 0 }}>
                <legend style={{ fontWeight: 600, marginBottom: 6 }}>Allergies, if any</legend>
                <div className="wrap">{ALLERGENS.map(([k, name]) => <button key={k} type="button" className="pill" aria-pressed={form.allergens.includes(k)} onClick={() => toggle(k)}>{name}</button>)}</div>
              </fieldset>
              {error && <p className="err" role="alert">{error}</p>}
              <button className="primary" disabled={busy || !form.name.trim()}>Join the order</button>
              <p className="mut small">We keep your name and food rules only for this order. The host sees your name and what you add.</p>
            </form>
          )}
          {view && status === "open" && (
            <>
              <div>
                <p className="eyebrow">Group order · closes in {left(view.expires_at)}</p>
                <h1 style={{ fontSize: 30 }}>{view.restaurant_name}</h1>
                <p className="mut" style={{ marginTop: 6 }}>
                  Adding as {view.me.name} · {DIETS.find(([k]) => k === view.me.diet)?.[1]}{view.me.allergens.length > 0 && ` · no ${view.me.allergens.map(allergenName).join(", ")}`}
                </p>
              </div>
              {!view.restaurant_open && <p className="warn">This restaurant has closed for now, so nothing can be added.</p>}
              {error && <p className="err" role="alert">{error}</p>}
              <section className="stack" style={{ gap: 12 }}>
                <h2 style={{ fontSize: 20 }}>Menu</h2>
                {[...view.dishes].sort((a, b) => Number(b.allowed) - Number(a.allowed) || a.name.localeCompare(b.name) || a.price - b.price).map((d) => (
                  <div key={d.dish_id} className="row" style={d.allowed ? undefined : { opacity: 0.6 }}>
                    <img className="thumb" src={photo(d.name)} alt="" loading="lazy" style={d.allowed ? undefined : { filter: "grayscale(1)" }} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <b style={{ display: "block" }}>{d.name}</b>
                      <span className="mut small">{rs(d.price)}{!d.allowed && ` · ${why(d)}`}</span>
                    </div>
                    {d.allowed && view.restaurant_open && (count(d.dish_id)
                      ? <Stepper value={count(d.dish_id)} name={d.name} onChange={(n) => set(d.dish_id, n)} />
                      : <button className="add" aria-label={`Add ${d.name}`} onClick={() => set(d.dish_id, 1)}>Add</button>)}
                  </div>
                ))}
              </section>
              <section className="stack" style={{ gap: 12 }}>
                <h2 style={{ fontSize: 20 }}>Everyone&apos;s order</h2>
                <People group={view} />
                <p className="mut small">The host checks the cart and places the order. Your share is {rs(me?.share ?? 0)}; settle it with them directly.</p>
              </section>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
