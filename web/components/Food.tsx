"use client";

import { useEffect, useRef, useState } from "react";
import { allergenName, api, ApiError, type Cart, CUISINES, type Dish, mine, payLine, type PayOptions, type Order, type Preview, type Restaurant, rs, why } from "@/lib/api";
import { type Group, photo, sizeName } from "@/lib/dishes";
import { type HelpTopic, Stars } from "./Help";
import { LiveMap } from "./Map";
import { Icon, Sheet, Stepper } from "./ui";

export type AskHelp = (order: Order, topic?: HelpTopic) => void;

export type AddDish = (d: { dish_id: string }, quantity?: number, mode?: "add" | "set") => Promise<void>;

export const Rating = ({ value, big }: { value: number; big?: boolean }) => (
  <span className="rate" style={big ? { fontSize: 20 } : undefined}><Icon name="star" size={big ? 18 : 13} /><span className="sr">Rated </span>{value}</span>
);
const KIND: Record<string, string> = { veg: "Veg", egg: "Has egg", nonveg: "Non-veg" };
export const VegMark = ({ kind }: { kind: string }) => <span className={`veg ${kind}`} role="img" aria-label={KIND[kind]} title={KIND[kind]} />;

/** "Add" until the dish is in the cart, then a stepper. */
export function AddButton({ dish, cart, onAdd }: { dish: { dish_id: string; name: string }; cart: Cart | null; onAdd: AddDish }) {
  const [busy, setBusy] = useState(false);
  const count = mine(cart, dish.dish_id);
  if (count) return <Stepper value={count} name={dish.name} onChange={(n) => onAdd(dish, n, "set")} />;
  return (
    <button className="add" disabled={busy} aria-label={`Add ${dish.name}`}
      onClick={async () => { setBusy(true); await onAdd(dish); setBusy(false); }}>Add</button>
  );
}

const heat = (n: number) => (n >= 4 ? "Very spicy" : n === 3 ? "Spicy" : n === 0 ? "Not spicy" : "Mild");
const facts = (d: Dish) => [heat(d.spice_level), d.jain_ok && "Jain", d.allergens.length ? `has ${d.allergens.map(allergenName).join(", ")}` : "no listed allergens"].filter(Boolean).join(" · ");

export function DishRow({ group, from, cart, onAdd, onChoose, closed }: { group: Group; from?: string; cart: Cart | null; onAdd: AddDish; onChoose?: () => void; closed?: boolean }) {
  const d = group.best;
  const several = group.options.length > 1;
  const inCart = group.options.reduce((n, o) => n + mine(cart, o.dish_id), 0);
  return (
    <article className="dish" data-dishes={group.options.map((o) => o.dish_id).join(" ")}>
      <div className="about">
        <span className="row" style={{ gap: 8 }}><VegMark kind={d.diet} /><Rating value={d.rating} />{d.allowed && d.rating >= 4.7 && <span className="tag">Loved here</span>}</span>
        <h3 style={{ fontSize: 18 }}>{group.name}</h3>
        <b>{several && "from "}{rs(group.from)}</b>
        <span className="mut small">{from && `${from} · `}{d.eta_min} min · {facts(d)}</span>
      </div>
      <div className="pic" style={d.allowed ? undefined : { paddingBottom: 0 }}>
        <img src={photo(group.name)} alt="" loading="lazy" style={d.allowed ? undefined : { filter: "grayscale(1)", opacity: 0.6 }} />
        {!d.allowed ? <span className="tag stop" style={{ marginTop: 6, whiteSpace: "normal" }}>{why(d)}</span>
          : closed ? null
          : several ? <button className="add" onClick={onChoose} aria-label={`Choose ${group.name}, ${group.options.length} options`}>{inCart ? `${inCart} added` : `${group.options.length} options`}</button>
          : <div className="add" style={{ border: 0, padding: 0, background: "none" }}><AddButton dish={d} cart={cart} onAdd={onAdd} /></div>}
      </div>
    </article>
  );
}

