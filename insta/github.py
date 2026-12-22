"""GitHub helpers: draft issues + public image hosting on a `media` branch.

Instagram fetches images from a public URL, so rendered JPEGs are committed to
a separate `media` branch and served via raw.githubusercontent.com.
=> The repository must be PUBLIC for Instagram to be able to fetch them.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
from pathlib import Path

import requests

from .config import env

API = "https://api.github.com"
MEDIA_BRANCH = "media"

LABEL_DRAFT = "insta-draft"
LABEL_PREVIEW = "preview"
LABEL_PUBLISH = "publish"
LABEL_PUBLISHED = "published"
LABELS = {
    LABEL_DRAFT: ("5319e7", "Automatisch gegenereerde Instagram draft"),
    LABEL_PREVIEW: ("fbca04", "Opnieuw renderen met bijgevoegde foto's"),
    LABEL_PUBLISH: ("d93f0b", "Publiceer deze draft op Instagram"),
    LABEL_PUBLISHED: ("0e8a16", "Staat op Instagram"),
}


class GitHub:
    def __init__(self, repo: str | None = None, token: str | None = None):
        self.repo = repo or env("GITHUB_REPOSITORY")
        self.token = token or env("GITHUB_TOKEN")
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })

    def _req(self, method: str, path: str, ok=(200, 201), **kw):
        r = self.s.request(method, f"{API}{path}", timeout=60, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"GitHub {method} {path} -> {r.status_code}: {r.text[:500]}")
        return r.json() if r.content else None

    # ---------- labels / issues ----------
    def ensure_labels(self):
        for name, (color, desc) in LABELS.items():
            self._req("POST", f"/repos/{self.repo}/labels", ok=(201, 422),
                      json={"name": name, "color": color, "description": desc})

    def find_draft(self, key: str) -> dict | None:
        issues = self._req("GET", f"/repos/{self.repo}/issues",
                           params={"labels": LABEL_DRAFT, "state": "all", "per_page": 50})
        marker = f"insta-key:{key}"
        return next((i for i in issues if marker in (i.get("body") or "")), None)

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict:
        return self._req("POST", f"/repos/{self.repo}/issues",
                         json={"title": title, "body": body, "labels": labels})

    def get_issue(self, number: int) -> dict:
        return self._req("GET", f"/repos/{self.repo}/issues/{number}")

    def update_issue(self, number: int, **fields) -> dict:
        return self._req("PATCH", f"/repos/{self.repo}/issues/{number}", json=fields)

    def comment(self, number: int, body: str):
        self._req("POST", f"/repos/{self.repo}/issues/{number}/comments", json={"body": body})

    def add_labels(self, number: int, labels: list[str]):
        self._req("POST", f"/repos/{self.repo}/issues/{number}/labels", json={"labels": labels})

    def remove_label(self, number: int, label: str):
        self._req("DELETE", f"/repos/{self.repo}/issues/{number}/labels/{label}", ok=(200, 404))

    # ---------- media hosting ----------
    def _ensure_media_branch(self):
        r = self.s.get(f"{API}/repos/{self.repo}/branches/{MEDIA_BRANCH}", timeout=30)
        if r.status_code == 200:
            return
        default = self._req("GET", f"/repos/{self.repo}")["default_branch"]
        sha = self._req("GET", f"/repos/{self.repo}/git/ref/heads/{default}")["object"]["sha"]
        self._req("POST", f"/repos/{self.repo}/git/refs",
                  json={"ref": f"refs/heads/{MEDIA_BRANCH}", "sha": sha})

    def upload_media(self, local: Path, remote_path: str) -> str:
        """Commit a file to the media branch, return its public raw URL."""
        self._ensure_media_branch()
        payload = {
            "message": f"media: {remote_path}",
            "content": base64.b64encode(local.read_bytes()).decode(),
            "branch": MEDIA_BRANCH,
        }
        # Overwriting an existing file requires its blob sha.
        r = self.s.get(f"{API}/repos/{self.repo}/contents/{remote_path}",
                       params={"ref": MEDIA_BRANCH}, timeout=30)
        if r.status_code == 200:
            payload["sha"] = r.json()["sha"]
        self._req("PUT", f"/repos/{self.repo}/contents/{remote_path}", json=payload)
        return f"https://raw.githubusercontent.com/{self.repo}/{MEDIA_BRANCH}/{remote_path}"

    def download_attachment(self, url: str, dest_dir: Path, stem: str) -> Path:
        # requests drops the Authorization header on cross-host redirects.
        r = self.s.get(url, timeout=60, allow_redirects=True)
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
        ext = mimetypes.guess_extension(ctype) or ".jpg"
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = dest_dir / f"{stem}{ext}"
        path.write_bytes(r.content)
        return path


# ---------- issue body format ----------
# The body holds: hidden spec (base64 JSON), preview images, editable caption,
# and one drop-zone per photo slot. Everything is delimited by HTML comments
# so humans can edit freely in between.

def _block(name: str, content: str) -> str:
    return f"<!-- {name}:start -->\n{content}\n<!-- {name}:end -->"


def _extract(body: str, name: str) -> str | None:
    m = re.search(rf"<!-- {re.escape(name)}:start -->\n?(.*?)\n?<!-- {re.escape(name)}:end -->",
                  body, re.S)
    return m.group(1) if m else None


def _replace(body: str, name: str, content: str) -> str:
    return re.sub(rf"<!-- {re.escape(name)}:start -->.*?<!-- {re.escape(name)}:end -->",
                  lambda _: _block(name, content), body, flags=re.S)


PLACEHOLDER = "_Sleep hier een foto in (optioneel)_"


def preview_md(urls: list[str]) -> str:
    return "\n".join(f'<img src="{u}" width="270">' for u in urls)


def build_body(spec: dict, caption: str, preview_urls: list[str],
               slots: list[tuple[str, str]]) -> str:
    encoded = base64.b64encode(json.dumps(spec).encode()).decode()
    parts = [
        f"<!-- insta-key:{spec['key']} -->",
        f"<!-- insta-spec:{encoded} -->",
        "## 🖼️ Preview",
        _block("preview", preview_md(preview_urls)),
        "",
        "## ✍️ Caption",
        "Pas de tekst tussen de markers aan (bewerk de issue via `···` → *Edit*).",
        "",
        _block("caption", caption),
        "",
        "## 📷 Eigen foto's (optioneel)",
        "Sleep een foto in een vak hieronder om de standaard teamfoto te vervangen. "
        "Gebruik JPG/PNG (geen HEIC).",
    ]
    for slot, label in slots:
        parts += ["", f"### {label}", _block(f"photo:{slot}", PLACEHOLDER)]
    parts += [
        "",
        "---",
        "**Volgende stap:** label `preview` = opnieuw renderen met je foto's · "
        "label `publish` = plaatsen op Instagram.",
    ]
    return "\n".join(parts)


def parse_body(body: str) -> dict:
    m = re.search(r"<!-- insta-spec:([A-Za-z0-9+/=]+) -->", body)
    if not m:
        raise ValueError("Issue body has no insta-spec marker; not a draft?")
    spec = json.loads(base64.b64decode(m.group(1)))
    caption = (_extract(body, "caption") or "").strip()
    photos = {}
    for slot in re.findall(r"<!-- photo:([\w-]+):start -->", body):
        block = _extract(body, f"photo:{slot}") or ""
        urls = re.findall(r"!\[[^\]]*\]\((https?://[^)\s]+)\)", block)
        urls += re.findall(r"<img[^>]+src=\"(https?://[^\"]+)\"", block)
        if urls:
            photos[slot] = urls[0]
    return {"spec": spec, "caption": caption, "photo_urls": photos}


def set_preview(body: str, urls: list[str]) -> str:
    return _replace(body, "preview", preview_md(urls))
