#!/usr/bin/env python3
"""Build a Motion Studio page from a scene spec.

Usage:
    python3 build.py spec.json OUT_DIR [--force]

Runs check.py first: 錯誤 stops the build (--force builds anyway), 提醒 are printed.

Writes OUT_DIR/index.html (player + editor, spec embedded as a fallback)
and OUT_DIR/spec.json (the copy the published page loads and saves).
Publish index.html as the artifact with spec.json as a supporting file.
"""
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check import check, report  # noqa: E402

ENGINE = Path(__file__).resolve().parent.parent / "assets" / "engine.html"


def build_html(spec: dict) -> str:
    title = (spec.get("meta") or {}).get("title") or "未命名動畫"
    spec_txt = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    page = ENGINE.read_text(encoding="utf-8")
    page = page.replace("__MOTION_TITLE__", html.escape(title), 1)
    page = page.replace("__MOTION_SPEC__", spec_txt, 1)
    return page


def main():
    args = [a for a in sys.argv[1:] if a != "--force"]
    force = len(args) != len(sys.argv) - 1
    if len(args) != 2:
        sys.exit(__doc__)
    spec_path, out = Path(args[0]), Path(args[1])
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    if not spec.get("scenes"):
        sys.exit("spec has no scenes")
    errs, warns = check(spec)
    if errs or warns:
        report(errs, warns)
    if errs and not force:
        sys.exit("有錯誤，沒有 build。修好再跑，或確定要照原樣做就加 --force")
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(build_html(spec), encoding="utf-8")
    (out / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(float(s.get("duration", 4)) for s in spec["scenes"])
    print(f"built {out/'index.html'} — {len(spec['scenes'])} scenes, {total:.1f}s")


if __name__ == "__main__":
    main()
