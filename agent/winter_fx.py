"""Winter season: topics about winter and a winter look, only until the date in season.json.

season.json next to the repository root, for example:
    {"season": "winter", "from": "2027-01-01", "until": "2027-01-31"}
Dates are in Samarkand time (UTC+5). From the day after "until" the agent is back to normal
by itself. The variable SEASON=off turns it off at once, SEASON=winter turns it on for a test.

apply(video_in, video_out) gives a finished video the winter look: falling snow, a soft frosty
edge and slightly colder colours. The sound is copied unchanged.
"""
import json
import math
import os
import random
import subprocess
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=5))


def _config():
    for root in (ROOT, os.path.dirname(ROOT), os.getcwd()):
        p = os.path.join(root, "season.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
    return {}


def active(now=None):
    """True while the winter season is on."""
    flag = os.environ.get("SEASON", "").strip().lower()
    if flag in ("off", "0", "none", "no"):
        return False
    if flag == "winter":
        return True
    cfg = _config()
    if cfg.get("season") != "winter" or not cfg.get("enabled", True):
        return False
    today = (now or datetime.now(TZ)).astimezone(TZ).date().isoformat()
    return cfg.get("from", "0000") <= today <= cfg.get("until", "0000")


# ------------------------------------------------------------------ the winter look

def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-show_entries", "format=duration",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    st = d["streams"][0]
    num, den = st["r_frame_rate"].split("/")
    return int(st["width"]), int(st["height"]), float(num) / float(den or 1), float(d["format"]["duration"])


def _frost(w, h, path):
    """A soft icy border: transparent in the middle, white-blue towards the edges and corners."""
    import numpy as np
    from PIL import Image, ImageFilter
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = np.minimum(x, w - 1 - x) / (w * 0.5)
    dy = np.minimum(y, h - 1 - y) / (h * 0.5)
    edge = np.minimum(dx * 1.6, dy * 2.2)              # 0 at the border, ~1 inside
    a = np.clip(1.0 - edge / 0.32, 0, 1) ** 1.8          # only a thin band near the edges
    rng = np.random.default_rng(7)
    noise = rng.random((h // 4, w // 4)).astype(np.float32)
    noise = np.array(Image.fromarray((noise * 255).astype("uint8")).resize((w, h)).filter(
        ImageFilter.GaussianBlur(3)), dtype=np.float32) / 255
    a = np.clip(a * (0.6 + 0.6 * noise), 0, 1) * 0.55
    img = np.zeros((h, w, 4), dtype=np.uint8)
    img[..., 0], img[..., 1], img[..., 2] = 232, 244, 255
    img[..., 3] = (a * 255).astype(np.uint8)
    Image.fromarray(img, "RGBA").save(path)


class _Snow:
    """Snowflakes at half size; ffmpeg scales them up (soft flakes, 4x less work)."""

    def __init__(self, w, h, density=1.0, seed=11):
        self.w, self.h = w, h
        rnd = random.Random(seed)
        n = int(95 * density * (w * h) / (540 * 960))
        self.flakes = []
        for _ in range(n):
            depth = rnd.random()                               # 0 = far, 1 = near
            self.flakes.append(dict(
                x=rnd.uniform(0, w), y=rnd.uniform(-h, h),
                r=1.0 + 3.0 * depth ** 1.5,
                v=(22 + 55 * depth) * h / 960,                 # pixels per second (half size)
                a=int(120 + 120 * depth),
                amp=rnd.uniform(4, 16) * w / 540, f=rnd.uniform(0.15, 0.45), ph=rnd.uniform(0, 6.3)))

    def frame(self, t):
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        span = self.h + 20
        for fl in self.flakes:
            y = (fl["y"] + fl["v"] * t) % span - 10
            x = (fl["x"] + fl["amp"] * math.sin(fl["f"] * 6.283 * t + fl["ph"]) + 6 * t) % (self.w + 20) - 10
            r = fl["r"]
            d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, fl["a"]))
        return img.tobytes()


def winterize(img, ground=0.55):
    """A drawn summer background (PIL image) made wintry: green grass turns to snow, green
    leaves get a frosty white. Other colours stay as they are."""
    import numpy as np
    from PIL import Image
    a = np.asarray(img.convert("RGB")).astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    green = (g > r + 12) & (g > b + 6)
    h = a.shape[0]
    rows = np.arange(h, dtype=np.float32)[:, None] / h
    k = np.where(rows > ground, 0.82, 0.42) * green           # ground: snow, trees: frost
    snow = np.array([236, 243, 252], dtype=np.float32)
    shade = (a.mean(axis=2, keepdims=True) / 255.0) * 0.12 + 0.9  # keep a little of the drawing's shading
    out = a * (1 - k[..., None]) + (snow * shade) * k[..., None]
    return Image.fromarray(out.clip(0, 255).astype("uint8"), "RGB")


GRADE = ("colorbalance=rs=-0.05:gs=-0.01:bs=0.07:rm=-0.04:bm=0.05:rh=-0.02:bh=0.04,"
         "eq=saturation=0.9:brightness=0.01")


def apply(src, dst, snow=True, frost=True, grade=True, density=1.3, crf="20", preset="medium"):
    """Give a finished video the winter look. Returns dst, or src if anything went wrong."""
    try:
        w, h, fps, dur = _probe(src)
        sw, sh = w // 2 // 2 * 2, h // 2 // 2 * 2
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src]
        parts, last, k = [], "0:v", 1
        if grade:
            parts.append(f"[0:v]{GRADE}[g]")
            last = "g"
        if frost:
            fpath = dst + ".frost.png"
            _frost(w, h, fpath)
            cmd += ["-loop", "1", "-i", fpath]
            parts.append(f"[{last}][{k}:v]overlay=0:0:shortest=1[f]")
            last, k = "f", k + 1
        if snow:
            cmd += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{sw}x{sh}", "-r", f"{fps:g}", "-i", "pipe:0"]
            parts.append(f"[{k}:v]scale={w}:{h}:flags=bicubic[s];[{last}][s]overlay=0:0:eof_action=pass[o]")
            last = "o"
        cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-map", "0:a?", "-c:a", "copy",
                "-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p",
                "-r", f"{fps:g}", "-movflags", "+faststart", dst]
        if snow:
            flakes = _Snow(sw, sh, density)
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            for i in range(int(math.ceil(dur * fps)) + 1):
                p.stdin.write(flakes.frame(i / fps))
            p.stdin.close()
            if p.wait() != 0:
                raise RuntimeError("ffmpeg failed")
        else:
            subprocess.run(cmd, check=True)
        print(f"❄  Winter look added: {dst}")
        return dst
    except Exception as e:                                     # never lose the video over the look
        print(f"⚠  Winter look skipped: {e}")
        return src
    finally:
        try:
            os.remove(dst + ".frost.png")
        except OSError:
            pass


def apply_in_place(path, **kw):
    """Same as apply, but the winter video takes the place of the original file."""
    tmp = path[:-4] + "_winter.mp4"
    if apply(path, tmp, **kw) == tmp:
        os.replace(path, path[:-4] + "_plain.mp4")
        os.replace(tmp, path)
    return path


if __name__ == "__main__":
    import sys
    apply(sys.argv[1], sys.argv[2])