export function OptionsSheet({ group, cart, onAdd, onClose }: { group: Group; cart: Cart | null; onAdd: AddDish; onClose: () => void }) {
  return (
    <Sheet title={group.name} onClose={onClose}>
      <img src={photo(group.name)} alt="" style={{ width: "100%", height: 200, objectFit: "cover", borderRadius: 18 }} />
      {group.options.map((d) => (
        <div key={d.dish_id} className="between" style={{ paddingBlock: 6 }}>
          <div style={{ minWidth: 0 }}>
            <b>{sizeName(d.name)} · {rs(d.price)}</b>
            <div className="mut small"><Rating value={d.rating} /> · {d.eta_min} min · {facts(d)}</div>
          </div>
          <AddButton dish={d} cart={cart} onAdd={onAdd} />
        </div>
      ))}
      <button className="primary" onClick={onClose}>Done</button>
    </Sheet>
  );
}

const single = (d: Dish): Group => ({ name: d.name, options: [d], from: d.price, best: d });

export function DishList({ restaurants, cart, onAdd }: { restaurants: Restaurant[]; cart: Cart | null; onAdd: AddDish }) {
  const dishes = restaurants.flatMap((r) => (r.matching_dishes ?? []).slice(0, 1).map((d) => ({ d, r }))).slice(0, 3);
  if (!dishes.length) return null;
  return (
    <div className="card rise" style={{ paddingBlock: 2 }}>
      {dishes.map(({ d, r }) => <DishRow key={d.dish_id} group={single(d)} from={r.name} cart={cart} onAdd={onAdd} />)}
    </div>
  );
}

export function SearchPage({ start, cart, onAdd, onOpen }: { start: string; cart: Cart | null; onAdd: AddDish; onOpen: (id: string) => void }) {
  const [q, setQ] = useState("");
  const [cuisine, setCuisine] = useState(start);
  const [cheap, setCheap] = useState(false);
  const [fast, setFast] = useState(false);
  const [found, setFound] = useState<Restaurant[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stale = false;
    const timer = setTimeout(async () => {
      const p = new URLSearchParams({ limit: "10" });
      if (q.trim()) p.set("q", q.trim());
      if (cuisine) p.set("cuisine", cuisine);
      if (cheap) p.set("max_price", "250");
      if (fast) p.set("max_eta_min", "30");
      try {
        const r = await api<{ restaurants: Restaurant[] }>(`search?${p}`);
        if (!stale) { setFound(r.restaurants); setError(""); }
      } catch (e) { if (!stale) setError((e as Error).message); }
    }, 250);
    return () => { stale = true; clearTimeout(timer); };
  }, [q, cuisine, cheap, fast]);

  return (
    <div className="scroll">
      <div className="page stack" style={{ maxWidth: 820, gap: 16 }}>
        <label className="sr" htmlFor="q">Search dishes or restaurants</label>
        <input id="q" className="field" type="search" autoFocus placeholder="Search a dish or restaurant" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="ideas" style={{ margin: "0 -16px", padding: "0 16px", flexWrap: "nowrap" }}>
          <button className="pill" aria-pressed={cheap} onClick={() => setCheap(!cheap)}>Under ₹250</button>
          <button className="pill" aria-pressed={fast} onClick={() => setFast(!fast)}>Within 30 min</button>
          {CUISINES.map((c) => <button key={c} className="pill" aria-pressed={cuisine === c} onClick={() => setCuisine(cuisine === c ? "" : c)}>{c}</button>)}
        </div>
        {error && <p className="err" role="alert">{error}</p>}
        {!found && !error && <div className="bone" style={{ height: 320 }} />}
        {found?.length === 0 && <p className="mut">Nothing fits that search and your food rules. Try another word or fewer filters.</p>}
        {found?.map((r) => (
          <section key={r.restaurant_id} className="card" style={{ paddingBottom: 2 }}>
            <button className="between" style={{ width: "100%", textAlign: "left", minHeight: 44 }} onClick={() => onOpen(r.restaurant_id)}>
              <span style={{ minWidth: 0 }}><b style={{ fontSize: 19 }}>{r.name}</b><span className="mut small" style={{ display: "block" }}>{r.cuisine} · {r.distance_km} km · from {r.eta_min} min</span></span>
              <span className="row" style={{ flexShrink: 0 }}><Rating value={r.rating} /><span className="small" style={{ fontWeight: 700 }}>Menu</span><Icon name="right" size={16} /></span>
            </button>
            {r.matching_dishes?.map((d) => <DishRow key={d.dish_id} group={single(d)} cart={cart} onAdd={onAdd} />)}
          </section>
        ))}
      </div>
    </div>
  );
}

