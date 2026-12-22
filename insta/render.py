"""Render HTML templates to JPEG with headless Chromium (Playwright).

Instagram's publishing API only accepts JPEG, so that's what we produce.
Local images (team photos, logo) are inlined as data: URIs.
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import ROOT, Config
from .posts import slides

TEMPLATES = ROOT / "templates"


def data_uri(path: str | Path | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.is_file():
        return None
    mime = mimetypes.guess_type(p.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"


def _env() -> Environment:
    return Environment(loader=FileSystemLoader(TEMPLATES),
                       autoescape=select_autoescape(["html"]))


def _inline_logos(spec: dict) -> dict:
    """Replace remote logo URLs with data: URIs (fetched via the Sportlink proxy
    if configured), so the headless browser never needs to reach Sportlink."""
    from .sportlink import fetch_binary

    cache: dict[str, str | None] = {}
    spec = {**spec, "matches": [dict(m) for m in spec["matches"]]}
    for m in spec["matches"]:
        for key in ("home_logo", "away_logo"):
            url = m.get(key)
            if not url or not str(url).startswith("http"):
                continue
            if url not in cache:
                got = fetch_binary(url)
                cache[url] = (f"data:{got[1]};base64,{base64.b64encode(got[0]).decode()}"
                              if got else None)
            m[key] = cache[url]
    return spec


def render_html(spec: dict, cfg: Config) -> list[str]:
    spec = _inline_logos(spec)
    env = _env()
    css = (TEMPLATES / "base.css").read_text()
    common = {
        "css": css,
        "club": cfg.club,
        "logo": data_uri(cfg.club.get("logo")),
        "width": cfg.width,
        "height": cfg.height,
    }
    out = []
    for tpl, ctx, photo in slides(spec, cfg):
        out.append(env.get_template(tpl).render(**common, **ctx, photo=data_uri(photo)))
    return out


def render_post(spec: dict, cfg: Config, out_dir: Path) -> list[Path]:
    """Render all slides of a post to out_dir/01.jpg, 02.jpg, ..."""
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    htmls = render_html(spec, cfg)
    paths = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": cfg.width, "height": cfg.height})
        for i, html in enumerate(htmls, 1):
            page.set_content(html, wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            path = out_dir / f"{i:02d}.jpg"
            page.screenshot(path=str(path), type="jpeg", quality=cfg.jpeg_quality)
            (out_dir / f"{i:02d}.html").write_text(html)  # handy for debugging
            paths.append(path)
        browser.close()
    return paths
