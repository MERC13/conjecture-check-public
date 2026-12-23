"""Join the frames of web/tools/record-clip.mjs into docs/clip.gif. Needs Pillow (a development tool only).

    python -I -X utf8 scripts/make_clip.py <frames folder>

Frames that look the same as the one before are merged, so each keeps the time it was really on screen.
One palette for all frames and no dithering: the site is flat colour, and this keeps text sharp.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
WIDTH, COLOURS, HOLD_END = 800, 96, 1200


def main() -> None:
    folder = Path(sys.argv[1])
    log = json.loads((folder / "frames.json").read_text(encoding="utf-8"))
    names, times = [f["name"] for f in log["frames"]], [f["t"] for f in log["frames"]] + [log["end"]]
    kept: list[Image.Image] = []
    spent: list[int] = []
    for i, name in enumerate(names):
        with Image.open(folder / name) as im:
            im = im.convert("RGB")
            im = im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.Resampling.LANCZOS)
        lasts = times[i + 1] - times[i]
        if kept and ImageChops.difference(im, kept[-1]).getbbox() is None:
            spent[-1] += lasts
        else:
            kept.append(im)
            spent.append(lasts)
    spent[-1] += HOLD_END
    # the palette is drawn from frames spread over the whole clip
    some = kept[:: max(1, len(kept) // 16)]
    sheet = Image.new("RGB", (WIDTH, sum(im.height for im in some)))
    y = 0
    for im in some:
        sheet.paste(im, (0, y))
        y += im.height
    palette = sheet.quantize(COLOURS, method=Image.Quantize.MEDIANCUT)
    flat = [im.quantize(palette=palette, dither=Image.Dither.NONE) for im in kept]
    out = ROOT / "docs" / "clip.gif"
    # GIF times are hundredths of a second
    flat[0].save(out, save_all=True, append_images=flat[1:], duration=[max(20, round(t / 10) * 10) for t in spent], loop=0, disposal=1)
    print(json.dumps({"frames": len(names), "kept": len(kept), "seconds": round(sum(spent) / 1000, 1), "bytes": out.stat().st_size, "size": flat[0].size}))


if __name__ == "__main__":
    main()
