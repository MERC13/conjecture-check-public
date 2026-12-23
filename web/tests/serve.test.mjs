import { createServer } from "node:http";
import { describe, expect, it } from "vitest";
import { serve } from "../tools/serve.mjs";

describe("the preview server", () => {
  it("listens on this computer only and never leaves web/out", async () => {
    const site = await serve();
    try {
      expect(site.base).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/);
      for (const path of ["/%2e%2e/package.json", "/..%5cpackage.json", "/%2e%2e%5c%2e%2e%5cREADME.md", "/%zz", "/no-such-page/"]) {
        const r = await fetch(site.base + path);
        expect(r.status, path).toBeGreaterThanOrEqual(400);
        expect(await r.text(), path).not.toMatch(/"dependencies"|independent, open audit/);
      }
    } finally {
      site.close();
    }
  });

  it("says so when the port is taken", async () => {
    const other = createServer();
    await new Promise((ok) => other.listen(0, "127.0.0.1", () => ok()));
    const { port } = other.address();
    await expect(serve(port)).rejects.toThrow(/EADDRINUSE/);
    other.close();
  });
});
