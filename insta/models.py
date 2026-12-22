from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime


@dataclass
class Match:
    team_id: str            # our team id from config (heren1, ...)
    code: str               # sportlink wedstrijdcode (unique id)
    kickoff: datetime       # timezone-aware
    home: str
    away: str
    we_are_home: bool
    venue: str = ""
    city: str = ""
    address: str = ""       # "Straat 1, Plaats" (announcements only)
    competition: str = ""
    home_logo: str | None = None
    away_logo: str | None = None
    home_score: int | None = None
    away_score: int | None = None

    @property
    def opponent(self) -> str:
        return self.away if self.we_are_home else self.home

    @property
    def has_result(self) -> bool:
        return self.home_score is not None and self.away_score is not None

    @property
    def our_score(self) -> int | None:
        return self.home_score if self.we_are_home else self.away_score

    @property
    def their_score(self) -> int | None:
        return self.away_score if self.we_are_home else self.home_score

    @property
    def outcome(self) -> str | None:
        """'win' | 'draw' | 'loss' | None"""
        if not self.has_result:
            return None
        if self.our_score > self.their_score:
            return "win"
        if self.our_score < self.their_score:
            return "loss"
        return "draw"

    @property
    def day(self) -> date:
        return self.kickoff.date()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["kickoff"] = self.kickoff.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Match":
        d = dict(d)
        d["kickoff"] = datetime.fromisoformat(d["kickoff"])
        return cls(**d)
