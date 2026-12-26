"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type Cart, CUISINES, type Dish, type Order, type Preview, type Restaurant, rs, why } from "@/lib/api";
import { Icon, Orb, Sheet, Stepper } from "./ui";

export type AddDish = (d: { dish_id: string }, quantity?: number, mode?: "add" | "set") => Promise<void>;

function DishRow({ dish, from, onAdd }: { dish: Dish; from?: string; onAdd: AddDish }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className={`dish${dish.allowed ? "" : " no"}`}>
      <div>
        <b>{dish.name}</b>
        <div className="mut small">
          {from && `${from} · `}{rs(dish.price)} · {dish.eta_min} min · rated {dish.rating}
          {dish.spice_level >= 3 && " · spicy"}
        </div>
      </div>
      {dish.allowed ? (
        <button className="pill" disabled={busy} aria-label={`Add ${dish.name}`}
          onClick={async () => { setBusy(true); await onAdd(dish); setBusy(false); }}>Add</button>
      ) : (
        <span className="tag stop" style={{ whiteSpace: "nowrap" }}>{why(dish)}</span>
      )}
    </div>
  );
}

export function DishList({ restaurants, onAdd }: { restaurants: Restaurant[]; onAdd: AddDish }) {
  const dishes = restaurants.flatMap((r) => (r.matching_dishes ?? []).slice(0, 1).map((d) => ({ d, r }))).slice(0, 3);
  if (!dishes.length) return null;
  return (
    <div className="card rise" style={{ paddingBlock: 6 }}>
      {dishes.map(({ d, r }) => <DishRow key={d.dish_id} dish={d} from={r.name} onAdd={onAdd} />)}
    </div>
  );
}

