#!/usr/bin/env python3
"""Render a Motion Studio spec to MP4 (or GIF / still frames).

Usage:
    python3 render.py spec.json out.mp4 [--scale 1.5] [--fps 30]
    python3 render.py spec.json out.gif [--scale 0.6] [--fps 15]
    python3 render.py spec.json frames_dir --stills auto        # one still per scene + sheet.png
    python3 render.py spec.json frames_dir --stills 0.5,3.2,7   # stills at those seconds + sheet.png

The spec may also be an index.html built by build.py (its embedded spec is used).
Needs: playwright (python) with a Chromium install, and ffmpeg.
Frames are rendered deterministically: the page is seeked to each frame time,
so the video timing never depends on machine speed.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import build_html  # noqa: E402
from check import in_end  # noqa: E402


def auto_times(spec):
    """Per scene: the moment every element has fully entered (same rule as the editor's
    first full frame), before anything leaves; never in the last 0.2s of the scene."""
    out, t0 = [], 0.0
    for i, sc in enumerate(spec.get("scenes") or [], 1):
        dur = float(sc.get("duration", 4))
        els = sc.get("elements") or []
        ready = max([in_end(e) for e in els] + [0.0]) + 0.1
        outs = [float(e["out"]["start"]) for e in els
                if e.get("out") and e["out"].get("effect", "none") != "none" and "start" in e["out"]]
        t = min([ready] + [o - 0.05 for o in outs if o > 0.1])
        t = max(0.05, min(t, dur - 0.2))
        out.append((t0 + t, f"{i} {sc.get('name', '')}"))
        t0 += dur
    return out


# 9:16 社群短片（Reels、Shorts）會被平台介面蓋住的區域，占畫面的比例。
# 綜合 Meta 9:16 安全區比例（上 14%、下 35%、左右 6%）與 Shorts 右側按鈕列，取保守值。
SAFE_9x16 = {"top": 0.15, "bottom": 0.35, "left": 0.06, "right": 0.15}


def mark_safe_zone(im):
    """直式（高寬比 ≥ 1.7）的檢查圖：安全區外蓋一層半透明紅色，安全區畫白框。只標在檢查圖上，不進影片。"""
    from PIL import Image, ImageDraw
    w, h = im.size
    if h / w < 1.7:
        return im
    z = SAFE_9x16
    x0, y0 = round(w * z["left"]), round(h * z["top"])
    x1, y1 = round(w * (1 - z["right"])), round(h * (1 - z["bottom"]))
    tint = Image.new("RGBA", (w, h), (220, 40, 40, 90))
    ImageDraw.Draw(tint).rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 0))
    out = Image.alpha_composite(im.convert("RGBA"), tint)
    ImageDraw.Draw(out).rectangle([x0, y0, x1, y1], outline=(255, 255, 255, 230), width=max(2, w // 360))
    return out.convert("RGB")


def contact_sheet(paths, labels, dest):
    from PIL import Image, ImageDraw, ImageFont
    ims = [mark_safe_zone(Image.open(p).convert("RGB")) for p in paths]
    w, h = ims[0].size
    cols = 2 if w >= h else 4
    cols = min(cols, len(ims))
    rows = -(-len(ims) // cols)
    bar, gap = 34, 8
    sheet = Image.new("RGB", (cols * w + (cols + 1) * gap, rows * (h + bar) + (rows + 1) * gap), "#3a3a3a")
    font = None
    for f in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"):
        try:
            font = ImageFont.truetype(f, 20)
            break
        except OSError:
            pass
    d = ImageDraw.Draw(sheet)
    for k, (im, lab) in enumerate(zip(ims, labels)):
        x = gap + (k % cols) * (w + gap)
        y = gap + (k // cols) * (h + bar + gap)
        d.text((x + 6, y + 5), lab, fill="#ffffff", font=font)
        sheet.paste(im, (x, y + bar))
    sheet.save(dest)


def load_spec(path: Path) -> dict:
    txt = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".html", ".htm"):
        m = re.search(r'<script type="application/json" id="motion-spec">(.*?)</script>', txt, re.S)
        if not m:
            sys.exit("no embedded motion-spec found in the html")
        txt = m.group(1).replace("<\\/", "</")
    return json.loads(txt)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("out")
    ap.add_argument("--scale", type=float, default=1.5, help="pixel scale (1.5 on 1280x720 = 1920x1080)")
    ap.add_argument("--fps", type=int, default=None)
    ap.add_argument("--stills", default=None, help="'auto' (one per scene) or comma separated seconds; writes PNGs + sheet.png into OUT dir")
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright

    spec = load_spec(Path(a.spec))
    out = Path(a.out)
    with tempfile.TemporaryDirectory() as td:
        page_path = Path(td) / "render.html"
        page_path.write_text(
            '<!doctype html><html><head><meta charset="utf-8"></head><body>' + build_html(spec) + "</body></html>",
            encoding="utf-8",
        )
        with sync_playwright() as p:
            browser = p.chromium.launch()
            meta = spec.get("meta", {})
            w, h = int(meta.get("width", 1280)), int(meta.get("height", 720))
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=a.scale)
            # no network in the sandbox: skip web fonts, the local Noto CJK fallback is used
            ctx.route(re.compile(r"^https?://"), lambda route: route.abort())
            pg = ctx.new_page()
            pg.add_init_script("window.__MOTION_RENDER=true;")
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(page_path.as_uri())
            pg.wait_for_function("window.__motion !== undefined", timeout=15000)
            pg.evaluate("window.__motion.ready")
            if errors:
                sys.exit("page error: " + "; ".join(errors))
            info = pg.evaluate("({d: window.__motion.duration, fps: window.__motion.fps})")
            fps = a.fps or int(info["fps"] or 30)
            dur = float(info["d"])
            clip = {"x": 0, "y": 0, "width": w, "height": h}

            if a.stills:
                out.mkdir(parents=True, exist_ok=True)
                if a.stills.strip() == "auto":
                    shots = auto_times(spec)
                else:
                    shots = [(float(x), "") for x in a.stills.split(",") if x.strip()]
                paths, labels = [], []
                for t, lab in shots:
                    pg.evaluate(f"window.__motion.seek({t})")
                    p = out / f"still_{t:06.2f}.png"
                    pg.screenshot(path=str(p), clip=clip)
                    paths.append(p)
                    labels.append(f"{lab}  {t:.1f}s".strip())
                browser.close()
                contact_sheet(paths, labels, out / "sheet.png")
                print(f"{len(paths)} stills + sheet.png written to {out}")
                return

            n = max(1, round(dur * fps))
            ow, oh = round(w * a.scale) // 2 * 2, round(h * a.scale) // 2 * 2
            if out.suffix.lower() == ".gif":
                vf = f"scale={ow}:{oh}:flags=lanczos,split[s0][s1];[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=4"
                cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-",
                       "-vf", vf, "-loop", "0", str(out)]
            else:
                cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-",
                       "-vf", f"scale={ow}:{oh}:flags=lanczos", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                       "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
            ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            for i in range(n):
                pg.evaluate(f"window.__motion.seek({i / fps})")
                ff.stdin.write(pg.screenshot(clip=clip, type="png"))
            ff.stdin.close()
            if ff.wait() != 0:
                sys.exit("ffmpeg failed")
            browser.close()
    print(f"rendered {out} — {dur:.1f}s, {n} frames @ {fps}fps, {ow}x{oh}")


if __name__ == "__main__":
    main()
