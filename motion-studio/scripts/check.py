#!/usr/bin/env python3
"""Check a Motion Studio spec against the storyboard rules before building or rendering.

Usage:
    python3 check.py spec.json

Prints 錯誤 (must fix: the page or video will be wrong) and 提醒 (rule of thumb broken:
look at it, fix or leave on purpose). Exit code 1 when there is any 錯誤.
build.py runs the same checks and stops on 錯誤.
"""
import json
import re
import sys
from pathlib import Path

TYPES = {"text", "counter", "shape", "image", "bars", "line", "list"}
IN_FX = {"none", "fade", "slideUp", "slideDown", "slideLeft", "slideRight", "scale", "pop",
         "wipe", "blur", "typewriter", "count", "grow", "draw"}
OUT_FX = {"none", "fade", "slideUp", "slideDown", "slideLeft", "slideRight", "scale", "wipe", "blur"}
EASES = {"outCubic", "inOutCubic", "outBack", "outExpo", "linear", "inCubic"}
TRANSITIONS = {"cut", "fade", "slide", "zoom", "wipe"}
BIG_FX = {"pop", "count", "draw"}
COLOR_KEYS = {"color", "fill", "stroke", "bg", "barColor", "labelColor", "valueColor",
              "dotColor", "axisColor", "accent"}
TEXTISH = {"text", "counter", "list", "bars", "line"}
CHARS_PER_SEC = 5      # 每秒 4～5 字，用寬鬆的 5 才報
READ_PAUSE = 1.5
IMG_WARN = 1_000_000   # 單張圖 data URI 超過就提醒
SPEC_WARN = 8_000_000
SPEC_ERR = 15_000_000  # 頁面上限 16MB，index.html 還要加播放器約 65KB


def is_color_literal(v):
    return isinstance(v, str) and (v.startswith("#") or v.startswith("rgb") or v.startswith("hsl")
                                   or v in ("none", "transparent", "white", "black"))


def reading_units(s):
    """CJK characters count one each, other words (English, numbers) count one each."""
    cjk = len(re.findall(r"[㐀-鿿豈-﫿]", s))
    words = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9.%,'-]*", s))
    return cjk + words


def in_end(el):
    """Same rule as the engine's firstFullFrame: when the element is fully on screen."""
    a = el.get("in") or {}
    if a.get("effect") == "none":
        return 0.0
    p = el.get("props") or {}
    extra = 0.0
    if el.get("type") == "list":
        extra = max(0, len(p.get("items") or []) - 1) * (0.3 if p.get("stagger") is None else float(p["stagger"]))
    elif el.get("type") == "bars":
        extra = max(0, len(p.get("data") or []) - 1) * (0.12 if p.get("stagger") is None else float(p["stagger"]))
    return float(a.get("start", 0)) + float(0.6 if a.get("dur") is None else a["dur"]) + extra


def visible_span(el, dur):
    a, o = el.get("in") or {}, el.get("out")
    start = 0.0 if a.get("effect") == "none" else float(a.get("start", 0))
    end = float(o["start"]) if o and o.get("effect", "none") != "none" and "start" in o else dur
    return start, end


