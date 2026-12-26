"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Persona } from "@/lib/api";
import { Icon } from "./ui";

export type Guide = { n: number; selector: string };
const LOOKS: Record<string, string> = { happy: "cheeky", excited: "excited", curious: "curious", playful: "playful", proud: "proud", sorry: "sorry", thinking: "thinking" };
const POSES = ["cheeky", "excited", "curious", "playful", "proud", "sorry", "thinking", "pointing"];

/**
 * Genie, from the 3D renders in the design: one image per mood, all stacked so he changes
 * expression with a quick fade. His mood comes from the server.
 */
export function Spirit({ mood, point }: { mood: string; point?: boolean }) {
  const show = point ? "pointing" : LOOKS[mood] ?? "cheeky";
  return (
    <span className="poses" aria-hidden>
      {POSES.map((p) => <img key={p} src={`/genie/${p}.webp`} alt="" width={480} height={600} draggable={false} className={p === show ? "on" : undefined} />)}
    </span>
  );
}

/** His gold lamp, with the spout on the left. Smoke leaks from the spout and the side bulges when he kicks. */
function LampArt() {
  return (
    <>
      <i className="wisp" /><i className="wisp late" /><i className="bump" />
      <img src="/genie/lamp.webp" alt="" width={360} height={169} draggable={false} />
    </>
  );
}


const SHOUTS = {
  en: ["Psst! Tap the lamp", "Let me out!", "Hungry yet?", "Oof, cramped in here", "Hello? Anyone?"],
  hinglish: ["Psst! Lamp dabao", "Bahar nikalo!", "Bhook lagi?", "Uff, yahan jagah nahi", "Koi hai?"],
};
const clamp = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n));

function frame() {
  const W = innerWidth, H = window.visualViewport?.height ?? innerHeight, wide = W >= 900;
  const h = wide ? Math.min(700, H - 130) : Math.min(H - 126, Math.max(380, H * 0.74));
  const w = wide ? 420 : W;
  return { W, H, wide, x: wide ? W - w - 24 : 0, y: H - h - (wide ? 24 : 0), w, h };
}
/** Where the lamp may wander: clear of the header and of the bars at the bottom. */
const bounds = (f: ReturnType<typeof frame>) => ({ x0: 4, x1: f.W - 134, y0: 76, y1: f.H - (f.wide ? 96 : 158) });

/**
 * The lamp that lives on every page, the Genie inside it, and his chat panel.
 * Closed: something kicks the lamp from inside and it hops about. Open: Genie is out and talking.
 * Guiding: the panel steps aside while he hovers over something on the page and points at it.
 */
