"""Gemini writes the next script DRAFT. The owner edits it and approves it; nothing is published from a draft.

Uses Google Search grounding for facts, then a second pass that checks every claim and leaves
notes for the owner (lines starting with "> CHECK:") where a fact is uncertain.
"""
import datetime
import json
import glob
import os
import re

import script_format as SF
from places import lookup, split_marks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
WORDS = int(os.environ.get("SCRIPT_WORDS", "1500"))
MAX_DRAFTS = int(os.environ.get("MAX_OPEN_DRAFTS", "2"))

RULES = f"""
You write scripts for an English YouTube channel of animated "what if" history videos.
The channel covers turning points from all of world history: Europe, the Middle East, Asia, Africa and the
Americas. The host is a history and philosophy lecturer from Samarkand, Uzbekistan. Do not tie every topic to
Central Asia: tell each story on its own terms, and mention Central Asia only where the real history touches it.
The host may bring an outside view as someone from Samarkand in the [YOUR TAKE] blocks.

HARD RULES
- Real history first, clearly separated from speculation. Say "we're guessing" when the speculation starts.
- Every fact must be true and checkable. Prefer named historians, primary sources and exact dates.
  If you are not sure of a fact, leave it out. Never invent quotes, numbers or sources.
- Quotes in [quote: ...] must be word for word from a real source you can name.
- Plain spoken English, short sentences, no clichés ("delve", "tapestry", "it's not X, it's Y",
  "buckle up", "in the annals"). No rhetorical triads everywhere. No moralising.
- Length of the VIDEO narration: about {WORDS} words (10 to 12 minutes).
- Hook in the first 3 sentences. A turn or a surprise every 40 to 60 seconds.
- Put exactly 4 [YOUR TAKE] blocks where the host's own view matters most. Under each one, one line
  starting with "> " in RUSSIAN telling the host what to write there.
- 3 Shorts: a trailer of the whole story and 2 self-contained moments. Each Short 80 to 120 words,
  ending with "The full story is on the channel."
- SOURCES: 5 to 8 real, reputable pages with full URLs (Britannica, university pages, journals,
  museum pages, Wikipedia only as a last resort). Only URLs you actually found.

FORMAT (follow exactly, this is parsed by a program)
---
title: What If ...?
status: draft
thumb_text: (at most 5 words)
thumb_map: (route for the thumbnail map, e.g. Paris > Brussels > Waterloo)
description: |
  (2 lines for YouTube)
tags: (8 to 12, comma separated)
---

# VIDEO

## (Chapter title, 4 to 8 chapters)
[visual line]
Narration for this visual, 1 to 3 sentences.

[visual line]
Narration...

# SHORTS

## Short: (title, a curiosity hook under 70 characters)
[visual line]
Narration...

# SOURCES
- Name: https://...

VISUAL LINES (one before every 1 to 3 sentences; vary them, never the same kind twice in a row)
[map: PlaceA > PlaceB > PlaceC | title: short label | mark: PlaceD, PlaceE]   route drawn in red; mark = gold dots
[number: 200,000 | label: what the number is]
[date: 18 February 1405 | place: where]
[quote: exact words | who: who said it, where]
[person: Name | role: short description]
[compare: Side A: short | vs: Side B: short]
[text: a short line on screen | sub: optional second line]
[title: a big line]
PICTURES: every visual line that is not a map ends with  | img: <3 to 6 words to search Wikimedia Commons>
for a real old miniature, painting, engraving or a photo of the place or object (for example
"Timur army miniature", "Yongle Emperor portrait", "Gur-e Amir", "Ming dynasty army"). Prefer art made in or near
the period. Pick a different picture for each scene. Text on screen is only a short caption.
Places for maps: use well-known cities. For any place that is not a big city, write Name@lat,lon
(for example Otrar@42.852,68.303).
"""


def client():
    from google import genai
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"])


FALLBACK = os.environ.get("GEMINI_FALLBACK", "gemini-3.5-flash-lite")
SEARCH = {"ok": True}   # Google Search grounding has no free quota on some keys


def _quota(e):
    return "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e)


def ask(prompt, search=True):
    import time
    from google.genai import types
    gem = client()  # keep a reference, or the client closes before the request
    last = None
    for i, model in enumerate([MODEL, MODEL, FALLBACK, FALLBACK, MODEL]):
        use_search = search and SEARCH["ok"]
        cfg = types.GenerateContentConfig(
            temperature=0.6,
            tools=[types.Tool(google_search=types.GoogleSearch())] if use_search else None)
        try:
            r = gem.models.generate_content(model=model, contents=prompt, config=cfg)
            if r.text:
                return r.text
        except Exception as e:
            last = e
            print("Gemini повтор:", model, "search" if use_search else "", repr(e)[:160])
            if use_search and _quota(e):
                SEARCH["ok"] = False
                print("Поиск Google в Gemini недоступен на этом ключе, пишу без поиска.")
                continue
            time.sleep(20 * (i + 1))
    raise RuntimeError(f"Gemini не ответил: {last!r}")


def dead_links(text):
    import urllib.request
    urls = sorted(set(re.findall(r"https?://[^\s)>\]]+", text.split("# SOURCES", 1)[-1])))
    bad = []
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (WhatIfHistoryAgent link check)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                if r.status >= 400:
                    bad.append(u)
        except Exception:
            bad.append(u)
    return bad


def strip_fences(text):
    text = text.strip()
    text = re.sub(r"^```[a-z]*\n", "", text)
    text = re.sub(r"\n```$", "", text)
    i = text.find("---")
    return text[i:] if i > 0 else text


