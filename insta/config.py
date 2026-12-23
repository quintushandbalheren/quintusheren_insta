from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Team:
    id: str
    name: str
    sportlink_names: list[str]
    photo: str | None = None          # team photo (Full time slide)
    player_photo: str | None = None   # Next match slide; a transparent PNG cut-out works best
    league: str | None = None         # header text; defaults to the Sportlink competition

    def matches_name(self, name: str) -> bool:
        """'Drive in Units/Quintus HS1 (h)' matches pattern 'Quintus HS1':
        sponsor prefixes (before '/') and '(h)'/'#' suffixes are ignored."""
        n = _norm(clean_team_name(name))
        return any(n == (p := _norm(s)) or n.endswith("/" + p) for s in self.sportlink_names)


@dataclass
class Config:
    club: dict
    teams: list[Team]
    tz: ZoneInfo
    days_ahead: int
    days_back: int
    width: int
    height: int
    jpeg_quality: int
    raw: dict = field(repr=False, default_factory=dict)

    def team(self, team_id: str) -> Team:
        for t in self.teams:
            if t.id == team_id:
                return t
        raise KeyError(team_id)


def clean_team_name(name: str) -> str:
    """Strip Sportlink suffixes: 'UniVerde HS2# (h)' -> 'UniVerde HS2'."""
    return re.sub(r"\s*\((h|d|g|m|v|H|D|G|M|V)\)\s*$", "", name).replace("#", "").strip()


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def load_config(path: str | os.PathLike | None = None) -> Config:
    path = Path(path) if path else ROOT / "config.yaml"
    data = yaml.safe_load(path.read_text())
    return Config(
        club=data["club"],
        teams=[Team(**t) for t in data["teams"]],
        tz=ZoneInfo(data.get("timezone", "Europe/Amsterdam")),
        days_ahead=data.get("announcements", {}).get("days_ahead", 7),
        days_back=data.get("results", {}).get("days_back", 7),
        width=data.get("image", {}).get("width", 1080),
        height=data.get("image", {}).get("height", 1350),
        jpeg_quality=data.get("image", {}).get("jpeg_quality", 92),
        raw=data,
    )


def env(name: str, required: bool = True) -> str | None:
    val = os.environ.get(name)
    if required and not val:
        raise SystemExit(f"Missing required environment variable: {name}")
    return val
