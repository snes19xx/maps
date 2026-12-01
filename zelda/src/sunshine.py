"""Sunshine Coast and Howe Sound in the Ocarina of Time overworld style.

Usage: sunshine.py [RES]   (metres per pixel, default 15)
"""
import sys
from pathlib import Path

import cv2
import geopandas as gpd
import numpy as np
import rasterio
from PIL import Image, ImageDraw
from pyproj import Transformer
from rasterio.warp import Resampling, reproject
from scipy.spatial import cKDTree
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "toronto"))
from overworld import compass, triforce  # noqa: E402
from zelda_common import (FONT_SERIF, FONT_TITLE, PAL, Canvas,  # noqa: E402
                          blur, draw_text, font, hexrgb, over, paper_grain,
                          pebble_pattern, signed_distance, stroke, to_pil,
                          value_noise, warp, wobble_field)

RES = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0
K = 15.0 / RES
SRC = Path("/home/snes/Documents/Howe_sound/data")
OUT = Path(__file__).resolve().parent
CRS = 26910
INK = (90, 36, 16, 255)
CREAM = (246, 231, 184, 255)

ELEV_STOPS = [(0, "#cfc25e"), (200, "#bdb650"), (500, "#a9a347"), (800, "#a48f56"), (1050, "#b0885a"),
              (1300, "#c49f74"), (1480, "#e8dcbb"), (1700, "#f7f1e2")]
DEPTH_STOPS = [(0, "#86b39a"), (25, "#6f9f88"), (120, "#5f8f7e"), (300, "#4f7d72"), (450, "#456f68")]

TOWNS = {"Gibsons": 46, "Sechelt": 46, "Roberts Creek": 34, "Halfmoon Bay": 32, "Langdale": 28, "Port Mellon": 28,
         "Lions Bay": 30, "Britannia Beach": 28, "Secret Cove": 24, "Granthams Landing": 22, "Furry Creek": 22,
         "Hopkins Landing": 22}
ISLANDS = {"Gambier Island": 40, "Keats Island": 32, "Bowen Island": 40, "Anvil Island": 28,
           "South Thormanby Island": 24, "Pasley Island": 20}
WATERS = {"Strait of Georgia": (64, None), "Sechelt Inlet": (32, None), "Thornbrough Channel": (26, None),
          "Queen Charlotte Channel": (24, None), "Malaspina Strait": (30, None), "Ramillies Channel": (22, None),
          "Montagu Channel": (22, None), "Collingwood Channel": (22, None)}


def ramp(v, stops):
    xs = np.array([s[0] for s in stops], np.float32)
    cols = np.stack([hexrgb(s[1]) for s in stops])
    return np.stack([np.interp(v, xs, cols[:, i]) for i in range(3)], -1).astype(np.float32)


def resample(path, cv_, method):
    with rasterio.open(path) as r:
        out = np.full(cv_.shape, np.nan, np.float32)
        reproject(rasterio.band(r, 1), out, src_transform=r.transform, src_crs=r.crs, dst_transform=cv_.transform,
                  dst_crs=f"EPSG:{CRS}", resampling=method, dst_nodata=np.nan)
    return out


def pine(dr, x, y, h, cols):
    """Stylised conifer: three stacked tiers, lit from the upper left."""
    dk, mid, lt = cols
    w = h * 0.42
    dr.line([(x, y), (x, y + h * 0.12)], fill=(80, 50, 22, 255), width=max(1, int(h * 0.1)))
    for i, (f0, f1) in enumerate(((0.55, 0.05), (0.35, -0.25), (0.15, -0.55))):
        ww = w * (1 - 0.22 * i)
        base_y, top_y = y + h * f0 * 0.25, y - h * (0.35 + 0.22 * i) + h * 0.05
        tri = [(x - ww, base_y), (x + ww, base_y), (x, top_y - h * 0.18)]
        dr.polygon(tri, fill=dk, outline=INK)
        dr.polygon([(x - ww * 0.8, base_y - 1), (x, base_y - 1), (x, top_y - h * 0.14)], fill=mid)
        dr.polygon([(x - ww * 0.55, base_y - h * 0.06), (x - ww * 0.12, base_y - h * 0.06),
                    (x - ww * 0.12, top_y - h * 0.05)], fill=lt)


