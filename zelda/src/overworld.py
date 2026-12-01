"""Whole-city Toronto map in the style of the Ocarina of Time field maps.

Usage: overworld.py [RES]   (metres per pixel, default 10; 20 for a quick preview)
"""
import pickle
import sys

import cv2
import geopandas as gpd
import numpy as np
import pandas as pd
from PIL import Image, ImageDraw
import shapely
from shapely import affinity
from shapely.geometry import Point, Polygon, box

from zelda_common import (DATA, FONT_SERIF, FONT_TITLE, OUT, PAL, Canvas, blur, draw_text, font, over,
                          paper_grain, pebble_pattern, signed_distance, stroke, to_pil, value_noise, warp,
                          wobble_field)

RES = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
K = 10.0 / RES  # sizes tuned at 10 m/px
ANG = -17.5     # levels Steeles Ave
CRS = 26917
CACHE = OUT / "_cache"
CACHE.mkdir(exist_ok=True)

LANDUSE_COLORS = {
    "Neighbourhoods": "#cbbd5a",
    "RoadsRail": "#cbbd5a",
    "ApartmentNeighbourhoods": "#d0b75e",
    "MixedUse": "#d8b766",
    "Institutional": "#cdbf63",
    "CoreEmploymentAreas": "#c9a253",
    "GeneralEmployment": "#cca85a",
    "Regeneration": "#d2ad5e",
    "Natural areas": "#a7a547",
    "Parks": "#b8b650",
    "OtherOpenSpace": "#bcb752",
    "UtilityCorridors": "#c6bb57",
}


def load():
    f = CACHE / "overworld.pkl"
    if f.exists():
        return pickle.loads(f.read_bytes())
    print("reading source data (first run only)...")
    bnd = gpd.read_file(DATA / "Boundaries/boundary/Boundary.shp").to_crs(CRS)
    toronto = bnd.loc[bnd.NAME == "Toronto", "geometry"].iloc[0]
    origin = toronto.centroid
    rot = lambda gs: gs.rotate(ANG, origin=origin)

    cl = gpd.read_file(DATA / "Streets/Centreline-4326.gpkg", columns=["FEATURE_CODE_DESC", "LINEAR_NAME_FULL"]).to_crs(CRS)
    cl = cl[cl.FEATURE_CODE_DESC.isin(["Expressway", "Major Arterial", "Minor Arterial", "River", "Creek/Tributary",
                                       "Major Railway", "Minor Railway", "Major Shoreline", "Ferry Route"])].copy()
    cl["geometry"] = rot(cl.geometry)

    lu = gpd.read_file(DATA / "LandUse/LandUse_Cleaned.shp", columns=["Class_name"])
    lu = lu.set_crs(CRS, allow_override=True)
    lu["geometry"] = rot(lu.geometry)

    gs = gpd.read_file(DATA / "OpenSpace/Green Spaces - 4326.geojson", columns=["AREA_CLASS", "AREA_NAME"]).to_crs(CRS)
    gs["geometry"] = rot(gs.geometry)

    bl = gpd.read_file(DATA / "Buildings/building_outlines/Building Outlines - 4326.shp", columns=[]).to_crs(CRS)
    bl = bl[bl.area > 1500].copy()
    bl["geometry"] = rot(bl.geometry)

    fm = gpd.read_file(DATA / "Boundaries/former_municipalities.geojson", columns=["AREA_NAME"]).to_crs(CRS)
    fm["geometry"] = rot(fm.geometry)

    sub = gpd.read_file(DATA / "Transit/toronto_transit_network.geojson").to_crs(CRS)
    sub = sub[sub.status == "Existing"].copy()
    sub["geometry"] = rot(sub.geometry)

    others = shapely.union_all([affinity.rotate(g, ANG, origin=origin) for g in bnd.loc[bnd.NAME != "Toronto", "geometry"]])
    d = dict(origin=origin, toronto=affinity.rotate(toronto, ANG, origin=origin), others=others,
             cl=cl, lu=lu, gs=gs, bl=bl, fm=fm, sub=sub)
    f.write_bytes(pickle.dumps(d))
    return d


def lonlat(origin, lon, lat):
    p = gpd.GeoSeries([Point(lon, lat)], crs=4326).to_crs(CRS).iloc[0]
    p = affinity.rotate(p, ANG, origin=origin)
    return p.x, p.y


