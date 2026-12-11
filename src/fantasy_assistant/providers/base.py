"""The provider interface every fantasy platform plugs into."""

from __future__ import annotations

import abc
from importlib import resources
from typing import Any

import yaml

from fantasy_assistant.model import Constraints, Fixture, Player, ScoringRules, Squad


def load_yaml_config(name: str) -> dict[str, Any]:
    """Read one of this package's bundled per-provider YAML config files."""
    text = resources.files("fantasy_assistant.config").joinpath(name).read_text("utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"config {name!r} is not a mapping")
    return data


class FantasyProvider(abc.ABC):
    """Read-only access to one fantasy platform's public data.

    v1 only needs the four public methods below; :meth:`import_squad` is optional
    and may raise :class:`NotImplementedError`. A real implementation would need
    the platform's private, per-user API -- a login token this project
    deliberately doesn't handle, since every provider here only reads public
    data. :mod:`fantasy_assistant.squad_init` (``fla squad init``) is the
    intended substitute: a quick, typo-tolerant way to supply a squad by hand
    instead of a real import.
    """

    #: short lowercase identifier, e.g. "laliga"
    key: str

    #: where the last :meth:`load_players` call got its data from, in plain words
    #: ("live API", "local snapshot", "sample"...). Reports print it so nobody mistakes
    #: the fictional demo league for real data.
    data_origin: str = "not loaded yet"

    @abc.abstractmethod
    def load_players(self) -> list[Player]:
        """The full player universe with current prices and points."""

    @abc.abstractmethod
    def fixtures(self, upcoming: int = 5) -> list[Fixture]:
        """The next ``upcoming`` gameweeks of fixtures."""

    @abc.abstractmethod
    def scoring_rules(self) -> ScoringRules:
        """How this platform turns match events into fantasy points."""

    @abc.abstractmethod
    def constraints(self) -> Constraints:
        """Squad-building rules for this platform."""

    def import_squad(self, *, team_id: str) -> Squad:
        """Fetch the user's current squad. Optional; not needed for v1."""
        raise NotImplementedError(
            f"{type(self).__name__} cannot import a squad yet — provide it via squad.yaml"
        )
