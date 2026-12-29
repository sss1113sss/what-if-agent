"""Checks exact Commons file names (no search): exists, licence, size. Prints OK or BAD per file."""
import sys
import pictures as P
titles = [l.strip() for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
info = P._infos(titles, 1600)
for t in titles:
    c = info.get(t)
    if not c:
        print("BAD missing |", t); continue
    print(("OK " if P.usable(c, 700) else "BAD") + f" {c['width']} {c['license']} |", t)
