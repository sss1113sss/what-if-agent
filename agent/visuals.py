"""Draws every scene with code: old-map parchment style, the same look in every video.

Each scene kind returns a function frame(t) -> PIL.Image (RGB, W x H).
Kinds: title, map, number, date, quote, text, person, compare, image, clip, end.
"""
import glob
import json
import math
import os
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from places import lookup, split_marks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.path.join(ROOT, "assets", "fonts")
GEO = os.path.join(ROOT, "assets", "geo")
CLIPS = os.path.join(ROOT, "clips")

PAPER = (233, 220, 192)
PAPER_DARK = (205, 188, 152)
SEA = (183, 189, 172)
INK = (46, 34, 24)
INK_SOFT = (96, 78, 58)
RED = (146, 34, 28)
GOLD = (170, 124, 46)
FPS = int(os.environ.get("FPS", "25"))
ZOOM = 1.10          # base layers are drawn this much bigger, then slowly zoomed (Ken Burns)


# ------------------------------------------------------------------ fonts and text
_font_cache = {}


def font(name, size, weight=None):
    key = (name, size, weight)
    if key not in _font_cache:
        files = {"title": "Cinzel[wght].ttf", "body": "EBGaramond[wght].ttf", "italic": "EBGaramond-Italic[wght].ttf"}
        f = ImageFont.truetype(os.path.join(FONTS, files[name]), size)
        try:
            f.set_variation_by_axes([weight or (700 if name == "title" else 500)])
        except Exception:
            pass
        _font_cache[key] = f
    return _font_cache[key]


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=fnt) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_text(draw, text, name, max_w, max_h, start, min_size=28, spacing=1.18, weight=None):
    size = start
    while size > min_size:
        f = font(name, size, weight)
        lines = wrap(draw, text, f, max_w)
        h = len(lines) * size * spacing
        if h <= max_h:
            return f, lines, size
        size = int(size * 0.92)
    f = font(name, min_size, weight)
    return f, wrap(draw, text, f, max_w), min_size


def draw_lines(draw, lines, fnt, size, cx, top, fill, spacing=1.18, anchor="mm"):
    y = top + size * spacing / 2
    for ln in lines:
        draw.text((cx, y), ln, font=fnt, fill=fill, anchor=anchor)
        y += size * spacing
    return y


# ------------------------------------------------------------------ paper
_paper_cache = {}


