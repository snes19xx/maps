"""Downtown Toronto in the style of the Ocarina of Time town maps.

Usage: downtown.py [RES]   (metres per pixel, default 0.9)
"""
import pickle
import sys

import cv2
import geopandas as gpd
import numpy as np
import pyogrio
from PIL import Image, ImageDraw
from shapely import affinity
from shapely.geometry import Point, box
from zelda_common import (DATA, FONT_SERIF, FONT_TITLE, OUT, PAL, Canvas, blur,
                          draw_text, font, hexrgb, over, paper_grain,
                          pebble_pattern, signed_distance, stroke, to_pil,
                          value_noise, warp, wobble_field)

RES = float(sys.argv[1]) if len(sys.argv) > 1 else 0.9
K = 0.9 / RES
ANG = -17.0
CRS = 26917
CENTER = (-79.3835, 43.6450)
HALF_W, HALF_H = 1900, 1250  # metres, in the rotated frame
CACHE = OUT / "_cache"
CACHE.mkdir(exist_ok=True)

STREET_W = {"Expressway": 0, "Expressway Ramp": 9, "Major Arterial": 22, "Minor Arterial": 17, "Collector": 14,
            "Local": 11, "Laneway": 5, "Access Road": 7, "Pending": 8, "Busway": 8, "Other": 6}
YARD = hexrgb("#8d5c2a")
GRASS = hexrgb("#b1ad4c")


def load():
    f = CACHE / "downtown.pkl"
    if f.exists():
        return pickle.loads(f.read_bytes())
    print("reading source data (first run only)...")
    c = gpd.GeoSeries([Point(*CENTER)], crs=4326).to_crs(CRS).iloc[0]
    r = np.hypot(HALF_W, HALF_H) + 300
    area = box(c.x - r, c.y - r, c.x + r, c.y + r)
    bbox4326 = gpd.GeoSeries([area], crs=CRS).to_crs(4326).total_bounds
    rot = lambda gs: gs.rotate(ANG, origin=c)

    def read(path, **kw):
        g = pyogrio.read_dataframe(DATA / path, bbox=tuple(bbox4326), **kw)
        g = g.to_crs(CRS)
        g = g[g.intersects(area)].copy()
        g["geometry"] = rot(g.geometry)
        return g

    cl = read("Streets/Centreline-4326.gpkg", columns=["FEATURE_CODE_DESC", "LINEAR_NAME_FULL"])
    bl = read("Buildings/building_outlines/Building Outlines - 4326.shp", columns=[])
    gs = read("OpenSpace/Green Spaces - 4326.geojson", columns=["AREA_CLASS", "AREA_NAME"])
    bnd = gpd.read_file(DATA / "Boundaries/boundary/Boundary.shp").to_crs(CRS)
    land = bnd.loc[bnd.NAME == "Toronto", "geometry"].iloc[0].intersection(area)
    d = dict(center=c, cl=cl, bl=bl, gs=gs, land=affinity.rotate(land, ANG, origin=c))
    f.write_bytes(pickle.dumps(d))
    return d


def lines_mask(cv_, geoms, width_px, mask=None):
    m = np.zeros(cv_.shape, np.float32) if mask is None else mask
    for g in geoms:
        for pts in cv_.line_coords(g):
            cv2.polylines(m, [np.round(pts * 16).astype(np.int32)], False, 1.0, max(1, int(round(width_px))),
                          cv2.LINE_AA, 4)
    return m


