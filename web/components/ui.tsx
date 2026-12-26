"use client";

import { useEffect, useRef } from "react";

const PATHS: Record<string, string> = {
  up: "M12 19V5M6 11l6-6 6 6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  cross: "M6 6l12 12M18 6L6 18",
  back: "M15 5l-7 7 7 7",
  search: "M11 4a7 7 0 100 14 7 7 0 000-14zM16.2 16.2L21 21",
  spark: "M12 3l2 6.5L20.5 12 14 14l-2 7-2-7-6.5-2L10 9.5z",
  user: "M12 4a4 4 0 100 8 4 4 0 000-8zM4 21c1.2-4 4.2-6 8-6s6.8 2 8 6",
  sun: "M12 8a4 4 0 100 8 4 4 0 000-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5",
  home: "M4 11l8-7 8 7M6 10v10h12V10",
  pin: "M12 21s7-6.2 7-11.5a7 7 0 10-14 0C5 14.8 12 21 12 21zM12 12a2.5 2.5 0 100-5 2.5 2.5 0 000 5z",
  clock: "M12 3a9 9 0 100 18 9 9 0 000-18zM12 7.5V12l3 2",
  star: "M12 4l2.4 5 5.6.7-4.1 3.8 1.1 5.5L12 16.3 7 19l1.1-5.5L4 9.7 9.6 9z",
  shield: "M12 3l7 3v5.5c0 4.5-3 7.7-7 9.5-4-1.8-7-5-7-9.5V6zM9 12l2.2 2.2L15.2 10",
  again: "M4 12a8 8 0 108-8 8 8 0 00-6 2.7L4 9M4 4v5h5",
  right: "M9 5l7 7-7 7",
  go: "M7 17L17 7M9 7h8v8",
  orders: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  bag: "M6 8h12l1 12H5zM9 8V6.5a3 3 0 016 0V8",
  mic: "M12 3a3 3 0 00-3 3v6a3 3 0 006 0V6a3 3 0 00-3-3zM5.5 11.5a6.5 6.5 0 0013 0M12 18v3",
  sound: "M4 10v4h3.5L12 18V6L7.5 10zM15.5 9a4 4 0 010 6M18 6.5a7.5 7.5 0 010 11",
  mute: "M4 10v4h3.5L12 18V6L7.5 10zM16 9.5l5 5M21 9.5l-5 5",
};

export function Icon({ name, size = 20 }: { name: keyof typeof PATHS; size?: number }) {
  return (
    <svg aria-hidden width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Orb({ size, fast, children }: { size: number; fast?: boolean; children?: React.ReactNode }) {
  return (
    <div className={`orb${fast ? " fast" : ""}`} aria-hidden={!children}
      style={{ width: size, height: size, "--s": `${size}px` } as React.CSSProperties}>
      <i /><i /><b />
      {children && <div>{children}</div>}
    </div>
  );
}

export function Stepper({ value, name, onChange }: { value: number; name: string; onChange: (n: number) => void }) {
  return (
    <div className="qty">
      <button aria-label={`One less ${name}`} onClick={() => onChange(value - 1)}>−</button>
      <b aria-live="polite">{value}</b>
      <button aria-label={`One more ${name}`} disabled={value >= 20} onClick={() => onChange(value + 1)}>+</button>
    </div>
  );
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; });
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") return close.current();
      if (e.key !== "Tab" || !box.current) return;
      const all = box.current.querySelectorAll<HTMLElement>("button:not(:disabled), input, a, select");
      const edge = e.shiftKey ? all[0] : all[all.length - 1];
      if (document.activeElement === edge || document.activeElement === box.current && e.shiftKey) {
        e.preventDefault();
        (e.shiftKey ? all[all.length - 1] : all[0])?.focus();
      }
    };
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("keydown", key); before?.focus(); };
  }, []);
  return (
    <div className="sheet" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={box} role="dialog" aria-modal aria-label={title} tabIndex={-1} className="stack rise">
        <div className="between">
          <h2 style={{ fontSize: 23 }}>{title}</h2>
          <button className="pill icon" aria-label="Close" onClick={onClose}><Icon name="cross" /></button>
        </div>
        {children}
      </div>
    </div>
  );
}
