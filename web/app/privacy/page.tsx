import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Privacy | Twiggy Genie" };

const PARTS: [string, string][] = [
  ["What we keep", "Your email, food rules (diet, allergies, budget), city, delivery address, cart, orders and chats with Genie. Genie also keeps short notes about your tastes when you tell him, which you can read and delete on your profile page. We also log which tools Genie used for you, so we can fix problems."],
  ["Your password", "We store only a one-way Argon2 hash, so nobody can read your password, including us. If you use Google, we never see your Google password. We receive only your email and a Google account number."],
  ["Who else sees it", "Google's Gemini reads your chat messages, food rules, city and cart so Genie can answer. Our email provider, Brevo, receives your email address to send codes. We don't sell your data or show ads."],
  ["Cookies", "One cookie keeps you logged in for up to 14 days. Short-lived ones protect Google sign-in. There are no tracking cookies."],
  ["Leaving", "Delete your account from your profile page at any time. That removes your profile, cart, orders, chats and tokens straight away."],
  ["Demo orders", "Restaurants and deliveries on Twiggy are simulated. No payment is taken."],
];

export default function Privacy() {
  return (
    <div className="shell">
      <header className="top"><div><Link className="logo" href="/">twiggy</Link></div></header>
      <main className="scroll">
        <div className="page stack" style={{ gap: 20 }}>
          <h1 style={{ fontSize: 30 }}>Privacy</h1>
          {PARTS.map(([name, text]) => <section key={name}><h2 style={{ fontSize: 20 }}>{name}</h2><p className="mut">{text}</p></section>)}
          <Link className="pill" href="/">Back to Twiggy</Link>
        </div>
      </main>
    </div>
  );
}
