import type { Metadata } from "next";
import Link from "next/link";
import { Top } from "@/components/Top";

export const metadata: Metadata = { title: "No page here: Conjecture Check" };

export default function NotFound() {
  return (
    <div className="page">
      <Top />
      <main>
        <section className="intro">
          <h1 className="big">This well is empty.</h1>
          <p className="ask">There is no page at this address. The link may be old, or mistyped.</p>
          <Link className="btn btn-big btn-solid" href="/">Play the game</Link>
        </section>
        <div className="plate lost" aria-hidden="true">
          <div className="wells wells-100">
            {Array.from({ length: 40 }, (_, i) => <span key={i} className="well" data-state={i === 26 ? "empty" : "listed"} />)}
          </div>
        </div>
      </main>
    </div>
  );
}
