import type { Metadata } from "next";
import data from "../../../public/pilot/claims.json";
import catalog from "../../../public/pilot/catalog.json";
import { Odds } from "@/components/Odds";
import { Top } from "@/components/Top";

export const metadata: Metadata = {
  title: "The odds: Conjecture Check",
  description: "When an AI literature search finds nothing, how likely is it that it missed something? Set the odds yourself.",
};

export default function Page() {
  const s = data.stats;
  return (
    <div className="page">
      <Top />
      <main>
        <Odds foundN={s.publishedFound} foundOf={s.published} low={s.foundLow} high={s.foundHigh} altered={s.altered} alteredHigh={s.alteredHigh} entries={catalog.audited.length} />
        <p className="small after">The measured rates are in <code>{s.file}</code>.</p>
      </main>
    </div>
  );
}
