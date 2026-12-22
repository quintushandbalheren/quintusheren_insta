"""Sportlink Club.Dataservice client (the API behind HandbalNL club data).

Docs: https://dataservice.sportlink.com/  — base URL https://data.sportlink.com
Auth is a per-club `client_id` query parameter (the same one your website uses).

Field names differ a bit between sports/versions, so the parser below accepts
several aliases. If something doesn't come through, run
`python -m insta fetch --raw` and adjust the FIELD aliases.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import ROOT, Config, clean_team_name
from .models import Match

BASE_URL = "https://data.sportlink.com"

# First alias that's present & non-empty wins.
FIELD = {
    "code": ["wedstrijdcode", "wedstrijdnummer", "id"],
    "date": ["wedstrijddatum", "datum", "datumopgemaakt"],
    "time": ["aanvangstijd", "tijd"],
    "home": ["thuisteam", "thuisteamnaam"],
    "away": ["uitteam", "uitteamnaam"],
    "venue": ["accommodatie", "sportpark", "locatie"],
    "city": ["plaats"],
    "competition": ["klasse", "competitienaam", "competitie"],
    "home_logo": ["thuisteamlogo", "thuisclublogo"],
    "away_logo": ["uitteamlogo", "uitclublogo"],
    "result": ["uitslag", "einduitslag"],
    "home_score": ["uitslag-thuis", "thuisscore", "doelpuntenthuis"],
    "away_score": ["uitslag-uit", "uitscore", "doelpuntenuit"],
}

SCORE_RE = re.compile(r"(\d+)\s*[-–:]\s*(\d+)")


def _get(row: dict, key: str):
    for alias in FIELD[key]:
        v = row.get(alias)
        if v not in (None, ""):
            return v
    return None


def _session() -> requests.Session:
    """Session that retries connection problems and 5xx/429 with backoff
    (waits ~3, 6, 12s).

    Sportlink blocks GitHub Actions runners, so in CI requests go through the
    Cloudflare Worker in proxy/ — set SPORTLINK_PROXY_URL (+ SPORTLINK_PROXY_KEY).
    """
    retry = Retry(total=3, connect=3, read=3, backoff_factor=3,
                  status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET",))
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=retry))
    if (key := os.environ.get("SPORTLINK_PROXY_KEY")):
        s.headers["X-Proxy-Key"] = key
    return s


def base_url() -> str:
    return (os.environ.get("SPORTLINK_PROXY_URL") or BASE_URL).rstrip("/")


TIMEOUT = (15, 30)  # (connect, read) seconds


def fetch_binary(url: str, session: requests.Session | None = None) -> tuple[bytes, str] | None:
    """Download a Sportlink image (club logo), via the proxy when configured.
    Returns (bytes, content_type) or None on any failure."""
    s = session or _session()
    proxy = os.environ.get("SPORTLINK_PROXY_URL")
    try:
        if proxy:
            r = s.get(f"{proxy.rstrip('/')}/binary", params={"u": url}, timeout=(10, 20))
        else:
            r = s.get(url, timeout=(10, 20))
        r.raise_for_status()
        return r.content, r.headers.get("Content-Type", "image/png").split(";")[0]
    except requests.RequestException as e:
        print(f"warning: could not download logo {url[:80]}: {e}")
        return None


class SportlinkClient:
    def __init__(self, client_id: str, session: requests.Session | None = None):
        self.client_id = client_id
        self.s = session or _session()

    def _call(self, endpoint: str, **params) -> list[dict]:
        params = {"client_id": self.client_id, **params}
        r = self.s.get(f"{base_url()}/{endpoint}", params=params, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        # Some endpoints wrap the list, most return it directly.
        if isinstance(data, dict):
            for v in data.values():
                if isinstance(v, list):
                    return v
            return []
        return data

    def programma(self, days: int) -> list[dict]:
        return self._call(
            "programma",
            aantaldagen=days,
            eigenwedstrijden="JA",
            thuis="JA",
            uit="JA",
            gebruiklokaleteamgegevens="NEE",
        )

    def match_info(self, code: str) -> dict:
        r = self.s.get(f"{base_url()}/wedstrijd-informatie",
                       params={"client_id": self.client_id, "wedstrijdcode": code}, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()

    def uitslagen(self, days: int) -> list[dict]:
        return self._call(
            "uitslagen",
            aantaldagen=days,
            eigenwedstrijden="JA",
            thuis="JA",
            uit="JA",
            gebruiklokaleteamgegevens="NEE",
        )


class SampleClient:
    """Offline client that reads fixtures from tests/fixtures (for previews)."""

    def __init__(self, folder: Path = ROOT / "tests" / "fixtures"):
        self.folder = folder

    def programma(self, days: int) -> list[dict]:
        return json.loads((self.folder / "programma.json").read_text())

    def uitslagen(self, days: int) -> list[dict]:
        return json.loads((self.folder / "uitslagen.json").read_text())

    def match_info(self, code: str) -> dict:
        p = self.folder / "wedstrijd-informatie" / f"{code}.json"
        return json.loads(p.read_text()) if p.exists() else {}


_PARTICLES = {"aan", "de", "den", "der", "het", "in", "op", "bij", "en", "ter", "ten", "van", "onder", "over"}
_PROVINCES = {"dr", "fl", "fr", "gd", "gld", "gr", "lb", "nb", "nh", "ov", "ut", "zh", "zl"}


def nice_city(name: str) -> str:
    """'2635DJ DEN HOORN ZH' -> 'Den Hoorn', "'S-GRAVENHAGE" -> "'s-Gravenhage"."""
    name = re.sub(r"^\d{4}\s?[A-Za-z]{2}\s+", "", (name or "").strip())  # postcode
    words = name.split()
    if words and words[-1].lower() in _PROVINCES and len(words) > 1:
        words = words[:-1]  # drop province suffix
    out = []
    for i, w in enumerate(words):
        parts = []
        for j, part in enumerate(w.split("-")):
            lw = part.lower()
            if lw in ("'s", "'t"):
                parts.append(lw)
            elif (i or j) and lw in _PARTICLES:
                parts.append(lw)
            else:
                parts.append(lw[:1].upper() + lw[1:])
        out.append("-".join(parts))
    return " ".join(out)


def _parse_kickoff(row: dict, cfg: Config) -> datetime | None:
    d = _get(row, "date")
    if not d:
        return None
    try:
        dt = datetime.fromisoformat(str(d).replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(str(d)[:10], "%d-%m-%Y")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=cfg.tz)
    dt = dt.astimezone(cfg.tz)
    t = _get(row, "time")
    if t and re.match(r"^\d{1,2}[:.]\d{2}", str(t)):
        hh, mm = re.split(r"[:.]", str(t))[:2]
        dt = datetime.combine(dt.date(), time(int(hh), int(mm[:2])), tzinfo=cfg.tz)
    return dt


def _parse_score(row: dict) -> tuple[int | None, int | None]:
    hs, as_ = _get(row, "home_score"), _get(row, "away_score")
    if hs is not None and as_ is not None:
        try:
            return int(hs), int(as_)
        except (TypeError, ValueError):
            pass
    res = _get(row, "result")
    if res:
        m = SCORE_RE.search(str(res))
        if m:
            return int(m.group(1)), int(m.group(2))
    return None, None


def parse_match(row: dict, cfg: Config) -> Match | None:
    """Turn a raw Sportlink row into a Match, or None if it's not one of our teams."""
    home, away = _get(row, "home"), _get(row, "away")
    if not home or not away:
        return None
    team, we_home = None, False
    for t in cfg.teams:
        if t.matches_name(home):
            team, we_home = t, True
            break
        if t.matches_name(away):
            team, we_home = t, False
            break
    if team is None:
        return None
    if re.search(r"afgelast|uitgesteld|vervallen", str(row.get("status", "")), re.I):
        return None
    kickoff = _parse_kickoff(row, cfg)
    if kickoff is None:
        return None
    hs, as_ = _parse_score(row)
    return Match(
        team_id=team.id,
        code=str(_get(row, "code") or f"{team.id}-{kickoff:%Y%m%d}"),
        kickoff=kickoff,
        home=clean_team_name(home),
        away=clean_team_name(away),
        we_are_home=we_home,
        venue=_get(row, "venue") or "",
        city=nice_city(_get(row, "city") or ""),
        competition=_get(row, "competition") or "",
        home_logo=_get(row, "home_logo"),
        away_logo=_get(row, "away_logo"),
        home_score=hs,
        away_score=as_,
    )


