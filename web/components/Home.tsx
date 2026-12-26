"use client";

import { useEffect, useMemo, useState } from "react";
import { api, type Cart, type Dish, type HomeData, type Order, type Restaurant, rs, type Storefront } from "@/lib/api";
import { baseName, CUISINE_PHOTO, type Group, group, photo } from "@/lib/dishes";
import { AddButton, type AddDish, DishRow, OptionsSheet, Rating, VegMark } from "./Food";
import { Icon } from "./ui";

type Shared = { cart: Cart | null; onAdd: AddDish };

function Pics({ names, className = "", children }: { names: string[]; className?: string; children?: React.ReactNode }) {
  const shown = names.length >= 3 ? names.slice(0, 3) : names.slice(0, 1);
  return (
    <div className={`pics ${shown.length === 1 ? "one" : ""} ${className}`}>
      {shown.map((n) => <img key={n} src={photo(n)} alt="" loading="lazy" />)}
      {children}
    </div>
  );
}

function PlaceCard({ place, onOpen }: { place: Storefront; onOpen: () => void }) {
  const ready = place.is_open && place.safe_dishes > 0;
  return (
    <button className="place" disabled={!ready} onClick={onOpen}>
      <Pics names={place.known_for.length ? place.known_for : [CUISINE_PHOTO[place.cuisine]]}>
        <span className="eta">{!place.is_open ? "Closed now" : !place.safe_dishes ? "Nothing for your diet" : <><Icon name="clock" size={15} />{place.eta_min} min</>}</span>
      </Pics>
      <div className="txt">
        <div className="between"><b className="cut" style={{ fontSize: 18 }}>{place.name}</b><Rating value={place.rating} /></div>
        <span className="mut small cut">{place.known_for.join(", ") || place.cuisine}</span>
        <span className="mut small">{place.cuisine} · {place.distance_km} km{place.from_price ? ` · from ${rs(place.from_price)}` : ""}</span>
      </div>
    </button>
  );
}

function Shelf({ title, dishes, cart, onAdd, onOpen }: Shared & { title: string; dishes: HomeData["top"]; onOpen: (restaurant: string) => void }) {
  if (!dishes.length) return null;
  return (
    <section className="sec">
      <h2>{title}</h2>
      <div className="rail dishes">
        {dishes.map((d) => (
          <article key={d.dish_id} className="bite">
            <button onClick={() => onOpen(d.restaurant_id)} aria-label={`${d.name} at ${d.restaurant_name}. See the menu`}>
              <img src={photo(d.name)} alt="" loading="lazy" />
              <div className="txt">
                <div className="between small"><VegMark kind={d.diet} /><span className="mut">{d.eta_min} min</span><Rating value={d.rating} /></div>
                <b className="two" style={{ marginTop: 6 }}>{d.name}</b>
                <div className="mut small cut">{d.restaurant_name}</div>
              </div>
            </button>
            <div className="between foot"><b>{rs(d.price)}</b><AddButton dish={d} cart={cart} onAdd={onAdd} /></div>
          </article>
        ))}
      </div>
    </section>
  );
}

/** A photo for each of the four ready-made wishes, in the order the copy lists them. */
const WISH_PHOTOS = ["Chole Bhature", "Idli Sambar", "Veg Thali", "Masala Dosa"];
const SORTS = [["", "Best for you"], ["eta", "Fastest"], ["rating", "Top rated"], ["price", "Low price"]] as const;

