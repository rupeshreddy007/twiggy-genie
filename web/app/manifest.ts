import type { MetadataRoute } from "next";

/** Lets a phone or desktop install Twiggy and open it in its own window. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Twiggy Genie",
    short_name: "Twiggy",
    description: "Say what you're craving. Genie finds food that fits your diet, allergies and budget.",
    start_url: "/",
    display: "standalone",
    background_color: "#f7f6f9",
    theme_color: "#4e2aae",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
