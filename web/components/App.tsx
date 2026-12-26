"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { allergenName, api, ApiError, type Cart, chat, DIETS, type Order, type Preview, type Profile, type Restaurant, rs, type ToolLine } from "@/lib/api";
import { ProfilePage, SignIn } from "./Auth";
import { CartPanel, Checkout, DishList, OrdersPage, PreviewCard, SearchPage, Tracker } from "./Food";
import { Icon, Orb, Sheet } from "./ui";

type Turn = {
  key: number;
  me?: string;
  text: string;
  steps: ToolLine[];
  dishes?: Restaurant[];
  preview?: Preview;
  second?: string[];
  order?: Order;
  error?: string;
  busy: boolean;
};
type View = "genie" | "search" | "orders" | "profile";

const COPY = {
  en: {
    head: ["What are you", "craving", "today?"], ask: "Tell Genie what you want", reply: "Say yes to order, or change it",
    ideas: ["Something spicy under ₹300, fast", "A light lunch", "I'm hungry, you choose", "Order my usual"],
  },
  hinglish: {
    head: ["Aaj kya", "khaana", "hai?"], ask: "Genie ko batao kya chahiye", reply: "Haan bolo, ya change batao",
    ideas: ["Kuch spicy, ₹300 ke andar, jaldi", "Halka lunch chahiye", "Bhook lagi hai, tum choose karo", "Mera usual order karo"],
  },
};

function Steps({ steps, busy }: { steps: ToolLine[]; busy: boolean }) {
  const [open, setOpen] = useState(false);
  if (!steps.length) return null;
  return (
    <div className="steps" aria-label="What Genie did">
      {steps.map((s, i) => (
        <div key={i} className="step rise">
          {s.line === undefined ? (busy ? <span className="pulse" /> : <Icon name="cross" size={16} />)
            : <span style={{ color: s.ok ? "var(--good)" : "var(--warm)" }}><Icon name={s.ok ? "check" : "cross"} size={16} /></span>}
          <span>{s.line ?? "Working on it"}{open && s.line && <code>{s.tool} {JSON.stringify(s.args)} · {s.ms} ms</code>}</span>
        </div>
      ))}
      {!busy && (
        <button className="small mut" style={{ alignSelf: "flex-start", minHeight: 32, textDecoration: "underline" }} aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide details" : "Show details"}
        </button>
      )}
    </div>
  );
}