def place_trees(mask, spacing, density, radius, seed, jitter=0.45):
    """Jittered grid of tree centres inside mask. Returns (x, y, r) rows."""
    rng = np.random.default_rng(seed)
    h, w = mask.shape
    gy, gx = np.mgrid[0:h:spacing, 0:w:spacing].astype(np.float32)
    x = gx.ravel() + rng.uniform(-jitter, jitter, gx.size) * spacing
    y = gy.ravel() + rng.uniform(-jitter, jitter, gy.size) * spacing
    ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
    x, y = x[ok], y[ok]
    keep = (mask[y.astype(int), x.astype(int)] > 0.5) & (rng.random(x.size) < density)
    r = radius * rng.uniform(0.8, 1.25, keep.sum())
    return np.stack([x[keep], y[keep], r], 1)


def draw_trees(shape, trees):
    """Paint round canopies back to front. Returns (rgb, alpha)."""
    h, w = shape
    s = 4  # cv2 subpixel shift
    rgb = np.zeros((h, w, 3), np.float32)
    a = np.zeros((h, w), np.float32)
    trees = trees[np.argsort(trees[:, 1])]
    c_base, c_lt, c_dk = PAL["tree"], PAL["tree_lt"], PAL["tree_dk"]
    mid = (c_base + c_lt) / 2
    for x, y, r in trees:
        def circ(dx, dy, rr, col, th=-1):
            cv2.circle(rgb, (int((x + dx) * 16), int((y + dy) * 16)), int(rr * 16), col.tolist(), th, cv2.LINE_AA, s)
        cv2.circle(a, (int(x * 16), int(y * 16)), int(r * 16), 1.0, -1, cv2.LINE_AA, s)
        circ(0, 0, r, c_dk)
        circ(-0.08 * r, -0.08 * r, r * 0.86, c_base)
        circ(-0.22 * r, -0.22 * r, r * 0.55, mid)
        circ(-0.3 * r, -0.3 * r, r * 0.3, c_lt)
    return rgb, a


def rail_ties(pil_draw, pts, k):
    seg = np.diff(pts, axis=0)
    lens = np.hypot(seg[:, 0], seg[:, 1])
    total = lens.sum()
    if total < 4:
        return
    step = 7 * k
    cum = np.concatenate([[0], np.cumsum(lens)])
    for t in np.arange(step / 2, total, step):
        i = min(np.searchsorted(cum, t) - 1, len(seg) - 1)
        f = (t - cum[i]) / max(lens[i], 1e-6)
        p = pts[i] + seg[i] * f
        n = np.array([-seg[i, 1], seg[i, 0]]) / max(lens[i], 1e-6)
        a, b = p + n * 3.2 * k, p - n * 3.2 * k
        pil_draw.line([tuple(a), tuple(b)], fill=(90, 36, 16, 230), width=max(1, int(1.3 * k)))


def castle_icon(d, x, y, s):
    """Small inked castle (Casa Loma)."""
    ink, roof, wall = (90, 36, 16, 255), (194, 95, 25, 255), (222, 196, 140, 255)
    lw = max(2, int(s * 0.06))
    d.rectangle([x - s * .55, y - s * .2, x + s * .55, y + s * .45], fill=wall, outline=ink, width=lw)
    for tx in (-0.55, 0.55):
        d.rectangle([x + tx * s - s * .17, y - s * .55, x + tx * s + s * .17, y + s * .45], fill=wall, outline=ink, width=lw)
        d.polygon([(x + tx * s - s * .24, y - s * .55), (x + tx * s + s * .24, y - s * .55), (x + tx * s, y - s * 1.0)],
                  fill=roof, outline=ink, width=lw)
    d.rectangle([x - s * .2, y - s * .6, x + s * .2, y + s * .45], fill=wall, outline=ink, width=lw)
    d.polygon([(x - s * .28, y - s * .6), (x + s * .28, y - s * .6), (x, y - s * 1.2)], fill=roof, outline=ink, width=lw)
    d.chord([x - s * .13, y + s * .12, x + s * .13, y + s * .6], 180, 360, fill=ink)
    d.rectangle([x - s * .13, y + s * .36, x + s * .13, y + s * .45], fill=ink)


