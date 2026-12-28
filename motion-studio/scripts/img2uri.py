#!/usr/bin/env python3
"""Shrink an image and turn it into a data URI for an image element's props.src.

Usage:
    python3 img2uri.py photo.png                                   # writes photo.uri.txt
    python3 img2uri.py shot.png --into spec.json --scene 2 --element 3
    python3 img2uri.py shot.png --into spec.json --name 步驟1截圖 [--max 1200] [--quality 85]

The long side is shrunk to --max (default 1600, never enlarged) and saved as JPEG
(--quality, default 85). Transparent areas are filled with the spec's background
color when --into is given, otherwise white. --png keeps PNG (sharper text, larger file).
--scene / --element count from 1, as check.py reports them. --name matches the
element's "name" field.
"""
import argparse
import base64
import io
import json
import sys
from pathlib import Path


def to_uri(path, max_side, quality, keep_png, bg):
    from PIL import Image
    im = Image.open(path)
    im.load()
    w, h = im.size
    if max(w, h) > max_side:
        r = max_side / max(w, h)
        im = im.resize((round(w * r), round(h * r)), Image.LANCZOS)
    buf = io.BytesIO()
    if keep_png:
        im.save(buf, "PNG", optimize=True)
        mime = "image/png"
    else:
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            base = Image.new("RGBA", im.size, bg)
            base.alpha_composite(im)
            im = base
        im.convert("RGB").save(buf, "JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode(), im.size


def resolve_bg(spec, scene):
    pal = spec.get("palette") or {}
    v = (scene or {}).get("background") or (spec.get("meta") or {}).get("background") or "#ffffff"
    v = pal.get(v, v)
    return v if isinstance(v, str) and v.startswith("#") and len(v) in (4, 7) else "#ffffff"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--into", help="spec.json to write the src into")
    ap.add_argument("--scene", type=int)
    ap.add_argument("--element", type=int)
    ap.add_argument("--name")
    ap.add_argument("--max", type=int, default=1600)
    ap.add_argument("--quality", type=int, default=85)
    ap.add_argument("--png", action="store_true")
    a = ap.parse_args()

    src_path = Path(a.image)
    before = src_path.stat().st_size

    if not a.into:
        uri, size = to_uri(src_path, a.max, a.quality, a.png, "#ffffff")
        dest = src_path.with_suffix(".uri.txt")
        dest.write_text(uri, encoding="utf-8")
        print(f"{src_path.name} {before/1e3:.0f}KB → {size[0]}×{size[1]}，data URI {len(uri)/1e3:.0f}KB，寫在 {dest}")
        return

    spec_path = Path(a.into)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    scenes = spec.get("scenes") or []
    target, scene = None, None
    if a.name:
        hits = [(sc, el) for sc in scenes for el in sc.get("elements") or [] if el.get("name") == a.name]
        if len(hits) != 1:
            sys.exit(f"name「{a.name}」找到 {len(hits)} 個元素，要剛好一個")
        scene, target = hits[0]
    elif a.scene and a.element:
        try:
            scene = scenes[a.scene - 1]
            target = scene["elements"][a.element - 1]
        except (IndexError, KeyError):
            sys.exit(f"第{a.scene}幕第{a.element}個元素不存在")
    else:
        sys.exit("用 --into 時要給 --name，或 --scene 加 --element")
    if target.get("type") != "image":
        sys.exit(f"目標元素是 {target.get('type')}，不是 image")

    uri, size = to_uri(src_path, a.max, a.quality, a.png, resolve_bg(spec, scene))
    target.setdefault("props", {})["src"] = uri
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    total = spec_path.stat().st_size
    print(f"{src_path.name} {before/1e3:.0f}KB → {size[0]}×{size[1]}，data URI {len(uri)/1e3:.0f}KB；"
          f"{spec_path.name} 現在 {total/1e6:.2f}MB")
    if total > 8_000_000:
        print("提醒：分鏡超過 8MB，頁面載入會慢，可以用 --max 1200 重做比較大的圖")


if __name__ == "__main__":
    main()