def check(spec):
    errs, warns = [], []
    meta = spec.get("meta") or {}
    W, H = int(meta.get("width", 1280)), int(meta.get("height", 720))
    palette = spec.get("palette") or {}
    base = min(W, H) / 720            # 字級、留邊以 720 為基準，1080 寬的比例放大 1.5 倍
    body_min, label_min = 32 * base, 20 * base
    side = 60 * base
    top_bottom = 120 if H > W else side   # 直式上下留給社群介面

    def color_ok(v, where):
        if v is None or is_color_literal(v) or v in palette:
            return
        errs.append(f"{where}：顏色「{v}」不是色票名稱也不是色碼（色票有：{'、'.join(palette) or '無'}）")

    color_ok(meta.get("background"), "meta.background")
    spec_size = len(json.dumps(spec, ensure_ascii=False).encode("utf-8"))
    if spec_size > SPEC_ERR:
        errs.append(f"分鏡 {spec_size/1e6:.1f}MB，超過頁面上限，圖片要再縮（img2uri.py）")
    elif spec_size > SPEC_WARN:
        warns.append(f"分鏡 {spec_size/1e6:.1f}MB，頁面載入會慢，圖片可以再縮（img2uri.py --max 1200）")

    for si, sc in enumerate(spec.get("scenes") or [], 1):
        sname = f"第{si}幕「{sc.get('name', '')}」"
        dur = float(sc.get("duration", 4))
        if dur < 0.5:
            errs.append(f"{sname}：duration {dur} 秒，最少 0.5")
        color_ok(sc.get("background"), f"{sname} background")
        tr = sc.get("transition") or {}
        if tr.get("type") and tr["type"] not in TRANSITIONS:
            errs.append(f"{sname}：轉場「{tr['type']}」不存在（可用 {', '.join(sorted(TRANSITIONS))}）")

        units, big, boxes = 0, [], []
        for ei, el in enumerate(sc.get("elements") or [], 1):
            t = el.get("type")
            p = el.get("props") or {}
            label = p.get("text") or el.get("name") or t
            ename = f"{sname} 第{ei}個元素（{t}：{str(label).splitlines()[0][:12]}）"
            if t not in TYPES:
                errs.append(f"{ename}：類型不存在")
                continue
            a, o = el.get("in") or {}, el.get("out")
            if a.get("effect") and a["effect"] not in IN_FX:
                errs.append(f"{ename}：進場效果「{a['effect']}」不存在")
            if a.get("ease") and a["ease"] not in EASES:
                errs.append(f"{ename}：ease「{a['ease']}」不存在")
            if o and o.get("effect") and o["effect"] not in OUT_FX:
                errs.append(f"{ename}：退場效果「{o['effect']}」不存在")
            if a.get("effect") in BIG_FX:
                big.append(a["effect"])

            # 時間
            if a.get("effect") != "none" and float(a.get("start", 0)) >= dur:
                errs.append(f"{ename}：進場 {a.get('start')} 秒晚於幕長 {dur} 秒，永遠不會出現")
            elif in_end(el) > dur + 0.01:
                warns.append(f"{ename}：進場要到 {in_end(el):.1f} 秒才完整，幕長只有 {dur} 秒")
            if o and o.get("effect", "none") != "none" and "start" in o:
                if float(o["start"]) < in_end(el):
                    warns.append(f"{ename}：退場 {o['start']} 秒時進場還沒做完（{in_end(el):.1f} 秒）")
                if float(o["start"]) + float(o.get("dur", 0.4)) > dur + 0.01:
                    warns.append(f"{ename}：退場做到一半就換幕了")

            # 位置
            x, y, w, h = (float(el.get(k, 0)) for k in ("x", "y", "w", "h"))
            is_bg = t in ("shape", "image") and x <= 0 and y <= 0 and x + w >= W and y + h >= H
            if not is_bg:
                if x < 0 or y < 0 or x + w > W or y + h > H:
                    errs.append(f"{ename}：超出畫面（x {x:.0f}～{x+w:.0f}、y {y:.0f}～{y+h:.0f}，畫面 {W}×{H}）")
                elif x < side or x + w > W - side or y < top_bottom or y + h > H - top_bottom:
                    warns.append(f"{ename}：離邊太近（左右至少 {side:.0f}px、上下至少 {top_bottom:.0f}px）")

            # 字級
            sizes = []
            if t in ("text", "counter", "list"):
                sizes.append(("字級", p.get("size", 48 if t != "counter" else 96), t == "text" or t == "list"))
            if t in ("bars", "line"):
                ls = p.get("labelSize", 22 if t == "bars" else 20)
                sizes.append(("標籤字級", ls, False))
                if p.get("showValues") is not False:
                    sizes.append(("數值字級", p.get("valueSize", round(ls * 1.1) if t == "bars" else 22), False))
            for nm, v, body in sizes:
                v = float(v)
                if v < label_min:
                    errs.append(f"{ename}：{nm} {v:.0f}px 小於下限 {label_min:.0f}px，看不清楚")
                elif body and v < body_min:
                    warns.append(f"{ename}：{nm} {v:.0f}px 小於內文下限 {body_min:.0f}px（只當標籤用可以不理）")

            # 顏色
            for k in COLOR_KEYS:
                if k in p:
                    color_ok(p[k], f"{ename} {k}")
            for d in p.get("data") or []:
                color_ok(d.get("color"), f"{ename} data 的 color")

            # 圖片
            if t == "image":
                src = p.get("src") or ""
                if not src:
                    warns.append(f"{ename}：還沒放圖片（頁面上會是虛線框）")
                elif len(src) > IMG_WARN:
                    warns.append(f"{ename}：圖片 {len(src)/1e6:.1f}MB，先用 img2uri.py 縮圖")

            # 閱讀量
            if t == "text":
                units += reading_units(str(p.get("text", "")))
            elif t == "list":
                units += sum(reading_units(str(s)) for s in p.get("items") or [])
            if t in TEXTISH and not is_bg:
                boxes.append((ename, x, y, w, h, visible_span(el, dur)))

        if units:
            need = units / CHARS_PER_SEC + READ_PAUSE
            if need > dur + 0.05:
                warns.append(f"{sname}：約 {units} 字，讀完要 {need:.1f} 秒，幕長只有 {dur} 秒")
        kinds = sorted(set(big))
        if len(kinds) > 1:
            warns.append(f"{sname}：搶眼效果混用 {len(kinds)} 種（{'、'.join(kinds)}），一幕擇一")
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                n1, x1, y1, w1, h1, s1 = boxes[i]
                n2, x2, y2, w2, h2, s2 = boxes[j]
                if x1 < x2 + w2 and x2 < x1 + w1 and y1 < y2 + h2 and y2 < y1 + h1 \
                        and s1[0] < s2[1] and s2[0] < s1[1]:
                    warns.append(f"{n1} 和 {n2.split(' ', 1)[1]} 的框重疊，同時在畫面上")

    used = {(sc.get("transition") or {}).get("type") for sc in (spec.get("scenes") or [])[1:]}
    used.discard(None)
    used.discard("cut")
    if len(used) > 2:
        warns.append(f"全片轉場用了 {len(used)} 種（{'、'.join(sorted(used))}），統一成一兩種")
    return errs, warns


def report(errs, warns):
    for e in errs:
        print("錯誤：" + e)
    for w in warns:
        print("提醒：" + w)
    if not errs and not warns:
        print("檢查通過")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    errs, warns = check(spec)
    report(errs, warns)
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