def peak_icon(dr, x, y, s):
    dr.polygon([(x - s, y + s * 0.6), (x + s, y + s * 0.6), (x, y - s * 0.9)], fill=(176, 132, 84, 255), outline=INK,
               width=2)
    dr.polygon([(x - s * 0.38, y - s * 0.33), (x + s * 0.38, y - s * 0.33), (x, y - s * 0.9)], fill=CREAM)
    dr.polygon([(x, y - s * 0.9), (x + s, y + s * 0.6), (x + s * 0.25, y + s * 0.6)], fill=(130, 90, 52, 255))
    dr.polygon([(x - s, y + s * 0.6), (x + s, y + s * 0.6), (x, y - s * 0.9)], outline=INK, width=2)


def dashed(dr, pts, dash, gap, fill, width):
    seg = np.diff(pts, axis=0)
    L = np.hypot(seg[:, 0], seg[:, 1])
    cum = np.concatenate([[0], np.cumsum(L)])

    def at(t):
        i = min(max(np.searchsorted(cum, t) - 1, 0), len(seg) - 1)
        return pts[i] + seg[i] * (t - cum[i]) / max(L[i], 1e-6)
    for t in np.arange(0, cum[-1] - dash, dash + gap):
        dr.line([tuple(at(t)), tuple(at(t + dash))], fill=fill, width=width)
    return cum[-1], at


def boat(dr, x, y, s):
    dr.polygon([(x - s, y), (x + s, y), (x + s * 0.7, y + s * 0.45), (x - s * 0.7, y + s * 0.45)], fill=(236, 236, 228, 255),
               outline=INK, width=2)
    dr.rectangle([x - s * 0.45, y - s * 0.45, x + s * 0.35, y], fill=(236, 236, 228, 255), outline=INK, width=2)
    dr.rectangle([x - s * 0.05, y - s * 0.75, x + s * 0.15, y - s * 0.45], fill=(200, 60, 40, 255), outline=INK)