export function HomePage({ rules, copy, cart, onAdd, onAsk, onOpen, onCuisine, onRules, onReorder }: Shared & {
  rules: string; copy: { head: string[]; ask: string; ideas: string[] };
  onAsk: (text: string) => void; onOpen: (restaurant: string) => void; onCuisine: (c: string) => void; onRules: () => void; onReorder: (o: Order) => void;
}) {
  const [data, setData] = useState<HomeData | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [sort, setSort] = useState<(typeof SORTS)[number][0]>("");
  useEffect(() => {
    api<HomeData>("home").then(setData, (e) => setError(e.message));
    api<Order[]>("orders").then(setOrders, () => {});
  }, []);

  const past = useMemo(() => {
    const seen = new Set<string>();
    return orders.filter((o) => {
      const key = o.restaurant_name + o.items.map((i) => i.dish_id).sort();
      return o.status === "DELIVERED" && !seen.has(key) && seen.add(key);
    }).slice(0, 6);
  }, [orders]);
  const places = useMemo(() => {
    const all = [...(data?.restaurants ?? [])];
    const last = (r: Storefront) => (r.is_open && r.safe_dishes ? 0 : 1);
    if (sort === "eta") all.sort((a, b) => last(a) - last(b) || (a.eta_min ?? 99) - (b.eta_min ?? 99));
    if (sort === "rating") all.sort((a, b) => last(a) - last(b) || b.rating - a.rating);
    if (sort === "price") all.sort((a, b) => last(a) - last(b) || (a.from_price ?? 9e9) - (b.from_price ?? 9e9));
    return all;
  }, [data, sort]);
  const cuisines = Object.keys(CUISINE_PHOTO).filter((c) => !data || data.restaurants.some((r) => r.cuisine === c && r.safe_dishes));
  const live = orders.find((o) => o.status !== "DELIVERED" && o.status !== "CANCELLED");

  return (
    <div className="scroll">
      <div className="wide">
        <section className="ask">
          <img className="who" src="/genie/cheeky.webp" alt="" width={480} height={600} />
          <h1>{copy.head.join(" ")}</h1>
          <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) onAsk(text); }}>
            <label className="sr" htmlFor="hero">Ask Genie</label>
            <input id="hero" autoComplete="off" maxLength={1000} placeholder={copy.ask} value={text} onChange={(e) => setText(e.target.value)} />
            <button className="go" aria-label="Ask Genie"><Icon name="up" /></button>
          </form>
        </section>
        <div className="wishes">
          {copy.ideas.map((idea, i) => (
            <button key={idea} className="wish" onClick={() => onAsk(idea)}>
              <img src={photo(WISH_PHOTOS[i % WISH_PHOTOS.length])} alt="" /><Icon name="go" size={18} /><span>{idea}</span>
            </button>
          ))}
        </div>
        {live && (
          <a className="live" href="#/orders">
            <i aria-hidden />
            <span style={{ flex: 1, minWidth: 0 }}><b>Genie is tracking your order</b><span className="mut small cut" style={{ display: "block" }}>{live.restaurant_name} · about {live.eta_remaining_min} min</span></span>
            <Icon name="right" size={18} />
          </a>
        )}

        <button className="rules" onClick={onRules}>
          <Icon name="shield" size={24} />
          <span style={{ flex: 1, minWidth: 0 }}><b>Only food that&apos;s safe for you{data ? `: ${data.safe_dishes} dishes` : ""}</b><span className="mut small" style={{ display: "block" }}>{rules}</span></span>
          <span className="small" style={{ fontWeight: 700 }}>Change</span>
        </button>

        {error && <p className="err" role="alert">{error}</p>}
        {past.length > 0 && (
          <section className="sec">
            <h2>Order again</h2>
            <div className="rail" style={{ gridAutoColumns: "minmax(280px, 340px)" }}>
              {past.map((o) => (
                <div key={o.order_id} className="card row">
                  <img className="thumb" src={photo(o.items[0].name)} alt="" />
                  <div style={{ flex: 1, minWidth: 0 }}><b className="cut" style={{ display: "block" }}>{o.items.map((i) => baseName(i.name)).join(", ")}</b><span className="mut small">{o.restaurant_name} · {rs(o.total)}</span></div>
                  <button className="pill" onClick={() => onReorder(o)} aria-label={`Order again from ${o.restaurant_name}`}>Again</button>
                </div>
              ))}
            </div>
          </section>
        )}

        <section className="sec">
          <h2>Pick a kitchen style</h2>
          <div className="rail kinds">
            {cuisines.map((c) => <button key={c} className="kind" onClick={() => onCuisine(c)}><img src={photo(CUISINE_PHOTO[c])} alt="" /><span>{c}</span></button>)}
          </div>
        </section>

        {!data && !error && <div className="places" aria-label="Loading restaurants">{[0, 1, 2, 3, 4, 5].map((i) => <div key={i} className="bone" style={{ height: 260 }} />)}</div>}
        {data && (
          <>
            <Shelf title="At your door soonest" dishes={data.fast} cart={cart} onAdd={onAdd} onOpen={onOpen} />
            <Shelf title="Highest rated near you" dishes={data.top} cart={cart} onAdd={onAdd} onOpen={onOpen} />
            <Shelf title="Easy on the wallet" dishes={data.cheap} cart={cart} onAdd={onAdd} onOpen={onOpen} />
            <section className="sec">
              <h2>{data.restaurants.filter((r) => r.is_open && r.safe_dishes).length} restaurants open for you</h2>
              <div className="wrap" role="group" aria-label="Sort restaurants" style={{ marginBottom: 16 }}>
                {SORTS.map(([k, name]) => <button key={k} className="pill" aria-pressed={sort === k} onClick={() => setSort(k)}>{name}</button>)}
              </div>
              <div className="places">{places.map((p) => <PlaceCard key={p.restaurant_id} place={p} onOpen={() => onOpen(p.restaurant_id)} />)}</div>
            </section>
            <p className="mut small">Photos show the dish, not this restaurant&apos;s exact plate. <a href="/credits">Photo credits</a> · <a href="/privacy">Privacy</a></p>
          </>
        )}
      </div>
    </div>
  );
}

