"""Turn the club's Canva SVG exports into static background layers.

Canva exports text as outlines, so its SVGs can't be filled in directly. Instead
we render each SVG with every *dynamic* element removed (photo, crests, score,
date, ...) and save the rest — background, "FULL TIME"/"NEXT MATCH" lettering,
sponsor strip — as a JPEG. Elements that Canva draws *in front of* the photo
(e.g. the logo boxes over the player's legs) go in a separate transparent
`<name>_over.png`. The HTML templates stack: background, photo, over-layer,
dynamic text/crests.

An element is removed when its on-screen box lies completely inside one of the
template's dynamic rectangles (1080x1350 px coordinates). Rects marked
`images_only` only remove embedded photos whose centre lies in them, so shapes
there (e.g. the green/white logo boxes) stay. The first image in the SVG is
the full-page background and is always kept.

Re-run after changing a template in Canva:
    python -m insta import-canva [--src assets/canva]
"""
from __future__ import annotations

from pathlib import Path

from .config import ROOT

OUT = ROOT / "assets" / "templates"

HEADER = (0, 0, 420, 125)

RESULT = [
    HEADER,
    {"rect": (0, 80, 1080, 780), "images_only": True},  # photo
    (100, 850, 360, 1050),                               # left crest
    (700, 850, 980, 1050),                               # right crest
    (340, 880, 740, 1010),                               # score
]
OVERVIEW = RESULT + [(230, 750, 850, 870)]               # also drop the FULL TIME box

NEXT = [
    HEADER,
    {"rect": (-700, 0, 800, 935), "images_only": True},  # player photo
    (80, 870, 280, 1065),                                # left crest (inside the box)
    (300, 870, 500, 1065),                               # right crest
    (560, 515, 880, 610),                                # date
    (560, 698, 780, 750),                                # kick-off time
    (775, 655, 1010, 750),                               # venue + city
]

# output name -> (svg path relative to the Canva export folder, dynamic rects)
LAYERS = {
    "result_home":      ("MATCH RESULT/HOME MATCH RESULT.svg", RESULT),
    "result_away":      ("MATCH RESULT/AWAY MATCH RESULT.svg", RESULT),
    "results_overview": ("MATCH RESULT/HOME MATCH RESULT.svg", OVERVIEW),
    "next_home":        ("NEXT MATCH/HOME NEXT MATCH.svg", NEXT),
    "next_away":        ("NEXT MATCH/AWAY NEXT MATCH.svg", NEXT),
}

_STRIP_JS = """(rects) => {
  const inside = (r, b) => b.width > 0 && b.x >= r[0] && b.y >= r[1] && b.right <= r[2] && b.bottom <= r[3];
  // Canva clips photos, and getBoundingClientRect ignores clipping, so photos
  // are matched on their centre instead of their full box.
  const centre = (r, b) => b.width > 0 && (b.x + b.width / 2) >= r[0] && (b.y + b.height / 2) >= r[1]
                                        && (b.x + b.width / 2) <= r[2] && (b.y + b.height / 2) <= r[3];
  // Everything drawn after the photo goes on the "over" layer (e.g. logo boxes
  // in front of the player's legs); it gets data-over.
  let removed = 0, seenBackground = false, afterPhoto = false, over = 0;
  for (const el of [...document.documentElement.children]) {
    if (['defs', 'metadata', 'style'].includes(el.tagName)) continue;
    const b = el.getBoundingClientRect();
    const isImage = el.tagName === 'image' || !!el.querySelector('image');
    if (isImage && !seenBackground) { seenBackground = true; continue; }  // full-page background
    const photo = rects.some(r => r.images_only && isImage && centre(r.rect, b));
    const hit = photo || rects.some(r => !r.images_only && inside(r.rect, b));
    if (hit) { removed++; el.remove(); if (photo) afterPhoto = true; continue; }
    if (afterPhoto) { el.setAttribute('data-over', ''); over++; }
  }
  return {removed, over};
}"""

_SHOW_JS = """(layer) => {
  for (const el of document.documentElement.children) {
    if (['defs', 'metadata', 'style'].includes(el.tagName)) continue;
    el.style.display = (el.hasAttribute('data-over') === (layer === 'over')) ? '' : 'none';
  }
}"""


def import_canva(src: Path, out: Path = OUT, quality: int = 90) -> list[Path]:
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    written = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1350})
        for name, (rel, rects) in LAYERS.items():
            svg = src / rel
            if not svg.is_file():
                print(f"  skip {name}: {svg} not found")
                continue
            page.goto(svg.resolve().as_uri())
            page.wait_for_timeout(300)
            norm = [r if isinstance(r, dict) else {"rect": r} for r in rects]
            info = page.evaluate(_STRIP_JS, norm)
            page.evaluate(_SHOW_JS, "under")
            path = out / f"{name}.jpg"
            page.screenshot(path=str(path), type="jpeg", quality=quality)
            written.append(path)
            over = out / f"{name}_over.png"
            over.unlink(missing_ok=True)
            if info["over"]:
                page.evaluate(_SHOW_JS, "over")
                page.screenshot(path=str(over), type="png", omit_background=True)
                written.append(over)
            print(f"  {name}: removed {info['removed']} dynamic elements, "
                  f"{info['over']} in front of the photo -> {path.relative_to(ROOT)}"
                  + (f" + {over.name}" if info["over"] else ""))
        browser.close()
    return written
