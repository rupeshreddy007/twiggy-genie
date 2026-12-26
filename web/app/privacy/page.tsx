import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Privacy | Twiggy Genie" };

const PARTS: [string, string][] = [
  ["What we keep", "Your email, food rules (diet, allergies, budget), city, delivery address, cart, orders and chats with Genie. Genie also keeps short notes about your tastes when you tell him, which you can read and delete on your profile page. We also log which tools Genie used for you, so we can fix problems."],
  ["Your password", "We store only a one-way Argon2 hash, so nobody can read your password, including us. If you use Google, we never see your Google password. We receive only your email and a Google account number."],
  ["Who else sees it", "Google's Gemini reads your chat messages, food rules, city and cart so Genie can answer. Our email provider, Brevo, receives your email address to send codes. We don't sell your data or show ads."],
  ["Voice", "If you tap the mic, your browser turns your speech into text, and the browser's maker (for example Google or Apple) may process the audio to do that. We receive only the text. Genie's spoken replies are made on your device."],
  ["Group orders", "When you share a group order link, friends who open it give a name and their food rules. We keep these with the cart so each person's rules are checked, and the host sees the names and dishes. Friends don't need an account."],
  ["Location", "If you tap \"Use my current location\", your browser asks first. We store the point with your address to work out distance and delivery time. To suggest a street name we send that point, with nothing else about you, to OpenStreetMap's Nominatim service. Map pictures are loaded by your browser from OpenStreetMap, which sees your internet address and the area you look at."],
  ["Payments", "You can pay the rider, or pay online through Razorpay where that is switched on. Card and UPI details go straight to Razorpay; we never see or store them. We keep only the payment's reference number, to match it to your order and to refund it if the order is cancelled."],
  ["Other apps and WhatsApp", "If you allow an app such as ChatGPT to order for you, it can see your cart, orders, address and food rules through Twiggy, and it can't change your rules or password. Disconnect it under You at any time. If you link WhatsApp, your messages to Genie pass through Meta. We keep a one-way hash of your number and its last four digits, not the number."],
  ["Cookies", "One cookie keeps you logged in for up to 14 days. Short-lived ones protect Google sign-in. There are no tracking cookies."],
  ["Leaving", "Delete your account from your profile page at any time. That removes your profile, cart, orders, chats and tokens straight away."],
  ["Demo orders", "Restaurants and deliveries on Twiggy are simulated."],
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
