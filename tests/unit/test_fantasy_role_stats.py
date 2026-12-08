"""
Per-role stat fields on the fantasy roster / games responses.

Skaters score from GP/G/A/penalties, goalies from GP/wins/ties/shutouts and refs
from games officiated / penalties called / game misconducts, so every per-player
stat line must carry all of those inputs — the UI picks the columns by role.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.blueprints.fantasy import (
    ROLE_TOTAL_KEYS,
    _game_score_fields,
    _role_rank,
    _role_total_columns,
    _role_totals,
)
from app.models.fantasy_game_scores import FantasyGameScores


# The shared conftest's autouse ``db_session`` fixture needs the Flask app + SQLite
# create_all (which currently fails on JSONB columns). Override it here so these
# tests stay independent of that.
@pytest.fixture(autouse=True)
def db_session():
    yield None


def _score(**kw):
    base = dict(
        goals=0, assists=0, penalties=0, games_played=0,
        is_goalie_win=False, is_shutout=False, is_goalie_tie=False,
        ref_games=0, ref_penalties=0, ref_gm=0,
    )
    base.update(kw)
    return SimpleNamespace(**base)


class TestGameScoreFields:
    def test_ref_row_carries_calls_and_misconducts(self):
        out = _game_score_fields(_score(ref_games=1, ref_penalties=6, ref_gm=1))
        assert out["ref_games"] == 1
        assert out["ref_penalties"] == 6
        assert out["ref_gm"] == 1
        assert out["games_played"] == 0

    def test_goalie_row_carries_outcome_flags(self):
        out = _game_score_fields(_score(games_played=1, is_goalie_win=True, is_shutout=True))
        assert out["is_goalie_win"] is True
        assert out["is_shutout"] is True
        assert out["is_goalie_tie"] is False

    def test_unscored_player_is_all_zero(self):
        out = _game_score_fields(None)
        assert set(out) == {
            "goals", "assists", "penalties", "games_played",
            "is_goalie_win", "is_shutout", "is_goalie_tie",
            "ref_games", "ref_penalties", "ref_gm",
        }
        assert not any(out.values())


class TestRoleTotals:
    def test_none_sums_become_zero(self):
        row = SimpleNamespace(**{k: None for k in ROLE_TOTAL_KEYS})
        assert _role_totals(row) == {k: 0 for k in ROLE_TOTAL_KEYS}

    def test_every_role_field_present(self):
        for k in ("gp", "goals", "assists", "penalties", "wins", "ties", "shutouts",
                  "ref_games", "ref_penalties", "ref_gm"):
            assert k in ROLE_TOTAL_KEYS

    def test_aggregates_real_rows_per_player(self):
        """Run the actual SELECT columns against SQLite (booleans summed as ints)."""
        engine = create_engine("sqlite:///:memory:")
        FantasyGameScores.__table__.create(engine)
        rows = [
            # skater 1: two games
            dict(hb_human_id=1, game_id=10, goals=2, assists=1, penalties=1, games_played=1),
            dict(hb_human_id=1, game_id=11, goals=0, assists=2, penalties=0, games_played=1),
            # goalie 2: win+shutout, tie, loss
            dict(hb_human_id=2, game_id=10, games_played=1, is_goalie_win=True, is_shutout=True),
            dict(hb_human_id=2, game_id=11, games_played=1, is_goalie_tie=True),
            dict(hb_human_id=2, game_id=12, games_played=1),
            # ref 3: two games officiated
            dict(hb_human_id=3, game_id=10, games_played=0, ref_games=1, ref_penalties=6, ref_gm=1),
            dict(hb_human_id=3, game_id=11, games_played=0, ref_games=1, ref_penalties=2, ref_gm=0),
        ]
        with Session(engine) as s:
            for r in rows:
                s.add(FantasyGameScores(league_id=1, user_id=1, points=0, **r))
            s.commit()
            got = {
                r.hb_human_id: _role_totals(r)
                for r in s.execute(
                    select(FantasyGameScores.hb_human_id, *_role_total_columns())
                    .group_by(FantasyGameScores.hb_human_id)
                ).all()
            }

        assert got[1] == dict(goals=2, assists=3, penalties=1, gp=2, wins=0, ties=0,
                              shutouts=0, ref_games=0, ref_penalties=0, ref_gm=0)
        assert got[2] == dict(goals=0, assists=0, penalties=0, gp=3, wins=1, ties=1,
                              shutouts=1, ref_games=0, ref_penalties=0, ref_gm=0)
        assert got[3] == dict(goals=0, assists=0, penalties=0, gp=0, wins=0, ties=0,
                              shutouts=0, ref_games=2, ref_penalties=8, ref_gm=1)


class TestRoleOrder:
    def test_skaters_then_goalie_then_ref(self):
        players = [
            {"name": "ref", "is_ref": True, "fantasy_points": 50},
            {"name": "goalie", "is_goalie": True, "fantasy_points": 40},
            {"name": "skater_lo", "fantasy_points": 5},
            {"name": "skater_hi", "fantasy_points": 30},
        ]
        players.sort(key=lambda p: (_role_rank(p), -p["fantasy_points"]))
        assert [p["name"] for p in players] == ["skater_hi", "skater_lo", "goalie", "ref"]
