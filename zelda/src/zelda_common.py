"""Raster drawing for the Zelda-style Toronto maps.

Layers are float32 masks in [0, 1], styled with distance fields, noise and blurs.
"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from rasterio import features
from rasterio.transform import Affine
from scipy.spatial import cKDTree

DATA = Path("/DATA")
OOT = Path("/home/snes/Documents/extracts/Ocarina of Time")
FONTS = OOT / "fonts"
TEX = OOT / "Textures"
OUT = ""

FONT_SERIF = str(FONTS / "HyliaSerifBeta-Regular.otf")
FONT_TITLE = str(FONTS / "The Wild Breath of Zelda.otf")


def hexrgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255


PAL = {
    "bg": hexrgb("#5e2914"),
    "gold": hexrgb("#c49300"),
    "ink": hexrgb("#5a2410"),
    "field": hexrgb("#cbbd5a"),
    "water": hexrgb("#6f9a86"),
    "water_deep": hexrgb("#5d8a7c"),
    "water_line": hexrgb("#a3c09a"),
    "water_rim": hexrgb("#b7cf9f"),
    "path": hexrgb("#e3cc86"),
    "path_edge": hexrgb("#b0934a"),
    "tree": hexrgb("#76762a"),
    "tree_lt": hexrgb("#9a9a42"),
    "tree_dk": hexrgb("#5b5a1f"),
    "roof": hexrgb("#c25f19"),
    "roof_lt": hexrgb("#d9772c"),
    "roof_dk": hexrgb("#97440f"),
    "wood": hexrgb("#9a6630"),
    "sand": hexrgb("#dcc07a"),
    "cream": hexrgb("#f6e7b8"),
}


class Canvas:
    """Pixel grid over a rotated metric frame."""

    def __init__(self, bounds, res, margin_px):
        xmin, ymin, xmax, ymax = bounds
        self.res = res
        self.w = int(np.ceil((xmax - xmin) / res)) + 2 * margin_px
        self.h = int(np.ceil((ymax - ymin) / res)) + 2 * margin_px
        self.transform = Affine.translation(xmin - margin_px * res, ymax + margin_px * res) * Affine.scale(res, -res)
        self.inv = ~self.transform

    @property
    def shape(self):
        return (self.h, self.w)

    def px(self, x, y):
        c, r = self.inv * (x, y)
        return c, r

    def burn(self, geoms, all_touched=False):
        geoms = [g for g in geoms if g is not None and not g.is_empty]
        if not geoms:
            return np.zeros(self.shape, np.float32)
        m = features.rasterize(((g, 1) for g in geoms), out_shape=self.shape, transform=self.transform,
                               fill=0, dtype="uint8", all_touched=all_touched)
        return m.astype(np.float32)

    def burn_values(self, pairs):
        return features.rasterize(pairs, out_shape=self.shape, transform=self.transform, fill=0, dtype="uint8")

    def line_coords(self, geom):
        """Yield pixel coordinate arrays for every part of a line geometry."""
        parts = getattr(geom, "geoms", [geom])
        for p in parts:
            xy = np.asarray(p.coords)[:, :2]
            c, r = self.inv * (xy[:, 0], xy[:, 1])
            yield np.stack([c, r], 1)


def value_noise(shape, cell, seed, octaves=1, persistence=0.5):
    """Smooth fractal noise in [-1, 1]."""
    rng = np.random.default_rng(seed)
    h, w = shape
    out = np.zeros(shape, np.float32)
    amp, total = 1.0, 0.0
    for _ in range(octaves):
        gh, gw = int(h / cell) + 3, int(w / cell) + 3
        g = rng.random((gh, gw), dtype=np.float32) * 2 - 1
        up = cv2.resize(g, (int(gw * cell), int(gh * cell)), interpolation=cv2.INTER_CUBIC)
        out += amp * up[:h, :w]
        total += amp
        amp *= persistence
        cell = max(cell / 2, 1.5)
    return out / total


def warp(mask, dx, dy):
    h, w = mask.shape
    xx, yy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return cv2.remap(mask, xx + dx, yy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def wobble_field(shape, seed, big=2.5, small=1.0):
    dx = big * value_noise(shape, 60, seed) + small * value_noise(shape, 7, seed + 1)
    dy = big * value_noise(shape, 60, seed + 2) + small * value_noise(shape, 7, seed + 3)
    return dx, dy


def blur(a, sigma):
    if sigma <= 0:
        return a
    return cv2.GaussianBlur(a, (0, 0), sigma)


def signed_distance(mask):
    """Positive outside, negative inside (pixels)."""
    b = (mask > 0.5).astype(np.uint8)
    d_out = cv2.distanceTransform(1 - b, cv2.DIST_L2, 5)
    d_in = cv2.distanceTransform(b, cv2.DIST_L2, 5)
    return d_out - d_in


def stroke(mask, width, offset=0.0):
    """Antialiased line along the mask edge. offset > 0 pushes it outward."""
    sd = signed_distance(mask) - offset
    a = np.clip(width / 2 + 0.5 - np.abs(sd), 0, 1)
    return blur(a, 0.5)


def over(img, color, alpha):
    """Alpha-composite a flat color (or per-pixel RGB array) onto img in place."""
    a = alpha[..., None]
    img *= 1 - a
    img += a * color


def tile_texture(path, shape, scale=1.0):
    t = np.asarray(Image.open(path).convert("L"), np.float32) / 255
    if scale != 1.0:
        t = cv2.resize(t, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    reps = (shape[0] // t.shape[0] + 1, shape[1] // t.shape[1] + 1)
    return np.tile(t, reps)[:shape[0], :shape[1]]


def paper_grain(shape, seed):
    """Multiplicative paper grain around 1.0."""
    weave = tile_texture(TEX / "Tapestries and patterns/CmnTex_Map_DetailMap_WallPaper_Alb.png", shape, 1.0)
    weave = (weave - weave.mean()) / (weave.std() + 1e-6)
    rng = np.random.default_rng(seed)
    speck = blur(rng.standard_normal(shape).astype(np.float32), 0.7)
    speck /= speck.std() + 1e-6
    blot = value_noise(shape, 25, seed + 5, octaves=3)
    return 1 + 0.025 * weave + 0.035 * speck + 0.04 * blot


def pebble_pattern(mask, cell, seed):
    """Light rounded cell borders inside a water mask."""
    ys, xs = np.nonzero(mask > 0.5)
    out = np.zeros(mask.shape, np.float32)
    if len(xs) == 0:
        return out
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    rng = np.random.default_rng(seed)
    gy, gx = np.mgrid[y0 - cell:y1 + cell:cell, x0 - cell:x1 + cell:cell].astype(np.float32)
    pts = np.stack([gx.ravel(), gy.ravel()], 1)
    pts += rng.uniform(-0.45, 0.45, pts.shape) * cell
    tree = cKDTree(pts)
    sub = mask[y0:y1, x0:x1] > 0.5
    qy, qx = np.nonzero(sub)
    d, _ = tree.query(np.stack([qx + x0, qy + y0], 1), k=2, workers=-1)
    edge = d[:, 1] - d[:, 0]
    w = cell * 0.10
    val = np.exp(-(edge / w) ** 2)
    tmp = np.zeros(sub.shape, np.float32)
    tmp[qy, qx] = val
    out[y0:y1, x0:x1] = tmp
    return blur(out, cell * 0.06)


def font(path, size):
    return ImageFont.truetype(path, int(size))


def draw_text(pil, text, xy, size, path=FONT_SERIF, fill=(246, 231, 184), stroke_fill=(90, 36, 16),
              stroke_w=None, spacing=0.0, anchor="mm", shadow=True):
    """Centered label with ink outline and drop shadow."""
    f = font(path, size)
    sw = stroke_w if stroke_w is not None else max(2, int(size * 0.09))
    x, y = xy
    if spacing:
        widths = [f.getlength(ch) for ch in text]
        total = sum(widths) + spacing * size * (len(text) - 1)
        cx = x - total / 2
        for ch, wch in zip(text, widths):
            draw_text(pil, ch, (cx + wch / 2, y), size, path, fill, stroke_fill, sw, 0, anchor, shadow)
            cx += wch + spacing * size
        return
    if shadow:
        sh = Image.new("RGBA", pil.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((x + size * 0.05, y + size * 0.07), text, font=f, fill=(40, 15, 5, 150),
                                anchor=anchor, stroke_width=sw, stroke_fill=(40, 15, 5, 150))
        bb = sh.getbbox()
        if bb:
            pad = int(size * 0.3)
            box = (max(bb[0] - pad, 0), max(bb[1] - pad, 0), min(bb[2] + pad, pil.size[0]), min(bb[3] + pad, pil.size[1]))
            crop = np.asarray(sh.crop(box), np.float32)
            crop = cv2.GaussianBlur(crop, (0, 0), max(size * 0.05, 1))
            pil.alpha_composite(Image.fromarray(crop.clip(0, 255).astype(np.uint8)), box[:2])
    ImageDraw.Draw(pil).text((x, y), text, font=f, fill=fill, anchor=anchor, stroke_width=sw, stroke_fill=stroke_fill)


def to_pil(img):
    return Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).convert("RGBA")