const REASON: Record<string, string> = { HIGH_VALUE: "above ₹2,000", OVER_BUDGET: "over your usual budget" };
export const reasons = (r: string[]) => r.map((x) => REASON[x] ?? x).join(" and ");

/** The one card everybody confirms from, whether Genie or the cart opened it. */
export function PreviewCard({ preview, second, live, busy, onConfirm, onDecline, online, onPayOnline, children }: {
  preview: Preview; second?: string[] | null; live: boolean; busy: boolean; onConfirm: () => void; onDecline: () => void;
  /** True when this confirm pays online; onPayOnline offers that as another way. */
  online?: boolean; onPayOnline?: () => void; children?: React.ReactNode;
}) {
  return (
    <div className={`card stack rise${live ? " approve" : ""}`}>
      {live && <span className="eyebrow">Needs your approval</span>}
      <div className="between">
        <h2 style={{ fontSize: 21 }}>{preview.cart.restaurant?.name}</h2>
        <span className="tag" style={{ whiteSpace: "nowrap" }}>{preview.eta_min} min</span>
      </div>
      {preview.cart.items.map((i) => (
        <div key={i.dish_id} className="row"><img className="thumb" src={photo(i.name)} alt="" /><span style={{ flex: 1 }}>{i.quantity} × {i.name}</span><b>{rs(i.line_total)}</b></div>
      ))}
      <hr className="rule" />
      <div className="between small"><span className="mut">Deliver to</span><span style={{ textAlign: "right" }}>{preview.delivery_address}</span></div>
      <div className="between small"><span className="mut">Delivery and platform fees</span><b style={{ color: "var(--good)" }}>None</b></div>
      <div className="between"><b>To pay</b><b style={{ fontSize: 24 }}>{rs(preview.total)}</b></div>
      {live && (
        <>
          {second ? <p className="warn" role="alert">Please confirm once more: {rs(preview.total)} is {reasons(second)}.</p>
            : preview.requires_second_confirmation && <p className="warn">This is {reasons(preview.second_confirmation_reasons)}, so you will be asked twice.</p>}
          <div className="row small"><span className="tick"><Icon name="check" size={12} /></span>Checked against your food rules</div>
          {children ?? <div className="between small"><span className="mut">Payment</span><span>Pay the rider, cash or UPI</span></div>}
          <button className="primary between" disabled={busy} onClick={onConfirm}>
            <span>{online ? (second ? "Yes, pay and order" : "Pay and order") : second ? "Yes, order it" : "Confirm order"}</span><span>{rs(preview.total)}</span>
          </button>
          {onPayOnline && <button className="pill" disabled={busy} onClick={onPayOnline}>Pay online instead</button>}
          <button className="pill" disabled={busy} onClick={onDecline}>Not yet</button>
          <p className="mut small" style={{ textAlign: "center" }}>Nothing is ordered until you confirm.</p>
        </>
      )}
    </div>
  );
}