export default function App() {
  const [profile, setProfile] = useState<Profile | null | undefined>(undefined);
  const [offline, setOffline] = useState("");
  const [view, setView] = useState<View>("genie");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [state, setState] = useState("idle");
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartOpen, setCartOpen] = useState(false);
  const [checkout, setCheckout] = useState(false);
  const [swap, setSwap] = useState<{ dish_id: string } | null>(null);
  const [toast, setToast] = useState("");
  const session = useRef<string | undefined>(undefined);
  const end = useRef<HTMLDivElement>(null);
  const counter = useRef(0);

  const refreshCart = useCallback(() => api<{ cart: Cart }>("cart").then((r) => setCart(r.cart)).catch(() => {}), []);

  useEffect(() => {
    api<Profile>("profile").then(
      (p) => { setProfile(p); refreshCart(); },
      (e: ApiError) => (e.status === 401 ? setProfile(null) : setOffline(e.message)),
    );
  }, [refreshCart]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns, view]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  const patchLast = (change: (t: Turn) => Turn) => setTurns((all) => [...all.slice(0, -1), change(all[all.length - 1])]);

  async function send(message: string, via: "text" | "button" = "text") {
    if (busy || (!message.trim() && via === "text")) return;
    setView("genie");
    setBusy(true);
    setText("");
    setTurns((all) => [...all, { key: counter.current++, me: message || "Yes, order it", text: "", steps: [], busy: true }]);
    try {
      await chat({ message, session_id: session.current, via }, (e) => {
        switch (e.type) {
          case "session": session.current = e.session_id; break;
          case "text": patchLast((t) => ({ ...t, text: t.text + e.text })); break;
          case "tool_start": patchLast((t) => ({ ...t, steps: [...t.steps, { tool: e.tool }] })); break;
          case "tool_result":
            patchLast((t) => {
              const steps = t.steps.at(-1)?.line === undefined ? t.steps.slice(0, -1) : t.steps;
              return { ...t, steps: [...steps, e] };
            });
            break;
          case "dishes": patchLast((t) => ({ ...t, dishes: e.restaurants })); break;
          case "cart": setCart(e.cart); break;
          case "preview": patchLast((t) => ({ ...t, preview: e.preview })); setCart(e.preview.cart); break;
          case "second":
            // The same order, asked again: carry the earlier card over with the reason on it.
            setTurns((all) => {
              const card = all.findLast((t) => t.preview)?.preview;
              return all.map((t, i) => (i === all.length - 1 ? { ...t, preview: card, second: e.reasons } : t));
            });
            break;
          case "order": patchLast((t) => ({ ...t, order: e.order })); break;
          case "error": patchLast((t) => ({ ...t, error: e.message })); break;
          case "done": setState(e.state); break;
        }
      });
    } catch (e) {
      patchLast((t) => ({ ...t, error: (e as Error).message }));
    }
    patchLast((t) => ({ ...t, busy: false }));
    setBusy(false);
    refreshCart();
  }

  async function change(d: { dish_id: string }, quantity = 1, mode: "add" | "set" = "add", replace = false) {
    try {
      const r = await api<{ cart: Cart }>("cart/items", "POST", { dish_id: d.dish_id, quantity, mode, replace_cart: replace });
      setCart(r.cart);
      setSwap(null);
      if (mode === "add") setToast("Added to your cart");
    } catch (e) {
      if ((e as ApiError).code === "OTHER_RESTAURANT_IN_CART") setSwap(d);
      else setToast((e as Error).message);
    }
  }
  const add = (d: { dish_id: string }, quantity?: number, mode?: "add" | "set") => change(d, quantity, mode);

  async function logout() {
    await api("auth/logout", "POST").catch(() => {});
    location.reload();
  }
  async function flipLanguage() {
    try { setProfile(await api<Profile>("profile", "PATCH", { language: profile?.language === "en" ? "hinglish" : "en" })); }
    catch (e) { setToast((e as Error).message); }
  }
  function flipTheme() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.theme = next;
  }

  if (offline) {
    return <div className="shell"><span /><div className="home"><Orb size={120} /><p role="alert">{offline}</p><button className="pill" onClick={() => location.reload()}>Try again</button></div></div>;
  }
  if (profile === undefined) return <div className="shell"><span /><div className="home"><Orb size={120} fast /></div></div>;
  if (profile === null) {
    return (
      <div className="shell">
        <header className="top"><span className="logo">twiggy</span><button className="pill icon" aria-label="Switch light and dark" onClick={flipTheme}><Icon name="sun" size={18} /></button></header>
        <main className="main"><SignIn onDone={(p) => { setProfile(p); refreshCart(); }} /></main>
      </div>
    );
  }

  const copy = COPY[profile.language];
  const waiting = state !== "idle";
  const count = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0;
  const rules = [
    DIETS.find(([k]) => k === profile.diet)?.[1],
    ...(profile.allergens.length ? [`no ${profile.allergens.map(allergenName).join(", ")}`] : []),
    ...(profile.budget ? [`up to ${rs(profile.budget)}`] : []),
  ].join(" · ");
  const lastCard = turns.findLastIndex((t) => t.preview);
  const cartBody = (
    <CartPanel cart={cart} onSet={add} onReview={() => { setCartOpen(false); setCheckout(true); }} />
  );

  return (
    <div className="shell">
      <header className="top">
        <button className="logo" onClick={() => setView("genie")}>twiggy</button>
        <nav className="nav" aria-label="Main">
          <button className="pill" aria-current={view === "genie" ? "page" : undefined} onClick={() => setView("genie")}><Icon name="spark" size={16} />Genie</button>
          <button className="pill" aria-current={view === "search" ? "page" : undefined} onClick={() => setView("search")}><Icon name="search" size={16} /><span className="hide-s">Search</span><span className="sr">Search dishes and restaurants</span></button>
          <button className="pill" aria-current={view === "orders" ? "page" : undefined} onClick={() => setView("orders")}><Icon name="bag" size={16} /><span className="hide-s">Orders</span><span className="sr">Your orders</span></button>
        </nav>
        <div className="nav">
          <button className="pill hide-s" onClick={flipLanguage}>
            {profile.language === "en" ? "English" : "Hinglish"}<span className="sr">. Switch language</span>
          </button>
          <button className="pill icon hide-s" aria-label="Switch light and dark" onClick={flipTheme}><Icon name="sun" size={18} /></button>
          <button className="pill icon" aria-label="Your food rules" aria-current={view === "profile" ? "page" : undefined} onClick={() => setView("profile")}><Icon name="user" size={18} /></button>
        </div>
      </header>

      <div className="body">
        <main className="main">
          {view === "search" && <SearchPage onAdd={add} />}
          {view === "orders" && <OrdersPage />}
          {view === "profile" && <ProfilePage profile={profile} onLogout={logout} onLanguage={flipLanguage} onTheme={flipTheme} onSaved={(p) => { setProfile(p); refreshCart(); setView("genie"); setToast("Saved your food rules"); }} />}
          {view === "genie" && (
            <>
              <div className="scroll">
                {turns.length === 0 ? (
                  <div className="page home">
                    <Orb size={168} />
                    <h1>{copy.head[0]} <span className="serif">{copy.head[1]}</span> {copy.head[2]}</h1>
                    <button className="pill" onClick={() => setView("profile")}><span style={{ color: "var(--good)" }}><Icon name="check" size={16} /></span>{rules}</button>
                    <div className="ideas">{copy.ideas.map((i) => <button key={i} className="idea glass" onClick={() => send(i)}>{i}</button>)}</div>
                  </div>
                ) : (
                  <div className="page thread" aria-live="polite">
                    {turns.map((t, i) => (
                      <div key={t.key} className="thread">
                        <div className="me rise">{t.me}</div>
                        {t.busy && !t.steps.length && !t.text && <Orb size={44} fast />}
                        <Steps steps={t.steps} busy={t.busy} />
                        {t.order && <Tracker order={t.order} />}
                        {t.preview && (
                          <PreviewCard preview={t.preview} second={t.second} live={waiting && i === lastCard && !t.busy} busy={busy}
                            onConfirm={() => send("", "button")} onDecline={() => send("No")} />
                        )}
                        {t.text && <div className="said">{t.text}</div>}
                        {!t.busy && !t.preview && !t.order && t.dishes && <DishList restaurants={t.dishes} onAdd={add} />}
                        {t.error && <p className="err" role="alert">{t.error}</p>}
                      </div>
                    ))}
                    <div ref={end} />
                  </div>
                )}
              </div>
              {count > 0 && !waiting && (
                <button className="cartbar between" onClick={() => setCartOpen(true)}><span>{count} in your cart</span><span>{rs(cart!.total)}</span></button>
              )}
              <div className="composer">
                <form className="glass" onSubmit={(e) => { e.preventDefault(); send(text); }}>
                  <label className="sr" htmlFor="ask">Message Genie</label>
                  <input id="ask" autoComplete="off" maxLength={1000} placeholder={waiting ? copy.reply : copy.ask} value={text} onChange={(e) => setText(e.target.value)} />
                  <button className="send" aria-label="Send" disabled={busy || !text.trim()}><Icon name="up" /></button>
                </form>
              </div>
            </>
          )}
          {view === "search" && count > 0 && (
            <div style={{ padding: "8px 0 16px", display: "grid" }}>
              <button className="cartbar between" onClick={() => setCartOpen(true)}><span>{count} in your cart</span><span>{rs(cart!.total)}</span></button>
            </div>
          )}
        </main>
        <aside className="side glass" aria-label="Your cart"><h2 className="serif" style={{ fontSize: 30, marginBottom: 14 }}>Your cart</h2>{cartBody}</aside>
      </div>

      {cartOpen && <Sheet title="Your cart" onClose={() => setCartOpen(false)}>{cartBody}</Sheet>}
      {checkout && (
        <Checkout onClose={() => setCheckout(false)} onPlaced={(o) => {
          setCheckout(false);
          setState("idle");
          refreshCart();
          setView("genie");
          setTurns((all) => [...all, { key: counter.current++, me: "Order it", text: "Done, your order is placed.", steps: [], order: o, busy: false }]);
        }} />
      )}
      {swap && (
        <Sheet title="Start a new cart?" onClose={() => setSwap(null)}>
          <p>Your cart has dishes from {cart?.restaurant?.name}. A cart holds one restaurant at a time.</p>
          <button className="primary" onClick={() => change(swap, 1, "add", true)}>Empty it and add this</button>
          <button className="pill" onClick={() => setSwap(null)}>Keep my cart</button>
        </Sheet>
      )}
      <div role="status" style={{ position: "fixed", left: 0, right: 0, bottom: 104, display: "grid", justifyItems: "center", pointerEvents: "none", padding: "0 16px", zIndex: 11 }}>
        {toast && <div className="pill rise" style={{ background: "var(--solid)", color: "var(--onsolid)", minHeight: 44, paddingBlock: 8 }}>{toast}</div>}
      </div>
    </div>
  );
}