def paper(w, h, seed=7, dark=False):
    key = (w, h, seed, dark)
    if key in _paper_cache:
        return _paper_cache[key].copy()
    rng = np.random.default_rng(seed)
    base = np.array(PAPER_DARK if dark else PAPER, np.float32)
    small = rng.normal(0, 1, (h // 16 + 2, w // 16 + 2)).astype(np.float32)
    blot = np.array(Image.fromarray(((small - small.min()) / (np.ptp(small) + 1e-6) * 255).astype(np.uint8))
                    .resize((w, h), Image.BICUBIC), np.float32) / 255 - 0.5
    grain = rng.normal(0, 1, (h, w)).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    vign = np.clip((r - 0.55) / 0.75, 0, 1) ** 1.6
    img = base[None, None, :] + blot[..., None] * 22 + grain[..., None] * 4
    img = img * (1 - 0.55 * vign[..., None])
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    _paper_cache[key] = out
    return out.copy()


def ornament_rule(draw, cx, y, half, color=GOLD, width=3):
    draw.line([(cx - half, y), (cx - 18, y)], fill=color, width=width)
    draw.line([(cx + 18, y), (cx + half, y)], fill=color, width=width)
    draw.polygon([(cx, y - 9), (cx + 9, y), (cx, y + 9), (cx - 9, y)], fill=color)


def frame_border(draw, w, h, m=None, color=INK_SOFT):
    m = m or int(min(w, h) * 0.035)
    draw.rectangle([m, m, w - m, h - m], outline=color, width=2)
    draw.rectangle([m + 8, m + 8, w - m - 8, h - m - 8], outline=color, width=1)


# ------------------------------------------------------------------ motion helpers
def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


class KenBurns:
    """Slow zoom over an oversized still. dir alternates so cuts feel alive."""

    def __init__(self, big, w, h, dur, seed=0):
        self.big, self.w, self.h, self.dur = big, w, h, max(dur, 0.1)
        rng = np.random.default_rng(seed)
        self.zin = bool(seed % 2 == 0)
        self.dx, self.dy = rng.uniform(-0.25, 0.25), rng.uniform(-0.2, 0.2)

    def crop(self, img, t):
        bw, bh = img.size
        p = ease(t / self.dur)
        s = (1 / ZOOM) + (1 - 1 / ZOOM) * (1 - p if self.zin else p) * 0.9   # fraction of big image shown
        cw, ch = bw * s, bh * s
        cx = bw / 2 + self.dx * (bw - cw) * (p - 0.5)
        cy = bh / 2 + self.dy * (bh - ch) * (p - 0.5)
        box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
        return img.resize((self.w, self.h), Image.BILINEAR, box=box)

    def __call__(self, t, img=None):
        return self.crop(img or self.big, t)


def fade(a, b, x):
    if x <= 0:
        return a
    if x >= 1:
        return b
    return Image.blend(a, b, x)


# ------------------------------------------------------------------ map
_geo = {}


def _load_geo(name):
    if name not in _geo:
        with open(os.path.join(GEO, f"ne_50m_{name}.geojson")) as f:
            gj = json.load(f)
        polys = []
        for feat in gj["features"]:
            g = feat["geometry"]
            if not g:
                continue
            if g["type"] in ("Polygon",):
                polys.append(g["coordinates"])
            elif g["type"] == "MultiPolygon":
                polys.extend(g["coordinates"])
            elif g["type"] == "LineString":
                polys.append([g["coordinates"]])
            elif g["type"] == "MultiLineString":
                polys.extend([[c] for c in g["coordinates"]])
        _geo[name] = polys
    return _geo[name]


def map_layer(w, h, pts, pad=0.22, min_span=14.0, side_pad=0.0):
    """Draws land, lakes, rivers for a box around pts. Returns (image, project)."""
    lats = [p[1] for p in pts]
    lons = [p[2] for p in pts]
    lat0 = (max(lats) + min(lats)) / 2
    k = math.cos(math.radians(lat0))
    x0, x1 = min(lons) * k, max(lons) * k
    y0, y1 = min(lats), max(lats)
    spanx = max(x1 - x0, min_span * k)
    spany = max(y1 - y0, min_span * 0.6)
    # match the frame's aspect
    if spanx / spany < w / h:
        spanx = spany * w / h
    else:
        spany = spanx * h / w
    spanx *= 1 + pad * 2 + side_pad * 2
    spany *= 1 + pad * 2 + side_pad * 2
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    scale = w / spanx

    def project(lat, lon):
        return ((lon * k - cx) * scale + w / 2, (cy - lat) * scale + h / 2)

    img = Image.new("RGB", (w, h), SEA)
    sea = paper(w, h, seed=3, dark=True)
    img = Image.blend(img, sea, 0.45)
    land = Image.new("L", (w, h), 0)
    ld = ImageDraw.Draw(land)
    edge = Image.new("L", (w, h), 0)
    ed = ImageDraw.Draw(edge)
    lon_min, lon_max = cx / k - spanx / k, cx / k + spanx / k
    lat_min, lat_max = cy - spany, cy + spany

    def visible(ring):
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return not (max(xs) < lon_min or min(xs) > lon_max or max(ys) < lat_min or min(ys) > lat_max)

    for poly in _load_geo("land"):
        ring = poly[0]
        if len(ring) < 3 or not visible(ring):
            continue
        xy = [project(p[1], p[0]) for p in ring]
        ld.polygon(xy, fill=255)
        ed.line(xy + [xy[0]], fill=255, width=3)
    for poly in _load_geo("lakes"):
        ring = poly[0]
        if len(ring) < 3 or not visible(ring):
            continue
        xy = [project(p[1], p[0]) for p in ring]
        ld.polygon(xy, fill=0)
        ed.line(xy + [xy[0]], fill=255, width=2)
    landimg = paper(w, h, seed=11)
    img.paste(landimg, (0, 0), land.filter(ImageFilter.GaussianBlur(0.8)))
    shade = Image.new("RGB", (w, h), INK_SOFT)
    img.paste(shade, (0, 0), edge.point(lambda v: int(v * 0.85)))
    d = ImageDraw.Draw(img)
    for line in _load_geo("rivers_lake_centerlines"):
        ring = line[0]
        if len(ring) < 2 or not visible(ring):
            continue
        d.line([project(p[1], p[0]) for p in ring], fill=(120, 132, 128), width=2)
    # graticule
    step = 10
    for lon in range(int(lon_min // step * step), int(lon_max) + step, step):
        d.line([project(lat_min, lon), project(lat_max, lon)], fill=(160, 146, 116), width=1)
    for lat in range(int(lat_min // step * step), int(lat_max) + step, step):
        d.line([project(lat, lon_min), project(lat, lon_max)], fill=(160, 146, 116), width=1)
    return img, project, scale


def _dashed(draw, pts, color, width, dash=26, gap=14, upto=None):
    """Draws a dashed polyline up to `upto` pixels of length. Returns the end point."""
    total = 0.0
    end = pts[0]
    on, left = True, dash
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        pos = 0.0
        while pos < seg:
            step = min(left, seg - pos)
            if upto is not None and total + step > upto:
                step = upto - total
                if step <= 0:
                    return end
            a = pos / seg
            b = (pos + step) / seg
            p0 = (x0 + (x1 - x0) * a, y0 + (y1 - y0) * a)
            p1 = (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)
            if on:
                draw.line([p0, p1], fill=color, width=width)
            end = p1
            pos += step
            total += step
            left -= step
            if left <= 1e-6:
                on = not on
                left = dash if on else gap
            if upto is not None and total >= upto:
                return end
    return end


def _curve(p0, p1, n=24, bend=0.12):
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    cx, cy = mx - dy * bend, my + dx * bend
    out = []
    for i in range(n + 1):
        t = i / n
        out.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * cx + t * t * p1[0],
                    (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * cy + t * t * p1[1]))
    return out


def scene_map(vis, w, h, dur, seed):
    route = [lookup(x) for x in vis["main"].split(">") if x.strip()]
    marks = [lookup(x) for x in split_marks(vis.get("mark", ""))]
    pts = route + marks
    bw, bh = int(w * ZOOM), int(h * ZOOM)
    base, project, scale = map_layer(bw, bh, pts, pad=0.22, side_pad=0.12 if h > w else 0.0)
    d = ImageDraw.Draw(base)
    frame_border(d, bw, bh)
    path = []
    for a, b in zip(route, route[1:]):
        path += _curve(project(a[1], a[2]), project(b[1], b[2]))
    length = sum(math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(path, path[1:])) if path else 0
    lab = font("title", int(min(bw, bh) * 0.036))
    title = vis.get("title")

    # label placement: try four sides, keep labels inside the visible part and apart from each other
    placed, label_pos = [], {}
    vis_x0, vis_x1 = bw * (1 - 1 / ZOOM) / 2 + bw * 0.03, bw - bw * (1 - 1 / ZOOM) / 2 - bw * 0.03
    for name, lat, lon in pts:
        x, y = project(lat, lon)
        tw = ImageDraw.Draw(base).textlength(name, font=lab)
        th = lab.size
        r = bh * 0.012
        options = [(x + r * 1.6, y - r * 0.8, "ls"), (x + r * 1.6, y + r * 0.8 + th, "ls"),
                   (x - r * 1.6, y - r * 0.8, "rs"), (x - r * 1.6, y + r * 0.8 + th, "rs")]
        best = None
        for ox, oy, anc in options:
            bx0 = ox if anc == "ls" else ox - tw
            box = (bx0, oy - th, bx0 + tw, oy)
            inside = box[0] >= vis_x0 and box[2] <= vis_x1
            clash = any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in placed)
            score = (0 if inside else 2) + (0 if not clash else 1)
            if best is None or score < best[0]:
                best = (score, (ox, oy, anc), box)
        placed.append(best[2])
        label_pos[name] = best[1]

    def city(dr, name, lat, lon, color, big=False):
        x, y = project(lat, lon)
        r = bh * (0.011 if big else 0.008)
        dr.ellipse([x - r, y - r, x + r, y + r], fill=color, outline=INK, width=2)
        ox, oy, anc = label_pos.get(name, (x + r * 1.8, y - r * 1.2, "ls"))
        dr.text((ox, oy), name, font=lab, fill=INK, anchor=anc, stroke_width=3, stroke_fill=PAPER)

    still = base.copy()
    ds = ImageDraw.Draw(still)
    for m in marks:
        city(ds, *m, GOLD)
    if title:
        tf = font("title", int(bh * 0.05))
        tw = ds.textlength(title, font=tf)
        x0, y0 = bw * 0.07, bh * 0.07
        ds.rectangle([x0 - 24, y0 - 18, x0 + tw + 24, y0 + bh * 0.05 + 26], fill=PAPER, outline=INK, width=2)
        ds.text((x0, y0), title, font=tf, fill=RED, anchor="lt")
    kb = KenBurns(still, w, h, dur, seed)
    draw_time = max(1.5, min(dur * 0.65, 9.0))

    def frame(t):
        img = still.copy()
        dr = ImageDraw.Draw(img)
        if route:
            city(dr, *route[0], RED, big=True)
        if path:
            upto = length * ease(t / draw_time)
            end = _dashed(dr, path, RED, max(4, int(bh * 0.006)), upto=upto)
            acc = 0.0
            seg_ends = [0.0]
            for a, b in zip(route, route[1:]):
                p0, p1 = project(a[1], a[2]), project(b[1], b[2])
                c = _curve(p0, p1)
                acc += sum(math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(c, c[1:]))
                seg_ends.append(acc)
            for i, stop in enumerate(route[1:], 1):
                if upto >= seg_ends[i] - 1:
                    city(dr, *stop, RED, big=(i == len(route) - 1))
            if upto < length:
                r = bh * 0.013
                dr.ellipse([end[0] - r, end[1] - r, end[0] + r, end[1] + r], outline=RED, width=4)
        return kb(t, img)

    return frame


# ------------------------------------------------------------------ text cards
def _card_base(w, h, seed, dark=False):
    bw, bh = int(w * ZOOM), int(h * ZOOM)
    img = paper(bw, bh, seed=seed % 5 + 20, dark=dark)
    frame_border(ImageDraw.Draw(img), bw, bh)
    return img, bw, bh


def scene_title(vis, w, h, dur, seed, kicker=None):
    img, bw, bh = _card_base(w, h, seed)
    d = ImageDraw.Draw(img)
    portrait = h > w
    maxw = bw * (0.78 if portrait else 0.7)
    tf, lines, size = fit_text(d, vis["main"], "title", maxw, bh * 0.4, int(bh * (0.075 if portrait else 0.11)))
    total = len(lines) * size * 1.18
    top = bh / 2 - total / 2
    if kicker or vis.get("sub"):
        kf = font("italic", int(bh * (0.03 if portrait else 0.045)))
        d.text((bw / 2, top - bh * 0.06), kicker or vis.get("sub"), font=kf, fill=INK_SOFT, anchor="mm")
    y = draw_lines(d, lines, tf, size, bw / 2, top, INK)
    ornament_rule(d, bw / 2, y + bh * 0.04, bw * (0.25 if portrait else 0.18))
    return _fade_in(img, w, h, dur, seed, bg=_card_base(w, h, seed)[0])


def _fade_in(img, w, h, dur, seed, bg, t_in=0.7):
    kb = KenBurns(img, w, h, dur, seed)

    def frame(t):
        if t < t_in:
            return kb(t, Image.blend(bg, img, ease(t / t_in)))
        return kb(t)
    return frame


def scene_text(vis, w, h, dur, seed):
    img, bw, bh = _card_base(w, h, seed)
    bg = img.copy()
    d = ImageDraw.Draw(img)
    portrait = h > w
    tf, lines, size = fit_text(d, vis["main"], "body", bw * (0.76 if portrait else 0.68), bh * 0.55,
                               int(bh * (0.055 if portrait else 0.075)), weight=600)
    total = len(lines) * size * 1.18
    draw_lines(d, lines, tf, size, bw / 2, bh / 2 - total / 2, INK)
    if vis.get("sub"):
        sf = font("italic", int(size * 0.6))
        d.text((bw / 2, bh / 2 + total / 2 + size * 0.7), vis["sub"], font=sf, fill=RED, anchor="mm")
    return _fade_in(img, w, h, dur, seed, bg)


def scene_number(vis, w, h, dur, seed):
    base, bw, bh = _card_base(w, h, seed)
    raw = vis["main"]
    digits = "".join(ch for ch in raw if ch.isdigit())
    target = int(digits) if digits else None
    prefix = raw[: len(raw) - len(raw.lstrip("~≈<>+")) ] if raw else ""
    portrait = h > w
    nf = font("title", int(bh * (0.085 if portrait else 0.2)), 800)
    lf = font("body", int(bh * (0.042 if portrait else 0.058)), 600)
    label = vis.get("label", "")
    d0 = ImageDraw.Draw(base)
    llines = wrap(d0, label, lf, bw * 0.75)
    ornament_rule(d0, bw / 2, bh * 0.5 + bh * 0.02, bw * 0.16)
    lsz = lf.size
    draw_lines(d0, llines, lf, lsz, bw / 2, bh * 0.56, INK)
    kb = KenBurns(base, w, h, dur, seed)
    count_t = min(1.6, dur * 0.4)
    suffix = raw.rstrip()[len(raw.rstrip().rstrip("+%")):] if raw else ""

    def frame(t):
        img = base.copy()
        d = ImageDraw.Draw(img)
        if target is not None and target >= 10:
            v = int(target * ease(t / count_t))
            txt = prefix + f"{v:,}" + suffix
        else:
            txt = raw
        d.text((bw / 2, bh * 0.4), txt, font=nf, fill=RED, anchor="mm")
        return kb(t, img)
    return frame


def scene_date(vis, w, h, dur, seed):
    img, bw, bh = _card_base(w, h, seed)
    bg = img.copy()
    d = ImageDraw.Draw(img)
    portrait = h > w
    df_, lines, size = fit_text(d, vis["main"], "title", bw * 0.8, bh * 0.3, int(bh * (0.08 if portrait else 0.12)))
    total = len(lines) * size * 1.18
    y = draw_lines(d, lines, df_, size, bw / 2, bh * 0.45 - total / 2, RED)
    ornament_rule(d, bw / 2, y + bh * 0.03, bw * 0.15)
    if vis.get("place"):
        pf = font("italic", int(bh * (0.04 if portrait else 0.055)))
        d.text((bw / 2, y + bh * 0.1), vis["place"], font=pf, fill=INK, anchor="mm")
    return _fade_in(img, w, h, dur, seed, bg)


def scene_quote(vis, w, h, dur, seed):
    base, bw, bh = _card_base(w, h, seed)
    portrait = h > w
    d0 = ImageDraw.Draw(base)
    q = vis["main"].strip().strip('"“”')
    qf, lines, size = fit_text(d0, "“" + q + "”", "italic", bw * (0.78 if portrait else 0.7), bh * 0.5,
                               int(bh * (0.055 if portrait else 0.075)), weight=500)
    total = len(lines) * size * 1.25
    top = bh / 2 - total / 2 - bh * 0.03
    who = vis.get("who", "")
    wf = font("title", int(size * 0.55))
    # cumulative reveal: one more line per step
    steps = []
    for k in range(len(lines) + 1):
        img = base.copy()
        d = ImageDraw.Draw(img)
        y = top + size * 1.25 / 2
        for i, ln in enumerate(lines[:k]):
            d.text((bw / 2, y), ln, font=qf, fill=INK, anchor="mm")
            y += size * 1.25
        if k == len(lines) and who:
            d.text((bw / 2, top + total + bh * 0.06), "— " + who, font=wf, fill=RED, anchor="mm")
        steps.append(img)
    kb = KenBurns(base, w, h, dur, seed)
    reveal = max(1.0, min(dur * 0.55, 1.1 * len(lines)))

    def frame(t):
        x = ease(t / reveal) * len(lines)
        k = int(x)
        if k >= len(lines):
            return kb(t, steps[-1])
        return kb(t, Image.blend(steps[k], steps[k + 1], x - k))
    return frame


def scene_person(vis, w, h, dur, seed):
    img, bw, bh = _card_base(w, h, seed)
    bg = img.copy()
    d = ImageDraw.Draw(img)
    portrait = h > w
    cx, cy = bw / 2, bh * (0.36 if portrait else 0.38)
    r = bh * (0.12 if portrait else 0.17)
    pic = _find_asset(vis.get("image"))
    if pic:
        p = Image.open(pic).convert("RGB")
        s = min(p.size)
        p = p.crop(((p.width - s) // 2, (p.height - s) // 2, (p.width + s) // 2, (p.height + s) // 2))
        p = p.resize((int(r * 2), int(r * 2)), Image.LANCZOS)
        mask = Image.new("L", p.size, 0)
        ImageDraw.Draw(mask).ellipse([0, 0, p.width - 1, p.height - 1], fill=255)
        img.paste(p, (int(cx - r), int(cy - r)), mask)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=PAPER_DARK)
        words = [x for x in vis["main"].split() if x.lower() not in ("the", "a", "an", "of", "king", "emperor", "sultan")]
        ini = (words[0][0] if words else vis["main"][:1]).upper()
        d.text((cx, cy), ini, font=font("title", int(r * 0.9), 800), fill=INK_SOFT, anchor="mm")
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=GOLD, width=6)
    d.ellipse([cx - r - 12, cy - r - 12, cx + r + 12, cy + r + 12], outline=INK_SOFT, width=2)
    nf, lines, size = fit_text(d, vis["main"], "title", bw * 0.8, bh * 0.15, int(bh * (0.06 if portrait else 0.08)))
    y = draw_lines(d, lines, nf, size, cx, cy + r + bh * 0.04, INK)
    if vis.get("role"):
        rf = font("italic", int(size * 0.62))
        for ln in wrap(d, vis["role"], rf, bw * 0.75):
            d.text((cx, y + rf.size * 0.7), ln, font=rf, fill=RED, anchor="mm")
            y += rf.size * 1.2
    return _fade_in(img, w, h, dur, seed, bg)


def scene_compare(vis, w, h, dur, seed):
    img, bw, bh = _card_base(w, h, seed)
    bg = img.copy()
    d = ImageDraw.Draw(img)
    left = vis["main"]
    right = vis.get("vs") or (vis.get("extra") or [""])[0]
    portrait = h > w
    cols = [(bw * 0.28, left), (bw * 0.72, right)] if not portrait else [(bh * 0.3, left), (bh * 0.66, right)]
    for i, (pos, txt) in enumerate(cols):
        head, _, rest = txt.partition(":")
        hf = font("title", int(bh * (0.05 if portrait else 0.065)))
        bf = font("body", int(bh * (0.036 if portrait else 0.045)), 500)
        if portrait:
            x, y = bw / 2, pos - bh * 0.08
        else:
            x, y = pos, bh * 0.32
        colw = bw * (0.7 if portrait else 0.36)
        hf2, hlines, hsize = fit_text(d, head.strip(), "title", colw, bh * 0.2, hf.size)
        for k, ln in enumerate(hlines):
            d.text((x, y + k * hsize * 1.15), ln, font=hf2, fill=RED if i == 0 else INK, anchor="mm")
        y += (len(hlines) - 1) * hsize * 1.15
        for j, ln in enumerate(wrap(d, rest.strip(), bf, colw)):
            d.text((x, y + hsize * 1.1 + j * bf.size * 1.25), ln, font=bf, fill=INK, anchor="mm")
    if portrait:
        ornament_rule(d, bw / 2, bh * 0.48, bw * 0.2)
    else:
        d.line([(bw / 2, bh * 0.22), (bw / 2, bh * 0.78)], fill=GOLD, width=3)
        d.text((bw / 2, bh * 0.5), "VS", font=font("title", int(bh * 0.05)), fill=GOLD, anchor="mm",
               stroke_width=10, stroke_fill=PAPER)
    return _fade_in(img, w, h, dur, seed, bg)


def _find_asset(name):
    if not name:
        return None
    for p in (os.path.join(CLIPS, name), os.path.join(ROOT, name)):
        if os.path.exists(p):
            return p
    return None


def scene_image(vis, w, h, dur, seed):
    path = _find_asset(vis["main"])
    if not path:
        print(f"  картинка {vis['main']} не найдена в clips/, ставлю карточку с подписью")
        return scene_text({"main": vis.get("caption") or vis["main"]}, w, h, dur, seed)
    p = Image.open(path).convert("RGB")
    bw, bh = int(w * ZOOM), int(h * ZOOM)
    s = max(bw / p.width, bh / p.height)
    p = p.resize((int(p.width * s) + 1, int(p.height * s) + 1), Image.LANCZOS)
    p = p.crop(((p.width - bw) // 2, (p.height - bh) // 2, (p.width - bw) // 2 + bw, (p.height - bh) // 2 + bh))
    if vis.get("caption"):
        d = ImageDraw.Draw(p)
        cf = font("italic", int(bh * 0.04))
        d.text((bw / 2, bh * 0.86), vis["caption"], font=cf, fill=PAPER, anchor="mm", stroke_width=4, stroke_fill=INK)
    return KenBurns(p, w, h, dur, seed)


class ClipReader:
    """User video clip from clips/ (for example made in Google Flow): cover-fit, looped."""

    def __init__(self, path, w, h):
        self.path, self.w, self.h = path, w, h
        self.proc, self.n = None, 0

    def _open(self):
        vf = f"scale={self.w}:{self.h}:force_original_aspect_ratio=increase,crop={self.w}:{self.h},fps={FPS}"
        self.proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", self.path, "-vf", vf, "-an",
                                      "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)

    def next(self):
        size = self.w * self.h * 3
        for _ in range(2):
            if self.proc is None:
                self._open()
            buf = self.proc.stdout.read(size)
            if len(buf) == size:
                self.last = Image.frombytes("RGB", (self.w, self.h), buf)
                return self.last
            self.proc = None
        return getattr(self, "last", Image.new("RGB", (self.w, self.h), PAPER))


def scene_clip(vis, w, h, dur, seed):
    path = _find_asset(vis["main"])
    if not path:
        print(f"  клип {vis['main']} не найден в clips/, ставлю карточку с подписью")
        return scene_text({"main": vis.get("caption") or vis["main"]}, w, h, dur, seed)
    reader = ClipReader(path, w, h)
    return lambda t: reader.next()


def scene_end(vis, w, h, dur, seed):
    img, bw, bh = _card_base(w, h, seed, dark=True)
    bg = img.copy()
    d = ImageDraw.Draw(img)
    portrait = h > w
    tf, lines, size = fit_text(d, vis["main"], "title", bw * 0.8, bh * 0.3, int(bh * (0.06 if portrait else 0.08)))
    y = draw_lines(d, lines, tf, size, bw / 2, bh * 0.42 - len(lines) * size * 0.6, INK)
    ornament_rule(d, bw / 2, y + bh * 0.03, bw * 0.2)
    if vis.get("sub"):
        sf = font("italic", int(size * 0.6))
        d.text((bw / 2, y + bh * 0.09), vis["sub"], font=sf, fill=RED, anchor="mm")
    return _fade_in(img, w, h, dur, seed, bg, t_in=0.4)


# ------------------------------------------------------------------ real pictures (Wikimedia Commons, own files)
LIGHT = (240, 230, 206)


def _grade(img):
    """One look for every picture: warm, slightly faded, dark edges."""
    g = img.convert("L").convert("RGB")
    sep = Image.merge("RGB", [c.point(lambda v, k=k: min(255, int(v * k))) for c, k in
                              zip(g.split(), (1.07, 0.96, 0.80))])
    img = Image.blend(img, sep, 0.28)
    w, h = img.size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    v = 1 - 0.45 * np.clip((r - 0.6) / 0.8, 0, 1) ** 1.5
    return Image.fromarray(np.clip(np.asarray(img, np.float32) * v[..., None], 0, 255).astype(np.uint8))


def photo_base(path, bw, bh):
    p = Image.open(path).convert("RGB")
    portrait_frame = bh > bw
    if portrait_frame and p.width > p.height * 0.9:
        # vertical frame, wide picture: blurred fill behind, the whole picture in the upper middle
        s = max(bw / p.width, bh / p.height)
        bg = p.resize((int(p.width * s) + 1, int(p.height * s) + 1), Image.BILINEAR)
        bg = bg.crop(((bg.width - bw) // 2, (bg.height - bh) // 2, (bg.width - bw) // 2 + bw, (bg.height - bh) // 2 + bh))
        bg = bg.filter(ImageFilter.GaussianBlur(28))
        bg = Image.blend(bg, Image.new("RGB", bg.size, (20, 16, 12)), 0.35)
        s2 = bw * 1.25 / p.width
        fg = p.resize((int(p.width * s2), int(p.height * s2)), Image.LANCZOS)
        if fg.height > bh * 0.5:
            s3 = bh * 0.5 / fg.height
            fg = fg.resize((int(fg.width * s3), int(fg.height * s3)), Image.LANCZOS)
        bg.paste(fg, ((bw - fg.width) // 2, int(bh * 0.31 - fg.height / 2)))
        return _grade(bg)
    s = max(bw / p.width, bh / p.height)
    p = p.resize((int(p.width * s) + 1, int(p.height * s) + 1), Image.LANCZOS)
    top = (p.height - bh) // 3 if p.height > p.width else (p.height - bh) // 2      # portraits: keep the face
    p = p.crop(((p.width - bw) // 2, top, (p.width - bw) // 2 + bw, top + bh))
    return _grade(p)


def _shade(img, box, alpha=150, fade=True):
    """Darkens a band so light text reads on any picture."""
    x0, y0, x1, y1 = [int(v) for v in box]
    layer = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(layer)
    d.rectangle([x0, y0, x1, y1], fill=alpha)
    if fade:
        layer = layer.filter(ImageFilter.GaussianBlur(max(20, (y1 - y0) // 4)))
    img.paste(Image.new("RGB", img.size, (14, 11, 8)), (0, 0), layer)
    return img


def _ltext(d, xy, text, fnt, fill=LIGHT, anchor="lm", stroke=3):
    d.text(xy, text, font=fnt, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=(20, 15, 10))


def scene_photo(vis, w, h, dur, seed):
    bw, bh = int(w * ZOOM), int(h * ZOOM)
    portrait = h > w
    base = photo_base(vis["img_path"], bw, bh)
    bg = base.copy()
    img = base.copy()
    kind = vis["kind"]
    main = vis.get("main", "")
    # what the viewer sees of the oversized frame (Ken Burns crops ~5% at each edge)
    mx, my = bw * 0.08, bh * 0.08
    if kind in ("number", "date"):
        big = main if kind == "date" else main
        sub = vis.get("label") or vis.get("place") or ""
        _shade(img, (0, bh * (0.58 if not portrait else 0.54), bw, bh * (1.0 if not portrait else 0.78)), 190)
        d = ImageDraw.Draw(img)
        nf, lines, size = fit_text(d, big, "title", bw * 0.8, bh * 0.16, int(bh * (0.07 if portrait else 0.11)), weight=800)
        y = bh * (0.7 if not portrait else 0.63)
        for ln in lines:
            _ltext(d, (bw / 2, y), ln, nf, fill=(226, 180, 92), anchor="mm")
            y += size * 1.1
        if sub:
            sf = font("body", int(bh * (0.03 if portrait else 0.045)), 600)
            for ln in wrap(d, sub, sf, bw * 0.75):
                _ltext(d, (bw / 2, y + sf.size * 0.2), ln, sf, anchor="mm", stroke=2)
                y += sf.size * 1.2
    elif kind == "quote":
        _shade(img, (0, 0, bw, bh), 95, fade=False)
        _shade(img, (0, bh * 0.3, bw, bh * 0.7), 150)
        d = ImageDraw.Draw(img)
        q = main.strip().strip('"“”')
        qf, lines, size = fit_text(d, "“" + q + "”", "italic", bw * 0.76, bh * 0.45, int(bh * (0.05 if portrait else 0.07)))
        y = bh * 0.5 - len(lines) * size * 1.25 / 2
        for ln in lines:
            _ltext(d, (bw / 2, y + size * 0.6), ln, qf, anchor="mm")
            y += size * 1.25
        if vis.get("who"):
            wf = font("title", int(size * 0.5))
            for ln in wrap(d, "— " + vis["who"], wf, bw * 0.8):
                _ltext(d, (bw / 2, y + size * 0.6), ln, wf, fill=(226, 180, 92), anchor="mm", stroke=2)
                y += wf.size * 1.3
    elif kind in ("title", "end"):
        _shade(img, (0, bh * 0.3, bw, bh * 0.75), 170)
        d = ImageDraw.Draw(img)
        tf, lines, size = fit_text(d, main, "title", bw * 0.8, bh * 0.3, int(bh * (0.065 if portrait else 0.1)))
        y = bh * 0.52 - len(lines) * size * 1.15 / 2
        if vis.get("sub"):
            kf = font("italic", int(size * 0.5))
            _ltext(d, (bw / 2, y - size * 0.45), vis["sub"], kf, fill=(226, 180, 92), anchor="mm", stroke=2)
        for ln in lines:
            _ltext(d, (bw / 2, y + size * 0.6), ln, tf, anchor="mm")
            y += size * 1.15
    elif kind == "compare":
        _shade(img, (0, 0, bw, bh), 140, fade=False)
        d = ImageDraw.Draw(img)
        left = main
        right = vis.get("vs") or (vis.get("extra") or [""])[0]
        for i, txt in enumerate((left, right)):
            head = txt.split(":")[0].strip()
            rest = txt.split(":", 1)[1].strip() if ":" in txt else ""
            cx = bw * (0.29 if i == 0 else 0.71) if not portrait else bw / 2
            cy = bh * 0.45 if not portrait else bh * (0.38 if i == 0 else 0.6)
            hf, hl, hs = fit_text(d, head, "title", bw * (0.36 if not portrait else 0.75), bh * 0.18, int(bh * (0.045 if portrait else 0.06)))
            for k, ln in enumerate(hl):
                _ltext(d, (cx, cy + k * hs * 1.15), ln, hf, fill=(226, 180, 92) if i == 0 else LIGHT, anchor="mm")
            if rest:
                bf = font("body", int(hs * 0.65), 600)
                for k, ln in enumerate(wrap(d, rest, bf, bw * (0.34 if not portrait else 0.7))):
                    _ltext(d, (cx, cy + len(hl) * hs * 1.15 + k * bf.size * 1.25), ln, bf, anchor="mm", stroke=2)
        vf = font("title", int(bh * 0.05))
        _ltext(d, (bw / 2, bh * (0.47 if not portrait else 0.49)), "VS", vf, fill=(226, 180, 92), anchor="mm")
    else:
        # text, person, image: a short caption in the lower left
        cap = main if kind != "image" else vis.get("caption", "")
        sub = vis.get("sub") or vis.get("role") or ""
        if cap or sub:
            _shade(img, (0, bh * (0.66 if not portrait else 0.6), bw, bh), 170)
            d = ImageDraw.Draw(img)
            cf, lines, size = fit_text(d, cap, "title", bw * (0.62 if not portrait else 0.8), bh * 0.14,
                                       int(bh * (0.04 if portrait else 0.06)))
            x = mx + bw * 0.02 if not portrait else bw / 2
            anc = "lm" if not portrait else "mm"
            y = bh * (0.79 if not portrait else 0.7)
            for ln in lines:
                _ltext(d, (x, y), ln, cf, anchor=anc)
                y += size * 1.12
            if sub:
                sf = font("italic", int(size * 0.62))
                d.line([(x if not portrait else bw / 2 - 60, y - size * 0.35), ((x + 120) if not portrait else bw / 2 + 60, y - size * 0.35)],
                       fill=(226, 180, 92), width=3)
                for ln in wrap(d, sub, sf, bw * 0.7):
                    _ltext(d, (x, y + sf.size * 0.35), ln, sf, fill=(226, 180, 92), anchor=anc, stroke=2)
                    y += sf.size * 1.2
    return _fade_in(img, w, h, dur, seed, bg, t_in=0.6)


KINDS = {
    "map": scene_map, "title": scene_title, "text": scene_text, "number": scene_number, "date": scene_date,
    "quote": scene_quote, "person": scene_person, "compare": scene_compare, "image": scene_image,
    "clip": scene_clip, "end": scene_end,
}


def build(vis, w, h, dur, seed):
    kind = vis["kind"]
    if kind not in KINDS:
        print(f"  неизвестный тип [{kind}:], показываю как текст")
        kind = "text"
    try:
        if vis.get("img_path") and kind not in ("map", "clip"):
            return scene_photo(dict(vis, kind=kind), w, h, dur, seed)
        return KINDS[kind](vis, w, h, dur, seed)
    except KeyError as e:
        raise
    except Exception as e:
        print(f"  сцена [{kind}: {vis.get('main','')[:40]}] не нарисовалась ({e!r}), ставлю текст")
        return scene_text({"main": vis.get("main", "")}, w, h, dur, seed)
