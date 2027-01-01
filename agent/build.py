"""Builds the long video, the Shorts and the thumbnail from an approved script."""
import glob
import json
import math
import os
import random
import subprocess
import wave
from multiprocessing import Pool

import numpy as np
from PIL import Image, ImageDraw

import visuals as V
from voice import SR, Narrator

ROOT = V.ROOT
FPS = V.FPS
GAP = float(os.environ.get("SCENE_GAP", "0.45"))       # pause after each scene, seconds
CARD = 2.4                                             # chapter title card, seconds
CHANNEL = os.environ.get("CHANNEL_NAME", "What If")


# ------------------------------------------------------------------ timeline
ONE_PASS = os.environ.get("ONE_PASS", "1") == "1"   # read a chapter in one go: smoother, more human voice


def _norm(x):
    return "".join(c for c in x.lower() if c.isalnum())


def _align(texts, words):
    """Index of the first spoken word of each scene, or None if the voice's words can't be matched."""
    toks, owner = [], []
    for k, tx in enumerate(texts):
        for tok in tx.split():
            n = _norm(tok)
            if n:
                toks.append(n)
                owner.append(k)
    first = [None] * len(texts)
    j = matched = 0
    for wi, (w, _, _) in enumerate(words):
        n = _norm(w)
        if not n:
            continue
        for look in range(j, min(j + 4, len(toks))):
            if toks[look].startswith(n[:4]) or n.startswith(toks[look][:4]):
                if first[owner[look]] is None:
                    first[owner[look]] = wi
                j = look + 1
                matched += 1
                break
    if matched < 0.7 * len(toks) or any(f is None for f in first):
        return None
    if any(first[i] >= first[i + 1] for i in range(len(first) - 1)):
        return None
    return first


def _voice_run(scenes, narrator, gap):
    """Voices consecutive scenes. Returns [(pcm, words)] per scene, words relative to the scene start."""
    texts = [sc["text"] for sc in scenes]
    if ONE_PASS and len(scenes) > 1:
        pcm, words = narrator.say(" ".join(texts))
        first = _align(texts, words)
        if first:
            cuts = [0.0] + [max(0.0, words[f][1] - 0.06) for f in first[1:]] + [len(pcm) / SR]
            out = []
            for k in range(len(scenes)):
                a, b = cuts[k], cuts[k + 1]
                part = pcm[int(a * SR):int(b * SR)]
                end = first[k + 1] if k + 1 < len(first) else len(words)
                ws = [[w, s - a, e - a] for w, s, e in words[first[k]:end]]
                if k == len(scenes) - 1:
                    part = np.concatenate([part, np.zeros(int(gap * SR), np.float32)])
                out.append((part, ws))
            return out
        print("  не удалось разметить главу по словам, озвучиваю по сценам")
    out = []
    for tx in texts:
        pcm, words = narrator.say(tx)
        out.append((np.concatenate([pcm, np.zeros(int(gap * SR), np.float32)]), words))
    return out


def timeline(chapters, narrator, short=False):
    """-> list of segments {vis, dur, start, words[(w, s, e) absolute]}, voice pcm, chapter marks."""
    segs, pcm_parts, marks, t = [], [], [], 0.0
    gap = GAP * (0.6 if short else 1.0)

    def add(vis, pcm, words, chapter):
        nonlocal t
        dur = len(pcm) / SR
        segs.append({"vis": vis, "dur": dur, "start": t, "chapter": chapter,
                     "words": [(w, s + t, e + t) for w, s, e in words]})
        pcm_parts.append(pcm)
        t += dur

    for ci, ch in enumerate(chapters):
        if not short and ci > 0 and ch["title"]:
            marks.append((t, ch["title"]))
            add({"kind": "title", "main": ch["title"], "sub": f"Chapter {roman(ci)}"},
                np.zeros(int(CARD * SR), np.float32), [], ch["title"])
        elif ci == 0:
            marks.append((0.0, ch["title"] or "Intro"))
        run = []
        for sc in ch["scenes"] + [None]:
            if sc is not None and sc["text"]:
                run.append(sc)
                continue
            if run:
                for sc_, (pcm, words) in zip(run, _voice_run(run, narrator, gap)):
                    add(sc_["visual"], pcm, words, ch["title"])
                run = []
            if sc is not None:
                add(sc["visual"], np.zeros(int(2.5 * SR), np.float32), [], ch["title"])
    return segs, np.concatenate(pcm_parts) if pcm_parts else np.zeros(1, np.float32), marks


def roman(n):
    vals = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


