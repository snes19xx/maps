"""Toronto rapid transit on the Ocarina of Time overworld: GO, UP Express, TTC subway, LRT and streetcars.

Usage: transit.py [RES]   (metres per pixel, default 10)
"""
import pickle

import numpy as np
import overworld as ow
import pandas as pd
from PIL import Image, ImageDraw
from pyproj import Transformer
from shapely.geometry import LineString
from zelda_common import (DATA, FONT_SERIF, FONT_TITLE, OUT, PAL, blur,
                          draw_text, font, hexrgb, to_pil)

K = ow.K
T = DATA / "Transit"
CACHE = OUT / "_cache"
TO_UTM = Transformer.from_crs(4326, 26917, always_xy=True)

SUBWAY = {"1": "Line 1 Yonge-University", "2": "Line 2 Bloor-Danforth", "4": "Line 4 Sheppard",
          "5": "Line 5 Eglinton", "6": "Line 6 Finch West"}
STREETCARS = [str(n) for n in range(501, 513)]
GO_ORDER = ["LW", "MI", "KI", "BR", "RH", "ST", "LE"]
GO_NAMES = {"LW": "Lakeshore West", "MI": "Milton", "KI": "Kitchener", "BR": "Barrie", "RH": "Richmond Hill",
            "ST": "Stouffville", "LE": "Lakeshore East"}
UP_COLOR = "6b3f8c"
PEARSON = (-79.6133, 43.6822)
UNION = (-79.3806, 43.6452)


def _longest_shapes(shapes, trips, route_ids, per_route=1):
    """Longest GTFS shapes per route, as lon/lat arrays."""
    out = {}
    sub = trips[trips.route_id.isin(route_ids)][["route_id", "shape_id"]].drop_duplicates()
    pts = shapes[shapes.shape_id.isin(sub.shape_id)].sort_values(["shape_id", "shape_pt_sequence"])
    geoms = {sid: g[["shape_pt_lon", "shape_pt_lat"]].to_numpy() for sid, g in pts.groupby("shape_id")}
    for rid, grp in sub.groupby("route_id"):
        cands = [(len(geoms[s]), geoms[s]) for s in grp.shape_id if s in geoms]
        cands.sort(key=lambda t: -LineString(t[1]).length)
        out[rid] = [c[1] for c in cands[:per_route]]
    return out


def _rail_stops(feed, trips, route_ids):
    """Stops served by the given routes, read from stop_times in chunks."""
    tids = set(trips.loc[trips.route_id.isin(route_ids), "trip_id"])
    hits = []
    for ch in pd.read_csv(T / feed / "stop_times.txt", usecols=["trip_id", "stop_id"], dtype=str, chunksize=2_000_000):
        hits.append(ch[ch.trip_id.isin(tids)])
    st = pd.concat(hits).merge(trips[["trip_id", "route_id"]], on="trip_id")
    return st.groupby("stop_id").route_id.agg(lambda s: sorted(set(s))).reset_index()