export function Companion({ open, busy, mood, unread, guide, saying, hinglish, sub, onToggle, onChat, children }: {
  open: boolean; busy: boolean; mood: string; unread: boolean; guide: Guide | null; saying: string; hinglish: boolean; sub: string;
  onToggle: () => void; onChat: () => void; children: React.ReactNode;
}) {
  const [f, setF] = useState(frame);
  const [at, setAt] = useState<[number, number]>(() => {
    try { const [x, y] = JSON.parse(localStorage.lamp); if (x >= 0 && y >= 0) return [x, y]; } catch { /* first visit */ }
    return [1, 1];
  });
  const [docked, setDocked] = useState(open);
  const [kick, setKick] = useState({ n: 0, d: 1, say: "" });
  const [spot, setSpot] = useState<{ n: number; x: number; y: number; left: boolean } | null>(null);
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const [dragging, setDragging] = useState(false);
  const kicks = useRef(0);
  const where = useRef(at);
  useEffect(() => { where.current = at; }, [at]);

  useEffect(() => {
    const size = () => setF(frame());
    addEventListener("resize", size);
    window.visualViewport?.addEventListener("resize", size);
    return () => { removeEventListener("resize", size); window.visualViewport?.removeEventListener("resize", size); };
  }, []);
  // The lamp waits for Genie to get back in before it leaves the panel.
  useEffect(() => {
    const t = setTimeout(() => setDocked(open), open ? 0 : 520);
    return () => clearTimeout(t);
  }, [open]);

  // Someone inside kicks it now and then, and it lands somewhere new.
  useEffect(() => {
    if (open || dragging || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let timer: ReturnType<typeof setTimeout>;
    const wait = (ms: number) => {
      timer = setTimeout(() => {
        if (!document.hidden && !document.querySelector(".sheet")) {
          const b = bounds(frame()), n = kicks.current++, big = n % 4 === 3, [x, y] = where.current;
          const far = (big ? 120 + Math.random() * 140 : 26 + Math.random() * 46) / (b.x1 - b.x0);
          let d = Math.random() < 0.5 ? -1 : 1;
          if (x + d * far < 0 || x + d * far > 1) d = -d;
          setAt([clamp(x + d * far, 0, 1), clamp(y + ((Math.random() - 0.5) * (big ? 160 : 50)) / (b.y1 - b.y0), 0, 1)]);
          const lines = SHOUTS[hinglish ? "hinglish" : "en"];
          setKick({ n: n + 1, d, say: n % 3 === 0 ? lines[(n / 3) % lines.length] : "" });
        }
        wait(3500 + Math.random() * 4500);
      }, ms);
    };
    wait(1600);
    return () => clearTimeout(timer);
  }, [open, dragging, hinglish]);
  useEffect(() => {
    if (!kick.say) return;
    const t = setTimeout(() => setKick((k) => ({ ...k, say: "" })), 2400);
    return () => clearTimeout(t);
  }, [kick.n, kick.say]);

  // Find what he should point at, bring it into view and stay beside it while the page scrolls.
  useEffect(() => {
    if (!guide || !open) return;
    let el: HTMLElement | null = null, tries = 0, settle: ReturnType<typeof setTimeout>;
    const measure = () => {
      if (!el?.isConnected) return;
      const r = el.getBoundingClientRect(), W = innerWidth, H = innerHeight;
      const x = clamp(r.right - 150, 8, W - 184);
      setSpot({ n: guide.n, x, y: r.top > 260 ? r.top - 186 : Math.min(r.bottom - 14, H - 300), left: x + 88 > W / 2 });
    };
    const find = setInterval(() => {
      const seen = [...document.querySelectorAll<HTMLElement>(guide.selector)].filter((e) => e.getBoundingClientRect().width > 0);
      if (!seen.length || ++tries < 3) { if (tries > 30) clearInterval(find); return; }
      clearInterval(find);
      el = seen[seen.length - 1];
      el.closest("details")?.setAttribute("open", "");
      el.scrollIntoView({ block: "center", behavior: "smooth" });
      el.classList.add("spotlit");
      settle = setTimeout(measure, 450);
    }, 120);
    addEventListener("scroll", measure, true);
    addEventListener("resize", measure);
    return () => {
      clearInterval(find); clearTimeout(settle); el?.classList.remove("spotlit");
      removeEventListener("scroll", measure, true); removeEventListener("resize", measure);
    };
  }, [guide, open]);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector(".sheet")) onToggle(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [open, onToggle]);

  const b = bounds(f);
  const roam: [number, number] = [b.x0 + at[0] * (b.x1 - b.x0), b.y0 + at[1] * (b.y1 - b.y0)];
  const guiding = open && guide && spot?.n === guide.n ? spot : null;
  const lamp = docked && !guiding ? [f.x + f.w - 140, f.y - 55] : roam;
  const mode = !open ? "in" : guiding ? "guide" : "out";
  // Shrunk into the spout, floating over the panel, or hovering by what he's showing.
  const genie = guiding ? [guiding.x, guiding.y] : open ? [f.x - 6, f.y - 146] : [lamp[0] - 70, lamp[1] - 190];
  const feeling = busy && !saying ? "thinking" : mood;

  const down = (e: React.PointerEvent) => { if (!open) drag.current = { x: e.clientX - roam[0], y: e.clientY - roam[1], moved: false }; };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const x = e.clientX - d.x, y = e.clientY - d.y;
    if (!d.moved && Math.hypot(x - roam[0], y - roam[1]) < 7) return;
    d.moved = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDragging(true);
    setAt([clamp((x - b.x0) / (b.x1 - b.x0), 0, 1), clamp((y - b.y0) / (b.y1 - b.y0), 0, 1)]);
  };
  const up = () => {
    if (drag.current?.moved) localStorage.lamp = JSON.stringify(at);
    setTimeout(() => { drag.current = null; }, 0);
    setDragging(false);
  };

  return (
    <>
      {open && (
        <section className={`gpanel${guiding ? " away" : ""}`} role="dialog" aria-label="Genie" style={{ left: f.x, top: f.y, width: f.w, height: f.h }}>
          <div className="ghead"><b style={{ fontSize: 19 }}>Genie</b><span className="small cut" style={{ opacity: 0.8 }}>{sub}</span></div>
          {children}
        </section>
      )}
      <div className={`spirit ${mode}`} style={{ transform: `translate(${genie[0]}px, ${genie[1]}px) scale(${mode === "in" ? 0.05 : mode === "guide" ? 0.82 : 1}) rotate(${mode === "in" ? 55 : 0}deg)` }}>
        {guiding ? (
          <>
            <button aria-label="Back to the chat with Genie" onClick={onChat}><Spirit mood={feeling} point /></button>
            <div className={`bubble ${guiding.left ? "l" : "r"}`} style={{ maxWidth: Math.max(150, (guiding.left ? guiding.x : f.W - guiding.x - 176) - 30) }} aria-live="polite">
              <span>{saying || "Here, look…"}</span>
              <button className="small" style={{ fontWeight: 700, color: "var(--solid)", minHeight: 32, justifySelf: "start" }} onClick={onChat}>Back to chat</button>
            </div>
          </>
        ) : <Spirit mood={feeling} />}
      </div>
      <button className={`lamp${dragging ? " drag" : ""}${busy || unread ? " glow" : ""}`} aria-expanded={open}
        aria-label={open ? "Send Genie back into the lamp" : unread ? "Open Genie, he has an answer" : "Open Genie"}
        style={{ transform: `translate(${lamp[0]}px, ${lamp[1]}px)` }}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
        onClick={() => { if (!drag.current?.moved) onToggle(); }}>
        <span key={kick.n} className={`art${kick.n && !open ? " kick" : ""}${open ? " gulp" : ""}`} style={{ "--d": kick.d } as React.CSSProperties}><LampArt /></span>
        {kick.say && !open && <span key={`s${kick.n}`} className={`say${roam[0] > f.W / 2 ? " l" : ""}`} aria-hidden>{kick.say}</span>}
        {unread && !open && <span className="dot" />}
      </button>
    </>
  );
}

/** Everything Genie has worked out or been told, in the open, with a way to make him forget. */
export function Knows() {
  const [p, setP] = useState<Persona | null>(null);
  const load = useCallback(() => api<Persona>("persona").then(setP).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  if (!p) return null;
  return (
    <div className="stack" data-spot="knows">
      <h2 style={{ fontSize: 20 }}>What Genie knows about you</h2>
      <p className="mut small">He works out habits from your orders and keeps notes when you tell him your tastes. They help him suggest food. They can never bend your food rules.</p>
      {p.habits.length > 0 && <div className="wrap">{p.habits.map((h) => <span key={h} className="tag">{h}</span>)}</div>}
      {p.notes.map((n) => (
        <div key={n.id} className="between">
          <span>{n.text}</span>
          <button className="pill" aria-label={`Forget: ${n.text}`} onClick={async () => { await api(`persona/notes/${n.id}`, "DELETE").catch(() => {}); load(); }}><Icon name="cross" size={16} />Forget</button>
        </div>
      ))}
      {!p.habits.length && !p.notes.length && <p className="small">Nothing yet. He learns as you order, or when you tell him things like &ldquo;I don&apos;t like coriander&rdquo;.</p>}
    </div>
  );
}
