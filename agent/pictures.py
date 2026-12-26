"""Real pictures for scenes from Wikimedia Commons: old miniatures, paintings, maps and photos.

Only files whose license allows reuse are taken (public domain, CC0, CC BY, CC BY-SA). Every picture used
is credited in the video description, as those licenses ask.

A scene asks for a picture with  | img: <search words>   or   | img: File:Exact name.jpg
"""
import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

API = "https://commons.wikimedia.org/w/api.php"
UA = "WhatIfHistoryAgent/1.0 (https://github.com/sss1113sss/what-if-agent)"
OK_LICENSES = re.compile(r"^(public domain|pd|cc0|cc by(-sa)? ?[0-9.]*|cc-by(-sa)?-[0-9.]+)", re.I)
BAD_WORDS = re.compile(r"\b(logo|icon|flag|coat of arms|map of|diagram|chart|stamp|coin|banknote|signature|svg)\b", re.I)


def _get(params, tries=3):
    url = API + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"Wikimedia не ответила: {last!r}")


def _clean(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()


def _info(page):
    ii = (page.get("imageinfo") or [{}])[0]
    m = ii.get("extmetadata", {})
    lic = _clean(m.get("LicenseShortName", {}).get("value", ""))
    return {
        "title": page.get("title", ""),
        "url": ii.get("thumburl") or ii.get("url"),
        "page": ii.get("descriptionurl", ""),
        "width": ii.get("width", 0), "height": ii.get("height", 0),
        "license": lic,
        "artist": _clean(m.get("Artist", {}).get("value", ""))[:80],
        "mime": ii.get("mime", ""),
    }


def usable(c, min_w=900):
    return (c["url"] and OK_LICENSES.match(c["license"] or "") and c["mime"] in ("image/jpeg", "image/png")
            and c["width"] >= min_w and not BAD_WORDS.search(c["title"]))


def search(query, limit=12, width=2400):
    props = {"prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": width, "format": "json"}
    if query.startswith("File:"):
        d = _get({"action": "query", "titles": query, **props})
    else:
        d = _get({"action": "query", "generator": "search", "gsrsearch": query + " filetype:bitmap",
                  "gsrnamespace": 6, "gsrlimit": limit, **props})
    pages = list((d.get("query") or {}).get("pages", {}).values())
    pages.sort(key=lambda p: p.get("index", 0))
    return [_info(p) for p in pages]


def fetch(query, cache, used=None):
    """Downloads the best usable picture for the query. Returns (path, credit) or (None, None)."""
    os.makedirs(cache, exist_ok=True)
    used = used if used is not None else set()
    try:
        cands = [c for c in search(query) if usable(c, 0 if query.startswith("File:") else 900)]
    except Exception as e:
        print(f"  картинка «{query}»: поиск не удался ({e})")
        return None, None
    fresh = [c for c in cands if c["title"] not in used] or cands
    if not fresh:
        print(f"  картинка «{query}»: подходящих нет")
        return None, None
    c = fresh[0]
    ext = ".png" if c["mime"] == "image/png" else ".jpg"
    path = os.path.join(cache, hashlib.md5(c["title"].encode()).hexdigest()[:12] + ext)
    if not os.path.exists(path):
        req = urllib.request.Request(c["url"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())
    used.add(c["title"])
    name = c["title"].replace("File:", "")
    credit = f"{name} — {c['artist'] or 'unknown author'}, {c['license']}, Wikimedia Commons: {c['page']}"
    return path, credit


def resolve_doc(doc, cache):
    """Downloads a picture for every scene that asks for one (img:). Returns the list of credits."""
    credits, used, memo = [], set(), {}
    parts = [doc["video"]] + [[s] for s in doc["shorts"]]
    for part in parts:
        for ch in part:
            for sc in ch["scenes"]:
                q = sc["visual"].get("img")
                if not q:
                    continue
                if q not in memo:
                    memo[q] = fetch(q, cache, used)
                path, credit = memo[q]
                if path:
                    sc["visual"]["img_path"] = path
                    if credit not in credits:
                        credits.append(credit)
    return credits