def load():
    f = CACHE / "transit.pkl"
    if f.exists():
        return pickle.loads(f.read_bytes())
    print("reading GTFS (first run only)...")
    lines, stations = [], []

    ttc = T / "april_gtfs"
    r = pd.read_csv(ttc / "routes.txt", dtype={"route_id": str, "route_short_name": str})
    tr = pd.read_csv(ttc / "trips.txt", dtype={"route_id": str, "shape_id": str, "trip_id": str})
    sh = pd.read_csv(ttc / "shapes.txt", dtype={"shape_id": str})
    rail_ids = list(SUBWAY) + STREETCARS
    rid = r[r.route_short_name.isin(rail_ids)].set_index("route_short_name").route_id
    shp = _longest_shapes(sh, tr, rid.tolist(), per_route=6)
    for name, route in rid.items():
        color = r.loc[r.route_id == route, "route_color"].iloc[0]
        kind = "streetcar" if name in STREETCARS else ("lrt" if name in ("5", "6") else "subway")
        for g in shp.get(route, []):
            lines.append(dict(kind=kind, key=name, color=str(color), xy=g))
            if kind != "streetcar":
                break

    stops = pd.read_csv(ttc / "stops.txt", dtype={"stop_id": str})
    served = _rail_stops("april_gtfs", tr, rid[list(SUBWAY)].tolist())
    s = stops.merge(served, on="stop_id")
    s["station"] = s.stop_name.str.split(" - ").str[0].str.replace(r"\s+Station$", "", regex=True).str.strip()
    inv = {v: k for k, v in rid.items()}
    for name, g in s.groupby("station"):
        lns = sorted({inv[x] for rs in g.route_id for x in rs if x in inv})
        stations.append(dict(name=name, lon=g.stop_lon.mean(), lat=g.stop_lat.mean(), kind="ttc", lines=lns))

    go = T / "go_gtfs"
    gr = pd.read_csv(go / "routes.txt", dtype=str)
    gr = gr[gr.route_type == "2"]
    gt = pd.read_csv(go / "trips.txt", dtype=str)
    gs = pd.read_csv(go / "shapes.txt", dtype={"shape_id": str})
    gshp = _longest_shapes(gs, gt, gr.route_id.tolist())
    for _, row in gr.iterrows():
        for g in gshp.get(row.route_id, []):
            lines.append(dict(kind="go", key=row.route_short_name, color=row.route_color, xy=g))
    gstops = pd.read_csv(go / "stops.txt", dtype={"stop_id": str})
    gserved = _rail_stops("go_gtfs", gt, gr.route_id.tolist())
    code = gr.set_index("route_id").route_short_name
    for _, row in gstops.merge(gserved, on="stop_id").iterrows():
        nm = row.stop_name.replace(" GO", "").replace(" Station", "").strip()
        stations.append(dict(name=nm, lon=row.stop_lon, lat=row.stop_lat, kind="go",
                             lines=sorted({code[x] for x in row.route_id if x in code})))

    d = dict(lines=lines, stations=stations)
    f.write_bytes(pickle.dumps(d))
    return d


GO_DEST = {"LW": "Hamilton", "MI": "Milton", "KI": "Kitchener", "BR": "Barrie", "RH": "Richmond Hill",
           "ST": "Stouffville", "LE": "Oshawa", "UP": "Pearson Airport"}
GO_OFFSET = {"LW": -1.5, "MI": -0.5, "KI": 0.5, "UP": 1.5, "BR": 2.5, "LE": -1.0, "ST": 0.0, "RH": 1.0}
INK = (90, 36, 16, 255)
CREAM = (246, 231, 184, 255)


def tone(hexcol):
    c = hexrgb(hexcol) * 0.86 + hexrgb("#7a5a30") * 0.14
    return tuple(int(v * 255) for v in np.clip(c, 0, 1)) + (255,)


def to_px(base, lonlat):
    x, y = TO_UTM.transform(lonlat[:, 0], lonlat[:, 1])
    o, a = base["origin"], np.radians(ow.ANG)
    dx, dy = x - o.x, y - o.y
    xr = o.x + dx * np.cos(a) - dy * np.sin(a)
    yr = o.y + dx * np.sin(a) + dy * np.cos(a)
    c, r = base["cv"].inv * (xr, yr)
    return np.stack([np.asarray(c), np.asarray(r)], 1)


def from_union(px, union_px):
    return px if np.hypot(*(px[0] - union_px)) <= np.hypot(*(px[-1] - union_px)) else px[::-1]


def offset(px, dist):
    if abs(dist) < 0.01:
        return [px]
    g = LineString(px).offset_curve(dist, join_style="round")
    return [np.asarray(p.coords) for p in getattr(g, "geoms", [g]) if len(p.coords) > 1]


def stroke_line(dr, px, color, width, casing):
    pts = [tuple(p) for p in px]
    if casing:
        dr.line(pts, fill=INK, width=int(width + 2 * casing), joint="curve")
    dr.line(pts, fill=color, width=int(width), joint="curve")