def roof(d, poly, cv_, rng, lw, base_col=None, lt_col=None, dk=(120, 52, 14, 255)):
    """Orange roof: ridge plus hatching, or a pyramid for compact footprints."""
    c, r = cv_.inv * np.asarray(poly.exterior.coords).T
    pts = list(zip(c, r))
    tone = rng.uniform(0.9, 1.08)
    base_col = PAL["roof"] if base_col is None else base_col
    lt_col = PAL["roof_lt"] if lt_col is None else lt_col
    base = tuple(int(v * 255) for v in (base_col * tone).clip(0, 1)) + (255,)
    lt = tuple(int(v * 255) for v in (lt_col * tone).clip(0, 1)) + (255,)
    ink = (90, 36, 16, 255)
    d.polygon(pts, fill=base)

    mrr = poly.minimum_rotated_rectangle
    if mrr.geom_type != "Polygon":
        d.polygon(pts, outline=ink, width=lw)
        return
    q = np.asarray(mrr.exterior.coords)[:4]
    qc, qr = cv_.inv * q.T
    q = np.stack([qc, qr], 1)
    e1, e2 = np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[1])
    if e1 < e2:
        q = np.roll(q, -1, axis=0)
        e1, e2 = e2, e1
    # q[0]->q[1] is the long side now
    ctr = q.mean(0)
    rect_like = poly.area / max(mrr.area, 1e-6) > 0.82
    short = e2
    if rect_like and e1 / max(short, 1e-6) < 1.35:
        # pyramid roof, lit upper left
        for i in range(4):
            a, b = q[i], q[(i + 1) % 4]
            face_mid = (a + b) / 2 - ctr
            col = lt if (face_mid[0] + face_mid[1]) < 0 else base
            d.polygon([tuple(a), tuple(b), tuple(ctr)], fill=col)
            d.line([tuple(a), tuple(ctr)], fill=dk, width=lw)
    elif rect_like:
        # hip roof, ridge on long axis
        u = (q[1] - q[0]) / e1
        ra = ctr - u * (e1 / 2 - short / 2)
        rb = ctr + u * (e1 / 2 - short / 2)
        side_a = [tuple(q[0]), tuple(q[1]), tuple(rb), tuple(ra)]
        d.polygon(side_a, fill=lt)
        for a, b in ((q[0], ra), (q[1], rb), (q[2], rb), (q[3], ra)):
            d.line([tuple(a), tuple(b)], fill=dk, width=lw)
        d.line([tuple(ra), tuple(rb)], fill=dk, width=lw)
        hatch(d, q, u, e1, short, dk, rng, lw)
    else:
        # irregular footprint: hatching only
        u = (q[1] - q[0]) / e1
        hatch(d, q, u, e1, short, dk, rng, lw, poly_px=np.array(pts))
    d.polygon(pts, outline=ink, width=lw)


def hatch(d, q, u, e1, short, col, rng, lw, poly_px=None):
    """Short shingle strokes across the slope."""
    v = np.array([-u[1], u[0]])
    n = int(e1 * short / 260) + 1
    for _ in range(min(n, 40)):
        t = rng.uniform(0.1, 0.9) * e1
        s = rng.uniform(0.12, 0.88) * short
        p = q[0] + u * t + v * s * np.sign(np.dot(q[3] - q[0], v))
        L = rng.uniform(4, 10)
        a, b = p - v * L / 2, p + v * L / 2
        if poly_px is not None and cv2.pointPolygonTest(poly_px.astype(np.float32), tuple(map(float, p)), False) < 0:
            continue
        d.line([tuple(a), tuple(b)], fill=col, width=max(1, lw - 1))


def rotated_label(pil, text, xy, size, angle, fill=(246, 231, 184), stroke_fill=(90, 36, 16)):
    f = font(FONT_SERIF, size)
    sw = max(2, int(size * 0.12))
    w = int(f.getlength(text) + 4 * sw + 10)
    h = int(size * 1.8)
    tmp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(tmp).text((w / 2, h / 2), text, font=f, fill=fill, anchor="mm", stroke_width=sw,
                             stroke_fill=stroke_fill)
    tmp = tmp.rotate(angle, expand=True, resample=Image.BICUBIC)
    pil.alpha_composite(tmp, (int(xy[0] - tmp.size[0] / 2), int(xy[1] - tmp.size[1] / 2)))


