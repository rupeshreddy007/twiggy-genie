"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { allergenName, api, ApiError, type Cart, chat, DIETS, type Order, type Persona, type Preview, type Profile, type Restaurant, rs, type Shown, type ToolLine } from "@/lib/api";
import { ProfilePage, SignIn } from "./Auth";
import { CartPanel, Checkout, DishList, OrdersPage, PreviewCard, SearchPage, Tracker } from "./Food";
import { Companion, type Guide } from "./Genie";
import { HomePage, MenuPage } from "./Home";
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
  noted?: { id: string; text: string }[];
  error?: string;
  busy: boolean;
};
type View = "home" | "search" | "orders" | "profile" | "menu";
const VIEWS: View[] = ["home", "search", "orders", "profile", "menu"];
const TABS: [View, string, string][] = [["home", "Home", "home"], ["search", "Search", "search"], ["orders", "Orders", "orders"], ["profile", "You", "user"]];
/** What Genie points at for each place he can show. The last match on the page wins. */
const SPOTS: Record<string, string> = {
  home: ".ask", search: "#q", cart: '[data-spot="cart"]', orders: '[data-spot="orders"]', profile: '[data-spot="profile"]', restaurant: '[data-spot="menu"]',
};

/** The page lives in the address (#/menu/R001), so back, refresh and sharing work. */
function place(): [View, string] {
  const [view, ...rest] = location.hash.replace(/^#\//, "").split("/");
  return VIEWS.includes(view as View) ? [view as View, decodeURIComponent(rest.join("/"))] : ["home", ""];
}

const COPY = {
  en: {
    hello: "Ahh, fresh air! Tell me what you're hungry for.", bonds: { new: "Just out of the lamp", friend: "Getting to know you", old_friend: "Old friends by now" },
    head: ["What are you", "craving", "today?"], ask: "Tell Genie what you want", reply: "Say yes to order, or change it",
    ideas: ["Something spicy under ₹300, fast", "A light lunch", "I'm hungry, you choose", "Order my usual"],
  },
  hinglish: {
    hello: "Aah, finally bahar! Batao, kya khaana hai?", bonds: { new: "Abhi abhi lamp se nikla", friend: "Aapko jaan raha hoon", old_friend: "Ab toh purane dost" },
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
            : <span className={`tick${s.ok ? "" : " no"}`}><Icon name={s.ok ? "check" : "cross"} size={12} /></span>}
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
  const [[view, detail], setPlace] = useState<[View, string]>(["home", ""]);
  const setView = useCallback((to: View, what = "") => { location.hash = `/${to}${what && `/${encodeURIComponent(what)}`}`; }, []);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [state, setState] = useState("idle");
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartOpen, setCartOpen] = useState(false);
  const [checkout, setCheckout] = useState(false);
  const [swap, setSwap] = useState<(() => Promise<void>) | null>(null);
  const [toast, setToast] = useState("");
  const [open, setOpen] = useState(false);
  const [mood, setMood] = useState("happy");
  const [unread, setUnread] = useState(false);
  const [guide, setGuide] = useState<Guide | null>(null);
  const [persona, setPersona] = useState<Persona | null>(null);
  const isOpen = useRef(false);
  const led = useRef(false);
  const ask = useRef<HTMLInputElement>(null);
  const session = useRef<string | undefined>(undefined);
  const end = useRef<HTMLDivElement>(null);
  const counter = useRef(0);

  const refreshCart = useCallback(() => api<{ cart: Cart }>("cart").then((r) => setCart(r.cart)).catch(() => {}), []);

  // Genie picks up the last conversation, so a refresh doesn't wipe what he suggested.
  const recall = useCallback(() => {
    api<{ session_id: string | null; messages: { role: string; text: string }[] }>("chat/resume", "POST").then((r) => {
      if (!r.session_id || session.current) return;
      session.current = r.session_id;
      const old: Turn[] = [];
      for (const m of r.messages) {
        if (m.role === "user" || !old.length) old.push({ key: counter.current++, me: m.role === "user" ? m.text : undefined, text: m.role === "user" ? "" : m.text, steps: [], busy: false });
        else old[old.length - 1].text += (old[old.length - 1].text && "\n") + m.text;
      }
      setTurns((now) => (now.length ? now : old));
    }).catch(() => {});
  }, []);
  const toggle = useCallback(() => { setOpen((o) => !o); setGuide(null); }, []);
  useEffect(() => {
    isOpen.current = open;
    if (!open) return;
    api<Persona>("persona").then(setPersona).catch(() => {});
    const t = setTimeout(() => { setUnread(false); if (innerWidth >= 900) ask.current?.focus(); }, 0);
    return () => clearTimeout(t);
  }, [open]);

  useEffect(() => {
    api<Profile>("profile").then(
      (p) => { setProfile(p); refreshCart(); recall(); },
      (e: ApiError) => (e.status === 401 ? setProfile(null) : setOffline(e.message)),
    );
  }, [refreshCart]);
  useEffect(() => {
    // Moving to another page ends the pointing, unless Genie is the one who moved us.
    const read = () => { setPlace(place()); setCartOpen(false); if (led.current) led.current = false; else setGuide(null); };
    read();
    addEventListener("hashchange", read);
    return () => removeEventListener("hashchange", read);
  }, []);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns, open, guide]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  const patchLast = (change: (t: Turn) => Turn) => setTurns((all) => [...all.slice(0, -1), change(all[all.length - 1])]);

  async function send(message: string, via: "text" | "button" = "text") {
    if (busy || (!message.trim() && via === "text")) return;
    setOpen(true);
    setGuide(null);
    setMood("happy");
    setBusy(true);
    setText("");
    const screen = view === "menu" ? (/^R\d{1,6}$/.test(detail) ? `menu:${detail}` : "") : view;
    setTurns((all) => [...all, { key: counter.current++, me: message || "Yes, order it", text: "", steps: [], busy: true }]);
    try {
      await chat({ message, session_id: session.current, via, screen }, (e) => {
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
          case "order": patchLast((t) => ({ ...t, order: e.order })); setMood("excited"); break;
          case "mood": setMood(e.mood); break;
          case "show": show(e); break;
          case "remembered": patchLast((t) => ({ ...t, noted: [...(t.noted ?? []), e] })); break;
          case "error": patchLast((t) => ({ ...t, error: e.message })); setMood("sorry"); break;
          case "done": setState(e.state); break;
        }
      });
    } catch (e) {
      patchLast((t) => ({ ...t, error: (e as Error).message }));
      setMood("sorry");
    }
    patchLast((t) => ({ ...t, busy: false }));
    setBusy(false);
    if (!isOpen.current) setUnread(true);
    refreshCart();
  }

  /** Genie wants to show something: go there, then let him fly over and point. */
  function show(e: Shown) {
    if (e.place === "cart") {
      setTimeout(() => {
        const side = document.querySelector<HTMLElement>("aside.side");
        if (!side || getComputedStyle(side).display === "none") setCartOpen(true);
      }, 200);
    } else {
      const before = location.hash;
      if (e.restaurant_id) setView("menu", e.restaurant_id);
      else setView(e.place as View);
      led.current = location.hash !== before;
    }
    const dish = e.dish_id && /^\w+$/.test(e.dish_id) ? `, [data-dishes~="${e.dish_id}"]` : "";
    setGuide({ n: counter.current++, selector: (SPOTS[e.place] ?? SPOTS.restaurant) + dish });
  }
  async function forget(id: string) {
    await api(`persona/notes/${id}`, "DELETE").catch(() => {});
    setTurns((all) => all.map((t) => (t.noted ? { ...t, noted: t.noted.filter((n) => n.id !== id) } : t)));
  }

  async function change(d: { dish_id: string }, quantity = 1, mode: "add" | "set" = "add", replace = false) {
    try {
      const r = await api<{ cart: Cart }>("cart/items", "POST", { dish_id: d.dish_id, quantity, mode, replace_cart: replace });
      setCart(r.cart);
      setSwap(null);
    } catch (e) {
      if ((e as ApiError).code === "OTHER_RESTAURANT_IN_CART") setSwap(() => () => change(d, 1, "add", true));
      else setToast((e as Error).message);
    }
  }
  const add = (d: { dish_id: string }, quantity?: number, mode?: "add" | "set") => change(d, quantity, mode);

  async function reorder(o: Order) {
    const fill = async () => {
      setSwap(null);
      try {
        await api("cart", "DELETE");
        for (const i of o.items) await api("cart/items", "POST", { dish_id: i.dish_id, quantity: i.quantity, mode: "set" });
        setCheckout(true);
      } catch (e) { setToast((e as Error).message); }
      refreshCart();
    };
    if (cart?.items.length) setSwap(() => fill);
    else await fill();
  }

  async function logout() {
    await api("auth/logout", "POST").catch(() => {});
    history.replaceState(null, "", "/");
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
    return <div className="shell" style={{ gridTemplateRows: "1fr" }}><div className="home"><Orb size={120} /><p role="alert">{offline}</p><button className="pill" onClick={() => location.reload()}>Try again</button></div></div>;
  }
  if (profile === undefined) return <div className="shell" style={{ gridTemplateRows: "1fr" }}><div className="home"><Orb size={120} fast /></div></div>;
  if (profile === null) {
    return (
      <div className="shell">
        <header className="top"><div className="between"><span className="logo">twiggy</span><button className="pill icon" aria-label="Switch light and dark" onClick={flipTheme}><Icon name="sun" size={18} /></button></div></header>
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
  const current = (v: View) => (view === v || (v === "home" && view === "menu") ? "page" : undefined);
  const showCart = count > 0 && view !== "profile" && view !== "orders";
  const said = turns.at(-1)?.text ?? "";
  const openMenu = (id: string) => setView("menu", id);

  return (
    <div className={`shell${open ? " out" : ""}`}>
      <header className="top">
        <div>
          <button className="logo" onClick={() => setView("home")}>twiggy<span className="sr"> home</span></button>
          <button className="where" onClick={() => setView("profile")}>
            <span style={{ color: "var(--solid)" }}><Icon name="pin" size={20} /></span>
            <span style={{ minWidth: 0 }}><span className="mut" style={{ fontSize: 12, lineHeight: 1.2 }}>Deliver to</span><b className="cut" style={{ lineHeight: 1.3 }}>{profile.address.includes(profile.city) ? profile.address : `${profile.address}, ${profile.city}`}</b></span>
          </button>
          <nav className="navs" aria-label="Main">
            {TABS.map(([v, name, icon]) => <button key={v} aria-current={current(v)} onClick={() => setView(v)}><Icon name={icon} size={18} />{name}</button>)}
            <button onClick={() => setCartOpen(true)}><Icon name="bag" size={18} />Cart{count > 0 && <span className="count">{count}</span>}</button>
          </nav>
        </div>
      </header>

      <div className={`body${showCart ? " has-side" : ""}`}>
        <main className="main">
          {view === "home" && <HomePage rules={rules} copy={copy} cart={cart} onAdd={add} onAsk={send} onOpen={openMenu} onCuisine={(c) => setView("search", c)} onRules={() => setView("profile")} onReorder={reorder} />}
          {view === "menu" && <MenuPage key={detail} id={detail} cart={cart} onAdd={add} onBack={() => (history.length > 1 ? history.back() : setView("home"))} onAsk={send} />}
          {view === "search" && <SearchPage key={detail} start={detail} cart={cart} onAdd={add} onOpen={openMenu} />}
          {view === "orders" && <OrdersPage onReorder={reorder} onBrowse={() => setView("home")} />}
          {view === "profile" && <ProfilePage profile={profile} onLogout={logout} onLanguage={flipLanguage} onTheme={flipTheme} onSaved={(p) => { setProfile(p); refreshCart(); setView("home"); setToast("Saved your food rules"); }} />}
          {showCart && (
            <button className="cartbar between" onClick={() => setCartOpen(true)}><span className="cut">{count} {count === 1 ? "item" : "items"} · {cart!.restaurant?.name}</span><span style={{ whiteSpace: "nowrap" }}>{rs(cart!.total)} · View cart</span></button>
          )}
        </main>
        {showCart && <aside className="side card" aria-label="Your cart"><h2 style={{ fontSize: 22, marginBottom: 12 }}>Your cart</h2>{cartBody}</aside>}
      </div>
      <nav className="tabs" aria-label="Main">
        {TABS.map(([v, name, icon]) => <button key={v} aria-current={current(v)} onClick={() => setView(v)}><Icon name={icon} size={22} />{name}</button>)}
      </nav>

      <Companion open={open} busy={busy} mood={mood} unread={unread} guide={guide} saying={said} hinglish={profile.language === "hinglish"}
        sub={persona ? `${copy.bonds[persona.bond]}${persona.orders ? ` · ${persona.orders} ${persona.orders === 1 ? "order" : "orders"} together` : ""}` : rules}
        onToggle={toggle} onChat={() => setGuide(null)}>
        <div className="scroll">
          <div className="page thread" aria-live="polite">
            {turns.length === 0 && (
              <>
                <p className="said">{persona?.greeting ?? copy.hello}</p>
                <p className="mut small">{rules}</p>
                <div className="wrap">{copy.ideas.map((i) => <button key={i} className="idea" onClick={() => send(i)}>{i}</button>)}</div>
              </>
            )}
            {turns.map((t, i) => (
              <div key={t.key} className="thread">
                {t.me && <div className="me rise">{t.me}</div>}
                <Steps steps={t.steps} busy={t.busy} />
                {t.noted?.map((n) => <div key={n.id} className="note rise"><Icon name="spark" size={16} /><span>I&apos;ll remember: <b>{n.text}</b></span><button onClick={() => forget(n.id)}>Forget</button></div>)}
                {t.order && <Tracker order={t.order} />}
                {t.preview && (
                  <PreviewCard preview={t.preview} second={t.second} live={waiting && i === lastCard && !t.busy} busy={busy}
                    onConfirm={() => send("", "button")} onDecline={() => send("No")} />
                )}
                {t.text && <div className="said">{t.text}</div>}
                {!t.busy && !t.preview && !t.order && t.dishes && <DishList restaurants={t.dishes} cart={cart} onAdd={add} />}
                {t.error && <p className="err" role="alert">{t.error}</p>}
              </div>
            ))}
            <div ref={end} />
          </div>
        </div>
        <div className="composer">
          <form onSubmit={(e) => { e.preventDefault(); send(text); }}>
            <label className="sr" htmlFor="ask">Message Genie</label>
            <input id="ask" ref={ask} autoComplete="off" maxLength={1000} placeholder={waiting ? copy.reply : copy.ask} value={text} onChange={(e) => setText(e.target.value)} />
            <button className="go" aria-label="Send" disabled={busy || !text.trim()}><Icon name="up" /></button>
          </form>
        </div>
      </Companion>
      {cartOpen && <Sheet title="Your cart" onClose={() => setCartOpen(false)}>{cartBody}</Sheet>}
      {checkout && (
        <Checkout onClose={() => setCheckout(false)} onPlaced={(o) => {
          setCheckout(false);
          setState("idle");
          refreshCart();
          setOpen(true);
          setGuide(null);
          setMood("excited");
          setTurns((all) => [...all, { key: counter.current++, me: "Order it", text: "Done, your order is placed.", steps: [], order: o, busy: false }]);
        }} />
      )}
      {swap && (
        <Sheet title="Start a new cart?" onClose={() => setSwap(null)}>
          <p>Your cart has dishes from {cart?.restaurant?.name}. A cart holds one restaurant at a time.</p>
          <button className="primary" onClick={() => swap()}>Empty it and continue</button>
          <button className="pill" onClick={() => setSwap(null)}>Keep my cart</button>
        </Sheet>
      )}
      <div role="status" style={{ position: "fixed", left: 0, right: 0, top: 74, display: "grid", justifyItems: "center", pointerEvents: "none", padding: "0 16px", zIndex: 11 }}>
        {toast && <div className="pill rise" style={{ background: "var(--ink)", color: "#fff", minHeight: 44, paddingBlock: 8 }}>{toast}</div>}
      </div>
    </div>
  );
}
