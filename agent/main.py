"""What If agent.

  python agent/main.py draft                    # Gemini writes the next script draft (status: draft)
  python agent/main.py render                   # builds every script with status: approved, uploads as PRIVATE
  python agent/main.py render --script scripts/001-timur.md --dry-run --allow-placeholders --fake-voice
"""
import argparse
import glob
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import script_format as SF  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state.json")
OUT = os.path.join(ROOT, "out")


def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE))
    return {"videos": {}}


def save_state(st):
    json.dump(st, open(STATE, "w"), indent=2, ensure_ascii=False)


def fmt_ts(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def description(doc, marks=None, long_url=None, credits=None):
    m = doc["meta"]
    parts = [str(m.get("description", "")).strip()]
    if long_url:
        parts = [f"Full story: {long_url}", ""] + parts
    if marks and len(marks) >= 3:
        parts += ["", "Chapters:"] + [f"{fmt_ts(t)} {title}" for t, title in marks]
    if doc["sources"]:
        parts += ["", "Sources:"] + [f"- {s}" for s in doc["sources"]]
    credits = credits if credits is not None else doc.get("credits", [])
    if credits:
        parts += ["", "Pictures:"] + [f"- {c}" for c in credits]
    about = m.get("about") or os.environ.get("CHANNEL_ABOUT", "")
    if about:
        parts += ["", about]
    return "\n".join(p for p in parts if p is not None).strip()


def tags(doc):
    t = doc["meta"].get("tags", "")
    return [x.strip() for x in (t.split(",") if isinstance(t, str) else t) if x.strip()]


def candidates(args):
    if args.script:
        return [args.script]
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, "scripts", "*.md"))):
        if os.path.basename(p).lower() == "readme.md":
            continue
        try:
            meta, _ = SF.split_front(open(p, encoding="utf-8").read())
        except SF.ScriptError:
            continue
        if str(meta.get("status", "")).lower() == "approved":
            out.append(p)
    return out


