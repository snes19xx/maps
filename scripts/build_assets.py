#!/usr/bin/env python3
import base64
import io
import json
import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).parent
FOLDERS = ["static"]

THUMB_PX = 560
THUMB_QUALITY = 70
DISPLAY_PX = 2000
DISPLAY_QUALITY = 78
LQIP_PX = 20
TITLES_FILE = "list.md"
TITLE_RE = re.compile(r"^\s*(\d+)\s*=\s*(.+?)\s*$")
DROPPED_RE = re.compile(r"to be deleted", re.IGNORECASE)


def read_titles() -> dict[int, str]:
    path = ROOT / TITLES_FILE
    if not path.exists():
        return {}

    titles = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = TITLE_RE.match(line)
        if not match:
            continue
        name = match.group(2)
        if DROPPED_RE.search(name):
            continue
        titles[int(match.group(1))] = name
    return titles


def lqip(img: Image.Image) -> str:
    small = img.copy()
    small.thumbnail((LQIP_PX, LQIP_PX), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.convert("RGB").save(buf, "WEBP", quality=40, method=6)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


def resize_to(img: Image.Image, box: int) -> Image.Image:
    out = img.copy()
    out.thumbnail((box, box), Image.Resampling.LANCZOS)
    return out


def build_folder(folder: str, titles: dict[int, str]) -> list[dict]:
    src_dir = ROOT / folder
    thumb_dir = src_dir / "thumbnails"
    display_dir = src_dir / "display"
    thumb_dir.mkdir(exist_ok=True)
    display_dir.mkdir(exist_ok=True)

    numbered = []
    for p in src_dir.glob("*.webp"):
        if p.stem.isdigit():
            numbered.append((int(p.stem), p))
    numbered.sort()

    entries = []
    for num, path in numbered:
        with Image.open(path) as img:
            img = img.convert("RGB")
            w, h = img.size

            resize_to(img, THUMB_PX).save(
                thumb_dir / f"{num}_thumbnail.webp",
                "WEBP",
                quality=THUMB_QUALITY,
                method=6,
            )
            resize_to(img, DISPLAY_PX).save(
                display_dir / f"{num}.webp",
                "WEBP",
                quality=DISPLAY_QUALITY,
                method=6,
            )

            entry = {"n": num, "w": w, "h": h, "lqip": lqip(img)}
            title = titles.get(num)
            if title:
                entry["t"] = title
            entries.append(entry)

        print(f"  [{folder}] {num}: {w}x{h}  {titles.get(num, '—')}")

    kept_thumbs = {f"{n}_thumbnail.webp" for n, _ in numbered}
    for stale in thumb_dir.glob("*_thumbnail.webp"):
        if stale.name not in kept_thumbs:
            stale.unlink()
            print(f"  [{folder}] removed stale {stale.name}")

    kept_display = {f"{n}.webp" for n, _ in numbered}
    for stale in display_dir.glob("*.webp"):
        if stale.name not in kept_display:
            stale.unlink()
            print(f"  [{folder}] removed stale display/{stale.name}")

    return entries


def main() -> None:
    titles = read_titles()
    manifest = {folder: build_folder(folder, titles) for folder in FOLDERS}
    out = ROOT / "manifest.json"
    out.write_text(json.dumps(manifest, separators=(",", ":")))
    total = sum(len(v) for v in manifest.values())
    print(f"\nWrote {out.name}: {total} images, {out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