# ------------------------------------------------------------------ frames -> segment files
def _render_segment(job):
    i, vis, dur, w, h, path = job
    n = max(1, int(round(dur * FPS)))
    frame = V.build(vis, w, h, n / FPS, seed=i)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", os.environ.get("X264_PRESET", "veryfast"),
           "-crf", "20", "-pix_fmt", "yuv420p", path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for k in range(n):
        p.stdin.write(frame(k / FPS).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError(f"ffmpeg не собрал сцену {i}")
    return path


def render_frames(segs, w, h, workdir, tag):
    os.makedirs(workdir, exist_ok=True)
    jobs = [(i, s["vis"], s["dur"], w, h, os.path.join(workdir, f"{tag}_{i:03d}.mp4")) for i, s in enumerate(segs)]
    with Pool(int(os.environ.get("WORKERS", os.cpu_count() or 2))) as pool:
        files = pool.map(_render_segment, jobs, chunksize=1)
    lst = os.path.join(workdir, f"{tag}_list.txt")
    with open(lst, "w") as f:
        for p in files:
            f.write(f"file '{os.path.abspath(p)}'\n")
    out = os.path.join(workdir, f"{tag}_video.mp4")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c", "copy", out], check=True)
    for p in files:
        os.remove(p)
    return out


# ------------------------------------------------------------------ audio
def write_wav(path, pcm, sr=SR):
    pcm = np.clip(pcm, -1, 1)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes((pcm * 32767).astype(np.int16).tobytes())


def ambient(seconds, seed=1, sr=SR):
    """Quiet drone bed: open fifths on D with a slow swell and rare soft notes of an old-world scale."""
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    t = np.arange(n) / sr
    out = np.zeros(n, np.float32)
    for f, a in ((73.42, 0.35), (110.0, 0.25), (146.83, 0.12), (220.0, 0.05)):
        lfo = 0.6 + 0.4 * np.sin(2 * np.pi * (0.03 + rng.uniform(0, 0.02)) * t + rng.uniform(0, 6))
        out += (a * lfo * np.sin(2 * np.pi * f * t + 0.6 * np.sin(2 * np.pi * 0.11 * t))).astype(np.float32)
    scale = [293.66, 311.13, 369.99, 392.0, 440.0, 466.16, 523.25, 587.33]     # D Phrygian dominant
    pos = rng.uniform(2, 6)
    while pos < seconds - 4:
        f0 = rng.choice(scale) * rng.choice([0.5, 1.0])
        k = np.arange(int(3.5 * sr))
        env = np.exp(-k / sr * 1.6) * np.minimum(1, k / (0.02 * sr))
        note = (np.sin(2 * np.pi * f0 * k / sr) + 0.3 * np.sin(4 * np.pi * f0 * k / sr)) * env * 0.12
        s = int(pos * sr)
        out[s:s + len(note)] += note[: max(0, n - s)].astype(np.float32)
        pos += rng.uniform(3.5, 9)
    fade = int(min(4, seconds / 4) * sr)
    out[:fade] *= np.linspace(0, 1, fade)
    out[-fade:] *= np.linspace(1, 0, fade)
    return out / (np.abs(out).max() + 1e-6) * 0.9


def mix(voice, workdir, tag, seconds):
    vpath = os.path.join(workdir, f"{tag}_voice.wav")
    write_wav(vpath, voice / (np.abs(voice).max() + 1e-6) * 0.92 if np.abs(voice).max() > 0 else voice)
    tracks = sorted(glob.glob(os.path.join(ROOT, "assets", "music", "*.mp3")) +
                    glob.glob(os.path.join(ROOT, "assets", "music", "*.m4a")))
    mpath = os.path.join(workdir, f"{tag}_music.wav")
    if tracks:
        tr = random.Random(tag).choice(tracks)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-stream_loop", "-1", "-i", tr, "-t", f"{seconds:.2f}",
                        "-ac", "1", "-ar", str(SR), "-af", f"afade=t=out:st={max(0, seconds - 3):.2f}:d=3", mpath],
                       check=True)
    else:
        write_wav(mpath, ambient(seconds, seed=len(tag)))
    out = os.path.join(workdir, f"{tag}_audio.m4a")
    vol = os.environ.get("MUSIC_VOLUME", "0.10")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", vpath, "-i", mpath, "-filter_complex",
                    f"[1:a]volume={vol}[m];[0:a][m]amix=inputs=2:duration=first:normalize=0,"
                    "loudnorm=I=-15:TP=-1.5:LRA=11[a]", "-map", "[a]", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", out], check=True)
    return out


# ------------------------------------------------------------------ subtitles
def ass_time(t):
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def subtitles(segs, path, w, h):
    vertical = h > w
    size = 54 if vertical else 40
    margin = 330 if vertical else 46
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,EB Garamond,{size},&H00F4F1EA,&H000000FF,&H00182230,&H64000000,-1,0,0,0,100,100,0,0,1,3,1,2,60,60,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    per = 5 if vertical else 8
    for s in segs:
        ws = s["words"]
        i = 0
        while i < len(ws):
            chunk = ws[i:i + per]
            # end a line early at a sentence or clause end
            for j, (wd, _, _) in enumerate(chunk):
                if j >= 2 and wd[-1:] in ".?!;:," and j < len(chunk) - 1:
                    chunk = chunk[: j + 1]
                    break
            st = chunk[0][1]
            en = chunk[-1][2]
            nxt = ws[i + len(chunk)][1] if i + len(chunk) < len(ws) else en + 0.3
            en = max(en, min(nxt, en + 0.3))
            text = " ".join(c[0] for c in chunk).replace("{", "(").replace("}", ")")
            lines.append(f"Dialogue: 0,{ass_time(st)},{ass_time(en)},Default,,0,0,0,,{text}")
            i += len(chunk)
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(lines) + "\n")
    return path


