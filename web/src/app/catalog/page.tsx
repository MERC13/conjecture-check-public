import type { Metadata } from "next";
import Link from "next/link";
import data from "../../../public/pilot/catalog.json";
import type { CatalogFile } from "@/catalog/catalog";
import { Catalog } from "@/components/Catalog";
import { Top } from "@/components/Top";

const file = data as unknown as CatalogFile;

export const metadata: Metadata = {
  title: "The catalog: Conjecture Check",
  description: `All ${file.entries.length} entries of Anthropic's Claude Conjectures catalog, and what our search found for the ${file.audited.length} we looked up.`,
};

export default function Page() {
  return (
    <div className="page">
      <Top />
      <main>
        <section className="intro">
          <h1 className="big">We searched for {file.audited.length} of the {file.entries.length} entries. None had a match.</h1>
          <p className="ask">
            Each well is one entry in Anthropic&rsquo;s Claude Conjectures catalog. The {file.audited.length} were drawn at random. No match
            means our search found no paper that reports the claim. There may still be one:{" "}
            <Link href="/odds/">see how likely a miss is</Link>.
          </p>
        </section>
        <Catalog file={file} />
        <p className="small after">
          {file.heldBack} entries are held back by a strict safety screen, which skips anything close to dangerous biology. We count them but do
          not mark which they are. Titles belong to the catalog. This is an independent project, not affiliated with Anthropic.
        </p>
      </main>
    </div>
  );
}
