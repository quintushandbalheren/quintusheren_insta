"""Post definitions: which slides a post has and what goes on them.

A post is described by a JSON-serialisable "spec" that is stored inside the
draft issue, so it can be re-rendered later (e.g. with a match photo that was
attached to the issue) without hitting Sportlink again.

spec = {
  "type": "announcement" | "results",
  "key": "announcement-2027-01-06",       # used to avoid duplicate drafts
  "matches": [Match.to_dict(), ...],
  "photos": {"<slot>": "local/path.jpg"}, # overrides of default team photos
}

Photo slots:
  announcement -> "cover"           (one photo for the single slide)
  results      -> "<team_id>" each  (photo per team slide)
"""
from __future__ import annotations

from datetime import date

from .config import Config
from .models import Match

WEEKDAYS = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]
MONTHS = ["januari", "februari", "maart", "april", "mei", "juni", "juli",
          "augustus", "september", "oktober", "november", "december"]
OUTCOME_NL = {"win": "Winst", "draw": "Gelijk", "loss": "Verlies"}


def nl_date(d: date, weekday: bool = True) -> str:
    s = f"{d.day} {MONTHS[d.month - 1]}"
    return f"{WEEKDAYS[d.weekday()]} {s}" if weekday else s


def make_spec(kind: str, matches: list[Match], today: date) -> dict:
    return {
        "type": kind,
        "key": f"{kind}-{today.isoformat()}",
        "matches": [m.to_dict() for m in matches],
        "photos": {},
    }


def photo_slots(spec: dict) -> list[tuple[str, str]]:
    """[(slot_id, human label)] that can receive a custom photo."""
    if spec["type"] == "announcement":
        return [("cover", "Achtergrondfoto aankondiging")]
    return [(m["team_id"], f"Foto {m['team_id']}") for m in spec["matches"]]


def _match_ctx(m: Match, cfg: Config) -> dict:
    team = cfg.team(m.team_id)
    return {
        "team": team.name,
        "team_id": team.id,
        "home": m.home,
        "away": m.away,
        "opponent": m.opponent,
        "we_are_home": m.we_are_home,
        "home_away": "THUIS" if m.we_are_home else "UIT",
        "date": nl_date(m.day),
        "date_short": f"{WEEKDAYS[m.day.weekday()][:2]} {m.day.day}/{m.day.month}",
        "time": m.kickoff.strftime("%H:%M"),
        "venue": m.venue,
        "city": m.city,
        "address": m.address,
        "location": m.address or m.city,
        "competition": m.competition,
        "home_logo": m.home_logo,
        "away_logo": m.away_logo,
        "home_score": m.home_score,
        "away_score": m.away_score,
        "our_score": m.our_score,
        "their_score": m.their_score,
        "outcome": m.outcome,
        "outcome_nl": OUTCOME_NL.get(m.outcome or "", ""),
    }


def slides(spec: dict, cfg: Config) -> list[tuple[str, dict, str | None]]:
    """[(template_name, context, photo_path_or_None)] for every slide."""
    matches = [Match.from_dict(d) for d in spec["matches"]]
    photos = spec.get("photos", {})
    ctxs = [_match_ctx(m, cfg) for m in matches]

    if spec["type"] == "announcement":
        days = sorted({m.day for m in matches})
        if len(days) == 1:
            period = nl_date(days[0])
        else:
            period = f"{nl_date(days[0], False)} – {nl_date(days[-1], False)}"
        return [("announcement.html", {"matches": ctxs, "period": period},
                 photos.get("cover"))]

    out = [("results_overview.html", {"matches": ctxs}, None)]
    for ctx in ctxs:
        team = cfg.team(ctx["team_id"])
        out.append(("result_team.html", {"m": ctx},
                    photos.get(team.id) or team.photo))
    return out


def default_caption(spec: dict, cfg: Config) -> str:
    matches = [Match.from_dict(d) for d in spec["matches"]]
    tags = " ".join(cfg.club.get("hashtags", []))
    lines: list[str] = []
    if spec["type"] == "announcement":
        lines.append("🤾‍♂️ Wedstrijden komend weekend!")
        lines.append("")
        for m in matches:
            loc = "🏠" if m.we_are_home else "✈️"
            lines.append(f"{loc} {cfg.team(m.team_id).name}: {m.home} – {m.away}")
            lines.append(f"   📅 {nl_date(m.day)} ⏰ {m.kickoff:%H:%M}")
            loc = ", ".join(x for x in (m.venue, m.address or m.city) if x)
            if loc:
                lines.append(f"   📍 {loc}")
        lines.append("")
        lines.append("Kom langs en steun onze heren! 💪")
    else:
        lines.append("📊 Uitslagen van het weekend")
        lines.append("")
        icon = {"win": "✅", "draw": "🤝", "loss": "❌"}
        for m in matches:
            lines.append(f"{icon[m.outcome]} {cfg.team(m.team_id).name}: "
                         f"{m.home} {m.home_score} – {m.away_score} {m.away}")
        lines.append("")
        lines.append("✍️ [Schrijf hier een kort verslag]")
    lines.append("")
    lines.append(tags)
    return "\n".join(lines).strip()
