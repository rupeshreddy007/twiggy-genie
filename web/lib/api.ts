export type Profile = {
  email: string | null;
  address: string;
  city: string;
  lat: number;
  lng: number;
  diet: string;
  allergens: string[];
  budget: number | null;
  language: "en" | "hinglish";
  has_password: boolean;
  has_google: boolean;
};
export type Dish = {
  dish_id: string;
  name: string;
  restaurant_id: string;
  price: number;
  diet: string;
  jain_ok: boolean;
  spice_level: number;
  allergens: string[];
  rating: number;
  eta_min: number;
  allowed: boolean;
  blocked_reasons: string[];
};
export type Restaurant = {
  restaurant_id: string;
  name: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  open_hours: string;
  distance_km: number;
  eta_min: number | null;
  matching_dishes?: Dish[];
};
export type Storefront = Restaurant & { safe_dishes: number; from_price: number | null; known_for: string[] };
export type ShelfDish = Dish & { restaurant_name: string };
export type HomeData = { safe_dishes: number; fast: ShelfDish[]; top: ShelfDish[]; cheap: ShelfDish[]; restaurants: Storefront[] };
export type Cart = {
  restaurant: { restaurant_id: string; name: string; is_open: boolean } | null;
  items: { dish_id: string; name: string; quantity: number; unit_price: number; line_total: number; added_by?: string | null }[];
  total: number;
  eta_min: number | null;
  extra_allergens: string[];
  issues: { dish_id: string | null; code: string; message: string }[];
};
/** A group order: friends add to the host's cart from a shared link. */
export type GroupState = {
  restaurant_id: string;
  restaurant_name: string;
  restaurant_open: boolean;
  expires_at: string;
  status: "open" | "placed" | "ended" | "expired";
  people: { name: string; host: boolean; you: boolean; items: { dish_id: string; name: string; quantity: number; line_total: number }[]; share: number }[];
  total: number;
};
export type MemberView = GroupState & { me: { name: string; diet: string; allergens: string[] }; dishes: Dish[] };
/** How many of a dish you added yourself (friends' lines in a group order don't count). */
export const mine = (cart: Cart | null, dish_id: string) => cart?.items.find((i) => i.dish_id === dish_id && !i.added_by)?.quantity ?? 0;
export type Preview = {
  confirmation_id?: string;
  cart: Cart;
  total: number;
  eta_min: number;
  delivery_address: string;
  requires_second_confirmation: boolean;
  second_confirmation_reasons: string[];
};
export type Order = {
  order_id: string;
  status: string;
  restaurant_name: string;
  items: { dish_id: string; name: string; quantity: number; unit_price: number }[];
  total: number;
  eta_remaining_min: number;
  delivery_address: string;
  placed_at: string;
  can_cancel: boolean;
  cancel_reason?: string | null;
  map?: { restaurant: { lat: number; lng: number }; home: { lat: number; lng: number }; out_at: string; arrives_at: string } | null;
  delivery_note?: string | null;
  rating?: number | null;
  payment_method?: "cod" | "online";
  payment_status?: "due" | "paid" | "refunded" | "refund_pending" | "not_charged";
  timeline: { status: string; at: string }[];
};
export type Persona = { orders: number; bond: "new" | "friend" | "old_friend"; habits: string[]; notes: { id: string; text: string }[]; favourite: string | null; greeting: string };
export type Shown = { place: string; restaurant_id?: string; dish_id?: string; name?: string };
export type ToolLine = { tool: string; line?: string; ok?: boolean; ms?: number; args?: object };
export type ChatEvent =
  | { type: "session"; session_id: string }
  | { type: "text"; text: string }
  | { type: "tool_start"; tool: string }
  | ({ type: "tool_result" } & Required<ToolLine>)
  | { type: "dishes"; restaurants: Restaurant[] }
  | { type: "cart"; cart: Cart }
  | { type: "preview"; preview: Preview }
  | { type: "second"; total: number; reasons: string[] }
  | { type: "order"; order: Order }
  | { type: "mood"; mood: string }
  | ({ type: "show" } & Shown)
  | { type: "remembered"; id: string; text: string }
  | { type: "error"; message: string }
  | { type: "done"; state: string; tool_calls: number; ms: number };

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

async function fail(r: Response): Promise<never> {
  const body = await r.json().catch(() => ({}));
  const detail = Array.isArray(body.detail)
    ? body.detail.map((d: { loc: string[]; msg: string }) => d.msg.startsWith("Value error, ") ? d.msg.slice(13) : `${d.loc.at(-1)}: ${d.msg}`).join(". ")
    : body.detail;
  throw new ApiError(
    body.error?.message ?? detail ?? "Something went wrong. Please try again.",
    r.status,
    body.error?.code,
    body.error?.details,
  );
}

export async function api<T>(path: string, method = "GET", body?: object): Promise<T> {
  const r = await fetch(`/api/${path}`, { method, body: body && JSON.stringify(body) });
  if (!r.ok) await fail(r);
  return r.status === 204 ? (undefined as T) : r.json();
}

export type Via = "text" | "voice" | "button";
/** Sends one chat message and hands over each server event as it arrives. */
export async function chat(
  body: { message: string; session_id?: string; via: Via; screen?: string },
  on: (e: ChatEvent) => void,
) {
  const r = await fetch("/api/chat", { method: "POST", body: JSON.stringify(body) });
  if (!r.ok || !r.body) await fail(r);
  const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop()!;
    for (const block of blocks) {
      const data = block.split("\n").find((l) => l.startsWith("data: "));
      if (data) on(JSON.parse(data.slice(6)));
    }
  }
}

export type Ticket = { ticket_id: string; order_id: string | null; kind: string; message: string; items: string[]; status: "open" | "resolved"; reply: string; created_at: string };
export type PayOptions = { cod: boolean; online: boolean; key_id: string | null };
/** One line on how an order is being paid, for the order card. */
export function payLine(o: Order): string {
  const online = o.payment_method === "online";
  switch (o.payment_status) {
    case "paid": return online ? `Paid ${rs(o.total)} online` : `Paid ${rs(o.total)} on delivery`;
    case "refunded": return `${rs(o.total)} refunded to your payment method`;
    case "refund_pending": return `Refund of ${rs(o.total)} is on its way`;
    case "not_charged": return "Nothing was charged";
    default: return `Pay ${rs(o.total)} to the rider, by cash or UPI`;
  }
}

export const rs = (n: number) => `₹${n.toLocaleString("en-IN")}`;
export const DIETS: [string, string][] = [
  ["veg", "Veg"], ["jain", "Jain"], ["eggetarian", "Eggetarian"], ["nonveg", "Non-veg"],
];
export const ALLERGENS: [string, string][] = [
  ["peanut", "Peanut"], ["tree_nut", "Tree nuts"], ["dairy", "Dairy"], ["gluten", "Gluten"],
  ["soy", "Soy"], ["egg", "Egg"], ["shellfish", "Shellfish"],
];
export const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
export const CUISINES = [
  "South Indian", "North Indian", "Biryani", "Chinese", "Street Food", "Seafood", "Desserts", "Healthy",
];
export const allergenName = (a: string) =>
  (ALLERGENS.find(([k]) => k === a)?.[1] ?? a).toLowerCase();
export const why = (d: Dish) => {
  const bad = d.blocked_reasons.filter((r) => r.startsWith("ALLERGEN:")).map((r) => allergenName(r.slice(9)));
  return bad.length ? `Has ${bad.join(", ")}` : "Not in your diet";
};