export function CartPanel({ cart, onSet, onReview }: { cart: Cart | null; onSet: AddDish; onReview: () => void }) {
  if (!cart?.items.length) {
    return (
      <div className="home" style={{ minHeight: 220 }} data-spot="cart">
        <Icon name="bag" size={30} />
        <p className="mut">Your cart is empty. Ask Genie, or pick something from home.</p>
      </div>
    );
  }
  return (
    <div className="stack" data-spot="cart">
      <p className="mut small">{cart.restaurant?.name} · about {cart.eta_min} min</p>
      {cart.items.map((i, n) => (
        <div key={`${i.dish_id} ${n}`} className="row">
          <img className="thumb" src={photo(i.name)} alt="" />
          <div style={{ flex: 1, minWidth: 0 }}><b className="small" style={{ display: "block" }}>{i.name}</b><span className="mut small">{rs(i.line_total)}{i.added_by && ` · added by ${i.added_by}`}</span></div>
          {i.added_by ? <b className="small" style={{ minWidth: 40, textAlign: "center" }}>× {i.quantity}</b> : <Stepper value={i.quantity} name={i.name} onChange={(n) => onSet(i, n, "set")} />}
        </div>
      ))}
      {cart.issues.map((i) => <p key={i.code + i.dish_id} className="err">{i.message}</p>)}
      <hr className="rule" />
      <div className="between"><span>Total</span><b style={{ fontSize: 28 }}>{rs(cart.total)}</b></div>
      <button className="primary" disabled={cart.issues.length > 0} onClick={onReview}>Go to checkout</button>
    </div>
  );
}

/** Preview and confirm for carts built by hand. Same server rules as Genie's path. */
type Razorpay = new (options: object) => { open: () => void; on: (event: string, then: (e: { error?: { description?: string } }) => void) => void };
/** Loads the payment provider's checkout the first time it is needed. */
function checkoutScript(): Promise<Razorpay> {
  const w = window as unknown as { Razorpay?: Razorpay };
  if (w.Razorpay) return Promise.resolve(w.Razorpay);
  return new Promise((done, fail) => {
    const tag = document.createElement("script");
    tag.src = "https://checkout.razorpay.com/v1/checkout.js";
    tag.onload = () => (w.Razorpay ? done(w.Razorpay) : fail(new Error("Online payment didn't load. Pay on delivery, or try again.")));
    tag.onerror = () => fail(new Error("Online payment didn't load. Pay on delivery, or try again."));
    document.head.append(tag);
  });
}

