"use client";

import { useEffect, useState } from "react";
import { api, type Order, payLine, rs, type Ticket } from "@/lib/api";
import { Icon, Sheet } from "./ui";

export type HelpTopic = "where" | "cancel" | "items" | "quality" | "payment" | "other";
const NAMES: Record<string, string> = {
  PLACED: "Placed, waiting for the restaurant", ACCEPTED: "Accepted by the restaurant", PREPARING: "Being cooked",
  OUT_FOR_DELIVERY: "On the way to you", DELIVERED: "Delivered", CANCELLED: "Cancelled",
};
const KINDS: Record<string, string> = {
  late: "Order is late", missing_item: "Missing dish", wrong_item: "Wrong dish", quality: "Food quality", payment: "Payment or refund", other: "Something else",
};
const REASONS = ["Ordered by mistake", "Want to change my order", "It's taking too long", "Wrong address", "Something else"];
const FAQ: [string, string][] = [
  ["Can Genie order without asking me?", "No. Genie can search and fill your cart, but an order is placed only after you say yes or tap Confirm. Large or over-budget orders ask twice."],
  ["Until when can I cancel?", "Until the kitchen starts cooking, which is a short while after the restaurant accepts. After that the food is being made for you, so the order can't be cancelled."],
  ["How do refunds work?", "If you paid online and cancel in time, the full amount goes back to the way you paid, usually within 5 to 7 working days. If you chose pay on delivery, nothing was charged."],
  ["Are there delivery or platform fees?", "No. You pay the price of the dishes."],
  ["A dish I want is hidden. Why?", "Dishes that break your diet or contain your allergens are kept off your list. You can change your food rules under You."],
  ["How do I order for someone with a different diet?", "Open a restaurant's menu and tap Order with friends. They get their own food rules on a shared link."],
];