def main():
    with rasterio.open(SRC / "work/coast/merged_30m.tif") as r:
        bx0, by0, bx1, by1 = r.bounds
    side, top, bot = int(110 * K), int(300 * K), int(330 * K)
    cv_ = Canvas((bx0, by0 - (bot - side) * RES, bx1, by1 + (top - side) * RES), RES, side)
    H, W = cv_.shape
    print(f"canvas {W}x{H} at {RES} m/px")

    Z = resample(SRC / "work/coast/merged_30m.tif", cv_, Resampling.cubic)
    landf = resample(SRC / "work/coast/land_mask.tif", cv_, Resampling.bilinear)
    valid = np.isfinite(Z)
    Z = np.nan_to_num(Z, nan=-50.0)
    Zs = cv2.GaussianBlur(Z, (0, 0), 1.6 * K)

    dx, dy = wobble_field(cv_.shape, 5, 2.2 * K, 1.0 * K)
    frame = box(bx0, by0, bx1, by1).buffer(-1800).buffer(1800)
    world_m = warp(cv_.burn([frame]) * valid, dx * 3, dy * 3)
    world = world_m > 0.5
    land_m = warp((np.nan_to_num(landf) > 0.5).astype(np.float32), dx, dy) * world

    vec = lambda name: gpd.read_file(SRC / f"vectors/coast/{name}.geojson").to_crs(CRS)
    lakes = vec("lakes")
    lake_m = warp(cv_.burn(lakes[lakes.area > 20000].geometry), dx, dy) * (land_m > 0.5)
    water_m = ((world & (land_m < 0.5)) | (lake_m > 0.5)).astype(np.float32) * world
    land = (land_m > 0.5) & (lake_m < 0.5)

    img = np.empty((H, W, 3), np.float32)
    img[:] = PAL["gold"]
    glow = blur((signed_distance(world_m) < 24 * K).astype(np.float32), 24 * K)
    glow = np.clip(np.clip(glow * 1.5, 0, 1) * (1 + 0.15 * value_noise(cv_.shape, 40 * K, 11)), 0, 1)

    # Land
    Zl = np.maximum(Zs, 0)
    base = ramp(Zl, ELEV_STOPS)
    gy, gx = np.gradient(Zs / RES)
    gy = -gy  # rows run south
    # NW hillshade, posterised
    ez = 1.4
    n = np.stack([-gx * ez, -gy * ez, np.ones_like(gx)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    alt = np.radians(40)
    light = np.array([-np.cos(alt) * 0.7071, np.cos(alt) * 0.7071, np.sin(alt)], np.float32)
    shade = np.clip(n @ light, 0, 1)
    shade_q = blur((np.round(shade * 5) / 5).astype(np.float32), 0.9)
    base *= (0.55 + 0.62 * shade_q)[..., None]
    base *= (1 + 0.05 * value_noise(cv_.shape, 60 * K, 3, octaves=4))[..., None]
    step = 150.0
    q = np.floor(Zl / step).astype(np.int16)
    edge = (cv2.morphologyEx(q, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0) & land
    edge = blur(edge.astype(np.float32), 0.6)
    over(base, PAL["ink"], edge * 0.38)
    lit = blur(np.roll(np.roll(edge, 1, 0), 1, 1), 0.6) * (shade > 0.75)
    over(base, hexrgb("#f3e4a8"), lit * 0.25)
    over(img, base, blur(land.astype(np.float32), 0.6))

    # Hachures on steep ground
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    pil_h = Image.new("L", (W, H), 0)
    hd = ImageDraw.Draw(pil_h)
    rng_h = np.random.default_rng(8)
    sp = 6 * K
    hy, hx = np.mgrid[0:H:sp, 0:W:sp].astype(np.float32)
    hx = (hx.ravel() + rng_h.uniform(-0.4, 0.4, hx.size) * sp).clip(0, W - 1)
    hy = (hy.ravel() + rng_h.uniform(-0.4, 0.4, hy.size) * sp).clip(0, H - 1)
    ii, jj = hy.astype(int), hx.astype(int)
    s_ = slope[ii, jj]
    sel = land[ii, jj] & (s_ > 20) & (Zl[ii, jj] > 120)
    for x, y, i, j in zip(hx[sel], hy[sel], ii[sel], jj[sel]):
        ex, ny_ = gx[i, j], gy[i, j]
        mag = np.hypot(ex, ny_) + 1e-9
        ux, uy = -ex / mag, ny_ / mag  # downhill, screen axes
        ln = (2.5 + slope[i, j] / 9) * K
        dark = 1 - shade[i, j]
        hd.line([(x, y), (x + ux * ln, y + uy * ln)], fill=int(90 + 150 * dark), width=max(1, int(1.2 * K)))
    hach = np.asarray(pil_h, np.float32) / 255
    over(img, PAL["ink"], hach * 0.75)

    # Towns
    towns = vec("towns_osm")
    town_m = cv_.burn(towns.geometry) * land
    over(img, PAL["sand"] * 0.96, blur(town_m, 1.5) * 0.75)

    # Roads
    roads = vec("roads_osm")
    road_m = np.zeros(cv_.shape, np.float32)
    for kinds, wpx in ((("motorway", "trunk"), 5.0), (("primary", "secondary"), 3.8), (("tertiary",), 2.4)):
        for g in roads.loc[roads.highway.isin(kinds) & roads.route.isna(), "geometry"]:
            for pts in cv_.line_coords(g):
                cv2.polylines(road_m, [np.round(pts * 16).astype(np.int32)], False, 1.0, max(1, int(wpx * K)),
                              cv2.LINE_AA, 4)
    road_m = road_m * land
    over(img, PAL["path_edge"], np.clip(blur(road_m, 2 * K) * 1.6 - road_m, 0, 1) * 0.35)
    over(img, PAL["path"], blur(road_m, 0.6) * 0.9)

    # Water
    depth = np.where(lake_m > 0.5, 8.0, np.clip(-Zs, 0, 450))
    wcol = ramp(depth, DEPTH_STOPS) * (1 + 0.04 * value_noise(cv_.shape, 50 * K, 21))[..., None]
    peb = pebble_pattern(water_m, 34 * K, 5)
    wcol = wcol * (1 - 0.5 * peb[..., None]) + PAL["water_line"] * 0.5 * peb[..., None]
    over(img, wcol, blur(water_m, 0.6))
    wd = -signed_distance(water_m)
    rim = blur(np.clip(1 - np.abs(wd - 4.5 * K) / (2.8 * K), 0, 1) * (water_m > 0.5), 1.0)
    over(img, PAL["water_rim"], rim * 0.7)
    over(img, PAL["ink"], stroke(land.astype(np.float32), 2.4 * K) * world)

    # Paper grain and transparency
    grain = paper_grain(cv_.shape, 4)
    img = img * (1 + (grain[..., None] - 1) * np.clip(glow + world_m, 0, 1)[..., None])
    pil = to_pil(img)
    pil.putalpha(Image.fromarray((np.maximum(glow, blur(world_m, 0.6)) * 255).astype(np.uint8)))
    dr = ImageDraw.Draw(pil)

    # Ferries
    ferries = roads[(roads.route == "ferry") & roads.name.notna()]
    ferries = ferries[ferries.name.str.contains("↔") & ~ferries.name.str.contains("Alaska|Nanaimo|Departure")]
    boats = []
    for nm, g in zip(ferries.name, ferries.geometry):
        for pts in cv_.line_coords(g):
            total, at = dashed(dr, pts, 12 * K, 9 * K, CREAM, max(2, int(3 * K)))
            if "Langdale ↔ Horseshoe" in nm or "Bowen" in nm:
                boats.append(at(total * 0.5))

    # Village roofs
    rng = np.random.default_rng(3)
    sp = 9 * K
    gy_, gx_ = np.mgrid[0:H:sp, 0:W:sp].astype(np.float32)
    xs = gx_.ravel() + rng.uniform(-0.35, 0.35, gx_.size) * sp
    ys = gy_.ravel() + rng.uniform(-0.35, 0.35, gy_.size) * sp
    ok = (xs >= 0) & (xs < W) & (ys >= 0) & (ys < H)
    xs, ys = xs[ok], ys[ok]
    keep = (town_m[ys.astype(int), xs.astype(int)] > 0.5) & (road_m[ys.astype(int), xs.astype(int)] < 0.3)
    keep &= rng.random(xs.size) < 0.55
    roofs = []
    for x, y in sorted(zip(xs[keep], ys[keep]), key=lambda t: t[1]):
        s = rng.uniform(2.6, 4.2) * K
        col = tuple(int(v * 255) for v in np.clip(PAL["roof"] * rng.uniform(0.9, 1.1), 0, 1)) + (255,)
        dr.rectangle([x - s + 1.2 * K, y - s * 0.75 + 1.5 * K, x + s + 1.2 * K, y + s * 0.75 + 1.5 * K], fill=(70, 30, 10, 120))
        dr.rectangle([x - s, y - s * 0.75, x + s, y + s * 0.75], fill=col, outline=INK)
        dr.line([(x - s, y), (x + s, y)], fill=(151, 68, 15, 255))
        roofs.append((x, y))

    # Conifer forests
    forest = land & (town_m < 0.5) & (road_m < 0.2) & (Zl > 15) & (Zl < 1100) & (slope < 32)
    forest = cv2.erode(forest.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    sp = 17 * K
    gy_, gx_ = np.mgrid[0:H:sp, 0:W:sp].astype(np.float32)
    xs = gx_.ravel() + rng.uniform(-0.45, 0.45, gx_.size) * sp
    ys = gy_.ravel() + rng.uniform(-0.45, 0.45, gy_.size) * sp
    ok = (xs >= 0) & (xs < W) & (ys >= 0) & (ys < H)
    xs, ys = xs[ok], ys[ok]
    zi = Zl[ys.astype(int), xs.astype(int)]
    clump = value_noise(cv_.shape, 70 * K, 17)[ys.astype(int), xs.astype(int)]
    dens = np.clip(0.2 + 1.3 * clump, 0, 1) * (1 - np.clip((zi - 600) / 500, 0, 1))
    keep = forest[ys.astype(int), xs.astype(int)] & (rng.random(xs.size) < dens)
    tx, ty, tz = xs[keep], ys[keep], zi[keep]
    print(f"{keep.sum()} trees, {len(roofs)} roofs")
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for x, y in zip(tx, ty):
        r = 7 * K
        sd.ellipse([x - r * 0.2, y - r * 0.2, x + r * 1.3, y + r * 0.6], fill=150)
    arr = np.asarray(pil, np.float32) / 255
    sha = blur(np.asarray(shade, np.float32) / 255, 1.5 * K)[..., None]
    arr[..., :3] = arr[..., :3] * (1 - 0.35 * sha) + np.array(hexrgb("#3a2a10")) * 0.35 * sha
    pil = Image.fromarray((arr * 255).clip(0, 255).astype(np.uint8), "RGBA")
    dr = ImageDraw.Draw(pil)
    pal_lo = [tuple(int(v * 255) for v in PAL[n]) + (255,) for n in ("tree_dk", "tree", "tree_lt")]
    pal_hi = [(64, 78, 40, 255), (86, 104, 52, 255), (122, 140, 72, 255)]
    for x, y, z in sorted(zip(tx, ty, tz), key=lambda t: t[1]):
        h = rng.uniform(15, 21) * K * (1 - 0.25 * np.clip((z - 900) / 450, 0, 1))
        pine(dr, x, y, h, pal_hi if (z > 600) ^ (rng.random() < 0.2) else pal_lo)

    for x, y in boats:
        boat(dr, x, y, 13 * K)

    # Labels
    to_utm = Transformer.from_crs(4326, CRS, always_xy=True)
    places = vec("places_osm")
    px_of = lambda g: cv_.px(g.x, g.y)
    inside = lambda x, y: 0 <= x < W and 0 <= y < H and world[int(y), int(x)]

    peaks = places[(places.natural == "peak") & places.ele.notna()].copy()
    peaks["ele"] = peaks.ele.astype(str).str.extract(r"(\d+)").astype(float)
    peaks = peaks.sort_values("ele", ascending=False)
    chosen = []
    for nm, g, e in zip(peaks.name, peaks.geometry, peaks.ele):
        x, y = px_of(g)
        half = font(FONT_SERIF, 26 * K).getlength(str(nm)) / 2 + 10 * K
        if not (inside(x - half, y) and inside(x + half, y)) or nm is None or any(np.hypot(x - a, y - b) < 260 * K for a, b, _, _ in chosen):
            continue
        chosen.append((x, y, nm, e))
        if len(chosen) >= 14:
            break
    for x, y, nm, e in chosen:
        peak_icon(dr, x, y, 18 * K)
        label = "The Lions" if nm in ("West Lion", "East Lion") else nm
        draw_text(pil, f"{label}", (x, y + 34 * K), 26 * K, FONT_SERIF)
        draw_text(pil, f"{int(e)} m", (x, y + 62 * K), 20 * K, FONT_SERIF, shadow=False, stroke_w=max(2, int(2 * K)))

    def lab(df, table, fill, style="area"):
        for nm, size in table.items():
            row = df[df.name == nm]
            if row.empty:
                continue
            g = row.geometry.iloc[0]
            g = g if g.geom_type == "Point" else g.representative_point()
            x, y = px_of(g)
            sz = size[0] if isinstance(size, tuple) else size
            half = font(FONT_SERIF, sz * K).getlength(nm) / 2
            if style == "water" and land[int(np.clip(y, 0, H - 1)), int(np.clip(x, 0, W - 1))]:
                continue
            if inside(x - half, y) and inside(x + half, y):
                draw_text(pil, nm, (x, y), sz * K, FONT_SERIF, fill=fill)

    lab(places, TOWNS, (255, 240, 200))
    lab(places, ISLANDS, (238, 228, 180))
    lab(places, {k: v for k, v in WATERS.items() if k != "Strait of Georgia"}, (225, 240, 222), "water")
    hx, hy = to_utm.transform(-123.66, 49.36)
    draw_text(pil, "Strait of Georgia", cv_.px(hx, hy), 64 * K, FONT_SERIF, fill=(225, 240, 222))
    draw_text(pil, "Howe Sound", cv_.px(471000, 5488700), 54 * K, FONT_SERIF, fill=(225, 240, 222))

    # Title, legend, compass, scale
    cx = W / 2
    ty = 95 * K
    draw_text(pil, "SUNSHINE COAST", (cx, ty), 120 * K, FONT_TITLE, fill=(236, 198, 64), stroke_fill=(70, 28, 10),
              stroke_w=int(7 * K), spacing=0.05)
    draw_text(pil, "~ Howe Sound and the Sechelt Shore ~", (cx, ty + 92 * K), 32 * K, FONT_SERIF)
    for sx in (-1, 1):
        triforce(ImageDraw.Draw(pil), cx + sx * 640 * K, ty - 4 * K, 26 * K, (236, 198, 64, 255), (70, 28, 10, 255),
                 max(1, int(2 * K)))

    legend(pil, W * 0.42, H - 150 * K, K * 1.5, pal_lo)
    lon_c, lat_c = -123.4, 49.42
    a = np.array(to_utm.transform(lon_c, lat_c)), np.array(to_utm.transform(lon_c, lat_c + 0.01))
    ang = float(np.degrees(np.arctan2(a[1][0] - a[0][0], a[1][1] - a[0][1])))
    compass(pil, W - 250 * K, H - 175 * K, 110 * K, ang)
    seg = 2000 / RES
    sx0, sy0 = W - 470 * K - 5 * seg, H - 150 * K
    dr = ImageDraw.Draw(pil)
    for i in range(5):
        fill = CREAM if i % 2 == 0 else (196, 147, 0, 255)
        dr.rectangle([sx0 + i * seg, sy0, sx0 + (i + 1) * seg, sy0 + 24 * K], fill=fill, outline=(40, 15, 5, 255),
                     width=max(2, int(3 * K)))
    for i, t in ((0, "0"), (5, "10")):
        draw_text(pil, t, (sx0 + i * seg, sy0 + 54 * K), 30 * K, FONT_SERIF)
    draw_text(pil, "10 km", (sx0 + 2.5 * seg, sy0 - 34 * K), 40 * K, FONT_SERIF)

    out = OUT / ("sunshine_coast.png" if RES == 15 else f"sunshine_coast_{RES:g}m.png")
    pil.save(out, optimize=True)
    print("wrote", out)


def legend(pil, cx, cy, k, tree_cols):
    d = ImageDraw.Draw(pil)
    f = font(FONT_SERIF, 24 * k)
    items = ["Conifer forest", "Peak", "Village", "Highway", "Ferry route", "Sea depth"]
    sw, gap = 62 * k, 40 * k
    widths = [sw + 14 * k + f.getlength(n) for n in items]
    total = sum(widths) + gap * (len(items) - 1)
    pad, h = 32 * k, 62 * k
    x0 = cx - total / 2
    d.rounded_rectangle([x0 - pad, cy - h / 2, x0 + total + pad, cy + h / 2], radius=14 * k, fill=(236, 220, 160, 245),
                        outline=(196, 147, 0, 255), width=max(1, int(4 * k)))
    d.rounded_rectangle([x0 - pad + 7 * k, cy - h / 2 + 7 * k, x0 + total + pad - 7 * k, cy + h / 2 - 7 * k],
                        radius=10 * k, outline=INK, width=max(1, int(1.2 * k)))
    x = x0
    for name, wd in zip(items, widths):
        m = x + sw / 2
        if name == "Conifer forest":
            for ox in (-18, 0, 18):
                pine(d, m + ox * k, cy + 10 * k, 20 * k, tree_cols)
        elif name == "Peak":
            peak_icon(d, m, cy, 15 * k)
        elif name == "Village":
            for ox, oy in ((-14, -6), (4, -8), (-6, 7), (14, 6)):
                s = 5 * k
                d.rectangle([m + ox * k - s, m * 0 + cy + oy * k - s * .75, m + ox * k + s, cy + oy * k + s * .75],
                            fill=tuple(int(v * 255) for v in PAL["roof"]) + (255,), outline=INK)
        elif name == "Highway":
            d.line([(x, cy), (x + sw, cy)], fill=tuple(int(v * 255) for v in PAL["path_edge"]) + (255,), width=int(10 * k))
            d.line([(x, cy), (x + sw, cy)], fill=tuple(int(v * 255) for v in PAL["path"]) + (255,), width=int(6 * k))
        elif name == "Ferry route":
            d.rounded_rectangle([x, cy - 12 * k, x + sw, cy + 12 * k], radius=6 * k,
                                fill=tuple(int(v * 255) for v in hexrgb("#6f9f88")) + (255,))
            for t in np.arange(x + 4 * k, x + sw - 8 * k, 16 * k):
                d.line([(t, cy), (t + 9 * k, cy)], fill=CREAM, width=int(3 * k))
        elif name == "Sea depth":
            for j, c in enumerate(("#86b39a", "#6f9f88", "#5f8f7e", "#4f7d72", "#456f68")):
                d.rectangle([x + j * sw / 5, cy - 12 * k, x + (j + 1) * sw / 5, cy + 12 * k],
                            fill=tuple(int(v * 255) for v in hexrgb(c)) + (255,))
            d.rectangle([x, cy - 12 * k, x + sw, cy + 12 * k], outline=INK, width=max(1, int(1.5 * k)))
        d.text((x + sw + 14 * k, cy), name, font=f, fill=INK, anchor="lm")
        x += wd + gap


if __name__ == "__main__":
    main()