def exit_point(px, inside):
    """Last point before the line leaves the map, walking out from its start."""
    h, w = inside.shape
    was_in, last = False, None
    for i, (x, y) in enumerate(px):
        ok = 0 <= x < w and 0 <= y < h and inside[int(y), int(x)]
        if ok:
            was_in, last = True, i
        elif was_in:
            return last
    return None


def legend_rows(pil, right, bottom, rows, k):
    """Legend panel anchored by its bottom-right corner."""
    d = ImageDraw.Draw(pil)
    f = font(FONT_SERIF, 24 * k)
    sw, gap, rowh = 60 * k, 40 * k, 50 * k
    widths = [[sw + 12 * k + f.getlength(lbl) for lbl, *_ in row] for row in rows]
    total = max(sum(w) + gap * (len(w) - 1) for w in widths)
    pad = 34 * k
    h = rowh * len(rows) + 26 * k
    cx, cy = right - total / 2 - pad, bottom - h / 2
    d.rounded_rectangle([cx - total / 2 - pad, cy - h / 2, cx + total / 2 + pad, cy + h / 2], radius=14 * k,
                        fill=(236, 220, 160, 245), outline=(196, 147, 0, 255), width=max(1, int(4 * k)))
    d.rounded_rectangle([cx - total / 2 - pad + 7 * k, cy - h / 2 + 7 * k, cx + total / 2 + pad - 7 * k,
                         cy + h / 2 - 7 * k], radius=10 * k, outline=INK, width=max(1, int(1.2 * k)))
    for ri, (row, ws) in enumerate(zip(rows, widths)):
        y = cy - h / 2 + 13 * k + rowh * (ri + 0.5)
        x = cx - (sum(ws) + gap * (len(ws) - 1)) / 2
        for (lbl, kind, col, wpx), wd in zip(row, ws):
            if kind == "line":
                stroke_line(d, [(x, y), (x + sw, y)], col, wpx, 2 * k)
            elif kind == "gobundle":
                n = len(col)
                for j, cj in enumerate(col):
                    yy = y + (j - (n - 1) / 2) * 6 * k
                    stroke_line(d, [(x, yy), (x + sw, yy)], cj, 5 * k, 1.2 * k)
            elif kind == "station":
                r = 9 * k
                d.ellipse([x + sw / 2 - r, y - r, x + sw / 2 + r, y + r], fill=CREAM, outline=INK, width=int(3 * k))
            elif kind == "interchange":
                r = 12 * k
                d.ellipse([x + sw / 2 - r, y - r, x + sw / 2 + r, y + r], fill=CREAM, outline=INK, width=int(4 * k))
                d.ellipse([x + sw / 2 - r * .45, y - r * .45, x + sw / 2 + r * .45, y + r * .45], fill=(196, 147, 0, 255))
            elif kind == "go":
                r = 9 * k
                d.rounded_rectangle([x + sw / 2 - r, y - r, x + sw / 2 + r, y + r], radius=3 * k, fill=CREAM,
                                    outline=tone("3e7f34"), width=int(4 * k))
            d.text((x + sw + 12 * k, y), lbl, font=f, fill=INK, anchor="lm")
            x += wd + gap


