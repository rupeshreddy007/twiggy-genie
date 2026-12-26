import type { Metadata } from "next";
import { Friend } from "@/components/Group";

// The link itself is the invitation, so keep it out of search results and referrer headers.
export const metadata: Metadata = {
  title: "Group order | Twiggy Genie",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function Page({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <Friend token={token} />;
}