def render(args):
    import build as B
    import upload as U

    todo = candidates(args)
    if not todo:
        print("Нет сценариев со status: approved. Нечего собирать.")
        return 0
    st = load_state()
    if not args.dry_run and not U.ready():
        print("Нет секретов YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN: загрузить на канал нельзя.\n"
              "Видео будут только в архиве запуска (Artifacts).")
    for path in todo[: args.limit]:
        name = os.path.splitext(os.path.basename(path))[0]
        print(f"\n=== {name} ===")
        try:
            doc = SF.load(path, allow_placeholders=args.allow_placeholders)
        except SF.ScriptError as e:
            print("Сценарий не готов:", e)
            if not args.dry_run:
                SF.set_status(path, "needs_fix", {"problem": json.dumps(str(e), ensure_ascii=False)})
            continue
        print(f"Слов в тексте: {SF.word_count(doc)}")
        work = os.path.join(OUT, name)
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work, exist_ok=True)
        if not args.no_pictures:
            import pictures
            doc["credits"] = pictures.resolve_doc(doc, os.path.join(OUT, "_pictures"))
            print(f"Картинок найдено: {len(doc['credits'])}")
            asked = [sc for ch in doc["video"] for sc in ch["scenes"] if sc["visual"].get("img")]
            got = [sc for sc in asked if sc["visual"].get("img_path")]
            share = len(got) / len(asked) if asked else 1.0
            print(f"Сцен с картинкой: {len(got)} из {len(asked)}")
            if share < MIN_PICTURE_SHARE and not args.dry_run:
                # Do not spend YouTube's daily upload limit on a version the owner would not want.
                problem = (f"Картинки нашлись только для {len(got)} сцен из {len(asked)}. "
                           "Ролик не загружен. Поставьте в строки img: точные имена файлов File:... и снова status: approved.")
                print(problem)
                SF.set_status(path, "needs_fix", {"problem": json.dumps(problem, ensure_ascii=False)})
                continue
        shorts_only = bool(doc["meta"].get("shorts_only"))   # a standalone Short (manual run, e.g. a holiday)
        if shorts_only:
            long_path, marks, seconds, thumb = None, None, 0, None
        else:
            long_path, marks, seconds = B.build_long(doc, work, fake_voice=args.fake_voice)
        shorts = [] if args.no_shorts else B.build_shorts(doc, work, fake_voice=args.fake_voice)
        if not shorts_only:
            thumb = B.thumbnail(doc, os.path.join(work, "thumb.png"))
        rec = {"title": doc["meta"]["title"], "minutes": round(seconds / 60, 1),
               "shorts": [s["title"] for s in shorts]}
        with open(os.path.join(work, "description.txt"), "w", encoding="utf-8") as f:
            f.write(description(doc, marks))
        if shorts_only:
            # everything the workflow "Publish the checked Short" needs to upload this exact file
            for k, s in enumerate(shorts, 1):
                title = s["title"] if "#shorts" in s["title"].lower() else f"{s['title']} #shorts"
                with open(os.path.join(work, f"short{k}.json"), "w", encoding="utf-8") as f:
                    json.dump({"title": title, "description": description(doc, None), "tags": tags(doc),
                               "script": name, "seconds": round(s["seconds"], 1)}, f, ensure_ascii=False, indent=1)
        if args.dry_run or not U.ready():
            print("Готово, на YouTube ничего не загружено:", work)
            st["videos"].setdefault(name, {}).update(rec, last_test=True)
            continue
        url = None
        rec.setdefault("short_ids", [])
        try:
            if shorts_only:
                vid, url = None, None
                rec.update(short_ids=[])
            else:
                vid = U.upload(long_path, doc["meta"]["title"], description(doc, marks), tags(doc))
                U.set_thumbnail(vid, thumb)
                url = f"https://youtu.be/{vid}"
                rec.update(long_id=vid, short_ids=[])
                print("Длинное видео загружено ПРИВАТНЫМ:", url)
            for s in shorts:
                title = s["title"] if "#shorts" in s["title"].lower() else f"{s['title']} #shorts"
                sid = U.upload(s["path"], title, description(doc, None, long_url=url), tags(doc))
                rec["short_ids"].append(sid)
                print("Short загружен ПРИВАТНЫМ:", f"https://youtube.com/shorts/{sid}")
        except Exception as e:
            if "uploadLimitExceeded" not in str(e):
                raise
            print("YouTube не принял загрузку: дневной лимит загрузок канала исчерпан. Попробуйте через сутки.")
            if not url and not rec.get("short_ids"):
                continue   # nothing went up: status stays approved, the next run uploads it
            st["videos"][name] = rec
            missing = len(shorts) - len(rec["short_ids"])
            extra = {"problem": json.dumps(
                f"Не загрузились {missing} Shorts из-за дневного лимита YouTube", ensure_ascii=False)}
            if url:
                extra["video"] = url
            SF.set_status(path, "uploaded", extra)
            continue
        st["videos"][name] = rec
        SF.set_status(path, "uploaded", {"video": url} if url else None)
    save_state(st)
    return 0


MIN_PICTURE_SHARE = float(os.environ.get("MIN_PICTURE_SHARE", "0.8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["draft", "render"])
    ap.add_argument("--script")
    ap.add_argument("--dry-run", action="store_true", help="build only, upload nothing")
    ap.add_argument("--allow-placeholders", action="store_true", help="test: skip [YOUR TAKE] blocks")
    ap.add_argument("--fake-voice", action="store_true", help="test: silent voice, no model")
    ap.add_argument("--no-shorts", action="store_true")
    ap.add_argument("--no-pictures", action="store_true", help="test: no Wikimedia pictures")
    ap.add_argument("--limit", type=int, default=1, help="how many approved scripts per run")
    ap.add_argument("--topic", help="draft: write about this topic instead of the next one in topics.txt")
    args = ap.parse_args()
    if args.cmd == "draft":
        import draft
        return draft.run(args.topic)
    return render(args)


if __name__ == "__main__":
    sys.exit(main())