export function SearchPage({ onAdd }: { onAdd: AddDish }) {
  const [q, setQ] = useState("");
  const [cuisine, setCuisine] = useState("");
  const [cheap, setCheap] = useState(false);
  const [fast, setFast] = useState(false);
  const [found, setFound] = useState<Restaurant[] | null>(null);
  const [menu, setMenu] = useState<{ restaurant: Restaurant; dishes: Dish[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stale = false;
    const timer = setTimeout(async () => {
      const p = new URLSearchParams({ limit: "10" });
      if (q.trim()) p.set("q", q.trim());
      if (cuisine) p.set("cuisine", cuisine);
      if (cheap) p.set("max_price", "300");
      if (fast) p.set("max_eta_min", "30");
      try {
        const r = await api<{ restaurants: Restaurant[] }>(`search?${p}`);
        if (!stale) { setFound(r.restaurants); setError(""); }
      } catch (e) { if (!stale) setError((e as Error).message); }
    }, 250);
    return () => { stale = true; clearTimeout(timer); };
  }, [q, cuisine, cheap, fast]);

  async function open(r: Restaurant) {
    try { setMenu(await api(`restaurants/${r.restaurant_id}/menu`)); setError(""); }
    catch (e) { setError((e as Error).message); }
  }

  if (menu) {
    const dishes = [...menu.dishes].sort((a, b) => Number(b.allowed) - Number(a.allowed));
    return (
      <div className="scroll" key="menu">
        <div className="page stack">
          <button className="pill" style={{ alignSelf: "flex-start" }} onClick={() => setMenu(null)}><Icon name="back" size={16} />Back to results</button>
          <div>
            <h1 style={{ fontSize: 28 }}>{menu.restaurant.name}</h1>
            <p className="mut">{menu.restaurant.cuisine} · rated {menu.restaurant.rating} · {menu.restaurant.distance_km} km away · open {menu.restaurant.open_hours}</p>
          </div>
          <div className="card" style={{ paddingBlock: 6 }}>{dishes.map((d) => <DishRow key={d.dish_id} dish={d} onAdd={onAdd} />)}</div>
        </div>
      </div>
    );
  }
  return (
    <div className="scroll" key="results">
      <div className="page stack">
        <h1 className="serif" style={{ fontSize: 40 }}>Find it yourself</h1>
        <label className="sr" htmlFor="q">Search dishes or restaurants</label>
        <input id="q" className="field" type="search" placeholder="Dish or restaurant name" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="wrap">
          <button className="pill" aria-pressed={cheap} onClick={() => setCheap(!cheap)}>Under ₹300</button>
          <button className="pill" aria-pressed={fast} onClick={() => setFast(!fast)}>Within 30 min</button>
          {CUISINES.map((c) => (
            <button key={c} className="pill" aria-pressed={cuisine === c} onClick={() => setCuisine(cuisine === c ? "" : c)}>{c}</button>
          ))}
        </div>
        {error && <p className="err" role="alert">{error}</p>}
        {found?.length === 0 && <p className="mut">Nothing fits that search and your food rules. Try another word or fewer filters.</p>}
        {found?.map((r) => (
          <div key={r.restaurant_id} className="card" style={{ paddingBottom: 6 }}>
            <div className="between">
              <div><h2 style={{ fontSize: 19 }}>{r.name}</h2><p className="mut small">{r.cuisine} · rated {r.rating} · {r.distance_km} km</p></div>
              <button className="pill" onClick={() => open(r)}>Full menu</button>
            </div>
            <div style={{ marginTop: 8 }}>{r.matching_dishes?.map((d) => <DishRow key={d.dish_id} dish={d} onAdd={onAdd} />)}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

const REASON: Record<string, string> = { HIGH_VALUE: "above ₹2,000", OVER_BUDGET: "over your usual budget" };
export const reasons = (r: string[]) => r.map((x) => REASON[x] ?? x).join(" and ");

/** The one card everybody confirms from, whether Genie or the cart opened it. */
export function PreviewCard({ preview, second, live, busy, onConfirm, onDecline }: {
  preview: Preview; second?: string[] | null; live: boolean; busy: boolean; onConfirm: () => void; onDecline: () => void;
}) {
  return (
    <div className="card stack rise">
      <div className="between">
        <h2 style={{ fontSize: 21 }}>{preview.cart.restaurant?.name}</h2>
        <span className="tag" style={{ whiteSpace: "nowrap" }}>{preview.eta_min} min</span>
      </div>
      {preview.cart.items.map((i) => (
        <div key={i.dish_id} className="between"><span>{i.quantity} × {i.name}</span><b>{rs(i.line_total)}</b></div>
      ))}
      <hr className="rule" />
      <div className="between small"><span className="mut">Deliver to</span><span style={{ textAlign: "right" }}>{preview.delivery_address}</span></div>
      <div className="between"><span>Total, no extra fees</span><b style={{ fontSize: 24 }}>{rs(preview.total)}</b></div>
      {live && (
        <>
          {second ? <p className="warn" role="alert">Please confirm once more: {rs(preview.total)} is {reasons(second)}.</p>
            : preview.requires_second_confirmation && <p className="warn">This is {reasons(preview.second_confirmation_reasons)}, so you will be asked twice.</p>}
          <button className="primary between" disabled={busy} onClick={onConfirm}>
            <span>{second ? "Yes, order it" : "Confirm order"}</span><span>{rs(preview.total)}</span>
          </button>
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
      <div className="home" style={{ minHeight: 220 }}>
        <Icon name="bag" size={30} />
        <p className="mut">Your cart is empty. Ask Genie, or add a dish from Search.</p>
      </div>
    );
  }
  return (
    <div className="stack">
      <p className="mut small">{cart.restaurant?.name} · about {cart.eta_min} min</p>
      {cart.items.map((i) => (
        <div key={i.dish_id} className="between">
          <div><b>{i.name}</b><div className="mut small">{rs(i.line_total)}</div></div>
          <Stepper value={i.quantity} name={i.name} onChange={(n) => onSet(i, n, "set")} />
        </div>
      ))}
      {cart.issues.map((i) => <p key={i.code + i.dish_id} className="err">{i.message}</p>)}
      <hr className="rule" />
      <div className="between"><span>Total</span><b style={{ fontSize: 28 }}>{rs(cart.total)}</b></div>
      <button className="primary" disabled={cart.issues.length > 0} onClick={onReview}>Review order</button>
    </div>
  );
}

/** Preview and confirm for carts built by hand. Same server rules as Genie's path. */
export function Checkout({ onClose, onPlaced }: { onClose: () => void; onPlaced: (o: Order) => void }) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [id, setId] = useState("");
  const [second, setSecond] = useState<string[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<Preview>("orders/preview", "POST", {}).then(
      (p) => { setPreview(p); setId(p.confirmation_id!); },
      (e) => setError(e.message),
    );
  }, []);

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      onPlaced(await api<Order>("orders", "POST", { confirmation_id: id }));
    } catch (e) {
      const no = e as ApiError;
      if (no.code === "SECOND_CONFIRMATION_REQUIRED") {
        setId(no.details.confirmation_id as string);
        setSecond(no.details.reasons as string[]);
      } else {
        setError(no.message);
        setPreview(null);
      }
      setBusy(false);
    }
  }
  return (
    <Sheet title="Check your order" onClose={onClose}>
      {error && <p className="err" role="alert">{error}</p>}
      {preview && <PreviewCard preview={preview} second={second} live busy={busy} onConfirm={confirm} onDecline={onClose} />}
    </Sheet>
  );
}

const STAGES = [["PLACED", "Placed"], ["ACCEPTED", "Accepted"], ["PREPARING", "Cooking"], ["OUT_FOR_DELIVERY", "En route"], ["DELIVERED", "Delivered"]];
const TITLE: Record<string, string> = {
  PLACED: "Order placed", ACCEPTED: "The restaurant said yes", PREPARING: "Cooking your food",
  OUT_FOR_DELIVERY: "Your rider is on the way", DELIVERED: "Delivered. Enjoy!", CANCELLED: "Order cancelled",
};

export function Tracker({ order: initial, onChange }: { order: Order; onChange?: (o: Order) => void }) {
  const [order, setOrder] = useState(initial);
  const [error, setError] = useState("");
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

  const at = STAGES.findIndex(([k]) => k === order.status);
  return (
    <div className="card stack rise" aria-live="polite">
      <div className="row" style={{ gap: 18 }}>
        <Orb size={104} fast={order.status === "OUT_FOR_DELIVERY"}>
          <b style={{ fontSize: 34, lineHeight: 1 }}>{finished ? <Icon name={order.status === "DELIVERED" ? "check" : "cross"} size={34} /> : order.eta_remaining_min}</b>
          {!finished && <span className="mut" style={{ fontSize: 12, fontWeight: 600 }}>min away</span>}
        </Orb>
        <div>
          <div className="serif" style={{ fontSize: 27, lineHeight: 1.15 }}>{TITLE[order.status]}</div>
          <div className="mut small">{order.restaurant_name} · {rs(order.total)}</div>
        </div>
      </div>
      {order.status !== "CANCELLED" && (
        <div className="stages">
          {STAGES.map(([k, name], i) => (
            <div key={k} className={`${i <= at ? "on" : ""}${i === at ? " now" : ""}`}><i /><span>{name}</span></div>
          ))}
        </div>
      )}
      <div className="small">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</div>
      {error && <p className="err" role="alert">{error}</p>}
      {order.can_cancel && (
        <button className="pill" onClick={async () => {
          try { const o = await api<Order>(`orders/${order.order_id}/cancel`, "POST", {}); setOrder(o); onChange?.(o); }
          catch (e) { setError((e as Error).message); }
        }}>Cancel order</button>
      )}
    </div>
  );
}

export function OrdersPage() {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<Order[]>("orders").then(setOrders, (e) => setError(e.message)); }, []);
  return (
    <div className="scroll">
      <div className="page stack">
        <h1 className="serif" style={{ fontSize: 40 }}>Your orders</h1>
        {error && <p className="err" role="alert">{error}</p>}
        {orders?.length === 0 && <p className="mut">No orders yet. Tell Genie what you&apos;re craving.</p>}
        {orders?.map((o) => <Tracker key={o.order_id} order={o} />)}
      </div>
    </div>
  );
}
