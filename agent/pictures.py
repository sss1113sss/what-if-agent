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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://commons.wikimedia.org/w/api.php"
UA = "WhatIfHistoryAgent/1.0 (https://github.com/sss1113sss/what-if-agent)"
OK_LICENSES = re.compile(r"^(public domain|pd|cc0|cc by(-sa)? ?[0-9.]*|cc-by(-sa)?-[0-9.]+)", re.I)
BAD_WORDS = re.compile(r"\b(logo|icon|flag|coat of arms|map of|diagram|chart|stamp|coin|banknote|signature|svg)\b", re.I)


_last_call = [0.0]


def _get(params, tries=6):
    """Polite API call: at most ~1 request a second, retries when Wikimedia asks to slow down."""
    url = API + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        wait = 1.1 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            if "error" in d:
                raise RuntimeError(d["error"].get("code", "error"))
            return d
        except Exception as e:
            last = e
            time.sleep((12 if "busy" in str(e) else 3) * (i + 1))
    raise RuntimeError(f"Wikimedia не ответила: {last!r}")


def _clean(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()


def _dedupe(t):
    h = len(t) // 2
    return t[:h] if len(t) % 2 == 0 and t[:h] == t[h:] else t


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
        "artist": _dedupe(_clean(m.get("Artist", {}).get("value", "")))[:80],
        "mime": ii.get("mime", ""),
    }


def usable(c, min_w=900):
    return (c["url"] and OK_LICENSES.match(c["license"] or "") and c["mime"] in ("image/jpeg", "image/png")
            and c["width"] >= min_w and not BAD_WORDS.search(c["title"]))


def _infos(titles, width):
    out = {}
    for i in range(0, len(titles), 10):
        d = _get({"action": "query", "titles": "|".join(titles[i:i + 10]), "prop": "imageinfo",
                  "iiprop": "url|size|mime|extmetadata", "iiurlwidth": width, "format": "json"})
        for p in (d.get("query") or {}).get("pages", {}).values():
            if p.get("imageinfo"):
                out[p["title"]] = _info(p)
    return out


def search(query, limit=12, width=2400):
    if query.startswith("File:"):
        titles = [query]
    else:
        d = _get({"action": "query", "list": "search", "srsearch": query + " filetype:bitmap", "srnamespace": 6,
                  "srlimit": limit, "format": "json"})
        titles = [x["title"] for x in (d.get("query") or {}).get("search", [])]
    infos = _infos(titles, width) if titles else {}
    return [infos[t] for t in titles if t in infos]


def explain(c, min_w=900):
    if not c["url"]:
        return "no url"
    if not OK_LICENSES.match(c["license"] or ""):
        return "license " + (c["license"] or "?")
    if c["mime"] not in ("image/jpeg", "image/png"):
        return "mime " + c["mime"]
    if c["width"] < min_w:
        return f"small {c['width']}"
    if BAD_WORDS.search(c["title"]):
        return "bad word"
    return "ok"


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
    started = time.time()
    budget = int(os.environ.get("PICTURE_BUDGET_SECONDS", "900"))
    parts = [doc["video"]] + [[s] for s in doc["shorts"]]
    for part in parts:
        for ch in part:
            for sc in ch["scenes"]:
                v = sc["visual"]
                q = v.get("img")
                if not q and v["kind"] == "image" and not os.path.exists(os.path.join(ROOT, "clips", v["main"])):
                    q = v["main"]
                if not q:
                    continue
                if q not in memo:
                    if not q.startswith("File:") and time.time() - started > budget:
                        print(f"  картинка «{q}»: время на поиск вышло, будет карточка без картинки")
                        memo[q] = (None, None)
                    else:
                        memo[q] = fetch(q, cache, used)
                path, credit = memo[q]
                if path:
                    sc["visual"]["img_path"] = path
                    if credit not in credits:
                        credits.append(credit)
    return credits


PIN_BUDGET = int(os.environ.get("PIN_BUDGET_SECONDS", "420"))


def pin_file(path):
    """In a script draft, turns every  img: <search words>  into  img: File:<exact name>  so the owner sees
    which picture goes where, and the render step needs no search."""
    import re as _re
    text = open(path, encoding="utf-8").read()
    used = set(_re.findall(r"img:\s*(File:[^|\]]+)", text))

    started = time.time()

    def repl(m):
        q = m.group(1).strip()
        if q.startswith("File:"):
            return m.group(0)
        if time.time() - started > PIN_BUDGET:
            return m.group(0)   # the render step searches for it later
        try:
            cands = [c for c in search(q) if usable(c)]
        except Exception as e:
            print(f"  картинка «{q}»: {e}")
            return m.group(0)
        fresh = [c for c in cands if c["title"] not in used]
        if not fresh:
            return m.group(0)
        used.add(fresh[0]["title"])
        return "img: " + fresh[0]["title"]

    text = _re.sub(r"img:\s*([^|\]]+)", repl, text)
    open(path, "w", encoding="utf-8").write(text)