export function MenuPage({ id, cart, onAdd, onBack, onAsk, friends, onGroup }: Shared & { id: string; onBack: () => void; onAsk: (text: string) => void; friends: number | null; onGroup: () => void }) {
  const [menu, setMenu] = useState<{ restaurant: Restaurant; dishes: Dish[] } | null>(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [mild, setMild] = useState(false);
  const [top, setTop] = useState(false);
  const [choosing, setChoosing] = useState<Group | null>(null);
  useEffect(() => { api<typeof menu>(`restaurants/${id}/menu`).then(setMenu, (e) => setError(e.message)); }, [id]);

  if (!menu) {
    return <div className="scroll"><div className="page stack">{error ? <><p className="err" role="alert">{error}</p><button className="pill" onClick={onBack}>Back</button></> : <><div className="bone" style={{ height: 200 }} /><div className="bone" style={{ height: 300 }} /></>}</div></div>;
  }
  const r = menu.restaurant;
  const match = (d: Dish) => d.name.toLowerCase().includes(q.trim().toLowerCase()) && (!mild || d.spice_level <= 2) && (!top || d.rating >= 4);
  const safe = group(menu.dishes.filter((d) => d.allowed && match(d)));
  const all = group(menu.dishes.filter((d) => d.allowed));
  const hidden = group(menu.dishes.filter((d) => !d.allowed));
  return (
    <div className="scroll">
      <div className="page stack" style={{ maxWidth: 820, gap: 18 }}>
        <button className="pill" style={{ alignSelf: "flex-start" }} onClick={onBack}><Icon name="back" size={16} />Back</button>
        <Pics className="cover" names={all.length ? all.map((g) => g.name) : [CUISINE_PHOTO[r.cuisine]]} />
        <div className="between" style={{ alignItems: "flex-start" }}>
          <div data-spot="menu">
            <h1 style={{ fontSize: 30 }}>{r.name}</h1>
            <p className="mut" style={{ marginTop: 4 }}>{r.cuisine} · {r.distance_km} km · open {r.open_hours}</p>
          </div>
          <div style={{ textAlign: "right", flexShrink: 0 }}><Rating value={r.rating} big /><div className="small" style={{ fontWeight: 600, whiteSpace: "nowrap" }}>from {r.eta_min} min</div></div>
        </div>
        {!r.is_open && <p className="warn">This restaurant is closed right now, so you can look but not order.</p>}
        {r.is_open && (
          <button className="rules" onClick={onGroup}>
            <Icon name="user" />
            <span style={{ flex: 1 }}>{friends === null
              ? <><b>Order with friends</b> <span className="mut">Share a link. Everyone adds their own dishes.</span></>
              : <><b>Group order is on</b> <span className="mut">{friends === 0 ? "Nobody has joined yet." : `${friends} ${friends === 1 ? "friend" : "friends"} joined.`} See the link and shares.</span></>}</span>
            <Icon name="right" size={18} />
          </button>
        )}
        <div className="wrap">
          <label className="sr" htmlFor="inmenu">Search this menu</label>
          <input id="inmenu" className="field" style={{ flex: "1 1 200px", minHeight: 44 }} type="search" placeholder={`Search in ${r.name}`} value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="pill" aria-pressed={top} onClick={() => setTop(!top)}>Rated 4+</button>
          <button className="pill" aria-pressed={mild} onClick={() => setMild(!mild)}>Mild</button>
        </div>
        <section>
          <h2 style={{ fontSize: 20 }}>{safe.length} {safe.length === 1 ? "dish" : "dishes"} safe for you</h2>
          {safe.map((g) => <DishRow key={g.name} group={g} cart={cart} onAdd={onAdd} onChoose={() => setChoosing(g)} closed={!r.is_open} />)}
          {!safe.length && <p className="mut" style={{ paddingBlock: 20 }}>Nothing here matches. Clear the search or filters to see more.</p>}
        </section>
        {hidden.length > 0 && (
          <details className="card">
            <summary style={{ cursor: "pointer", fontWeight: 700 }}>Kept off your list: {hidden.length} dishes that break your food rules</summary>
            {hidden.map((g) => <DishRow key={g.name} group={g} cart={cart} onAdd={onAdd} />)}
          </details>
        )}
        <button className="rules" onClick={() => onAsk(`What do you recommend from ${r.name}?`)}><Icon name="spark" /><span style={{ flex: 1 }}><b>Can&apos;t decide?</b> <span className="mut">Ask Genie to pick from this menu.</span></span><Icon name="right" size={18} /></button>
      </div>
      {choosing && <OptionsSheet group={choosing} cart={cart} onAdd={onAdd} onClose={() => setChoosing(null)} />}
    </div>
  );
}