def _sort(matches: list[Match], cfg: Config) -> list[Match]:
    order = {t.id: i for i, t in enumerate(cfg.teams)}
    return sorted(matches, key=lambda m: (order[m.team_id], m.kickoff))


def upcoming_matches(client, cfg: Config, today: date) -> list[Match]:
    end = today + timedelta(days=cfg.days_ahead)
    out = []
    # Sportlink counts aantaldagen from the real current date; widen the request
    # when simulating a future date (--date).
    days = max(cfg.days_ahead, (end - datetime.now(cfg.tz).date()).days)
    for row in client.programma(days):
        m = parse_match(row, cfg)
        if m and today <= m.day < end:
            out.append(m)
    for m in out:
        _add_location(client, m)
    return _sort(out, cfg)


def _add_location(client, m: Match):
    """Fill venue/address from the wedstrijd-informatie endpoint (best effort)."""
    try:
        acc = (client.match_info(m.code) or {}).get("accommodatie") or {}
    except Exception as e:  # address is nice-to-have, never fail the post on it
        print(f"warning: no match info for {m.code}: {e}")
        return
    if acc.get("naam"):
        m.venue = acc["naam"]
    city = nice_city(acc.get("plaats", "")) or m.city
    m.city = city
    if acc.get("straat"):
        m.address = f"{acc['straat']}, {city}" if city else acc["straat"]


def recent_results(client, cfg: Config, today: date) -> list[Match]:
    start = today - timedelta(days=cfg.days_back)
    out = []
    days = max(cfg.days_back, (datetime.now(cfg.tz).date() - start).days)
    for row in client.uitslagen(days):
        m = parse_match(row, cfg)
        if m and m.has_result and start < m.day <= today:
            out.append(m)
    return _sort(out, cfg)
