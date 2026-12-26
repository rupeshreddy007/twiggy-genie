import type { Metadata } from "next";
import Link from "next/link";
import credits from "@/lib/credits.json";

export const metadata: Metadata = { title: "Photo credits | Twiggy Genie" };

export default function Credits() {
  return (
    <div className="shell">
      <header className="top"><div><Link className="logo" href="/">twiggy</Link></div></header>
      <main className="scroll">
        <div className="page stack" style={{ gap: 16 }}>
          <h1 style={{ fontSize: 30 }}>Photo credits</h1>
          <p className="mut">These photographers shared their work under open licences. We cropped and resized each photo. The cropped versions carry the same licence as the original.</p>
          {credits.map((c) => (
            <div key={c.dish} className="row" style={{ alignItems: "flex-start" }}>
              <img className="thumb" src={`/dishes/${c.dish.toLowerCase().replaceAll(" ", "-")}.webp`} alt={c.dish} loading="lazy" />
              <p className="small" style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <b>{c.dish}</b><br />
                <a href={c.source}>{c.title}</a> by {c.by}, {c.licenceUrl ? <a href={c.licenceUrl}>{c.licence}</a> : c.licence}
              </p>
            </div>
          ))}
          <Link className="pill" href="/">Back to Twiggy</Link>
        </div>
      </main>
    </div>
  );
}