def final(video, audio, ass, out, burn=True):
    fonts = os.path.join(ROOT, "assets", "fonts")
    vf = ["-vf", f"subtitles={ass}:fontsdir={fonts}"] if burn and ass else []
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", video, "-i", audio, *vf,
                    "-c:v", "libx264", "-preset", os.environ.get("X264_PRESET", "veryfast"), "-crf", "20",
                    "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", "-movflags", "+faststart", out], check=True)
    return out


# ------------------------------------------------------------------ thumbnail
def thumbnail(doc, path):
    w, h = 1280, 720
    maps = [s["visual"] for c in doc["video"] for s in c["scenes"] if s["visual"]["kind"] == "map"]
    first_map = maps[0] if maps else None
    if doc["meta"].get("thumb_map"):                       # e.g. thumb_map: Samarkand > Otrar > Beijing
        first_map = {"kind": "map", "main": str(doc["meta"]["thumb_map"])}
    if first_map:
        img = V.build(dict(first_map, title=""), w, h, 6.0, seed=3)(5.9)
    else:
        img = V.paper(w, h)
    img = Image.blend(img, Image.new("RGB", (w, h), V.PAPER), 0.25)
    d = ImageDraw.Draw(img)
    text = (doc["meta"].get("thumb_text") or doc["meta"]["title"]).upper()
    f, lines, size = V.fit_text(d, text, "title", w * 0.86, h * 0.36, 100, weight=900)
    y = h * 0.09 + size * 0.56                         # text on top, the route stays visible below
    for ln in lines:
        d.text((w / 2, y), ln, font=f, fill=V.RED, anchor="mm", stroke_width=8, stroke_fill=V.PAPER)
        y += size * 1.12
    V.frame_border(d, w, h, m=18, color=V.INK)
    img.save(path)
    return path


# ------------------------------------------------------------------ entry points
def build_long(doc, workdir, fake_voice=False, burn_subs=True):
    narrator = Narrator(fake=fake_voice, workdir=workdir)
    segs, voice, marks = timeline(doc["video"], narrator)
    seconds = len(voice) / SR
    print(f"Длинное видео: {len(segs)} сцен, {seconds / 60:.1f} мин")
    video = render_frames(segs, 1920, 1080, workdir, "long")
    audio = mix(voice, workdir, "long", seconds)
    ass = subtitles(segs, os.path.join(workdir, "long.ass"), 1920, 1080)
    out = final(video, audio, ass, os.path.join(workdir, "long.mp4"), burn_subs)
    import winter_fx
    if winter_fx.active():        # январь 2027: морозная рамка и холодные цвета, без снега (season.json)
        winter_fx.apply_in_place(out, snow=False, preset="veryfast")
    return out, marks, seconds


def build_shorts(doc, workdir, fake_voice=False, burn_subs=True):
    narrator = Narrator(fake=fake_voice, workdir=workdir)
    outs = []
    for k, sh in enumerate(doc["shorts"], 1):
        chapters = [{"title": sh["title"], "scenes": sh["scenes"] + [
            {"visual": {"kind": "end", "main": doc["meta"].get("short_end_title", "Full story on the channel"),
                        "sub": doc["meta"].get("short_end", "Watch the whole video")}, "text": ""}]}]
        segs, voice, _ = timeline(chapters, narrator, short=True)
        segs[-1]["dur"] = 2.2
        voice = voice[: int(sum(s["dur"] for s in segs) * SR)]
        seconds = len(voice) / SR
        print(f"Short {k} «{sh['title']}»: {seconds:.0f} с")
        if seconds > 175:
            print("  Short длиннее 3 минут, YouTube не примет его как Short. Сократите текст.")
        video = render_frames(segs, 1080, 1920, workdir, f"short{k}")
        audio = mix(voice, workdir, f"short{k}", seconds)
        ass = subtitles(segs, os.path.join(workdir, f"short{k}.ass"), 1080, 1920)
        path = final(video, audio, ass, os.path.join(workdir, f"short{k}.mp4"), burn_subs)
        import winter_fx
        if winter_fx.active():    # январь 2027: снег, морозная рамка, холодные цвета (season.json)
            winter_fx.apply_in_place(path)
        outs.append({"path": path, "title": sh["title"], "seconds": seconds})
    return outs