def problems(path):
    out = []
    try:
        doc = SF.load(path, allow_placeholders=True)
    except SF.ScriptError as e:
        return [str(e)]
    n = SF.word_count(doc)
    if n < WORDS * 0.7:
        out.append(f"VIDEO narration is only {n} words, write about {WORDS}")
    takes = open(path, encoding="utf-8").read().count(SF.TAKE)
    if takes < 3:
        out.append("put 4 [YOUR TAKE] blocks")
    if len(doc["shorts"]) < 2:
        out.append("write 3 Shorts")
    for part in (doc["video"], doc["shorts"]):
        for ch in part:
            for sc in ch["scenes"]:
                v = sc["visual"]
                if v["kind"] == "map":
                    for p in [x for x in v["main"].split(">")] + split_marks(v.get("mark", "")):
                        if p.strip():
                            try:
                                lookup(p)
                            except (KeyError, ValueError) as e:
                                out.append(str(e).replace("Нет координат для", "No coordinates for")
                                           .replace("Напишите так", "Write it as"))
    return out


def next_topic():
    used = set()
    for p in glob.glob(os.path.join(ROOT, "scripts", "*.md")):
        try:
            meta, _ = SF.split_front(open(p, encoding="utf-8").read())
            used.add(str(meta.get("topic", meta.get("title", ""))).strip().lower())
        except SF.ScriptError:
            pass
    import winter_fx
    files = ["topics.txt"]
    if winter_fx.active():                 # январь 2027: сначала зимние темы (season.json)
        files.insert(0, "topics_winter.txt")
    for name in files:
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8"):
            t = line.split("#")[0].strip()
            if t and t.lower() not in used:
                return t
    return None


def open_drafts():
    n = 0
    for p in glob.glob(os.path.join(ROOT, "scripts", "*.md")):
        try:
            meta, _ = SF.split_front(open(p, encoding="utf-8").read())
        except SF.ScriptError:
            continue
        if str(meta.get("status")) in ("draft", "needs_fix"):
            n += 1
    return n


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def run(topic=None):
    if not topic and open_drafts() >= MAX_DRAFTS:
        print(f"Уже есть {MAX_DRAFTS} неодобренных черновика. Новый не пишу, пока вы их не проверите.")
        return 0
    topic = topic or next_topic()
    if not topic:
        print("Темы в topics.txt закончились. Добавьте новые строки.")
        return 0
    print("Тема:", topic)
    example = open(os.path.join(ROOT, "scripts", "001-what-if-timur-reached-china.md"), encoding="utf-8").read()
    text = strip_fences(ask(f"{RULES}\n\nHere is an approved script in the right format and tone:\n\n{example}\n\n"
                            f"Now write a NEW script on this topic: {topic}\nReturn only the file."))
    nums = sorted(glob.glob(os.path.join(ROOT, "scripts", "[0-9][0-9][0-9]-*.md")))
    num = int(os.path.basename(nums[-1])[:3]) + 1 if nums else 1
    path = os.path.join(ROOT, "scripts", f"{num:03d}-{slug(topic)}.md")
    open(path, "w", encoding="utf-8").write(text)
    for attempt in range(2):
        issues = problems(path)
        if not issues:
            break
        print("Исправляю:", issues)
        text = strip_fences(ask(f"{RULES}\n\nFix these problems in the script below and return the whole file:\n- "
                                + "\n- ".join(issues) + f"\n\n{text}"))
        open(path, "w", encoding="utf-8").write(text)
    # fact check: notes for the owner, nothing is removed silently
    check = ask("You are a strict fact-checker of a history script. Search the web. For every factual claim "
                "(dates, numbers, names, quotes) decide if reputable sources confirm it. Return ONLY lines of this form, "
                "one per doubtful claim, nothing for confirmed claims:\n"
                "CHECK: <claim, max 15 words> | <what sources say, in Russian> | <url>\n"
                "If everything is confirmed, return the single word OK.\n\n" + text)
    notes = [l.strip() for l in check.splitlines() if l.strip().startswith("CHECK:")]
    try:
        import pictures
        pictures.pin_file(path)
    except Exception as e:
        print("Картинки не подобрались:", repr(e)[:200])
    SF.set_status(path, "draft", {"topic": json.dumps(topic), "drafted": datetime.date.today().isoformat()})
    body = open(path, encoding="utf-8").read()
    extra = ""
    if not SEARCH["ok"]:
        extra += ("\n> ВНИМАНИЕ: поиск Google в Gemini на этом ключе недоступен, черновик написан по памяти модели. "
                  "Проверьте каждую дату, цифру и цитату по источникам.\n")
    bad = dead_links(body)
    if bad:
        extra += "\n> ИСТОЧНИКИ: эти ссылки не открылись, возможно, их нет:\n" + "\n".join("> " + u for u in bad) + "\n"
        print("Не открылись ссылки:", len(bad))
    if extra:
        body = body.replace("\n# VIDEO", extra + "\n# VIDEO", 1)
        open(path, "w", encoding="utf-8").write(body)
    if notes:
        body = open(path, encoding="utf-8").read()
        block = ("\n> ПРОВЕРКА ФАКТОВ: Gemini не уверен в этих местах. Проверьте и исправьте текст:\n"
                 + "\n".join("> " + n for n in notes) + "\n")
        body = body.replace("\n# VIDEO", block + "\n# VIDEO", 1)
        open(path, "w", encoding="utf-8").write(body)
    print("Черновик готов:", os.path.relpath(path, ROOT), f"(сомнительных мест: {len(notes)})")
    with open(os.path.join(ROOT, ".draft_path"), "w") as f:
        f.write(os.path.relpath(path, ROOT))
    return 0
