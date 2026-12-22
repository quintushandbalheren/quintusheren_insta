"""Instagram Graph API publishing.

Set up via "Instagram API with Unified login" in the Meta app dashboard, which
issues a non-expiring system-user access token used against graph.facebook.com.

Required env:
  IG_ACCESS_TOKEN  system-user access token (never expires)
  IG_USER_ID       Instagram professional account id (shown under the account
                   name in the Meta dashboard, e.g. 17841...)
Optional:
  IG_GRAPH_HOST    default graph.facebook.com (graph.instagram.com for tokens
                   from the "Instagram Login" flow)
  IG_API_VERSION   default v23.0

Note: the API can only publish, there is no "draft" endpoint — that's why the
draft step lives in GitHub issues.
"""
from __future__ import annotations

import os
import time

import requests

from .config import env

CAPTION_LIMIT = 2200
CAROUSEL_LIMIT = 10


class InstagramError(RuntimeError):
    pass


class Instagram:
    def __init__(self):
        self.token = env("IG_ACCESS_TOKEN")
        self.host = os.environ.get("IG_GRAPH_HOST", "graph.facebook.com")
        self.version = os.environ.get("IG_API_VERSION", "v23.0")
        self.s = requests.Session()

    @property
    def base(self) -> str:
        return f"https://{self.host}/{self.version}"

    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.token
        r = self.s.request(method, f"{self.base}/{path}",
                           params=params if method == "GET" else None,
                           data=params if method != "GET" else None, timeout=60)
        data = r.json() if r.content else {}
        if r.status_code >= 400 or "error" in data:
            raise InstagramError(f"{method} {path}: {data.get('error', r.text)}")
        return data

    def whoami(self) -> dict:
        """Check the token can see the Instagram account."""
        return self._call("GET", self.user_id, fields="id,username,name,media_count")

    @property
    def user_id(self) -> str:
        return env("IG_USER_ID")

    def _container(self, **params) -> str:
        return self._call("POST", f"{self.user_id}/media", **params)["id"]

    def _wait(self, container_id: str, timeout: int = 120):
        deadline = time.time() + timeout
        while time.time() < deadline:
            status = self._call("GET", container_id, fields="status_code").get("status_code")
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Container {container_id} status {status}")
            time.sleep(3)
        raise InstagramError(f"Container {container_id} not ready after {timeout}s")

    def publish(self, image_urls: list[str], caption: str) -> dict:
        """Publish a single image or a carousel. Returns {'id', 'permalink'}."""
        if not image_urls:
            raise ValueError("No images")
        if len(image_urls) > CAROUSEL_LIMIT:
            raise ValueError(f"Max {CAROUSEL_LIMIT} images per carousel")
        if len(caption) > CAPTION_LIMIT:
            raise ValueError(f"Caption is {len(caption)} chars, max {CAPTION_LIMIT}")

        if len(image_urls) == 1:
            cid = self._container(image_url=image_urls[0], caption=caption)
        else:
            children = [self._container(image_url=u, is_carousel_item="true")
                        for u in image_urls]
            for c in children:
                self._wait(c)
            cid = self._container(media_type="CAROUSEL", children=",".join(children),
                                  caption=caption)
        self._wait(cid)
        media_id = self._call("POST", f"{self.user_id}/media_publish", creation_id=cid)["id"]
        info = self._call("GET", media_id, fields="permalink")
        return {"id": media_id, "permalink": info.get("permalink")}
