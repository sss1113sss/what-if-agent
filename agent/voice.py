"""Narrator voice: Microsoft neural voice via edge-tts (Brian, picked by the owner), Kokoro as a spare.

One voice per video: if Kokoro fails anywhere, the whole video is voiced again with the spare,
or the run stops when REQUIRE_KOKORO=1, so a video never mixes two narrators."""
import asyncio
import os
import subprocess

import numpy as np

SR = 24000
ENGINE = os.environ.get("TTS_ENGINE", "edge")
KOKORO_VOICE = os.environ.get("KOKORO_VOICE", "bm_george")      # calm British male, a storyteller
KOKORO_SPEED = float(os.environ.get("KOKORO_SPEED", "0.98"))
EDGE_VOICE = os.environ.get("TTS_VOICE", "en-US-BrianMultilingualNeural")
EDGE_RATE = os.environ.get("EDGE_RATE", "+0%")

_kpipe = None


def _kokoro(text):
    global _kpipe
    from kokoro import KPipeline
    if _kpipe is None:
        lang = "b" if KOKORO_VOICE.startswith("b") else "a"
        _kpipe = KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
    chunks, words, off = [], [], 0.0
    for r in _kpipe(text, voice=KOKORO_VOICE, speed=KOKORO_SPEED):
        a = r.audio.numpy() if hasattr(r.audio, "numpy") else np.asarray(r.audio)
        for tk in (r.tokens or []):
            txt = (tk.text or "").strip()
            if not txt:
                continue
            if not any(ch.isalnum() for ch in txt) and words:
                words[-1][0] += txt
                continue
            if tk.start_ts is None:
                continue
            words.append([txt, off + tk.start_ts, off + (tk.end_ts or tk.start_ts + 0.2)])
        chunks.append(a.astype(np.float32))
        off += len(a) / SR
    return (np.concatenate(chunks) if chunks else np.zeros(1, np.float32)), words


async def _edge_async(text, path):
    import edge_tts
    words = []
    com = edge_tts.Communicate(text, EDGE_VOICE, rate=EDGE_RATE, boundary="WordBoundary")
    with open(path, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                st = ch["offset"] / 1e7
                words.append([ch["text"], st, st + ch["duration"] / 1e7])
    return words


def _edge(text, tmp):
    last = None
    for _ in range(4):
        try:
            words = asyncio.run(_edge_async(text, tmp))
            pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", tmp, "-f", "f32le", "-ac", "1",
                                  "-ar", str(SR), "-"], capture_output=True, check=True).stdout
            return np.frombuffer(pcm, np.float32).copy(), _punct(text, words)
        except Exception as e:
            last = e
    raise RuntimeError(f"edge-tts не сработал: {last!r}")


def _punct(text, words):
    """edge-tts word timings come without punctuation; take each word's spelling from the script."""
    toks, out, j = text.split(), [], 0
    norm = lambda x: "".join(c for c in x if c.isalnum()).lower()
    for w in words:
        txt, core = w[0], norm(w[0])
        for k in range(j, min(j + 5, len(toks))):
            n = norm(toks[k])
            if core and n and (n.startswith(core[:4]) or core.startswith(n[:4])):
                txt, j = toks[k], k + 1
                break
        out.append([txt, w[1], w[2]])
    return out


def _fake(text):
    """Silent stand-in for tests without the voice model: about 2.5 words a second."""
    words, t = [], 0.1
    for w in text.split():
        d = 0.17 + 0.045 * len(w)
        words.append([w, t, t + d])
        t += d + 0.05
    return np.zeros(int((t + 0.1) * SR), np.float32), words


def trim(pcm, words, keep=0.05, thr=0.01):
    """Cuts the silence the TTS leaves around a passage; word timings move with the cut."""
    win = int(0.01 * SR)
    n = len(pcm) // win
    if n < 3:
        return pcm, words
    env = np.abs(pcm[: n * win]).reshape(n, win).max(axis=1)
    loud = np.nonzero(env > thr)[0]
    if not len(loud):
        return pcm, words
    a = max(0, loud[0] * win - int(keep * SR))
    b = min(len(pcm), (loud[-1] + 1) * win + int(keep * SR))
    sh = a / SR
    return pcm[a:b], [[w, max(0.0, s - sh), max(0.0, e - sh)] for w, s, e in words]


class Narrator:
    def __init__(self, fake=False, workdir="out"):
        self.fake, self.workdir = fake, workdir
        self.engine = "fake" if fake else ENGINE

    def say(self, text):
        if self.engine == "fake":
            return _fake(text)
        if self.engine == "kokoro":
            pcm, words = _kokoro(text)
        else:
            pcm, words = _edge(text, os.path.join(self.workdir, "_edge.mp3"))
        return trim(pcm, words)
