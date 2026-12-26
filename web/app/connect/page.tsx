import type { Metadata } from "next";
import { Suspense } from "react";
import { Connect } from "@/components/Connections";

export const metadata: Metadata = { title: "Connect an app | Twiggy Genie", robots: { index: false, follow: false } };

export default function Page() {
  return <Suspense><Connect /></Suspense>;
}