def main():
    data = load()
    base = ow.main(transit=True, lake_reach=3500)
    pil, W, H = base["pil"], base["W"], base["H"]
    land, water, world = base["land_m"] > 0.5, base["water_m"] > 0.5, base["world_m"]

    # Fade the base map
    arr = np.asarray(pil, np.float32) / 255
    rgb, a = arr[..., :3], arr[..., 3:]
    wl = blur(land.astype(np.float32), 1)[..., None]
    ww = blur(water.astype(np.float32), 1)[..., None]
    rgb = rgb * (1 - 0.32 * wl) + hexrgb("#efe2b0") * 0.32 * wl
    rgb = rgb * (1 - 0.15 * ww) + hexrgb("#bfd8c4") * 0.15 * ww
    pil = Image.fromarray((np.dstack([rgb, a]) * 255).clip(0, 255).astype(np.uint8), "RGBA")

    union_px = to_px(base, np.array([UNION]))[0]
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer)
    lines = data["lines"]
    inside = world > 0.5
    exits = []

    for ln in (l for l in lines if l["kind"] == "streetcar"):
        stroke_line(dr, to_px(base, ln["xy"]), tone(ln["color"]), 4 * K, 1.5 * K)

    go = {l["key"]: l for l in lines if l["kind"] == "go"}
    if "KI" in go:
        ki = go["KI"]["xy"]
        ki = ki if np.hypot(*(ki[0] - UNION)) < np.hypot(*(ki[-1] - UNION)) else ki[::-1]
        cut = np.argmax(ki[:, 0] <= -79.585) or len(ki)
        go["UP"] = dict(kind="go", key="UP", color=UP_COLOR, xy=np.vstack([ki[:cut], [PEARSON]]))
    for key in GO_ORDER + ["UP"]:
        if key not in go:
            continue
        px = from_union(to_px(base, go[key]["xy"]), union_px)
        for part in offset(px, GO_OFFSET.get(key, 0) * 7 * K):
            stroke_line(dr, part, tone(go[key]["color"]), (6 if key == "UP" else 8) * K, 2.2 * K)
        e = exit_point(px, inside)
        if e is not None and e < len(px) - 1:
            exits.append((key, px[max(e - 3, 0)], px[e]))

    for ln in sorted((l for l in lines if l["kind"] in ("lrt", "subway")), key=lambda l: l["kind"] == "subway"):
        wpx = 11 if ln["kind"] == "subway" else 8
        stroke_line(dr, to_px(base, ln["xy"]), tone(ln["color"]), wpx * K, 2.6 * K)

    la = np.asarray(layer, np.float32)
    la[..., 3] *= np.clip(blur(world, 2), 0, 1)
    pil.alpha_composite(Image.fromarray(la.clip(0, 255).astype(np.uint8), "RGBA"))

    # Stations, colocated TTC/GO merged
    st = data["stations"]
    pts = to_px(base, np.array([[s["lon"], s["lat"]] for s in st]))
    merged = []
    for s, p in sorted(zip(st, pts), key=lambda t: t[0]["kind"] != "ttc"):
        if not (0 <= p[0] < W and 0 <= p[1] < H) or not inside[int(p[1]), int(p[0])]:
            continue
        near = next((m for m in merged if np.hypot(*(m["p"] - p)) < 22 * K), None)
        if near:
            near["lines"] = sorted(set(near["lines"]) | set(s["lines"]))
            near["kinds"].add(s["kind"])
            continue
        merged.append(dict(name=s["name"], p=p, lines=list(s["lines"]), kinds={s["kind"]}))

    dr = ImageDraw.Draw(pil)
    for m in merged:
        x, y = m["p"]
        ttc_lines = [l for l in m["lines"] if l in SUBWAY]
        inter = len(ttc_lines) > 1 or ("ttc" in m["kinds"] and "go" in m["kinds"]) or m["name"] == "Union"
        m["inter"] = inter
        if inter:
            r = 12 * K
            dr.ellipse([x - r, y - r, x + r, y + r], fill=CREAM, outline=INK, width=int(4 * K))
            dr.ellipse([x - r * .45, y - r * .45, x + r * .45, y + r * .45], fill=(196, 147, 0, 255))
        elif "ttc" in m["kinds"]:
            r = 6.5 * K
            dr.ellipse([x - r, y - r, x + r, y + r], fill=CREAM, outline=INK, width=int(2.5 * K))
        else:
            r = 7.5 * K
            dr.rounded_rectangle([x - r, y - r, x + r, y + r], radius=3 * K, fill=CREAM, outline=tone("3e7f34"),
                                 width=int(3.5 * K))

    # Station names, by priority
    taken = []
    f = font(FONT_SERIF, 19 * K)

    def place(text, x, y, size):
        fs = font(FONT_SERIF, size)
        tw, th = fs.getlength(text), size
        for dx, dy, anc in ((14 * K, 0, "lm"), (-14 * K, 0, "rm"), (0, -19 * K, "mm"), (0, 19 * K, "mm")):
            if anc == "lm":
                box_ = (x + dx, y - th / 2, x + dx + tw, y + th / 2)
            elif anc == "rm":
                box_ = (x + dx - tw, y - th / 2, x + dx, y + th / 2)
            else:
                box_ = (x - tw / 2, y + dy - th / 2, x + tw / 2, y + dy + th / 2)
            pad = 3 * K
            if all(box_[2] + pad < b[0] or box_[0] - pad > b[2] or box_[3] + pad < b[1] or box_[1] - pad > b[3]
                   for b in taken):
                taken.append(box_)
                draw_text(pil, text, (x + dx, y + dy), size, FONT_SERIF, anchor=anc, shadow=False,
                          stroke_w=max(2, int(3 * K)))
                return True
        return False

    for m in merged:
        r = 12 * K if m["inter"] else 7 * K
        taken.append((m["p"][0] - r, m["p"][1] - r, m["p"][0] + r, m["p"][1] + r))
    order = sorted(merged, key=lambda m: (not m["inter"], "go" not in m["kinds"], m["name"]))
    for m in order:
        place(m["name"], *m["p"], (22 if m["inter"] else 17) * K)

    for key, a_, b_ in exits:
        v = b_ - a_
        v = v / (np.hypot(*v) + 1e-9)
        x, y = b_ - v * 60 * K
        place(f"to {GO_DEST[key]}", x, y, 20 * K)

    P = base["P"]
    draw_text(pil, "Lake Ontario", P(-79.33, 43.615), 64 * K, FONT_SERIF, fill=(225, 240, 222))

    cx, ty = W / 2, 95 * K
    draw_text(pil, "TORONTO", (cx, ty), 120 * K, FONT_TITLE, fill=(236, 198, 64), stroke_fill=(70, 28, 10),
              stroke_w=int(7 * K), spacing=0.06)
    draw_text(pil, "~ Rails of the Great Lake ~", (cx, ty + 92 * K), 30 * K, FONT_SERIF)
    tri = ImageDraw.Draw(pil)
    for sx in (-1, 1):
        ow.triforce(tri, cx + sx * 330 * K, ty - 4 * K, 26 * K, (236, 198, 64, 255), (70, 28, 10, 255),
                    max(1, int(2 * K)))

    color_of = {l["key"]: l["color"] for l in lines}
    lk = K * 1.5
    item = lambda n: (f"Line {n}", "line", tone(color_of[n]), (11 if n in "124" else 8) * lk)
    rows = [
        [("Streetcar", "line", tone(color_of.get("501", "ED1C24")), 4 * lk), item("1"), item("2")],
        [item("4"), item("5"),
         ("GO Train", "gobundle", [tone(go[c]["color"]) for c in ("LW", "KI", "BR", "LE") if c in go], 0)],
        [("Station", "station", None, 0), ("Interchange", "interchange", None, 0), ("GO station", "go", None, 0)],
    ]
    legend_rows(pil, W - 640 * K, H - 45 * K, rows, lk)

    ow.compass(pil, W - 330 * K, H - 400 * K, 170 * K, ow.north_angle(ow.ANG, base["origin"]))
    dr = ImageDraw.Draw(pil)
    seg = 1000 / ow.RES
    sx0, sy0 = W - 580 * K, H - 120 * K
    for i in range(5):
        fill = CREAM if i % 2 == 0 else (196, 147, 0, 255)
        dr.rectangle([sx0 + i * seg, sy0, sx0 + (i + 1) * seg, sy0 + 26 * K], fill=fill, outline=(40, 15, 5, 255),
                     width=max(2, int(3 * K)))
    for i in (0, 5):
        draw_text(pil, f"{i}", (sx0 + i * seg, sy0 + 58 * K), 34 * K, FONT_SERIF)
    draw_text(pil, "5 km", (sx0 + 2.5 * seg, sy0 - 38 * K), 44 * K, FONT_SERIF)

    out = OUT / ("toronto_transit.png" if ow.RES == 10 else f"toronto_transit_{int(ow.RES)}m.png")
    pil.save(out, optimize=True)
    print("wrote", out)


if __name__ == "__main__":
    main()