def tower_icon(d, x, y, s):
    """CN Tower."""
    ink, body, pod = (90, 36, 16, 255), (222, 196, 140, 255), (194, 95, 25, 255)
    lw = max(2, int(s * 0.05))
    d.polygon([(x - s * .14, y + s * .5), (x + s * .14, y + s * .5), (x + s * .05, y - s * .9), (x - s * .05, y - s * .9)],
              fill=body, outline=ink, width=lw)
    d.ellipse([x - s * .2, y - s * .62, x + s * .2, y - s * .42], fill=pod, outline=ink, width=lw)
    d.line([(x, y - s * .9), (x, y - s * 1.5)], fill=ink, width=lw)
    d.ellipse([x - s * .07, y - s * 1.0, x + s * .07, y - s * .9], fill=pod, outline=ink, width=max(1, lw - 1))


def triforce(d, x, y, s, fill, outline, lw):
    h = s * np.sqrt(3) / 2
    tri = lambda cx, cy: [(cx, cy - h / 2), (cx + s / 2, cy + h / 2), (cx - s / 2, cy + h / 2)]
    for cx, cy in ((x, y - h / 2), (x - s / 2, y + h / 2), (x + s / 2, y + h / 2)):
        d.polygon(tri(cx, cy), fill=fill, outline=outline, width=lw)


def north_angle(ang, origin, lon=-79.39, lat=43.70):
    """True north on screen, degrees clockwise from up, for a map rotated by ang."""
    pts = gpd.GeoSeries([Point(lon, lat), Point(lon, lat + 0.01)], crs=4326).to_crs(CRS)
    pts = pts.rotate(ang, origin=origin)
    return float(np.degrees(np.arctan2(pts.iloc[1].x - pts.iloc[0].x, pts.iloc[1].y - pts.iloc[0].y)))


def compass(pil, x, y, s, angle_deg):
    """Compass rose; the needle points to true north on the rotated map."""
    d = ImageDraw.Draw(pil)
    ink, gold, cream = (90, 36, 16, 255), (196, 147, 0, 255), (246, 231, 184, 255)
    lw = max(2, int(s * 0.03))
    d.ellipse([x - s, y - s, x + s, y + s], outline=gold, width=lw * 2)
    d.ellipse([x - s * .86, y - s * .86, x + s * .86, y + s * .86], outline=gold, width=lw)
    th = np.radians(angle_deg)
    rotp = lambda px, py: (x + px * np.cos(th) - py * np.sin(th), y + px * np.sin(th) + py * np.cos(th))
    for i in range(4):
        a = i * np.pi / 2
        tip = (np.sin(a) * s * .8, -np.cos(a) * s * .8)
        l = (np.sin(a - .5) * s * .2, -np.cos(a - .5) * s * .2)
        r = (np.sin(a + .5) * s * .2, -np.cos(a + .5) * s * .2)
        d.polygon([rotp(*tip), rotp(*l), rotp(0, 0)], fill=gold if i else cream, outline=ink)
        d.polygon([rotp(*tip), rotp(*r), rotp(0, 0)], fill=ink if i else gold, outline=ink)
    nx, ny = rotp(0, -s * 1.22)
    draw_text(pil, "N", (nx, ny), s * .32, FONT_SERIF)