/** Help for one order, or general help when there is none. Reports go to support; nothing here moves money except cancelling. */
export function HelpSheet({ order: given, topic: start, onClose, onChange }: {
  order?: Order | null; topic?: HelpTopic; onClose: () => void; onChange: (o: Order) => void;
}) {
  const [order, setOrder] = useState<Order | null>(given ?? null);
  const [topic, setTopic] = useState<HelpTopic | null>(start ?? null);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [reason, setReason] = useState(REASONS[0]);
  const [picked, setPicked] = useState<string[]>([]);
  const [wrong, setWrong] = useState(false);
  const [words, setWords] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState<Ticket | null>(null);

  useEffect(() => {
    if (given === undefined) api<Order[]>("orders").then((all) => setOrder(all[0] ?? null)).catch(() => {});
    api<Ticket[]>("issues").then(setTickets).catch(() => {});
  }, [given]);

  const live = order && order.status !== "DELIVERED" && order.status !== "CANCELLED";
  const arrived = order?.status === "DELIVERED";
  const go = (t: HelpTopic | null) => { setTopic(t); setError(""); setSent(null); setWords(""); };

  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await work(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  const cancel = () => attempt(async () => {
    const next = await api<Order>(`orders/${order!.order_id}/cancel`, "POST", { reason });
    setOrder(next);
    onChange(next);
  });
  const report = (kind: string, dish_ids: string[] = []) => attempt(async () => {
    const t = await api<Ticket>("issues", "POST", { order_id: order?.order_id ?? null, kind, message: words, dish_ids });
    setSent(t);
    setTickets((all) => [t, ...all.filter((x) => x.ticket_id !== t.ticket_id)]);
  });

  const topics: [HelpTopic, string, string][] = [
    ...(live ? [["where", "Where is my order?", NAMES[order.status]] as [HelpTopic, string, string]] : []),
    ...(live ? [["cancel", "Cancel this order", order.can_cancel ? "Free until the kitchen starts" : "Too late to cancel"] as [HelpTopic, string, string]] : []),
    ...(arrived ? [["items", "A dish is missing or wrong", "Tell us which one"] as [HelpTopic, string, string], ["quality", "The food wasn't good", "Cold, spilled or not as described"] as [HelpTopic, string, string]] : []),
    ...(order ? [["payment", "Payment or refund", payLine(order)] as [HelpTopic, string, string]] : []),
    ["other", "Something else", "Write to our support team"],
  ];
  const box = (label: string, need = false) => (
    <>
      <label className="label" htmlFor="helpwords">{label}</label>
      <textarea id="helpwords" className="field" style={{ minHeight: 96, padding: 12 }} maxLength={500} required={need} value={words} onChange={(e) => setWords(e.target.value)} />
    </>
  );
  const done = sent && (
    <div className="card stack" role="status" style={{ gap: 6 }}>
      <b><span className="tick" style={{ marginRight: 8 }}><Icon name="check" size={12} /></span>Report received</b>
      <span className="small">{sent.reply}</span>
      <span className="mut small">Reference {sent.ticket_id}. You can find it here under Your reports.</span>
    </div>
  );

  return (
    <Sheet title={topic ? topics.find(([k]) => k === topic)?.[1] ?? "Help" : "Help and support"} onClose={onClose}>
      <div className="stack" style={{ gap: 14 }}>
        {topic && <button className="pill" style={{ alignSelf: "flex-start" }} onClick={() => go(null)}><Icon name="back" size={16} />All help topics</button>}
        {order && (
          <div className="card" style={{ padding: 14 }}>
            <div className="between"><b>{order.restaurant_name}</b><b>{rs(order.total)}</b></div>
            <div className="mut small">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</div>
            <div className="small" style={{ marginTop: 4 }}>{NAMES[order.status]} · Order {order.order_id.replace("ord_", "#")}</div>
          </div>
        )}
        {error && <p className="err" role="alert">{error}</p>}

        {!topic && (
          <>
            {!order && <p className="mut">You have no orders yet. Ask anything below, or write to us.</p>}
            {topics.map(([k, name, hint]) => (
              <button key={k} className="rules" onClick={() => go(k)}>
                <span style={{ flex: 1 }}><b style={{ display: "block" }}>{name}</b><span className="mut small">{hint}</span></span><Icon name="right" size={18} />
              </button>
            ))}
            <h3 style={{ fontSize: 18, marginTop: 6 }}>Common questions</h3>
            {FAQ.map(([q, a]) => <details key={q} className="card" style={{ padding: 14 }}><summary style={{ cursor: "pointer", fontWeight: 600 }}>{q}</summary><p className="small" style={{ marginTop: 8 }}>{a}</p></details>)}
            {tickets.length > 0 && (
              <>
                <h3 style={{ fontSize: 18, marginTop: 6 }}>Your reports</h3>
                {tickets.map((t) => (
                  <div key={t.ticket_id} className="card" style={{ padding: 14 }}>
                    <div className="between"><b>{KINDS[t.kind]}</b><span className={`tag${t.status === "open" ? " stop" : ""}`}>{t.status === "open" ? "Waiting for support" : "Answered"}</span></div>
                    {(t.items.length > 0 || t.message) && <p className="small" style={{ marginTop: 4 }}>{[t.items.join(", "), t.message].filter(Boolean).join(" · ")}</p>}
                    <p className="mut small" style={{ marginTop: 4 }}>{t.reply}</p>
                  </div>
                ))}
              </>
            )}
          </>
        )}

        {topic === "where" && order && (
          <>
            <p><b>{NAMES[order.status]}.</b> {live ? `About ${order.eta_remaining_min} min to go.` : ""}</p>
            <p className="mut small">The time is an estimate from the kitchen&apos;s cooking time and the distance to you. You can follow it live on the order card.</p>
            {done ?? <>{box("Worried about this order? Tell us")}<button className="pill" disabled={busy} onClick={() => report("late")}>Tell support it&apos;s late</button></>}
          </>
        )}

        {topic === "cancel" && order && (order.status === "CANCELLED" ? (
          <div className="card stack" role="status" style={{ gap: 6 }}>
            <b>This order is cancelled.</b>
            <span className="small">{payLine(order)}.{order.payment_status === "refunded" && " Banks usually show it within 5 to 7 working days."}</span>
          </div>
        ) : order.can_cancel ? (
          <>
            <p className="small">You can cancel free of charge until the kitchen starts cooking. {order.payment_method === "online" ? `Your ${rs(order.total)} will be refunded to the way you paid.` : "You chose pay on delivery, so nothing has been charged."}</p>
            <div role="radiogroup" aria-label="Why are you cancelling?" className="stack" style={{ gap: 8 }}>
              <span className="label">Why are you cancelling?</span>
              {REASONS.map((r) => <button key={r} type="button" role="radio" aria-checked={reason === r} className={`payway${reason === r ? " on" : ""}`} onClick={() => setReason(r)}><i /><span>{r}</span></button>)}
            </div>
            <button className="primary" disabled={busy} onClick={cancel}>Yes, cancel order</button>
            <button className="pill" disabled={busy} onClick={onClose}>Keep my order</button>
          </>
        ) : (
          <>
            <p className="warn">The kitchen has started on this order, so it can no longer be cancelled.</p>
            <p className="small">If something is wrong when it arrives, come back here and report it. We&apos;ll look into it.</p>
          </>
        ))}

        {topic === "items" && order && (done ?? (
          <form className="stack" style={{ gap: 12 }} onSubmit={(e) => { e.preventDefault(); report(wrong ? "wrong_item" : "missing_item", picked); }}>
            <div className="wrap" role="group" aria-label="What happened">
              <button type="button" className="pill" aria-pressed={!wrong} onClick={() => setWrong(false)}>It was missing</button>
              <button type="button" className="pill" aria-pressed={wrong} onClick={() => setWrong(true)}>I got the wrong dish</button>
            </div>
            <span className="label">Which dishes?</span>
            {order.items.map((i) => (
              <label key={i.dish_id} className="row" style={{ minHeight: 44 }}>
                <input type="checkbox" style={{ width: 22, height: 22 }} checked={picked.includes(i.dish_id)} onChange={() => setPicked(picked.includes(i.dish_id) ? picked.filter((d) => d !== i.dish_id) : [...picked, i.dish_id])} />
                <span>{i.quantity} × {i.name}</span>
              </label>
            ))}
            {box("Anything to add? (optional)")}
            <button className="primary" disabled={busy || !picked.length}>Send report</button>
          </form>
        ))}

        {(topic === "quality" || topic === "payment" || topic === "other") && (done ?? (
          <form className="stack" style={{ gap: 12 }} onSubmit={(e) => { e.preventDefault(); report(topic); }}>
            {topic === "payment" && order && <p className="small"><b>{payLine(order)}.</b> {order.payment_method === "online" ? "Refunds go back to the way you paid, usually within 5 to 7 working days." : "Pay-on-delivery orders are never charged online."}</p>}
            {box(topic === "quality" ? "What was wrong with the food?" : topic === "payment" ? "What looks wrong with the payment?" : "How can we help?", true)}
            <button className="primary" disabled={busy || !words.trim()}>Send to support</button>
            <p className="mut small">A person reads every report and replies here. Sending a report doesn&apos;t change or refund the order by itself.</p>
          </form>
        ))}
      </div>
    </Sheet>
  );
}

/** Five stars for a delivered order. Tapping again changes the rating. */
export function Stars({ order, onRated }: { order: Order; onRated: (o: Order) => void }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="row" role="group" aria-label={`Rate your order from ${order.restaurant_name}`}>
      <span className="mut small" style={{ flex: 1 }}>{order.rating ? "Your rating" : "How was it?"}</span>
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} className={`starbtn${n <= (order.rating ?? 0) ? " on" : ""}`} disabled={busy} aria-label={`${n} ${n === 1 ? "star" : "stars"}`} aria-pressed={order.rating === n}
          onClick={async () => { setBusy(true); try { onRated(await api<Order>(`orders/${order.order_id}/rating`, "POST", { stars: n })); } catch { /* stays as it was */ } setBusy(false); }}>
          <Icon name="star" size={24} />
        </button>
      ))}
    </div>
  );
}
