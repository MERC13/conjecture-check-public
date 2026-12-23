"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { REPO } from "@/repo";

const PAGES = [
  { href: "/", name: "Play" },
  { href: "/odds/", name: "The odds" },
  { href: "/catalog/", name: "The catalog" },
  { href: "/how/", name: "How it works" },
];

const trim = (p: string) => p.replace(/\/+$/, "");

export function Top({ children }: { children?: React.ReactNode }) {
  const here = trim(usePathname() ?? "/");
  return (
    <header className="top">
      <p className="wordmark">Conjecture Check</p>
      <nav aria-label="Pages">
        {PAGES.map((p) => (
          <Link key={p.href} href={p.href} aria-current={trim(p.href) === here ? "page" : undefined}>{p.name}</Link>
        ))}
        <a className="code" href={REPO} target="_blank" rel="noreferrer">Code</a>
      </nav>
      {children}
    </header>
  );
}