def legend(pil, cx, cy, k):
    """One-row key on a parchment strip, centred at (cx, cy)."""
    d = ImageDraw.Draw(pil)
    ink, gold = (90, 36, 16, 255), (196, 147, 0, 255)
    cream = ink  # line swatches
    c = lambda name: tuple(int(v * 255) for v in PAL[name]) + (255,)
    items = ["Ravine forest", "River & creek", "Lake Ontario", "Expressway / arterial", "Railway",
             "Large building", "Bluffs"]
    fsize, sw_w, gap = 27 * k, 66 * k, 46 * k
    f = font(FONT_SERIF, fsize)
    widths = [sw_w + 14 * k + f.getlength(n) for n in items]
    total = sum(widths) + gap * (len(items) - 1)
    pad, h = 34 * k, 58 * k
    x0 = cx - total / 2
    d.rounded_rectangle([x0 - pad, cy - h / 2, x0 + total + pad, cy + h / 2], radius=14 * k,
                        fill=(236, 220, 160, 245), outline=gold, width=max(1, int(4 * k)))
    d.rounded_rectangle([x0 - pad + 7 * k, cy - h / 2 + 7 * k, x0 + total + pad - 7 * k, cy + h / 2 - 7 * k],
                        radius=10 * k, outline=ink, width=max(1, int(1.2 * k)))
    lw = max(1, int(1.6 * k))
    xs = np.concatenate([[x0], x0 + np.cumsum(np.array(widths) + gap)])[:-1]
    for i, (name, sx) in enumerate(zip(items, xs)):
        ex = sx + sw_w
        if i == 0:
            for j, ox in enumerate((0, 18, 36, 9, 27)):
                rr, oy = 9 * k, (-5 if j < 3 else 6) * k
                d.ellipse([sx + ox * k + 4 * k - rr, cy + oy - rr, sx + ox * k + 4 * k + rr, cy + oy + rr],
                          fill=c("tree"), outline=ink, width=lw)
        elif i == 1:
            d.line([(sx, cy + 6 * k), (sx + 20 * k, cy - 6 * k), (ex, cy + 4 * k)], fill=ink, width=int(9 * k))
            d.line([(sx, cy + 6 * k), (sx + 20 * k, cy - 6 * k), (ex, cy + 4 * k)], fill=c("water"), width=int(5 * k))
        elif i == 2:
            d.rounded_rectangle([sx, cy - 11 * k, ex, cy + 11 * k], radius=6 * k, fill=c("water"), outline=ink, width=lw)
        elif i == 3:
            d.line([(sx, cy - 4 * k), (ex, cy - 4 * k)], fill=c("path_edge"), width=int(11 * k))
            d.line([(sx, cy - 4 * k), (ex, cy - 4 * k)], fill=c("path"), width=int(7 * k))
            d.line([(sx, cy + 8 * k), (ex, cy + 8 * k)], fill=c("path_edge"), width=int(7 * k))
            d.line([(sx, cy + 8 * k), (ex, cy + 8 * k)], fill=c("path"), width=int(3 * k))
        elif i == 4:
            d.line([(sx, cy), (ex, cy)], fill=cream, width=lw)
            for tx in np.arange(sx + 3 * k, ex, 7 * k):
                d.line([(tx, cy - 4 * k), (tx, cy + 4 * k)], fill=cream, width=lw)
        elif i == 5:
            d.rectangle([sx + 8 * k, cy - 10 * k, ex - 14 * k, cy + 10 * k], fill=c("roof"), outline=ink, width=lw)
            d.line([(sx + 8 * k, cy), (ex - 14 * k, cy)], fill=c("roof_dk"), width=lw)
        elif i == 6:
            d.line([(sx, cy + 8 * k), (ex, cy + 8 * k)], fill=cream, width=lw)
            for tx in np.arange(sx, ex, 5 * k):
                d.line([(tx, cy + 6 * k), (tx + 2 * k, cy - 8 * k)], fill=cream, width=lw)
        ImageDraw.Draw(pil).text((ex + 14 * k, cy), name, font=f, fill=ink, anchor="lm")


