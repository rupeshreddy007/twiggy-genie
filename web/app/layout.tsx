import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Instrument_Serif, Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({ variable: "--font-sans", subsets: ["latin"] });
const display = Bricolage_Grotesque({ variable: "--font-display", subsets: ["latin"], weight: ["600", "700"] });
const serif = Instrument_Serif({
  variable: "--font-serif", subsets: ["latin"], weight: "400", style: "italic",
});

export const metadata: Metadata = {
  title: "Twiggy Genie",
  description: "Say what you're craving. Genie finds food that fits your diet, allergies and budget.",
  appleWebApp: { capable: true, title: "Twiggy", statusBarStyle: "default" },
  icons: { apple: "/icon-192.png" },
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#4e2aae" };

// Runs before paint so a saved theme doesn't flash the wrong one first.
const THEME = `try{document.documentElement.dataset.theme=localStorage.theme||"light"}catch{}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="light" className={`${inter.variable} ${serif.variable} ${display.variable}`} suppressHydrationWarning>
      <body>
        <script dangerouslySetInnerHTML={{ __html: THEME }} />
        {children}
      </body>
    </html>
  );
}
