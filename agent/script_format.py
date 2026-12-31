"""Reads and writes the script file (scripts/*.md) that the channel owner edits.

Format (see scripts/README.md for the human version):

    ---
    title: What If Timur Had Reached China?
    status: draft            # the owner changes this to: approved
    description: |
      Two or three lines for YouTube.
    tags: timur, tamerlane, history
    ---

    # VIDEO

    ## Hook
    [map: Samarkand > Otrar > Beijing | title: Winter, 1405]
    Narration paragraph, read aloud.

    [YOUR TAKE]
    > A note to the owner. Lines starting with ">" are never read aloud.

    # SHORTS

    ## Short: He marched on China with 200,000 men
    [number: 200,000 | label: soldiers]
    Narration...

    # SOURCES
    - History Today, "The Death of Tamerlane": https://...

A scene is one [visual] line plus the narration under it, up to the next [visual] line.
Each "## Heading" in VIDEO starts a chapter (a title card and a YouTube chapter).
"""
import re

import yaml

TAKE = "[YOUR TAKE]"
VISUAL_RE = re.compile(r"^\[(?P<kind>[a-z]+)\s*:\s*(?P<body>.*)\]\s*$", re.I)


class ScriptError(ValueError):
    pass


def split_front(text):
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if not m:
        raise ScriptError("В начале файла нет блока --- ... --- с title и status")
    meta = yaml.safe_load(m.group(1)) or {}
    return meta, m.group(2)


def parse_visual(line):
    m = VISUAL_RE.match(line.strip())
    if not m:
        return None
    kind = m.group("kind").lower()
    parts = [p.strip() for p in m.group("body").split("|")]
    vis = {"kind": kind, "main": parts[0]}
    for p in parts[1:]:
        if ":" in p:
            k, v = p.split(":", 1)
            vis[k.strip().lower()] = v.strip()
        elif p:
            vis.setdefault("extra", []).append(p)
    return vis


def _sections(body):
    """Top-level '# NAME' blocks -> {NAME: text}."""
    out, cur, buf = {}, None, []
    for line in body.splitlines():
        m = re.match(r"^#\s+(\S.*)$", line)
        if m and not line.startswith("##"):
            if cur:
                out[cur] = "\n".join(buf)
            cur, buf = m.group(1).strip().upper(), []
        else:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf)
    return out


def parse_scenes(block, allow_placeholders=False):
    """Returns a list of chapters: {"title", "scenes": [{"visual", "text"}]}."""
    chapters, ch, scene, para = [], None, None, []

    def flush_para():
        nonlocal para
        if para and scene is not None:
            t = " ".join(x.strip() for x in para).strip()
            if t:
                scene["text"] = (scene["text"] + " " + t).strip()
        para = []

    skipping_take = False
    for raw in block.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if s.startswith("## "):
            flush_para()
            ch = {"title": s[3:].strip(), "scenes": []}
            chapters.append(ch)
            scene, skipping_take = None, False
            continue
        if s.startswith(">") or s.startswith("<!--"):
            continue                                   # notes for the owner, never read aloud
        if s.upper().startswith(TAKE):
            if not allow_placeholders:
                raise ScriptError(f"Остался {TAKE} в главе «{ch['title'] if ch else '?'}»: "
                                  "напишите свой абзац вместо этой строки")
            flush_para()
            skipping_take = True
            continue
        vis = parse_visual(s)
        if vis:
            flush_para()
            skipping_take = False
            if ch is None:
                ch = {"title": "", "scenes": []}
                chapters.append(ch)
            scene = {"visual": vis, "text": ""}
            ch["scenes"].append(scene)
            continue
        if not s:
            flush_para()
            continue
        if skipping_take:
            continue
        if scene is None:
            if ch is None:
                ch = {"title": "", "scenes": []}
                chapters.append(ch)
            scene = {"visual": {"kind": "text", "main": ch["title"]}, "text": ""}
            ch["scenes"].append(scene)
        para.append(s)
    flush_para()
    for c in chapters:
        c["scenes"] = [x for x in c["scenes"] if x["text"] or x["visual"]["kind"] in ("title", "clip")]
    return [c for c in chapters if c["scenes"]]


def load(path, allow_placeholders=False):
    text = open(path, encoding="utf-8").read()
    meta, body = split_front(text)
    secs = _sections(body)
    if "VIDEO" not in secs and not (meta.get("shorts_only") and "SHORTS" in secs):
        raise ScriptError("Нет раздела '# VIDEO'")
    video = parse_scenes(secs.get("VIDEO", ""), allow_placeholders)
    shorts = parse_scenes(secs.get("SHORTS", ""), allow_placeholders)
    for s in shorts:
        s["title"] = re.sub(r"^short\s*:\s*", "", s["title"], flags=re.I).strip()
    sources = [l.strip("- ").strip() for l in secs.get("SOURCES", "").splitlines() if l.strip().startswith("-")]
    return {"meta": meta, "video": video, "shorts": shorts, "sources": sources, "path": path}


def set_status(path, status, extra=None):
    text = open(path, encoding="utf-8").read()
    text = re.sub(r"(?m)^status:\s*\S+", f"status: {status}", text, count=1)
    if extra:
        head, rest = text.split("\n---", 1)
        for k, v in extra.items():
            if re.search(rf"(?m)^{k}:", head):
                head = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", head)
            else:
                head += f"\n{k}: {v}"
        text = head + "\n---" + rest
    open(path, "w", encoding="utf-8").write(text)


def word_count(doc):
    return sum(len(s["text"].split()) for c in doc["video"] for s in c["scenes"])
