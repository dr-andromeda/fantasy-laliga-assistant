"""Refresh the local player database from a live source.

``fla data update`` asks a provider for today's players (prices, points, form, status)
and the next fixtures, and writes them to ``data/players.csv`` and ``data/fixtures.csv``
-- a local snapshot that is git-ignored, so real data never ends up in the repository.
The first line records when it was fetched, so a stale snapshot can be called out
instead of silently trusted.

Why a snapshot at all, when ``--provider biwenger`` already reads live data on every
command? Because it keeps working offline, because the official LaLiga Fantasy endpoint
is frequently down (the ``laliga`` provider falls back to this file), and because one
fetch is gentler on a public API than a fetch per command.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:  # only a type here; importing it at runtime would make a cycle with the providers
    from fantasy_assistant.providers.base import FantasyProvider

PLAYER_FIELDS = [
    "id", "name", "team", "position", "price", "total_points", "points_by_gameweek", "status",
]
FIXTURE_FIELDS = ["gameweek", "home_team", "away_team"]
#: a snapshot older than this gets a "run fla data update" nudge
STALE_AFTER_DAYS = 7

_FETCHED = re.compile(r"^#\s*fetched:\s*(\S+)")


class SnapshotInfo(BaseModel):
    players: int
    fixtures: int
    fetched_at: str
    origin: str
    players_path: str
    fixtures_path: str | None


def read_fetched_at(path: Path) -> dt.datetime | None:
    """When the snapshot at ``path`` was fetched, from its header, or ``None`` if unknown."""
    try:
        with path.open(encoding="utf-8") as fh:
            for _ in range(5):
                m = _FETCHED.match(fh.readline())
                if m:
                    return dt.datetime.fromisoformat(m.group(1))
    except (OSError, ValueError):
        pass
    return None


def age_in_days(path: Path, *, now: dt.datetime | None = None) -> int | None:
    fetched = read_fetched_at(path)
    if fetched is None:
        return None
    return max(0, ((now or dt.datetime.now(dt.UTC)) - fetched).days)


def write_snapshot(
    provider: FantasyProvider,
    out_dir: Path | str = "data",
    *,
    upcoming: int = 5,
    now: dt.datetime | None = None,
) -> SnapshotInfo:
    """Fetch from ``provider`` and (over)write the local snapshot in ``out_dir``."""
    out = Path(out_dir)
    if out.name == "sample":
        raise ValueError("refusing to overwrite the bundled sample dataset")

    players = provider.load_players()
    if not players:
        raise ValueError("the source returned no players; keeping the existing snapshot")
    fixtures = provider.fixtures(upcoming=upcoming)

    stamp = (now or dt.datetime.now(dt.UTC)).replace(microsecond=0).isoformat()
    note = f"# fetched: {stamp}\n# origin: {provider.data_origin}. Local copy, not committed.\n"
    out.mkdir(parents=True, exist_ok=True)

    players_path = out / "players.csv"
    with players_path.open("w", newline="", encoding="utf-8") as fh:
        fh.write(note)
        writer = csv.DictWriter(fh, fieldnames=PLAYER_FIELDS)
        writer.writeheader()
        for p in players:
            writer.writerow({
                "id": p.id, "name": p.name, "team": p.team, "position": p.position.value,
                "price": p.price, "total_points": p.total_points,
                "points_by_gameweek": ";".join(str(x) for x in p.points_by_gameweek),
                "status": p.status.value,
            })

    fixtures_path = out / "fixtures.csv"
    if fixtures:
        with fixtures_path.open("w", newline="", encoding="utf-8") as fh:
            fh.write(note)
            writer = csv.DictWriter(fh, fieldnames=FIXTURE_FIELDS)
            writer.writeheader()
            for f in fixtures:
                writer.writerow({
                    "gameweek": f.gameweek, "home_team": f.home_team, "away_team": f.away_team,
                })
    else:
        # don't leave last week's fixtures next to this week's players
        fixtures_path.unlink(missing_ok=True)

    return SnapshotInfo(
        players=len(players), fixtures=len(fixtures), fetched_at=stamp,
        origin=provider.data_origin, players_path=str(players_path),
        fixtures_path=str(fixtures_path) if fixtures else None,
    )
