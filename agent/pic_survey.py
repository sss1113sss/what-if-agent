"""Helper: for each search query, a contact sheet of the usable Commons candidates (to choose File: names)."""
import io
import json
import os
import sys
import urllib.request

from PIL import Image, ImageDraw

import pictures as P


def main(qfile, out):
    os.makedirs(out, exist_ok=True)
    allc = {}
    queries = [l.strip() for l in open(qfile) if l.strip() and not l.startswith("#")]
    for qi, q in enumerate(queries):
        try:
            raw = P.search(q, limit=20, width=400)
            print("   raw", len(raw), "|", "; ".join(P.explain(c, 700) for c in raw[:10]))
            cands = [c for c in raw if P.usable(c, 700)][:8]
        except Exception as e:
            print("fail", q, e)
            continue
        allc[q] = cands
        sheet = Image.new("RGB", (4 * 400, 2 * 300 + 40), "white")
        d = ImageDraw.Draw(sheet)
        d.text((8, 8), f"{qi:02d} {q}", fill="black")
        for i, c in enumerate(cands):
            try:
                req = urllib.request.Request(c["url"], headers={"User-Agent": P.UA})
                im = Image.open(io.BytesIO(urllib.request.urlopen(req, timeout=30).read())).convert("RGB")
                im.thumbnail((396, 260))
                x, y = (i % 4) * 400, 40 + (i // 4) * 300
                sheet.paste(im, (x + 2, y))
                d.text((x + 4, y + 262), f"{i} {c['width']}x{c['height']} {c['license'][:18]}", fill="black")
                d.text((x + 4, y + 276), c["title"][5:60], fill="black")
            except Exception as e:
                print("thumb fail", c["title"], e)
        sheet.save(os.path.join(out, f"q{qi:02d}.jpg"), quality=80)
        print(qi, q, len(cands))
    json.dump(allc, open(os.path.join(out, "candidates.json"), "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
