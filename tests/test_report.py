from __future__ import annotations

from pathlib import Path

import pytest

from fantasy_assistant.model import Constraints, Fixture, Player, Squad, SquadPlayer
from fantasy_assistant.providers.laliga_fantasy import LaLigaFantasyProvider
from fantasy_assistant.report import build_report
from fantasy_assistant.squad_io import load_squad

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "squad.example.yaml"


@pytest.fixture
def world() -> tuple[Squad, list[Player], list[Fixture], Constraints]:
    prov = LaLigaFantasyProvider(source="csv")
    universe = prov.load_players()
    return (
        load_squad(EXAMPLE, universe), universe, prov.fixtures(upcoming=5), prov.constraints(),
    )


def test_report_contains_every_section(
    world: tuple[Squad, list[Player], list[Fixture], Constraints],
) -> None:
    squad, universe, fixtures, constraints = world
    page = build_report(squad, universe, fixtures, constraints, horizon=3)

    assert page.startswith("<!doctype html>")
    for heading in ("Your squad", "Recommended XI", "Suggested transfers", "Backtest"):
        assert heading in page
    assert "Abad" in page                      # a player from the example squad
    assert "<svg" in page                      # the pitch and the backtest chart
    assert "<script" not in page               # self-contained, no JavaScript


def test_report_warns_when_data_is_the_fictional_sample(
    world: tuple[Squad, list[Player], list[Fixture], Constraints],
) -> None:
    squad, universe, fixtures, constraints = world
    assert "fictional" in build_report(squad, universe, fixtures, constraints, origin="sample")
    live = build_report(squad, universe, fixtures, constraints, origin="live Biwenger API")
    assert "fictional" not in live
    assert "live Biwenger API" in live


def test_report_escapes_names_that_came_from_data(
    world: tuple[Squad, list[Player], list[Fixture], Constraints],
) -> None:
    squad, universe, fixtures, constraints = world
    evil = squad.players[0].player.model_copy(update={"name": "<script>alert(1)</script>"})
    squad.players[0] = SquadPlayer(player=evil, in_lineup=True)
    page = build_report(squad, [evil, *universe], fixtures, constraints)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_report_skips_the_backtest_without_a_flagged_captain(
    world: tuple[Squad, list[Player], list[Fixture], Constraints],
) -> None:
    squad, universe, fixtures, constraints = world
    for sp in squad.players:
        sp.is_captain = False
    page = build_report(squad, universe, fixtures, constraints)
    assert "Skipped" in page
    assert "Your squad" in page                # everything else still renders
