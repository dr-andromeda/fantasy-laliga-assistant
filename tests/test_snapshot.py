from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from fantasy_assistant.cli import app
from fantasy_assistant.model import Constraints, Fixture, Player, ScoringRules
from fantasy_assistant.providers.base import FantasyProvider
from fantasy_assistant.providers.biwenger import BiwengerProvider
from fantasy_assistant.providers.laliga_fantasy import LaLigaFantasyProvider
from fantasy_assistant.snapshot import age_in_days, read_fetched_at, write_snapshot

runner = CliRunner()

_PAYLOAD: dict[str, Any] = {
    "teams": {
        "1": {"name": "Home FC", "nextGames": [
            {"id": 100, "date": 1000, "round": {"id": 5}, "home": {"id": 1}, "away": {"id": 2}}]},
        "2": {"name": "Away FC", "nextGames": [
            {"id": 100, "date": 1000, "round": {"id": 5}, "home": {"id": 1}, "away": {"id": 2}}]},
    },
    "players": {
        "10": {"id": 10, "name": "Star", "teamID": 1, "position": 3, "price": 15_000_000,
               "points": 40, "fitness": [8, 6, 5], "status": "ok"},
        "12": {"id": 12, "name": "Hurt", "teamID": 2, "position": 4, "price": 3_000_000,
               "points": 5, "fitness": [], "status": "injured"},
    },
}


def _biwenger() -> BiwengerProvider:
    prov = BiwengerProvider()
    prov._cache = _PAYLOAD  # no network in tests
    return prov


def test_write_snapshot_round_trips_through_the_laliga_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.UTC)
    info = write_snapshot(_biwenger(), tmp_path, now=now)

    assert info.players == 2 and info.fixtures == 1
    assert read_fetched_at(tmp_path / "players.csv") == now

    local = LaLigaFantasyProvider(source="auto", data_dir=tmp_path)
    monkeypatch.setattr(local, "_get", _always_down)
    players = {p.name: p for p in local.load_players()}
    assert players["Star"].price == 15_000_000
    assert players["Star"].points_by_gameweek == [8, 6, 5]
    assert players["Hurt"].status.value == "injured"
    assert local.data_origin.startswith("local snapshot (fetched 2026-12-11")
    assert [f.home_team for f in local.fixtures()] == ["Home FC"]


def _always_down(_path: str) -> object:
    raise httpx.ConnectError("down")


def test_a_stale_snapshot_is_called_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(days=30)
    write_snapshot(_biwenger(), tmp_path, now=long_ago)
    assert (age_in_days(tmp_path / "players.csv") or 0) >= 30

    local = LaLigaFantasyProvider(source="auto", data_dir=tmp_path)
    monkeypatch.setattr(local, "_get", _always_down)
    local.load_players()
    out = capsys.readouterr().out
    assert "days old" in out
    assert "fla data update" in out


def test_refuses_to_overwrite_the_bundled_sample(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="sample"):
        write_snapshot(_biwenger(), tmp_path / "sample")


class _EmptyProvider(FantasyProvider):
    key = "empty"

    def load_players(self) -> list[Player]:
        return []

    def fixtures(self, upcoming: int = 5) -> list[Fixture]:
        return []

    def scoring_rules(self) -> ScoringRules:
        return ScoringRules(provider="empty")

    def constraints(self) -> Constraints:
        return Constraints(provider="empty")


def test_an_empty_source_never_wipes_the_existing_snapshot(tmp_path: Path) -> None:
    write_snapshot(_biwenger(), tmp_path)
    before = (tmp_path / "players.csv").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="no players"):
        write_snapshot(_EmptyProvider(), tmp_path)
    assert (tmp_path / "players.csv").read_text(encoding="utf-8") == before


def test_data_update_command_writes_the_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fantasy_assistant.cli.get_provider", lambda *_a, **_k: _biwenger())
    result = runner.invoke(app, ["data", "update", "--out-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Updated 2 players" in result.output
    assert (tmp_path / "players.csv").exists()


def test_data_update_reports_a_failing_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object, **_k: object) -> BiwengerProvider:
        raise httpx.ConnectError("no network")

    monkeypatch.setattr("fantasy_assistant.cli.get_provider", boom)
    result = runner.invoke(app, ["data", "update", "--out-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "Could not update" in result.output
    assert not (tmp_path / "players.csv").exists()


def test_squad_report_command_writes_an_html_file(tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "squad.example.yaml"
    out = tmp_path / "report.html"
    result = runner.invoke(
        app, ["squad", "report", "--source", "csv", "--squad", str(example), "--out", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "LaLiga Fantasy report" in out.read_text(encoding="utf-8")