def main():
    d = load()
    c, cl, bl, gs, land = d["center"], d["cl"], d["bl"], d["gs"], d["land"]
    frame = box(c.x - HALF_W, c.y - HALF_H, c.x + HALF_W, c.y + HALF_H)
    side, top = int(150 * K), int(300 * K)
    cv_ = Canvas((c.x - HALF_W, c.y - HALF_H, c.x + HALF_W, c.y + HALF_H + (top - side) * RES), RES, side)
    H, W = cv_.shape
    print(f"canvas {W}x{H} at {RES} m/px")

    dx, dy = wobble_field(cv_.shape, 17, 3.0 * K, 1.2 * K)
    # ragged playable area
    world_g = frame.buffer(-120).buffer(120)
    world_m = warp(cv_.burn([world_g]), dx * 2, dy * 2)
    land_m = warp(cv_.burn([land]), dx, dy) * (world_m > 0.5)
    water_m = ((world_m > 0.5) & (land_m < 0.5)).astype(np.float32)

    img = np.empty((H, W, 3), np.float32)
    img[:] = PAL["gold"]
    glow = blur((signed_distance(world_m) < 26 * K).astype(np.float32), 26 * K)
    glow = np.clip(np.clip(glow * 1.5, 0, 1) * (1 + 0.15 * value_noise(cv_.shape, 50 * K, 3)), 0, 1)
    backdrop = img.copy()

    # Yards between streets
    occupied = cv_.burn(bl.geometry)
    for feat in ("Major Arterial", "Minor Arterial", "Collector", "Local", "Laneway"):
        lines_mask(cv_, cl.loc[cl.FEATURE_CODE_DESC == feat, "geometry"], 8 / RES, occupied)
    far = cv2.distanceTransform((occupied < 0.5).astype(np.uint8), cv2.DIST_L2, 5) * RES
    open_ = blur(np.clip((far - 22) / 18, 0, 1), 3 * K)[..., None]
    yard = YARD * (1 - open_) + PAL["field"] * open_
    yard = yard * (1 + 0.08 * value_noise(cv_.shape, 60 * K, 4, octaves=3))[..., None]
    over(img, yard, blur(land_m, 0.6))

    # Parks and squares
    park_g = gs[~gs.AREA_CLASS.isin(["Civic Centre Square", "Traffic Island", "OTHER_ROAD", "Boulevard"])].geometry
    sq_g = gs[gs.AREA_CLASS.isin(["Civic Centre Square"])].geometry
    park_m = warp(cv_.burn(park_g), dx * .5, dy * .5) * (land_m > 0.5)
    grass = GRASS * (1 + 0.06 * value_noise(cv_.shape, 30 * K, 6, octaves=3))[..., None]
    over(img, grass, blur(park_m, 0.7))

    # Streets
    street_m = np.zeros(cv_.shape, np.float32)
    for feat, wm in STREET_W.items():
        if wm:
            lines_mask(cv_, cl.loc[cl.FEATURE_CODE_DESC == feat, "geometry"], wm / RES, street_m)
    lines_mask(cv_, cl.loc[cl.FEATURE_CODE_DESC.isin(["Walkway", "Trail"]), "geometry"], 3.5 / RES, street_m)
    street_m = np.clip(street_m + cv_.burn(sq_g), 0, 1)
    street_m = warp(street_m, dx * .3, dy * .3) * (land_m > 0.5)
    street = PAL["sand"] * (1 + 0.05 * value_noise(cv_.shape, 20 * K, 8, octaves=3))[..., None]
    over(img, PAL["ink"], stroke(street_m, 1.6 * K, offset=0.8 * K) * 0.55 * (land_m > 0.5))
    over(img, street, blur(street_m, 0.7))

    # Rail corridor
    rails = cl.loc[cl.FEATURE_CODE_DESC.isin(["Major Railway", "Minor Railway"]), "geometry"]
    bed = lines_mask(cv_, rails, 9 / RES) * (land_m > 0.5)
    over(img, hexrgb("#a28a5a"), blur(bed, 1.0))
    pil = to_pil(img)
    dr = ImageDraw.Draw(pil)
    lw = max(1, int(1.6 * K))
    for g in rails:
        for pts in cv_.line_coords(g):
            seg = np.diff(pts, axis=0)
            L = np.hypot(seg[:, 0], seg[:, 1])
            cum = np.concatenate([[0], np.cumsum(L)])
            for t in np.arange(0, cum[-1], 4.2 * K):
                i = min(np.searchsorted(cum, t) - 1, len(seg) - 1)
                if L[i] < 1e-6:
                    continue
                p = pts[i] + seg[i] * (t - cum[i]) / L[i]
                n = np.array([-seg[i, 1], seg[i, 0]]) / L[i]
                dr.line([tuple(p - n * 3.2 * K), tuple(p + n * 3.2 * K)], fill=(110, 70, 35, 255), width=lw)
            for off in (-1.6 * K, 1.6 * K):
                nrm = np.zeros_like(pts)
                if len(pts) > 1:
                    s_ = np.gradient(pts, axis=0)
                    s_ /= np.maximum(np.hypot(s_[:, 0], s_[:, 1]), 1e-6)[:, None]
                    nrm = np.stack([-s_[:, 1], s_[:, 0]], 1)
                dr.line([tuple(p) for p in pts + nrm * off], fill=(70, 50, 40, 255), width=max(1, int(1.1 * K)))
    img = np.asarray(pil, np.float32)[..., :3] / 255

    # Water
    wd = -signed_distance(water_m)
    depth = np.clip(wd / (120 * K), 0, 1)[..., None]
    water_col = PAL["water"] * (1 - depth) + PAL["water_deep"] * depth
    peb = pebble_pattern(water_m, 70 * K, 12)
    water_col = water_col * (1 - 0.55 * peb[..., None]) + PAL["water_line"] * 0.55 * peb[..., None]
    over(img, water_col, blur(water_m, 0.6))
    rim = blur(np.clip(1 - np.abs(wd - 8 * K) / (5 * K), 0, 1) * (water_m > 0.5), 1.5)
    over(img, PAL["water_rim"], rim * 0.7)
    over(img, PAL["ink"], stroke(land_m, 3.2 * K) * (world_m > 0.5))

    # Ferry routes
    pil = to_pil(img)
    dr = ImageDraw.Draw(pil)
    for g in cl.loc[cl.FEATURE_CODE_DESC == "Ferry Route", "geometry"]:
        for pts in cv_.line_coords(g):
            seg = np.diff(pts, axis=0)
            L = np.hypot(seg[:, 0], seg[:, 1])
            cum = np.concatenate([[0], np.cumsum(L)])
            for t in np.arange(0, cum[-1] - 8 * K, 16 * K):
                def at(tt):
                    i = min(np.searchsorted(cum, tt) - 1, len(seg) - 1)
                    return pts[i] + seg[i] * (tt - cum[i]) / max(L[i], 1e-6)
                dr.line([tuple(at(t)), tuple(at(t + 8 * K))], fill=(246, 231, 184, 255), width=max(2, int(2.5 * K)))

    # Building shadows, then roofs
    polys = []
    for g in bl.geometry:
        if g is None or g.is_empty or not g.intersects(world_g):
            continue
        for p in getattr(g, "geoms", [g]):
            if p.area > 12:
                polys.append(p.simplify(0.35))
    print(f"{len(polys)} buildings")
    sh = Image.new("L", (W, H), 0)
    sd_ = ImageDraw.Draw(sh)
    off = 4 * K
    for p in polys:
        cc, rr = cv_.inv * np.asarray(p.exterior.coords).T
        sd_.polygon([(x + off, y + off) for x, y in zip(cc, rr)], fill=255)
    shade = blur(np.asarray(sh, np.float32) / 255, 2.5 * K)
    img = np.asarray(pil, np.float32)[..., :3] / 255
    over(img, hexrgb("#3a1a08"), shade * 0.5 * (water_m < 0.5))
    pil = to_pil(img)
    dr = ImageDraw.Draw(pil)
    rng = np.random.default_rng(1)
    for p in sorted(polys, key=lambda p: p.area, reverse=True):
        roof(dr, p, cv_, rng, max(1, int(1.6 * K)))

    # Trees in parks
    img = np.asarray(pil, np.float32)[..., :3] / 255
    from overworld import draw_trees, place_trees
    bmask = np.asarray(sh, np.float32) > 0
    pk = cv2.erode(((park_m > 0.5) & ~bmask & (street_m < 0.5)).astype(np.uint8), np.ones((5, 5), np.uint8))
    trees = place_trees(pk.astype(np.float32), 22 * K, 0.55, 8.5 * K, 3)
    trgb, ta = draw_trees(cv_.shape, trees)
    canopy = (ta > 0.5).astype(np.float32)
    over(img, PAL["ink"], blur(np.roll(np.roll(canopy, int(4 * K), 0), int(3 * K), 1), 2.5 * K) * 0.4)
    over(img, trgb / np.maximum(ta[..., None], 1e-3), ta)
    over(img, PAL["ink"], stroke(canopy, 1.8 * K) * 0.9)

    # Gardiner, drawn over everything
    gard = cl.loc[cl.FEATURE_CODE_DESC == "Expressway", "geometry"]
    deck = lines_mask(cv_, gard, 24 / RES) * (world_m > 0.5)
    over(img, hexrgb("#3a1a08"), blur(np.roll(np.roll(deck, int(6 * K), 0), int(4 * K), 1), 4 * K) * 0.45)
    over(img, hexrgb("#c9ad6e"), blur(deck, 0.7))
    over(img, PAL["ink"], stroke(deck, 2.4 * K) * (world_m > 0.5))
    lane = lines_mask(cv_, gard, 1.2 * K) * (deck > 0.5)
    over(img, hexrgb("#efe0b0"), lane * 0.7)

    # Clip to map area
    wa = blur(world_m, 0.8)[..., None]
    img = img * wa + backdrop * (1 - wa)

    # Grain
    grain = paper_grain(cv_.shape, 9)
    inside = np.clip(glow + world_m, 0, 1)[..., None]
    img = img * (1 + (grain[..., None] - 1) * inside)
    pil = to_pil(img)
    pil.putalpha(Image.fromarray((np.maximum(glow, blur(world_m, 0.6)) * 255).astype(np.uint8)))

    # Street names, on longest segment
    named = cl[cl.FEATURE_CODE_DESC.isin(["Major Arterial", "Minor Arterial", "Collector"])].copy()
    named = named[named.LINEAR_NAME_FULL.notna()]
    inner = frame.buffer(-180)
    want = ["Yonge St", "Bay St", "University Ave", "Spadina Ave", "Bathurst St", "Jarvis St", "Church St",
            "Queen St W", "Queen St E", "King St W", "King St E", "Front St W", "Front St E", "Dundas St W",
            "Dundas St E", "Richmond St W", "Adelaide St W", "Queens Quay W", "Queens Quay E", "Lake Shore Blvd W",
            "Lake Shore Blvd E", "College St", "Sherbourne St", "Parliament St", "John St", "Simcoe St"]
    for name in want:
        segs = named.loc[named.LINEAR_NAME_FULL == name, "geometry"]
        segs = [s.intersection(inner) for s in segs]
        segs = [s for s in segs if not s.is_empty and s.length > 60]
        if not segs:
            continue
        s = max(segs, key=lambda g: g.length)
        s = max(getattr(s, "geoms", [s]), key=lambda g: g.length)
        mid = s.interpolate(0.5, normalized=True)
        a, b = s.interpolate(0.4, normalized=True), s.interpolate(0.6, normalized=True)
        ang = np.degrees(np.arctan2(b.y - a.y, b.x - a.x))
        if ang > 90:
            ang -= 180
        if ang < -90:
            ang += 180
        rotated_label(pil, name.replace(" St ", " St. ").replace(" St", " St.") if name.endswith(" St") else name,
                      cv_.px(mid.x, mid.y), 27 * K, ang)

    # Landmarks
    lm = [("CN Tower", -79.3871, 43.6418), ("Rogers Centre", -79.3891, 43.6414 - 0.0003),
          ("Union Station", -79.3806, 43.6453), ("City Hall", -79.3841, 43.6534),
          ("St. Lawrence Market", -79.3716, 43.6487), ("Harbourfront", -79.3830, 43.6388),
          ("Toronto Harbour", -79.3790, 43.6345), ("Billy Bishop Airport", -79.3962, 43.6285),
          ("Kensington", -79.4005, 43.6545), ("Distillery", -79.3596, 43.6503),
          ("Fort York", -79.4035, 43.6392), ("Toronto Islands", -79.3800, 43.6225)]
    for label, lon, lat in lm:
        p = gpd.GeoSeries([Point(lon, lat)], crs=4326).to_crs(CRS).iloc[0]
        p = affinity.rotate(p, ANG, origin=c)
        x, y = cv_.px(p.x, p.y)
        if 0 < x < W and 0 < y < H and world_m[int(y), int(x)] > 0.5:
            draw_text(pil, label, (x, y), 30 * K, FONT_SERIF, fill=(255, 240, 200))

    cx = W / 2
    draw_text(pil, "OLD TORONTO", (cx, top * 0.42), 110 * K, FONT_TITLE, fill=(236, 198, 64),
              stroke_fill=(70, 28, 10), stroke_w=int(7 * K), spacing=0.05)

    dr = ImageDraw.Draw(pil)

    # 500 m scale bar
    seg = 100 / RES
    sx0, sy0 = W - 90 * K - 5 * seg, H - 100 * K
    for i in range(5):
        fill = (246, 231, 184, 255) if i % 2 == 0 else (196, 147, 0, 255)
        dr.rectangle([sx0 + i * seg, sy0, sx0 + (i + 1) * seg, sy0 + 32 * K], fill=fill, outline=(40, 15, 5, 255),
                     width=max(2, int(3 * K)))
    draw_text(pil, "500 m", (sx0 - 24 * K, sy0 + 16 * K), 50 * K, FONT_SERIF, anchor="rm")

    out = OUT / ("toronto_downtown.png" if RES == 0.9 else f"toronto_downtown_{RES:g}m.png")
    pil.save(out, optimize=True)
    print("wrote", out)


if __name__ == "__main__":
    main()