export function Checkout({ onClose, onPlaced, startOnline }: { onClose: () => void; onPlaced: (o: Order) => void; startOnline?: boolean }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [id, setId] = useState("");
  const [second, setSecond] = useState<string[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState<PayOptions | null>(null);
  const [method, setMethod] = useState<"cod" | "online">("cod");
  const [note, setNote] = useState("");

  useEffect(() => {
    api<Preview>("orders/preview", "POST", {}).then(
      (p) => { setPreview(p); setId(p.confirmation_id!); },
      (e) => setError(e.message),
    );
    api<PayOptions>("pay").then((o) => { setOptions(o); if (o.online && startOnline) setMethod("online"); }).catch(() => {});
  }, [startOnline]);

  /** A refusal either asks for the second yes, or ends this preview. */
  function refused(e: unknown) {
    const no = e as ApiError;
    if (no.code === "SECOND_CONFIRMATION_REQUIRED") {
      setId(no.details.confirmation_id as string);
      setSecond(no.details.reasons as string[]);
    } else if (no.code === "PAYMENT_UNAVAILABLE") {
      setError(no.message);
      setMethod("cod");
    } else {
      setError(no.message);
      setPreview(null);
    }
    setBusy(false);
  }
  async function confirm() {
    setBusy(true);
    setError("");
    try {
      if (method === "cod") return onPlaced(await api<Order>("orders", "POST", { confirmation_id: id, delivery_note: note || null }));
      // Online: the server checks the confirmation, the provider takes the money, and only
      // then is the order placed, with the provider's signature as proof.
      const start = await api<{ order_id: string; amount: number; currency: string; key_id: string }>("payments", "POST", { confirmation_id: id });
      const Pay = await checkoutScript();
      const sheet = new Pay({
        key: start.key_id, order_id: start.order_id, amount: start.amount, currency: start.currency,
        name: "Twiggy", description: preview?.cart.restaurant?.name, theme: { color: "#c41255" },
        modal: { ondismiss: () => setBusy(false) },
        handler: async (paid: { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string }) => {
          try {
            onPlaced(await api<Order>("orders", "POST", {
              confirmation_id: id, delivery_note: note || null,
              payment: { order_id: paid.razorpay_order_id, payment_id: paid.razorpay_payment_id, signature: paid.razorpay_signature },
            }));
          } catch (e) { refused(e); }
        },
      });
      sheet.on("payment.failed", (e) => { setError(e.error?.description ?? "The payment didn't go through. Nothing was ordered."); setBusy(false); });
      sheet.open();
    } catch (e) { refused(e); }
  }
  return (
    <Sheet title="Check your order" onClose={onClose}>
      {error && <p className="err" role="alert">{error}</p>}
      {preview && (
        <PreviewCard preview={preview} second={second} live busy={busy} online={method === "online"} onConfirm={confirm} onDecline={onClose}>
          <div className="stack" style={{ gap: 8 }}>
            <label className="mut small" htmlFor="ridernote">Note for the rider (optional)</label>
            <div className="wrap">{["Leave at the door", "Don't ring the bell", "Call when you arrive"].map((n) => <button key={n} type="button" className="pill" style={{ minHeight: 36, fontSize: 13 }} aria-pressed={note === n} onClick={() => setNote(note === n ? "" : n)}>{n}</button>)}</div>
            <input id="ridernote" className="field" style={{ minHeight: 44 }} maxLength={140} placeholder="Gate code, landmark, floor" value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          {options?.online ? (
            <div role="radiogroup" aria-label="How to pay" className="stack" style={{ gap: 8 }}>
              <span className="mut small">How to pay</span>
              {([["cod", "Pay on delivery", "Cash or UPI to the rider"], ["online", "Pay online now", "UPI, card or netbanking, through Razorpay"]] as const).map(([k, name, how]) => (
                <button key={k} type="button" role="radio" aria-checked={method === k} className={`payway${method === k ? " on" : ""}`} disabled={busy} onClick={() => setMethod(k)}>
                  <i /><span><b>{name}</b><span className="mut small" style={{ display: "block" }}>{how}</span></span>
                </button>
              ))}
            </div>
          ) : <div className="between small"><span className="mut">Payment</span><span>Pay the rider, cash or UPI</span></div>}
        </PreviewCard>
      )}
    </Sheet>
  );
}

const STAGES = [["PLACED", "Placed"], ["ACCEPTED", "Accepted"], ["PREPARING", "Cooking"], ["OUT_FOR_DELIVERY", "En route"], ["DELIVERED", "Delivered"]];
const TITLE: Record<string, string> = {
  PLACED: "Order placed", ACCEPTED: "The restaurant said yes", PREPARING: "Cooking your food",
  OUT_FOR_DELIVERY: "Your rider is on the way", DELIVERED: "Delivered. Enjoy!", CANCELLED: "Order cancelled",
};

const PATH = "M40 96 C 110 96 96 38 170 38 S 236 92 300 74 S 348 40 380 40";

function Road({ progress, moving }: { progress: number; moving: boolean }) {
  return (
    <svg className="road" viewBox="0 0 420 130" role="img" aria-label={moving ? "Your rider is on the road" : "Waiting at the restaurant"}>
      <g fill="none" stroke="var(--line)" strokeWidth="2" opacity="0.8"><path d="M0 60H420M110 0V130M250 0V130M0 112H420" /></g>
      <path d={PATH} fill="none" stroke="var(--glass)" strokeWidth="14" strokeLinecap="round" />
      <path d={PATH} fill="none" stroke="var(--good)" strokeWidth="4" strokeLinecap="round" strokeDasharray="2 9" />
      <g transform="translate(40 96)"><circle r="17" fill="var(--ink)" /><path d="M-6-7v5a3 3 0 006 0v-5M-3-7V8M6 8V-7c-3 2-3 6-3 8h3" stroke="#fff" strokeWidth="1.8" fill="none" strokeLinecap="round" /></g>
      <g transform="translate(380 40)"><circle r="17" fill="var(--solid)" /><path d="M-8 0l8-7 8 7M-5-1v8H5v-8" stroke="#fff" strokeWidth="1.8" fill="none" strokeLinecap="round" strokeLinejoin="round" /></g>
      {moving && (
        <g className="rider" style={{ offsetPath: `path("${PATH}")`, offsetDistance: `${Math.min(96, Math.max(6, progress * 100))}%`, offsetRotate: "0deg" }}>
          <circle r="15" fill="var(--good)" stroke="var(--glass)" strokeWidth="3" />
          <g stroke="#fff" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round"><circle cx="-5.5" cy="4" r="2.5" /><circle cx="5.5" cy="4" r="2.5" /><path d="M-3 4h5l2-7h-3M-7-1h5l2 5" /></g>
        </g>
      )}
    </svg>
  );
}

export function Tracker({ order: initial, onChange, onHelp }: { order: Order; onChange?: (o: Order) => void; onHelp: AskHelp }) {
  const [order, setOrder] = useState(initial);
  useEffect(() => setOrder(initial), [initial]);
  const finished = order.status === "DELIVERED" || order.status === "CANCELLED";

  useEffect(() => {
    if (finished) return;
    const live = new EventSource(`/api/orders/${order.order_id}/events`);
    live.addEventListener("order_status", (e) => {
      const next: Order = JSON.parse((e as MessageEvent).data);
      setOrder(next);
      onChange?.(next);
      if (next.status === "DELIVERED" || next.status === "CANCELLED") live.close();
    });
    return () => live.close();
  }, [order.order_id, finished, onChange]);

  // The ride's length is the time left when it began, or the first we saw of it.
  const ride = useRef(0);
  if (order.status === "OUT_FOR_DELIVERY") ride.current = Math.max(ride.current, order.eta_remaining_min);

  const at = STAGES.findIndex(([k]) => k === order.status);
  return (
    <div className="card stack rise" aria-live="polite">
      <div className="between">
        <div style={{ minWidth: 0 }}>
          <h3 style={{ fontSize: 22 }}>{TITLE[order.status]}</h3>
          <div className="mut small">{order.restaurant_name} · {rs(order.total)}</div>
        </div>
        {!finished && <div style={{ textAlign: "center", flexShrink: 0 }}><b style={{ fontSize: 32, lineHeight: 1 }}>{order.eta_remaining_min}</b><div className="mut small">min left</div></div>}
      </div>
      {!finished && order.map && <LiveMap from={order.map.restaurant} to={order.map.home} outAt={order.map.out_at} arrivesAt={order.map.arrives_at} moving={order.status === "OUT_FOR_DELIVERY"} />}
      {!finished && !order.map && <Road progress={order.status === "OUT_FOR_DELIVERY" ? 1 - order.eta_remaining_min / Math.max(ride.current, 1) : 0} moving={order.status === "OUT_FOR_DELIVERY"} />}
      {order.status !== "CANCELLED" && (
        <ol className="stages" aria-label="Genie is on it">
          {STAGES.map(([k, name], i) => (
            <li key={k} className={i < at || order.status === "DELIVERED" ? "on" : i === at ? "now" : ""}>
              <i>{(i < at || order.status === "DELIVERED") && <Icon name="check" size={12} />}</i><span>{name}</span>
              <span className="mut small">{i < at || order.status === "DELIVERED" ? "Done" : i === at ? "Now" : ""}</span>
            </li>
          ))}
        </ol>
      )}
      <div className="small">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</div>
      <div className="row small" data-pay={order.payment_status}><Icon name="bag" size={16} /><span>{payLine(order)}</span></div>
      {order.delivery_note && <div className="mut small">Note for the rider: {order.delivery_note}</div>}
      <div className="wrap">
        {order.can_cancel && <button className="pill" style={{ flex: 1 }} onClick={() => onHelp(order, "cancel")}>Cancel order</button>}
        <button className="pill" style={{ flex: 1 }} onClick={() => onHelp(order)}>Get help</button>
      </div>
    </div>
  );
}

export function OrdersPage({ onReorder, onBrowse, onHelp }: { onReorder: (o: Order) => void; onBrowse: () => void; onHelp: AskHelp }) {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Order[]>("orders").then(setOrders, (e) => setError(e.message)); }, []);
  const live = (o: Order) => o.status !== "DELIVERED" && o.status !== "CANCELLED";
  const swap = (next: Order) => setOrders((all) => all?.map((o) => (o.order_id === next.order_id ? next : o)) ?? null);
  const done = (next: Order) => { if (!live(next)) swap(next); };
  return (
    <div className="scroll">
      <div className="page stack" style={{ gap: 16 }}>
        <h1 style={{ fontSize: 30, alignSelf: "flex-start" }} data-spot="orders">Your orders</h1>
        {error && <p className="err" role="alert">{error}</p>}
        {!orders && !error && <div className="bone" style={{ height: 220 }} />}
        {orders?.length === 0 && <div className="home" style={{ minHeight: 300 }}><Icon name="orders" size={34} /><p className="mut">No orders yet. Your first one will show up here.</p><button className="pill" onClick={onBrowse}>See what&apos;s nearby</button></div>}
        {orders?.filter(live).map((o) => <Tracker key={o.order_id} order={o} onChange={done} onHelp={onHelp} />)}
        {orders?.filter((o) => !live(o)).map((o) => (
          <article key={o.order_id} className="card stack">
            <div className="row">
              <img className="thumb" src={photo(o.items[0].name)} alt="" />
              <div style={{ flex: 1, minWidth: 0 }}><b>{o.restaurant_name}</b><div className="mut small">{new Date(o.placed_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</div></div>
              <span className={`tag${o.status === "CANCELLED" ? " stop" : ""}`}>{o.status === "CANCELLED" ? "Cancelled" : "Delivered"}</span>
            </div>
            <p className="small">{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</p>
            {o.status === "DELIVERED" && <Stars order={o} onRated={swap} />}
            <details>
              <summary className="small" style={{ cursor: "pointer", fontWeight: 600 }}>Order details</summary>
              <dl className="facts" style={{ marginTop: 10 }}>
                {o.items.map((i) => <div key={i.dish_id} style={{ display: "contents" }}><dt>{i.quantity} × {i.name}</dt><dd>{rs(i.unit_price * i.quantity)}</dd></div>)}
                <dt>Delivery and fees</dt><dd>None</dd>
                <dt><b style={{ color: "var(--fg)" }}>Total</b></dt><dd><b>{rs(o.total)}</b></dd>
                <dt>Payment</dt><dd>{payLine(o)}</dd>
                <dt>Delivered to</dt><dd>{o.delivery_address}</dd>
                {o.delivery_note && <><dt>Note for the rider</dt><dd>{o.delivery_note}</dd></>}
                {o.cancel_reason && <><dt>Cancelled because</dt><dd>{o.cancel_reason}</dd></>}
                <dt>Order number</dt><dd>{o.order_id.replace("ord_", "#")}</dd>
              </dl>
            </details>
            <div className="between"><b>{rs(o.total)}</b><span className="row"><button className="pill" onClick={() => onHelp(o)}>Help</button><button className="pill" onClick={() => onReorder(o)}><Icon name="again" size={16} />Order again</button></span></div>
          </article>
        ))}
      </div>
    </div>
  );
}