def main(transit=False, lake_reach=9000):
    d = load()
    toronto, others, cl, lu, gs, bl = d["toronto"], d["others"], d["cl"], d["lu"], d["gs"], d["bl"]

    # Lake Ontario, shore band only
    shoreline = shapely.union_all(cl.loc[cl.FEATURE_CODE_DESC == "Major Shoreline", "geometry"].tolist())
    sx0, _, sx1, _ = shoreline.bounds
    lake = shoreline.buffer(lake_reach).intersection(box(sx0, -1e8, sx1, 1e8))
    # square cut at city limits
    xy = shapely.get_coordinates(shoreline)
    for e in (xy[np.argmin(xy[:, 0])], xy[np.argmax(xy[:, 0])]):
        d_ = np.hypot(*(xy - e).T)
        a = xy[np.argmin(np.abs(d_ - 600))]
        t = (e - a) / np.hypot(*(e - a))
        n = np.array([-t[1], t[0]]) * 1e5
        half = Polygon([e + n, e + n + t * 1e5, e - n + t * 1e5, e - n])
        lake = lake.difference(half)
    lake = lake.buffer(-lake_reach * 0.45).buffer(lake_reach * 0.45)
    world = shapely.union_all([toronto, lake]).buffer(60).buffer(-60)

    xmin, ymin, xmax, ymax = world.bounds
    top, side = int((280 if transit else 390) * K), int(150 * K)
    cv_ = Canvas((xmin, ymin, xmax, ymax + (top - side) * RES), RES, side)  # title headroom
    H, W = cv_.shape
    print(f"canvas {W}x{H} at {RES} m/px")

    dx, dy = wobble_field(cv_.shape, 7, 2.6 * K, 1.1 * K)
    world_m = warp(cv_.burn([world]), dx, dy)
    land_m = warp(cv_.burn([toronto]), dx, dy) * (world_m > 0.5)

    # Rivers, widths exaggerated
    river_m = np.zeros(cv_.shape, np.float32)
    for feat, wid in (("River", 6.0), ("Creek/Tributary", 3.6)):
        for g in cl.loc[cl.FEATURE_CODE_DESC == feat, "geometry"]:
            for pts in cv_.line_coords(g):
                cv2.polylines(river_m, [np.round(pts * 16).astype(np.int32)], False, 1.0,
                              max(1, int(wid * K)), cv2.LINE_AA, 4)
    river_m = warp((river_m > 0.4).astype(np.float32), dx * .5, dy * .5)
    water_m = np.clip(((world_m > 0.5) & (land_m < 0.5)).astype(np.float32) + river_m, 0, 1) * (world_m > 0.5)

    # Land use tints the fields
    classes = list(LANDUSE_COLORS)
    code = {c: i + 1 for i, c in enumerate(classes)}
    lu_r = cv_.burn_values(((g, code.get(c, 1)) for g, c in zip(lu.geometry, lu.Class_name)))
    lut = np.stack([PAL["field"]] + [np.array([int(LANDUSE_COLORS[c][i:i + 2], 16) for i in (1, 3, 5)]) / 255
                                     for c in classes]).astype(np.float32)
    tint = lut[lu_r]
    tint[lu_r == 0] = PAL["field"]
    tint = blur(tint, 4 * K)
    mott = value_noise(cv_.shape, 90 * K, 3, octaves=4)
    tint *= (1 + 0.07 * mott)[..., None]
    natural = warp((lu_r == code["Natural areas"]).astype(np.float32), dx, dy)
    parks = (lu_r == code["Parks"]) | (lu_r == code["OtherOpenSpace"])

    img = np.empty((H, W, 3), np.float32)
    img[:] = PAL["gold"]

    # Gold glow, alpha outside map
    glow = blur((signed_distance(world_m) < 22 * K).astype(np.float32), 22 * K)
    glow = np.clip(np.clip(glow * 1.5, 0, 1) * (1 + 0.15 * value_noise(cv_.shape, 40 * K, 11)), 0, 1)

    land_a = blur(land_m, 0.6)
    over(img, tint, land_a)

    # Expressways and arterials
    path_m = np.zeros(cv_.shape, np.float32)
    for feat, wid in (("Expressway", 6.5), ("Major Arterial", 3.6), ("Minor Arterial", 2.2)):
        for g in cl.loc[cl.FEATURE_CODE_DESC == feat, "geometry"]:
            for pts in cv_.line_coords(g):
                cv2.polylines(path_m, [np.round(pts * 16).astype(np.int32)], False, 1.0,
                              max(1, int(wid * K)), cv2.LINE_AA, 4)
    path_m = warp(path_m, dx * .4, dy * .4) * (land_m > 0.5)
    halo = np.clip(blur(path_m, 2.2 * K) * 1.6 - path_m, 0, 1)
    over(img, PAL["path_edge"], halo * 0.35 * land_a)
    over(img, PAL["path"], blur(path_m, 0.7) * 0.85)

    # Rail, transit.py draws its own
    if not transit:
        pil_rail = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rd = ImageDraw.Draw(pil_rail)
        for g in cl.loc[cl.FEATURE_CODE_DESC.isin(["Major Railway", "Minor Railway"]), "geometry"]:
            for pts in cv_.line_coords(g):
                rd.line([tuple(p) for p in pts], fill=(90, 36, 16, 200), width=max(1, int(1.4 * K)))
                rail_ties(rd, pts, K)
        ra = np.asarray(pil_rail, np.float32)[..., 3] / 255 * (land_m > 0.5) * (1 - blur(river_m, 1))
        over(img, PAL["ink"], ra * 0.85)

    # Water
    wd = -signed_distance(water_m)
    depth = np.clip(wd / (60 * K), 0, 1)[..., None]
    water_col = PAL["water"] * (1 - depth) + PAL["water_deep"] * depth
    water_col = water_col * (1 + 0.05 * value_noise(cv_.shape, 50 * K, 21))[..., None]
    peb = pebble_pattern(water_m, 40 * K, 5)
    water_col = water_col * (1 - 0.55 * peb[..., None]) + PAL["water_line"] * 0.55 * peb[..., None]
    wa = blur(water_m, 0.6)
    over(img, water_col, wa)
    rim = np.clip(1 - np.abs(wd - 4 * K) / (3 * K), 0, 1) * (water_m > 0.5) * (land_m > 0.5).astype(np.float32)
    rim = blur(np.clip(1 - np.abs(wd - 4.5 * K) / (2.8 * K), 0, 1) * (water_m > 0.5), 1.0)
    shore = blur((land_m > 0.5).astype(np.float32), 6 * K) > 0.02
    over(img, PAL["water_rim"], rim * 0.75 * shore)
    land_edge = stroke(land_m, 2.6 * K) * (world_m > 0.5)
    river_edge = stroke(river_m, 2.0 * K) * (land_m > 0.5) * (1 - (wd > 1))
    over(img, PAL["ink"], np.clip(land_edge + river_edge, 0, 1))

    # Bridges
    br = (path_m > 0.5) & (water_m > 0.5) & (land_m > 0.5)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(br.astype(np.uint8), connectivity=8)
    small = np.zeros(n, bool)
    small[1:] = stats[1:, cv2.CC_STAT_AREA] < 120 * K * K  # skip roads along rivers
    br = small[lab]
    br = cv2.dilate(br.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32) * (water_m > 0.5)
    over(img, PAL["wood"], blur(br, 0.6))
    over(img, PAL["ink"], stroke(br, 1.4 * K) * (water_m > 0.5) * 0.9)

    # Big buildings
    core = gpd.GeoSeries([box(-79.418, 43.638, -79.36, 43.668)], crs=4326).to_crs(CRS).iloc[0]
    core = affinity.rotate(core, ANG, origin=d["origin"])
    bl = bl[(bl.area > 6000) | bl.intersects(core)]
    if transit:
        bl = bl.iloc[:0]
    pil = to_pil(img)
    bd = ImageDraw.Draw(pil)
    roof_px = []
    for g in bl.geometry:
        if g is None or g.is_empty:
            continue
        g = max(getattr(g, "geoms", [g]), key=lambda p: p.area).simplify(RES * 0.4)
        c, r = cv_.inv * np.asarray(g.exterior.coords).T
        cx, cy = np.mean(c), np.mean(r)
        if not (0 <= cx < W and 0 <= cy < H) or land_m[int(cy), int(cx)] < 0.5 or water_m[int(cy), int(cx)] > 0.5:
            continue
        roof_px.append((g, c, r))
    shadow = Image.new("L", (W, H), 0)
    sd_ = ImageDraw.Draw(shadow)
    for g, c, r in roof_px:
        sd_.polygon([(x + 1.5 * K, y + 1.5 * K) for x, y in zip(c, r)], fill=150)
    sh = blur(np.asarray(shadow, np.float32) / 255, 1.2 * K)
    base = np.asarray(pil, np.float32)[..., :3] / 255
    over(base, PAL["ink"], sh * 0.45)
    pil = to_pil(base)
    bd = ImageDraw.Draw(pil)
    lw = max(1, int(1.1 * K))
    rng = np.random.default_rng(2)
    for g, c, r in roof_px:
        col = tuple(int(v * 255) for v in (PAL["roof"] * rng.uniform(0.92, 1.08)).clip(0, 1)) + (255,)
        bd.polygon(list(zip(c, r)), fill=col, outline=(90, 36, 16, 255), width=lw)
        mrr = g.minimum_rotated_rectangle
        if mrr.geom_type == "Polygon":
            q = np.asarray(mrr.exterior.coords)[:4]
            e1, e2 = q[1] - q[0], q[2] - q[1]
            if np.hypot(*e1) < np.hypot(*e2):
                a, b = (q[0] + q[1]) / 2, (q[2] + q[3]) / 2
            else:
                a, b = (q[1] + q[2]) / 2, (q[3] + q[0]) / 2
            (ax, bx), (ay, by) = cv_.inv * np.array([[a[0], b[0]], [a[1], b[1]]])
            if np.hypot(bx - ax, by - ay) > 6 * K:
                bd.line([(ax, ay), (bx, by)], fill=(151, 68, 15, 255), width=lw)
    img = np.asarray(pil, np.float32)[..., :3] / 255

    # Trees
    nat = cv2.erode((natural > 0.5).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32)
    nat *= (water_m < 0.5) * (land_m > 0.5)
    pk = parks.astype(np.float32) * (water_m < 0.5) * (land_m > 0.5) * (path_m < 0.3)
    hood = ((lu_r == code["Neighbourhoods"]) & (path_m < 0.3) & (water_m < 0.5)).astype(np.float32)
    trees = np.concatenate([
        place_trees(nat, 9.5 * K, 0.95, 6.8 * K, 1),
        place_trees(pk, 15 * K, 0.35, 6.0 * K, 2),
        place_trees(hood, 30 * K, 0.04, 5.0 * K, 3, jitter=0.5),
    ])
    print(f"{len(trees)} trees")
    trgb, ta = draw_trees(cv_.shape, trees)
    canopy = (ta > 0.5).astype(np.float32)
    tshadow = blur(np.roll(np.roll(canopy, int(3 * K), 0), int(2 * K), 1), 2 * K)
    over(img, PAL["ink"], tshadow * 0.35 * (land_m > 0.5))
    over(img, trgb / np.maximum(ta[..., None], 1e-3), ta)
    over(img, PAL["ink"], stroke(canopy, 1.8 * K) * 0.9)

    # Scarborough Bluffs hachures
    origin = d["origin"]
    bluff_box = gpd.GeoSeries([box(-79.262, 43.695, -79.15, 43.79)], crs=4326).to_crs(CRS).iloc[0]
    bluff_box = affinity.rotate(bluff_box, ANG, origin=origin)
    shore_g = shapely.union_all(cl.loc[cl.FEATURE_CODE_DESC == "Major Shoreline", "geometry"].tolist()).intersection(bluff_box)
    pil = to_pil(img)
    pd_ = ImageDraw.Draw(pil)
    rng = np.random.default_rng(9)
    for pts in cv_.line_coords(shore_g) if not shore_g.is_empty else []:
        seg = np.diff(pts, axis=0)
        L = np.hypot(seg[:, 0], seg[:, 1])
        cum = np.concatenate([[0], np.cumsum(L)])
        for t in np.arange(0, cum[-1], 4.5 * K):
            i = min(np.searchsorted(cum, t) - 1, len(seg) - 1)
            if L[i] < 1e-6:
                continue
            p = pts[i] + seg[i] * (t - cum[i]) / L[i]
            n = np.array([-seg[i, 1], seg[i, 0]]) / L[i]
            probe = p + n * 8 * K
            if not (0 <= probe[0] < W and 0 <= probe[1] < H) or land_m[int(probe[1]), int(probe[0])] < 0.5:
                n = -n
            ln = rng.uniform(7, 15) * K
            pd_.line([tuple(p + n * 2 * K), tuple(p + n * ln)], fill=(90, 36, 16, 255), width=max(1, int(1.6 * K)))

    # Paper grain
    img = np.asarray(pil, np.float32)[..., :3] / 255
    grain = paper_grain(cv_.shape, 4)
    inside = np.clip(glow + world_m, 0, 1)[..., None]
    img = img * (1 + (grain[..., None] - 1) * inside)
    vign = np.clip(-signed_distance(world_m) / (400 * K), 0, 1)
    img *= (1 + 0.06 * vign)[..., None]

    pil = to_pil(img)
    alpha = np.maximum(glow, blur(world_m, 0.6))
    pil.putalpha(Image.fromarray((alpha * 255).astype(np.uint8)))
    dr = ImageDraw.Draw(pil)
    P = lambda lon, lat: cv_.px(*lonlat(origin, lon, lat))
    if transit:
        return dict(pil=pil, cv=cv_, d=d, P=P, W=W, H=H, top=top, side=side, world_m=world_m, land_m=land_m,
                    water_m=water_m, origin=origin)

    # Landmarks
    castle_icon(dr, *P(-79.4094, 43.6780), 26 * K)
    tower_icon(dr, *P(-79.3871, 43.6426), 30 * K)

    # Former municipalities
    fm = d["fm"]
    for name, g in zip(fm.AREA_NAME, fm.geometry):
        p = g.representative_point() if name not in ("TORONTO",) else None
        if name == "TORONTO":
            x, y = P(-79.405, 43.665)
            label = "OLD TORONTO"
        elif name == "YORK":
            x, y = P(-79.475, 43.688)
            label = "YORK"
        elif name == "EAST YORK":
            x, y = P(-79.335, 43.700)
            label = "EAST YORK"
        else:
            x, y = cv_.px(p.x, p.y)
            label = name
        size = 46 if name in ("SCARBOROUGH", "NORTH YORK", "ETOBICOKE") else 28
        draw_text(pil, label, (x, y), size * K, FONT_SERIF, spacing=0.12)

    small = [
        ("Lake Ontario", -79.36, 43.575, 84, (225, 240, 222)),
        ("Toronto Islands", -79.372, 43.611, 26, None),
        ("High Park", -79.463, 43.640, 26, None),
        ("Rouge Park", -79.175, 43.832, 28, None),
        ("Humber River", -79.520, 43.725, 24, None),
        ("Don Valley", -79.345, 43.718, 24, None),
        ("Scarborough Bluffs", -79.232, 43.712, 24, None),
        ("Casa Loma", -79.4094, 43.6738, 21, None),
        ("CN Tower", -79.3871, 43.6383, 21, None),
        ("Leslie Spit", -79.325, 43.622, 21, None),
        ("Downsview", -79.478, 43.742, 24, None),
        ("Toronto Zoo", -79.185, 43.817, 21, None),
    ]
    for label, lon, lat, sz, col in small:
        draw_text(pil, label, P(lon, lat), sz * K, FONT_SERIF, fill=col or (246, 231, 184))

    # Title banner
    cx = W / 2
    ty = 95 * K
    draw_text(pil, "TORONTO", (cx, ty), 120 * K, FONT_TITLE, fill=(236, 198, 64), stroke_fill=(70, 28, 10),
              stroke_w=int(7 * K), spacing=0.06)
    draw_text(pil, "~ The Land Beside the Great Lake ~", (cx, ty + 92 * K), 30 * K, FONT_SERIF)
    tri = ImageDraw.Draw(pil)
    for sx in (-1, 1):
        triforce(tri, cx + sx * 330 * K, ty - 4 * K, 26 * K, (236, 198, 64, 255), (70, 28, 10, 255), max(1, int(2 * K)))

    legend(pil, cx, ty + 195 * K, K * 1.6)
    compass(pil, W - 330 * K, H - 470 * K, 190 * K, north_angle(ANG, origin))

    # Scale bar (5 km)
    sx0, sy0 = W - 580 * K, H - 120 * K
    seg = 1000 / RES
    for i in range(5):
        fill = (246, 231, 184, 255) if i % 2 == 0 else (196, 147, 0, 255)
        dr.rectangle([sx0 + i * seg, sy0, sx0 + (i + 1) * seg, sy0 + 26 * K], fill=fill, outline=(40, 15, 5, 255),
                     width=max(2, int(3 * K)))
    for i in (0, 5):
        draw_text(pil, f"{i}", (sx0 + i * seg, sy0 + 58 * K), 34 * K, FONT_SERIF)
    draw_text(pil, "5 km", (sx0 + 2.5 * seg, sy0 - 38 * K), 44 * K, FONT_SERIF)

    out = OUT / ("toronto_overworld.png" if RES == 10 else f"toronto_overworld_{int(RES)}m.png")
    pil.save(out, optimize=True)
    print("wrote", out)


if __name__ == "__main__":
    main()
