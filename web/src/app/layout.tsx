import type { Metadata, Viewport } from "next";
import "@fontsource-variable/mona-sans/wdth.css";
import "@fontsource-variable/stix-two-text/wght.css";
import "./globals.css";

const title = "Conjecture Check: has this been published?";
const description = "Guess whether a biology claim comes from a real paper or had one detail changed, then watch AI agents search the literature for it.";

// Link previews need the site's full address, so they are added only when a build is given one: SITE_URL=https://...
const address = process.env.SITE_URL;

export const metadata: Metadata = {
  title,
  description,
  ...(address && {
    metadataBase: new URL(address),
    openGraph: { type: "website", siteName: "Conjecture Check", images: [{ url: "/preview.png", width: 1200, height: 630, alt: "The game: a claim, and two buttons to guess whether it was published." }] },
    twitter: { card: "summary_large_image" },
  }),
};

export const viewport: Viewport = { themeColor: "#f7a3c1" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
