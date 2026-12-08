"""
Fantasy blueprint.

GET  /api/fantasy/levels               — list eligible levels with pool sizes
POST /api/fantasy/leagues              — create a league (require_auth)
GET  /api/fantasy/leagues              — list all leagues (optional_auth)
GET  /api/fantasy/leagues/<id>         — league detail + managers + status
POST /api/fantasy/leagues/<id>/join    — join a league (require_auth)
GET  /api/fantasy/leagues/<id>/pool    — available players (not yet drafted)
POST /api/fantasy/leagues/<id>/draft   — make a pick (require_auth)
GET  /api/fantasy/leagues/<id>/draft/queue — current draft state
GET  /api/fantasy/leagues/<id>/roster/<user_id> — a manager's roster
GET  /api/fantasy/leagues/<id>/standings   — league standings
POST /api/fantasy/leagues/<id>/open-draft  — open draft (creator only, require_auth)
POST /api/fantasy/leagues/<id>/start   — start season (creator only, require_auth)
"""

import random
import string
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select, func, or_, text

from app.auth.jwt_validator import require_auth, optional_auth
from app.db import HBSession, PredSession
from app.models.fantasy_league import FantasyLeague
from app.models.fantasy_manager import FantasyManager
from app.models.fantasy_roster import FantasyRoster
from app.models.fantasy_draft_queue import FantasyDraftQueue
from app.models.fantasy_standings import FantasyStandings
from app.models.pred_user import PredUser
from app.utils.names import format_player_name
from app.utils.response import error_response, reject_if_migrated
from hockey_blast_common_lib.game_status import StatusId, FINAL_STATUS_IDS


# ── Per-role stat fields ──────────────────────────────────────────────────────
# Each roster role scores from different inputs (see fantasy_scoring_service.
# _compute_points), so every per-player stat line carries all of them and the
# UI picks the columns for the player's role:
#   skater: games_played, goals, assists, penalties (a COUNT, not minutes)
#   goalie: games_played, wins, ties, shutouts
#   ref:    ref_games, ref_penalties (called), ref_gm (game misconducts given)


def _game_score_fields(sc) -> dict:
    """Stat fields of ONE fantasy_game_scores row (None = not scored -> zeros)."""
    return {
        "goals": sc.goals if sc else 0,
        "assists": sc.assists if sc else 0,
        "penalties": sc.penalties if sc else 0,
        "games_played": sc.games_played if sc else 0,
        "is_goalie_win": bool(sc.is_goalie_win) if sc else False,
        "is_shutout": bool(sc.is_shutout) if sc else False,
        "is_goalie_tie": bool(sc.is_goalie_tie) if sc else False,
        "ref_games": sc.ref_games if sc else 0,
        "ref_penalties": sc.ref_penalties if sc else 0,
        "ref_gm": sc.ref_gm if sc else 0,
    }


def _role_total_columns():
    """SELECT columns summing every role's scoring inputs over fantasy_game_scores."""
    from sqlalchemy import Integer, cast
    from app.models.fantasy_game_scores import FantasyGameScores as S

    return (
        func.sum(S.goals).label("goals"),
        func.sum(S.assists).label("assists"),
        func.sum(S.penalties).label("penalties"),
        func.sum(S.games_played).label("gp"),
        func.sum(cast(S.is_goalie_win, Integer)).label("wins"),
        func.sum(cast(S.is_goalie_tie, Integer)).label("ties"),
        func.sum(cast(S.is_shutout, Integer)).label("shutouts"),
        func.sum(S.ref_games).label("ref_games"),
        func.sum(S.ref_penalties).label("ref_penalties"),
        func.sum(S.ref_gm).label("ref_gm"),
    )


ROLE_TOTAL_KEYS = (
    "goals", "assists", "penalties", "gp",
    "wins", "ties", "shutouts",
    "ref_games", "ref_penalties", "ref_gm",
)


def _role_rank(p) -> int:
    """Display order of a roster role: skaters 0, goalies 1, refs 2."""
    if p.get("is_ref"):
        return 2
    if p.get("is_goalie"):
        return 1
    return 0


def _role_totals(row) -> dict:
    """Aggregated row from _role_total_columns() -> int totals (None -> 0)."""
    return {k: int(getattr(row, k, None) or 0) for k in ROLE_TOTAL_KEYS}


fantasy_bp = Blueprint("fantasy", __name__)


# ── Levels ────────────────────────────────────────────────────────────────────

def parse_league_dt(val):
    """Parse a league datetime from the API — ISO (with or without Z) or plain forms."""
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    from datetime import timezone as _tz
    normalized = str(val).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(val), fmt).replace(tzinfo=_tz.utc)
        except ValueError:
            continue
    return None


def validate_draft_window(opens_at, closes_at, season_starts_at):
    """
    Returns an error message if the draft window is impossible, else None.

    A draft that closes after the season starts silently loses games: scoring only
    counts games on/after season_starts_at, so anything played while the draft is
    still running never scores for anyone.
    """
    if opens_at and closes_at and closes_at <= opens_at:
        return "Draft Closes must be after Draft Opens"
    if closes_at and season_starts_at and closes_at > season_starts_at:
        return "Draft Closes must be on or before Season Starts — games played while the draft is still running are not scored"
    if opens_at and season_starts_at and opens_at >= season_starts_at:
        return "Draft Opens must be before Season Starts"
    return None


@fantasy_bp.route("/levels", methods=["GET"])
@optional_auth
def list_levels():
    """GET /api/fantasy/levels — list levels that have a fantasy league for the current season."""
    from hockey_blast_common_lib.models import Level
    from hockey_blast_common_lib.stats_models import LevelStatsSkater
    from app.models.fantasy_league import FantasyLeague
    from app.db import PredSession

    hb = HBSession()
    pred = PredSession()
    org_id = request.args.get("org_id", 1, type=int)
    season_label = request.args.get("season_label", "Spring 2026")

    # Fetch all fantasy leagues for this org+season (not just level_ids)
    # We need hb_league_id per level so the create form can pass it through.
    # A level may appear in multiple HB leagues (e.g. O35 in Masters and Over35) —
    # each becomes a separate entry in the dropdown.
    existing_leagues = pred.execute(
        select(FantasyLeague.level_id, FantasyLeague.hb_league_id)
        .where(
            FantasyLeague.org_id == org_id,
            FantasyLeague.season_label == season_label,
            FantasyLeague.status.notin_(["completed"]),
        )
        .distinct()
    ).all()

    if not existing_leagues:
        return jsonify({"levels": []})

    # Build a map: level_id -> set of hb_league_ids
    from collections import defaultdict
    level_to_hb_leagues = defaultdict(set)
    for row in existing_leagues:
        level_to_hb_leagues[row.level_id].add(row.hb_league_id)

    existing_level_ids = set(level_to_hb_leagues.keys())

    # Get level metadata + skater counts
    stmt = (
        select(Level, func.count(LevelStatsSkater.human_id).label("skater_count"))
        .join(LevelStatsSkater, LevelStatsSkater.level_id == Level.id, isouter=True)
        .where(Level.id.in_(existing_level_ids))
        .group_by(Level.id)
        .order_by(Level.skill_value.asc().nullslast())
    )

    rows = hb.execute(stmt).all()

    # Build HB league name map for display
    from hockey_blast_common_lib.models import League as HBLeague
    hb_league_names = {}
    all_hb_league_ids = {lid for lids in level_to_hb_leagues.values() for lid in lids if lid}
    if all_hb_league_ids:
        hb_league_rows = hb.execute(
            select(HBLeague.id, HBLeague.league_name).where(HBLeague.id.in_(all_hb_league_ids))
        ).all()
        hb_league_names = {r.id: r.league_name for r in hb_league_rows}

    levels = []
    for level, skater_count in rows:
        usable = int(skater_count * 0.7)
        roster_skaters = 5
        for r in range(10, 4, -1):
            if usable // r >= 4:
                roster_skaters = r
                break
        max_managers = min(12, usable // roster_skaters) if roster_skaters > 0 else 4
        max_managers = max(0, max_managers)
        if max_managers < 4:
            continue  # skip levels with insufficient pool

        level_name = level.short_name or level.level_name or str(level.id)
        hb_league_ids = sorted(lv for lv in level_to_hb_leagues[level.id] if lv is not None)

        if len(hb_league_ids) > 1:
            # Multiple HB leagues for same level — emit one entry per HB league
            for hb_lid in hb_league_ids:
                hb_lname = hb_league_names.get(hb_lid, str(hb_lid))
                levels.append({
                    "level_id": level.id,
                    "level_name": level_name,
                    "hb_league_id": hb_lid,
                    "hb_league_name": hb_lname,
                    "display_name": f"{level_name} ({hb_lname})",
                    "org_id": level.org_id,
                    "skater_count": skater_count,
                    "roster_skaters": roster_skaters,
                    "max_managers": max_managers,
                })
        else:
            hb_lid = hb_league_ids[0] if hb_league_ids else None
            levels.append({
                "level_id": level.id,
                "level_name": level_name,
                "hb_league_id": hb_lid,
                "hb_league_name": hb_league_names.get(hb_lid) if hb_lid else None,
                "display_name": level_name,
                "org_id": level.org_id,
                "skater_count": skater_count,
                "roster_skaters": roster_skaters,
                "max_managers": max_managers,
            })

    return jsonify({"levels": levels})



# ── Public level/league selectors (for user create form) ──────────────────────

@fantasy_bp.route("/hb-leagues", methods=["GET"])
def list_hb_leagues():
    """GET /api/fantasy/hb-leagues?org_id=1 — list HB leagues for org (public)."""
    from hockey_blast_common_lib.models import League
    from app.db import HBSession
    org_id = request.args.get("org_id", 1, type=int)
    hb = HBSession()
    leagues = hb.execute(
        select(League).where(League.org_id == org_id).order_by(League.league_name)
    ).scalars().all()
    return jsonify({"leagues": [{"id": l.id, "league_name": l.league_name} for l in leagues]})


@fantasy_bp.route("/active-levels", methods=["GET"])
def list_active_levels():
    """GET /api/fantasy/active-levels?org_id=1&league_id=2 — active levels (public)."""
    from datetime import date, timedelta
    from hockey_blast_common_lib.models import Season, Division, Level
    from app.db import HBSession
    import re

    org_id = request.args.get("org_id", 1, type=int)
    league_id = request.args.get("league_id", None, type=int)

    hb = HBSession()
    cutoff = date.today() - timedelta(days=30)

    stmt = (
        select(Division.level_id, Level.level_name, Level.short_name)
        .join(Season, Season.id == Division.season_id)
        .join(Level, Level.id == Division.level_id)
        .where(Season.org_id == org_id, Season.end_date >= cutoff)
        .distinct()
    )
    if league_id:
        stmt = stmt.where(Season.league_id == league_id)

    rows = hb.execute(stmt).all()

    seen = {}
    for row in rows:
        if row.level_id not in seen:
            seen[row.level_id] = {
                "level_id": row.level_id,
                "level_name": row.level_name,
                "short_name": row.short_name,
            }

    def _natural_sort_key(x):
        name = x["short_name"] or x["level_name"] or ""
        return [int(c) if c.isdigit() else c.lower() for c in re.split(r'(\d+)', name)]

    levels = sorted(
        [v for v in seen.values() if v["short_name"] or v["level_name"]],
        key=_natural_sort_key,
    )
    return jsonify({"levels": levels})



@fantasy_bp.route("/level-pool", methods=["GET"])
def get_level_pool():
    """GET /api/fantasy/level-pool?level_id=X&hb_league_id=Y&org_id=1 — returns max_managers for a level (public)."""
    from hockey_blast_common_lib.models import Level
    from app.db import HBSession
    from app.services.fantasy_pool_service import get_player_pool

    level_id = request.args.get("level_id", type=int)
    hb_league_id = request.args.get("hb_league_id", type=int)
    org_id = request.args.get("org_id", 1, type=int)
    min_games = request.args.get("min_games", 1, type=int)

    if not level_id:
        return jsonify({"error": "level_id required"}), 400

    hb = HBSession()
    level = hb.execute(select(Level).where(Level.id == level_id)).scalar_one_or_none()
    if not level:
        return jsonify({"error": "Level not found"}), 404

    try:
        pool = get_player_pool(level_id, org_id=org_id, league_id=hb_league_id, min_games=min_games)
        return jsonify({
            "max_managers": pool["max_managers"],
            "roster_skaters": pool["roster_skaters"],
            "skater_count": len(pool.get("skaters", [])),
            "teams_this_season": pool.get("teams_this_season"),
            "max_pool_skaters": pool.get("max_pool_skaters"),
            "goalie_count": len(pool.get("goalies", [])),
            "ref_count": len(pool.get("refs", [])),
            "resolved_season_id": pool.get("resolved_season_id"),
            "resolved_season_name": pool.get("resolved_season_name"),
            "last_game_date": pool.get("last_game_date"),
            "new_player_season_id": pool.get("new_player_season_id"),
            "new_player_season_name": pool.get("new_player_season_name"),
            "new_player_count": pool.get("new_player_count", 0),
        })
    except Exception as e:
        return jsonify({"max_managers": 12, "roster_skaters": 8})  # fallback

@fantasy_bp.route("/league-by-code/<string:code>", methods=["GET"])
@require_auth
def get_league_by_code(code: str):
    """GET /api/fantasy/league-by-code/<code> — look up a private league by join code."""
    from app.models.fantasy_league import FantasyLeague
    from app.db import PredSession
    code = code.strip().upper()
    pred = PredSession()
    league = pred.execute(
        select(FantasyLeague).where(FantasyLeague.join_code == code)
    ).scalar_one_or_none()
    if league is None:
        return error_response("NOT_FOUND", "Invalid code — no league found", 404)
    return jsonify({"id": league.id, "name": league.name, "status": league.status})


# ── Leagues ───────────────────────────────────────────────────────────────────

@fantasy_bp.route("/leagues", methods=["POST"])
@require_auth
def create_league():
    """POST /api/fantasy/leagues — create a new fantasy league."""
    data = request.get_json(force=True, silent=True) or {}
    user = g.pred_user

    level_id = data.get("level_id")
    name = (data.get("name") or "").strip()
    team_name = (data.get("team_name") or "").strip()

    if not level_id:
        return error_response("VALIDATION_ERROR", "level_id is required", 400)
    if not name:
        return error_response("VALIDATION_ERROR", "name is required", 400)
    if not team_name:
        return error_response("VALIDATION_ERROR", "team_name is required", 400)

    # Look up level info from HB
    from hockey_blast_common_lib.models import Level
    hb = HBSession()
    level = hb.execute(select(Level).where(Level.id == level_id)).scalar_one_or_none()
    if level is None:
        return error_response("NOT_FOUND", f"Level {level_id} not found", 404)

    level_name = level.short_name or level.level_name or str(level_id)

    # hb_league_id — passed from frontend (comes from levels API).
    # Critical: determines which HB league's stats are used for the player pool.
    hb_league_id = data.get("hb_league_id") or None

    # Minimum games played filter (becomes a league property for drafting)
    try:
        min_games_played = max(1, min(5, int(data.get("min_games_played", 1))))
    except (ValueError, TypeError):
        min_games_played = 1

    # Compute roster sizing using the correct hb_league_id and org_id
    from app.services.fantasy_pool_service import get_player_pool
    try:
        pool_info = get_player_pool(level_id, org_id=level.org_id, league_id=hb_league_id, min_games=min_games_played)
    except Exception as e:
        return error_response("INTERNAL_ERROR", f"Could not load player pool: {e}", 500)

    # draft_season_id = season used to build the player pool (past season, rich stats)
    # hb_season_id = season used for live scoring (starts NULL, auto-assigned when play season starts)
    draft_season_id = pool_info.get("resolved_season_id")
    hb_season_id = None  # will be auto-assigned by scoring service when play season begins

    # Get player pool counts for validation
    total_skaters = len(pool_info.get("skaters", []))
    total_goalies = len(pool_info.get("goalies", []))
    total_refs = len(pool_info.get("refs", []))

    # How many of those skaters will actually play this season. The pool comes from
    # last season's stats and over-counts (players leave); teams * SKATERS_PER_TEAM
    # is the better estimate. Caller may override, but never above the real pool.
    max_pool_skaters = data.get("max_pool_skaters")
    if max_pool_skaters is not None:
        try:
            max_pool_skaters = max(1, min(total_skaters, int(max_pool_skaters)))
        except (ValueError, TypeError):
            max_pool_skaters = None
    if max_pool_skaters is None:
        max_pool_skaters = pool_info.get("max_pool_skaters") or total_skaters
    # Every roster calculation from here on uses the capped count, not the raw pool.
    from app.services.fantasy_pool_service import cap_skater_pool
    draftable_skaters = cap_skater_pool(total_skaters, max_pool_skaters)

    auto_adjust_rosters = bool(data.get("auto_adjust_rosters", False))

    if auto_adjust_rosters:
        # Roster sizes are recomputed when the draft opens based on actual managers joined.
        # Cap max_managers so each manager is guaranteed at least 2 skaters.
        max_managers = draftable_skaters // 2
        max_managers = max(2, max_managers) if max_managers >= 2 else 2

        override = data.get("max_managers_override")
        if override is not None:
            try:
                override = int(override)
                if 2 <= override <= max_managers:
                    max_managers = override
            except (ValueError, TypeError):
                pass

        # Placeholder roster sizes assuming the league fills up — recomputed at draft open.
        roster_skaters = max(1, min(10, draftable_skaters // max_managers))
        roster_goalies = max(0, min(1, total_goalies // max_managers))
        roster_refs = max(0, min(1, total_refs // max_managers))
    else:
        # Get roster sizes from user (skaters 1-10, goalies/refs 1-5; defaults 2/1/1)
        roster_skaters = data.get("roster_skaters", 2)
        roster_goalies = data.get("roster_goalies", 1)
        roster_refs = data.get("roster_refs", 1)

        # Validate roster sizes (skaters 1-10, goalies/refs 0-5)
        try:
            roster_skaters = max(1, min(10, int(roster_skaters)))
            roster_goalies = max(0, min(5, int(roster_goalies)))
            roster_refs = max(0, min(5, int(roster_refs)))
        except (ValueError, TypeError):
            roster_skaters, roster_goalies, roster_refs = 2, 1, 1

        # Default max_managers is min(12, available players per position)
        max_by_skaters = draftable_skaters // roster_skaters if roster_skaters > 0 else 0
        max_by_goalies = total_goalies // roster_goalies if roster_goalies > 0 else 999
        max_by_refs = total_refs // roster_refs if roster_refs > 0 else 999
        max_managers = min(12, max_by_skaters, max_by_goalies, max_by_refs)
        max_managers = max(2, max_managers) if max_managers >= 2 else 2

        # Allow user to override max_managers (must not exceed calculated max)
        override = data.get("max_managers_override")
        if override is not None:
            try:
                override = int(override)
                if 2 <= override <= max_managers:
                    max_managers = override
            except (ValueError, TypeError):
                pass

    if max_managers < 2:
        return error_response("VALIDATION_ERROR", "Not enough players at this level to form a league", 400)

    # draft_closes_at is mandatory — the entire deadline system depends on it
    if not data.get("draft_closes_at"):
        return error_response("VALIDATION_ERROR", "draft_closes_at is required", 400)

    # The draft has to finish before the season it drafts for starts playing. A draft
    # running past the first puck drop can't be fixed after the fact: scoring only
    # counts games on/after season_starts_at, so those games are silently skipped.
    err = validate_draft_window(
        parse_league_dt(data.get("draft_opens_at")),
        parse_league_dt(data.get("draft_closes_at")),
        parse_league_dt(data.get("season_starts_at")),
    )
    if err:
        return error_response("VALIDATION_ERROR", err, 400)

    # Handle private league + join_code
    is_private = bool(data.get("is_private", False))
    join_code = None
    if is_private:
        join_code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))

    pred = PredSession()
    try:
        _parse_dt = parse_league_dt

        league = FantasyLeague(
            name=name,
            level_id=level_id,
            level_name=level_name,
            hb_league_id=hb_league_id,
            hb_season_id=hb_season_id,  # NULL — auto-assigned when play season starts
            draft_season_id=draft_season_id,  # locked to draft pool season
            org_id=level.org_id,
            season_label=data.get("season_label"),
            status="forming",
            max_managers=max_managers,
            roster_skaters=roster_skaters,
            roster_goalies=roster_goalies,
            roster_refs=roster_refs,
            auto_adjust_rosters=auto_adjust_rosters,
            min_games_played=min_games_played,
            max_pool_skaters=max_pool_skaters,
            draft_pick_hours=data.get("draft_pick_hours", 24),
            created_by=user.id,
            is_private=is_private,
            join_code=join_code,
            season_starts_at=_parse_dt(data.get("season_starts_at")),
            draft_opens_at=_parse_dt(data.get("draft_opens_at")),
            draft_closes_at=_parse_dt(data.get("draft_closes_at")),
        )
        pred.add(league)
        pred.flush()

        mgr = FantasyManager(
            league_id=league.id,
            user_id=user.id,
            team_name=team_name,
        )
        pred.add(mgr)
        pred.commit()
        pred.refresh(league)

    except Exception as e:
        pred.rollback()
        return error_response("INTERNAL_ERROR", str(e), 500)

    return jsonify(league.to_dict()), 201


@fantasy_bp.route("/leagues", methods=["GET"])
@optional_auth
def list_leagues():
    """GET /api/fantasy/leagues — list all leagues."""
    pred = PredSession()
    status_filter = request.args.get("status")

    stmt = select(FantasyLeague).order_by(FantasyLeague.created_at.desc())
    if status_filter:
        stmt = stmt.where(FantasyLeague.status == status_filter)

    # Filter: only show public leagues OR leagues where user is a member
    if g.pred_user:
        member_league_ids = select(FantasyManager.league_id).where(FantasyManager.user_id == g.pred_user.id)
        stmt = stmt.where(
            or_(
                FantasyLeague.is_private == False,  # noqa: E712
                FantasyLeague.id.in_(member_league_ids),
            )
        )
    else:
        stmt = stmt.where(FantasyLeague.is_private == False)  # noqa: E712

    leagues = pred.execute(stmt).scalars().all()

    # Batch-load champions for completed leagues
    winner_ids = {l.winner_user_id for l in leagues if l.winner_user_id}
    winner_map = {}
    if winner_ids:
        for mgr, user in pred.execute(
            select(FantasyManager, PredUser)
            .join(PredUser, PredUser.id == FantasyManager.user_id)
            .where(
                FantasyManager.user_id.in_(winner_ids),
                FantasyManager.league_id.in_([l.id for l in leagues]),
            )
        ).all():
            winner_map[(mgr.league_id, mgr.user_id)] = (mgr.team_name, user.display_name)

    # Batch-load org names and HB league names for display
    from hockey_blast_common_lib.models import League as HBLeague
    hb = HBSession()
    org_ids = {l.org_id for l in leagues if l.org_id}
    hb_league_ids = {l.hb_league_id for l in leagues if l.hb_league_id}
    org_names = {}
    hb_league_name_map = {}
    if org_ids:
        from app.services.hb_ref_data import get_orgs

        org_names = {oid: o["name"] for oid, o in get_orgs(org_ids, hb).items() if o}
    if hb_league_ids:
        for row in hb.execute(select(HBLeague.id, HBLeague.league_name).where(HBLeague.id.in_(hb_league_ids))).all():
            hb_league_name_map[row.id] = row.league_name

    result = []
    for league in leagues:
        mgr_count = pred.execute(
            select(func.count()).select_from(FantasyManager).where(FantasyManager.league_id == league.id)
        ).scalar_one()
        d = league.to_dict()
        d["manager_count"] = mgr_count
        d["org_name"] = org_names.get(league.org_id)
        d["hb_league_name"] = hb_league_name_map.get(league.hb_league_id) if league.hb_league_id else None
        _w = winner_map.get((league.id, league.winner_user_id))
        d["winner_team_name"] = _w[0] if _w else None
        d["winner_display_name"] = _w[1] if _w else None

        # Is current user a member? Is it their turn to draft?
        if g.pred_user:
            mgr = pred.execute(
                select(FantasyManager).where(
                    FantasyManager.league_id == league.id,
                    FantasyManager.user_id == g.pred_user.id,
                )
            ).scalar_one_or_none()
            d["is_member"] = mgr is not None

            # Check if it's the user's turn in the draft
            is_your_turn = False
            if mgr and league.status in ("drafting", "draft_open"):
                from app.models.fantasy_draft_queue import FantasyDraftQueue
                current_pick = pred.execute(
                    select(FantasyDraftQueue)
                    .where(
                        FantasyDraftQueue.league_id == league.id,
                        FantasyDraftQueue.hb_human_id.is_(None),
                        FantasyDraftQueue.is_skipped == False,  # noqa: E712
                    )
                    .order_by(FantasyDraftQueue.overall_pick.asc())
                    .limit(1)
                ).scalar_one_or_none()
                is_your_turn = current_pick is not None and current_pick.user_id == g.pred_user.id
            d["is_your_turn"] = is_your_turn
        else:
            d["is_member"] = False
            d["is_your_turn"] = False

        # Check for live games in this league's division (active leagues only)
        has_live = False
        if league.status == "active" and league.hb_division_id:
            try:
                live_row = hb.execute(
                    text("SELECT 1 FROM games WHERE division_id = :div_id AND status_id = :open_id LIMIT 1"),
                    {"div_id": league.hb_division_id, "open_id": StatusId.OPEN},
                ).fetchone()
                has_live = live_row is not None
            except Exception:
                pass
        d["has_live_game"] = has_live

        result.append(d)

    return jsonify({"leagues": result})


@fantasy_bp.route("/leagues/<int:league_id>", methods=["GET"])
@optional_auth
def get_league(league_id: int):
    """GET /api/fantasy/leagues/<id> — league detail with managers."""
    pred = PredSession()
    league = pred.get(FantasyLeague, league_id)
    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)

    # Get managers with user info
    mgr_stmt = (
        select(FantasyManager, PredUser)
        .join(PredUser, FantasyManager.user_id == PredUser.id)
        .where(FantasyManager.league_id == league_id)
        .order_by(FantasyManager.draft_position.asc().nullslast(), FantasyManager.joined_at.asc())
    )
    mgr_rows = pred.execute(mgr_stmt).all()

    managers = []
    for mgr, user in mgr_rows:
        m = mgr.to_dict()
        m["display_name"] = user.display_name
        m["avatar_url"] = user.avatar_url
        managers.append(m)

    d = league.to_dict()
    d["managers"] = managers
    d["manager_count"] = len(managers)

    # While a league is still forming with auto-adjust on, the stored roster_skaters is
    # only the placeholder written at creation (pool / max_managers, i.e. assuming the
    # league fills up). Project what build_draft_queue will actually write at draft
    # open, using the same rule against the managers who have actually joined. Goalies
    # and refs are left as stored: their projection needs the live pool counts, and
    # min(1, pool // managers) only ever differs from 1 past the manager cap.
    d["projected_roster_skaters"] = None
    if (
        league.status == "forming"
        and league.auto_adjust_rosters
        and league.max_pool_skaters
        and len(managers) > 0
    ):
        from app.services.fantasy_pool_service import roster_skaters_for
        d["projected_roster_skaters"] = roster_skaters_for(league.max_pool_skaters, len(managers))

    winner = next((m for m in managers if m["user_id"] == league.winner_user_id), None) if league.winner_user_id else None
    d["winner_team_name"] = winner["team_name"] if winner else None
    d["winner_display_name"] = winner["display_name"] if winner else None

    if g.pred_user:
        is_member = any(m["user_id"] == g.pred_user.id for m in managers)
        d["is_member"] = is_member
        d["is_creator"] = league.created_by == g.pred_user.id
    else:
        d["is_member"] = False
        d["is_creator"] = False

    # Enrich with human-readable ORG / LEAGUE / LEVEL / SEASON labels
    from hockey_blast_common_lib.models import Organization, League as HBLeague, Season as HBSeason
    from sqlalchemy import func as safunc
    hb = HBSession()

    org = hb.execute(select(Organization).where(Organization.id == league.org_id)).scalar_one_or_none()
    d["org_name"] = org.organization_name if org else None

    if league.hb_league_id:
        hb_league = hb.execute(select(HBLeague).where(HBLeague.id == league.hb_league_id)).scalar_one_or_none()
        d["hb_league_name"] = hb_league.league_name if hb_league else None
    else:
        d["hb_league_name"] = None

    # Resolved season: explicit hb_season_id or auto-detect latest for this level
    if league.hb_season_id:
        season = hb.execute(select(HBSeason).where(HBSeason.id == league.hb_season_id)).scalar_one_or_none()
        d["hb_season_name"] = season.season_name if season else None
        d["hb_season_resolved_id"] = league.hb_season_id
    else:
        # Find latest season that has divisions for this level
        from hockey_blast_common_lib.models import Division
        latest_season_id = hb.execute(
            select(safunc.max(Division.season_id)).where(
                Division.level_id == league.level_id,
                Division.org_id == league.org_id,
            )
        ).scalar()
        if latest_season_id:
            season = hb.execute(select(HBSeason).where(HBSeason.id == latest_season_id)).scalar_one_or_none()
            d["hb_season_name"] = season.season_name if season else None
            d["hb_season_resolved_id"] = latest_season_id
        else:
            d["hb_season_name"] = None
            d["hb_season_resolved_id"] = None

    return jsonify(d)


@fantasy_bp.route("/leagues/<int:league_id>/join", methods=["POST"])
@require_auth
def join_league(league_id: int):
    """POST /api/fantasy/leagues/<id>/join — join a league."""
    pred = PredSession()
    user = g.pred_user
    data = request.get_json(force=True, silent=True) or {}
    team_name = (data.get("team_name") or "").strip()

    if not team_name:
        return error_response("VALIDATION_ERROR", "team_name is required", 400)

    league = pred.get(FantasyLeague, league_id)
    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)
    resp = reject_if_migrated(league)
    if resp:
        return resp
    if league.status != "forming":
        return error_response("CONFLICT", "League is no longer accepting managers", 409)

    # Validate join_code for private leagues
    if league.is_private:
        submitted_code = (data.get("join_code") or "").strip().upper()
        if not submitted_code:
            return error_response("VALIDATION_ERROR", "join_code is required for private leagues", 400)
        if submitted_code != (league.join_code or "").upper():
            return error_response("FORBIDDEN", "Invalid join code", 403)

    # Check already joined
    existing = pred.execute(
        select(FantasyManager).where(
            FantasyManager.league_id == league_id,
            FantasyManager.user_id == user.id,
        )
    ).scalar_one_or_none()
    if existing:
        return error_response("CONFLICT", "You are already in this league", 409)

    # Check capacity
    mgr_count = pred.execute(
        select(func.count()).select_from(FantasyManager).where(FantasyManager.league_id == league_id)
    ).scalar_one()
    if mgr_count >= league.max_managers:
        return error_response("CONFLICT", "League is full", 409)

    try:
        mgr = FantasyManager(
            league_id=league_id,
            user_id=user.id,
            team_name=team_name,
        )
        pred.add(mgr)
        pred.commit()

        # When league hits max_managers, assign draft positions.
        # Only auto-open immediately if draft_opens_at is already past (or not set).
        # Otherwise stay in "forming" so managers can build their queues until scheduled time.
        new_count = mgr_count + 1
        if new_count >= league.max_managers and league.status == "forming":
            import random as _random
            from datetime import datetime, timezone as _tz
            managers = pred.execute(
                select(FantasyManager).where(FantasyManager.league_id == league_id)
            ).scalars().all()
            positions = list(range(1, len(managers) + 1))
            _random.shuffle(positions)
            for m, pos in zip(managers, positions):
                m.draft_position = pos

            now_utc = datetime.now(_tz.utc)
            opens_at = league.draft_opens_at
            if opens_at is None or opens_at <= now_utc:
                # No scheduled time or already past — open immediately
                league.status = "draft_open"
                pred.commit()
                from app.services.fantasy_draft_service import build_draft_queue
                try:
                    build_draft_queue(league_id)
                except Exception:
                    pass
            else:
                # Scheduled time in the future — stay forming, managers can build queues
                pred.commit()

    except Exception as e:
        pred.rollback()
        return error_response("INTERNAL_ERROR", str(e), 500)

    return jsonify(mgr.to_dict()), 201


@fantasy_bp.route("/leagues/<int:league_id>/pool", methods=["GET"])
@optional_auth
def get_pool(league_id: int):
    """GET /api/fantasy/leagues/<id>/pool — available (undrafted) players."""
    pred = PredSession()
    league = pred.get(FantasyLeague, league_id)
    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)

    from app.services.fantasy_pool_service import get_player_pool
    try:
        pool = get_player_pool(
            league.level_id,
            org_id=league.org_id,
            league_id=league.hb_league_id,
            season_id=league.draft_season_id or league.hb_season_id,
            min_games=league.min_games_played or 1,
        )
    except Exception as e:
        return error_response("INTERNAL_ERROR", str(e), 500)

    # Query who drafted which players in this league
    roster_rows = pred.execute(
        select(FantasyRoster.hb_human_id, FantasyRoster.user_id)
        .where(FantasyRoster.league_id == league_id)
    ).all()

    # Build drafted map: hb_human_id -> user_id
    drafted_map = {row.hb_human_id: row.user_id for row in roster_rows}
    drafted_ids = set(drafted_map.keys())

    # Build manager team name map
    mgr_rows = pred.execute(
        select(FantasyManager.user_id, FantasyManager.team_name)
        .where(FantasyManager.league_id == league_id)
    ).all()
    mgr_team_map = {row.user_id: row.team_name for row in mgr_rows}

    def enrich_drafted(player):
        hid = player["hb_human_id"]
        if hid in drafted_map:
            uid = drafted_map[hid]
            player["drafted_by"] = {"user_id": uid, "team_name": mgr_team_map.get(uid)}
        else:
            player["drafted_by"] = None
        return player

    # Filter out blocked players
    blocked_ids = set((league.settings or {}).get("draft_blocked", []))

    # Apply type filter
    type_filter = request.args.get("type", "").lower()

    all_skaters = [enrich_drafted(p) for p in pool["skaters"] if p["hb_human_id"] not in blocked_ids]
    all_goalies = [enrich_drafted(p) for p in pool["goalies"] if p["hb_human_id"] not in blocked_ids]
    all_refs = [enrich_drafted(p) for p in pool.get("refs", []) if p["hb_human_id"] not in blocked_ids]

    # Sort: skaters by fantasy_ppg DESC, goalies by fantasy_points DESC
    all_skaters.sort(key=lambda p: p.get("fantasy_ppg", 0), reverse=True)
    all_goalies.sort(key=lambda p: p.get("fantasy_points", 0), reverse=True)

    # Season the newcomers' stats come from — the UI labels the NEW badge with it.
    pool_meta = {
        "draft_season_id": pool.get("resolved_season_id"),
        "draft_season_name": pool.get("resolved_season_name"),
        "new_player_season_id": pool.get("new_player_season_id"),
        "new_player_season_name": pool.get("new_player_season_name"),
        "new_player_count": pool.get("new_player_count", 0),
        "teams_this_season": pool.get("teams_this_season"),
        "max_pool_skaters": league.max_pool_skaters,
    }

    if type_filter == "skaters":
        return jsonify({"skaters": all_skaters, "goalies": [], **pool_meta})
    elif type_filter == "goalies":
        return jsonify({"skaters": [], "goalies": all_goalies, **pool_meta})

    return jsonify({
        "skaters": all_skaters,
        "goalies": all_goalies,
        "refs": all_refs,
        **pool_meta,
    })


@fantasy_bp.route("/leagues/<int:league_id>/draft", methods=["POST"])
@require_auth
def make_pick(league_id: int):
    """POST /api/fantasy/leagues/<id>/draft — make a pick."""
    user = g.pred_user
    data = request.get_json(force=True, silent=True) or {}
    hb_human_id = data.get("hb_human_id")

    if not hb_human_id:
        return error_response("VALIDATION_ERROR", "hb_human_id is required", 400)

    resp = reject_if_migrated(PredSession().get(FantasyLeague, league_id))
    if resp:
        return resp

    from app.services.fantasy_draft_service import make_pick as _make_pick
    try:
        result = _make_pick(league_id, user.id, int(hb_human_id))
    except ValueError as e:
        return error_response("VALIDATION_ERROR", str(e), 400)
    except Exception as e:
        return error_response("INTERNAL_ERROR", str(e), 500)

    return jsonify(result)


@fantasy_bp.route("/leagues/<int:league_id>/draft/queue", methods=["GET"])
@optional_auth
def get_draft_queue(league_id: int):
    """GET /api/fantasy/leagues/<id>/draft/queue — full draft board."""
    pred = PredSession()
    league = pred.get(FantasyLeague, league_id)
    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)

    stmt = (
        select(FantasyDraftQueue)
        .where(FantasyDraftQueue.league_id == league_id)
        .order_by(FantasyDraftQueue.overall_pick.asc())
    )
    picks = pred.execute(stmt).scalars().all()

    # Enrich with player name if picked
    human_names = {}
    if picks:
        picked_ids = [p.hb_human_id for p in picks if p.hb_human_id is not None]
        if picked_ids:
            from hockey_blast_common_lib.models import Human
            hb = HBSession()
            humans = hb.execute(
                select(Human).where(Human.id.in_(picked_ids))
            ).scalars().all()
            human_names = {h.id: format_player_name(h.first_name, h.middle_name, h.last_name) for h in humans}

    # Manager names
    mgr_stmt = (
        select(FantasyManager, PredUser)
        .join(PredUser, FantasyManager.user_id == PredUser.id)
        .where(FantasyManager.league_id == league_id)
    )
    mgr_rows = pred.execute(mgr_stmt).all()
    mgr_map = {mgr.user_id: {"team_name": mgr.team_name, "display_name": user.display_name} for mgr, user in mgr_rows}

    queue = []
    for p in picks:
        d = p.to_dict()
        d["player_name"] = human_names.get(p.hb_human_id) if p.hb_human_id else None
        d["manager"] = mgr_map.get(p.user_id)
        queue.append(d)

    return jsonify({
        "league_id": league_id,
        "status": league.status,
        "queue": queue,
    })


@fantasy_bp.route("/leagues/<int:league_id>/draft/my-queue", methods=["GET"])
@require_auth
def get_my_draft_queue(league_id: int):
    """GET /api/fantasy/leagues/<id>/draft/my-queue — current user's priority wishlist."""
    from app.models.fantasy_manager_queue import FantasyManagerQueue
    user_id = g.pred_user.id
    pred = PredSession()
    stmt = (
        select(FantasyManagerQueue)
        .where(
            FantasyManagerQueue.league_id == league_id,
            FantasyManagerQueue.user_id == user_id,
        )
        .order_by(FantasyManagerQueue.position.asc())
    )
    items = pred.execute(stmt).scalars().all()

    # A blocked player stays in the queue — the manager chose them, and a block can be
    # lifted. Flag them so the UI can show the entry as unavailable; the draft engine
    # skips them either way.
    league = pred.get(FantasyLeague, league_id)
    blocked_ids = set((league.settings or {}).get("draft_blocked", []) if league else [])

    queue = []
    for i in items:
        entry = i.to_dict()
        entry["is_blocked"] = i.hb_human_id in blocked_ids
        queue.append(entry)

    return jsonify({"queue": queue})


@fantasy_bp.route("/leagues/<int:league_id>/draft/my-queue", methods=["PUT"])
@require_auth
def save_my_draft_queue(league_id: int):
    """PUT /api/fantasy/leagues/<id>/draft/my-queue — replace user's priority wishlist.

    Body: {"queue": [hb_human_id, hb_human_id, ...]}  (ordered, position 1 = first)
    """
    from app.models.fantasy_manager_queue import FantasyManagerQueue
    user_id = g.pred_user.id
    pred = PredSession()
    resp = reject_if_migrated(pred.get(FantasyLeague, league_id))
    if resp:
        return resp

    data = request.get_json(silent=True) or {}
    human_ids = data.get("queue", [])
    if not isinstance(human_ids, list):
        return error_response("INVALID", "queue must be a list", 400)
    # Deduplicate preserving order. Blocked players are NOT stripped — the block is a
    # draft-time filter, and silently editing someone's saved list would lose their
    # ordering if the block is later lifted.
    seen = set()
    deduped = []
    for hid in human_ids:
        if isinstance(hid, int) and hid not in seen:
            seen.add(hid)
            deduped.append(hid)

    # Replace entire queue atomically
    pred.query(FantasyManagerQueue).filter(
        FantasyManagerQueue.league_id == league_id,
        FantasyManagerQueue.user_id == user_id,
    ).delete()

    for pos, hid in enumerate(deduped, 1):
        pred.add(FantasyManagerQueue(
            league_id=league_id,
            user_id=user_id,
            hb_human_id=hid,
            position=pos,
        ))

    pred.commit()
    return jsonify({"ok": True, "count": len(deduped)})


@fantasy_bp.route("/leagues/<int:league_id>/draft/process-queue", methods=["POST"])
@require_auth
def process_draft_queue(league_id: int):
    """POST /api/fantasy/leagues/<id>/draft/process-queue
    Called by the frontend when it's the user's turn and they have a queue.
    Triggers auto-pick from queue immediately if conditions are met.
    Returns {"picked": true/false, "player": {...}} so the frontend can refresh.
    """
    from app.models.fantasy_draft_queue import FantasyDraftQueue
    from app.services.fantasy_draft_service import _best_available_from_queue_only, _record_pick, _set_next_deadline, _compute_pick_hours
    from sqlalchemy import select
    from datetime import datetime, timezone

    user_id = g.pred_user.id
    pred = PredSession()
    league = pred.get(FantasyLeague, league_id)
    resp = reject_if_migrated(league)
    if resp:
        return resp

    if league is None or league.status not in ("draft_open", "drafting"):
        return jsonify({"picked": False, "reason": "draft not active"})

    # Get current pick
    stmt = (
        select(FantasyDraftQueue)
        .where(
            FantasyDraftQueue.league_id == league_id,
            FantasyDraftQueue.hb_human_id.is_(None),
            FantasyDraftQueue.is_skipped == False,  # noqa: E712
        )
        .order_by(FantasyDraftQueue.overall_pick.asc())
        .limit(1)
    )
    current = pred.execute(stmt).scalar_one_or_none()

    if current is None or current.user_id != user_id:
        return jsonify({"picked": False, "reason": "not your turn"})

    best = _best_available_from_queue_only(league_id, user_id, pred, league, current_slot=current)
    if best is None:
        return jsonify({"picked": False, "reason": "no queue match"})

    now = datetime.now(timezone.utc)
    current.deadline = now
    pred.commit()
    _record_pick(league_id, current, best["hb_human_id"],
        is_goalie=current.is_goalie_pick and best.get("is_goalie", False),
        pred=pred, now=now,
        is_ref=current.is_ref_pick and best.get("is_ref", False))

    if league.status == "draft_open":
        league.status = "drafting"
        league.draft_started_at = now
        pred.commit()

    _set_next_deadline(league_id, pred, _compute_pick_hours(league))

    return jsonify({"picked": True, "player": {"hb_human_id": best["hb_human_id"],
        "first_name": best.get("first_name"), "last_name": best.get("last_name")}})


@fantasy_bp.route("/leagues/<int:league_id>/roster/<int:user_id>", methods=["GET"])
@optional_auth
def get_roster(league_id: int, user_id: int):
    """GET /api/fantasy/leagues/<id>/roster/<user_id> — a manager's roster with stats."""
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import func, text as sa_text
    pred = PredSession()
    hb = HBSession()

    stmt = select(FantasyRoster).where(
        FantasyRoster.league_id == league_id,
        FantasyRoster.user_id == user_id,
    )
    roster = pred.execute(stmt).scalars().all()

    if not roster:
        return jsonify({"roster": []})

    human_ids = [r.hb_human_id for r in roster]

    # Player names
    from hockey_blast_common_lib.models import Human
    humans = hb.execute(select(Human).where(Human.id.in_(human_ids))).scalars().all()
    human_map = {h.id: h for h in humans}

    # Fantasy stats per player (aggregated across all scored games)
    from app.models.fantasy_game_scores import FantasyGameScores
    stats_rows = pred.execute(
        select(
            FantasyGameScores.hb_human_id,
            *_role_total_columns(),
            func.sum(FantasyGameScores.points).label("total_pts"),
            func.bool_or(FantasyGameScores.is_provisional).label("has_provisional"),
        )
        .where(
            FantasyGameScores.league_id == league_id,
            FantasyGameScores.hb_human_id.in_(human_ids),
        )
        .group_by(FantasyGameScores.hb_human_id)
    ).all()
    stats_map = {
        r.hb_human_id: {
            **_role_totals(r),
            "total_pts": float(r.total_pts or 0),
            "has_provisional": bool(r.has_provisional or False),
        }
        for r in stats_rows
    }

    # Determine which players are "live" right now:
    # Find games scheduled within the last 3 hours (approximate game duration)
    # that are still in Scheduled status (not yet Final) for this league's divisions.
    live_human_ids: set[int] = set()
    live_game_id_map: dict[int, int] = {}
    try:
        league_row = pred.execute(
            sa_text("SELECT level_id, hb_season_id FROM fantasy_leagues WHERE id = :lid"),
            {"lid": league_id},
        ).fetchone()
        if league_row:
            now_utc = datetime.now(timezone.utc)
            window_start = now_utc - timedelta(hours=3)
            div_rows = hb.execute(
                sa_text("SELECT id FROM divisions WHERE level_id = :lvl AND season_id = :sid"),
                {"lvl": league_row.level_id, "sid": league_row.hb_season_id},
            ).fetchall()
            if div_rows:
                div_ids_sql = ",".join(str(r.id) for r in div_rows)
                # Games with status Scheduled that started within the last 3h
                # HB stores date + time separately; use last_update_ts as proxy for recent activity
                live_games = hb.execute(sa_text(
                    "SELECT id FROM games "
                    f"WHERE division_id IN ({div_ids_sql}) "
                    "AND status_id IN (8, 9, 10) "
                    "AND last_update_ts >= :ws"
                ), {"ws": window_start}).fetchall()
                if live_games:
                    live_game_ids = [g.id for g in live_games]
                    lg_ids_sql = ",".join(str(g) for g in live_game_ids)
                    live_players = hb.execute(sa_text(
                        f"SELECT human_id, game_id FROM game_rosters WHERE game_id IN ({lg_ids_sql})"
                    )).fetchall()
                    live_human_ids = {r.human_id for r in live_players}
                    live_game_id_map = {r.human_id: r.game_id for r in live_players}
    except Exception as e:
        pass  # live status is best-effort

    # Most popular jersey number per player within this league's division/season.
    jersey_map: dict[int, str] = {}
    try:
        league_row = pred.execute(
            sa_text("SELECT level_id, hb_season_id FROM fantasy_leagues WHERE id = :lid"),
            {"lid": league_id},
        ).fetchone()
        div_ids_sql = None
        if league_row:
            div_rows = hb.execute(
                sa_text("SELECT id FROM divisions WHERE level_id = :lvl AND season_id = :sid"),
                {"lvl": league_row.level_id, "sid": league_row.hb_season_id},
            ).fetchall()
            if div_rows:
                div_ids_sql = ",".join(str(r.id) for r in div_rows)
        hid_sql = ",".join(str(int(h)) for h in human_ids)
        if div_ids_sql:
            jersey_rows = hb.execute(sa_text(
                f"SELECT gr.human_id, gr.jersey_number, COUNT(*) AS cnt "
                f"FROM game_rosters gr JOIN games g ON g.id = gr.game_id "
                f"WHERE gr.human_id IN ({hid_sql}) "
                f"AND g.division_id IN ({div_ids_sql}) "
                f"AND gr.jersey_number IS NOT NULL AND gr.jersey_number != '' "
                f"GROUP BY gr.human_id, gr.jersey_number "
                f"ORDER BY gr.human_id, cnt DESC"
            )).fetchall()
        else:
            jersey_rows = hb.execute(sa_text(
                f"SELECT human_id, jersey_number, COUNT(*) AS cnt "
                f"FROM game_rosters "
                f"WHERE human_id IN ({hid_sql}) "
                f"AND jersey_number IS NOT NULL AND jersey_number != '' "
                f"GROUP BY human_id, jersey_number "
                f"ORDER BY human_id, cnt DESC"
            )).fetchall()
        for row in jersey_rows:
            if row.human_id not in jersey_map:
                jersey_map[row.human_id] = str(row.jersey_number)
    except Exception:
        pass  # jersey numbers are best-effort

    result = []
    for r in roster:
        d = r.to_dict()
        h = human_map.get(r.hb_human_id)
        if h:
            d["first_name"] = h.first_name
            d["middle_name"] = h.middle_name
            d["last_name"] = h.last_name
            d["player_name"] = format_player_name(h.first_name, h.middle_name, h.last_name)
        s = stats_map.get(r.hb_human_id, {})
        for k in ROLE_TOTAL_KEYS:
            d[k] = s.get(k, 0)
        d["fantasy_points"] = s.get("total_pts", 0.0)
        d["is_live"] = r.hb_human_id in live_human_ids
        d["live_game_id"] = live_game_id_map.get(r.hb_human_id) if r.hb_human_id in live_human_ids else None
        d["jersey_number"] = jersey_map.get(r.hb_human_id)
        d["is_live_scoring"] = bool(s.get("has_provisional", False))
        result.append(d)

    # Sort: skaters, then goalies, then refs; each group by fantasy_points desc
    result.sort(key=lambda p: (_role_rank(p), -p.get("fantasy_points", 0)))

    return jsonify({"roster": result})


@fantasy_bp.route("/leagues/<int:league_id>/standings", methods=["GET"])
@optional_auth
def get_standings(league_id: int):
    """GET /api/fantasy/leagues/<id>/standings — standings table."""
    pred = PredSession()
    league = pred.get(FantasyLeague, league_id)
    winner_user_id = league.winner_user_id if league and league.status == "completed" else None

    stmt = (
        select(FantasyStandings, FantasyManager, PredUser)
        .join(FantasyManager, (FantasyManager.league_id == FantasyStandings.league_id) & (FantasyManager.user_id == FantasyStandings.user_id))
        .join(PredUser, PredUser.id == FantasyStandings.user_id)
        .where(FantasyStandings.league_id == league_id)
        .order_by(FantasyStandings.rank.asc().nullslast(), FantasyStandings.total_points.desc())
    )
    rows = pred.execute(stmt).all()

    standings = []
    for s, mgr, user in rows:
        d = s.to_dict()
        d["team_name"] = mgr.team_name
        d["display_name"] = user.display_name
        d["avatar_url"] = user.avatar_url
        d["is_winner"] = winner_user_id is not None and s.user_id == winner_user_id
        standings.append(d)

    # If no standings yet, show managers with 0 pts
    if not standings:
        mgr_stmt = (
            select(FantasyManager, PredUser)
            .join(PredUser, FantasyManager.user_id == PredUser.id)
            .where(FantasyManager.league_id == league_id)
        )
        mgr_rows = pred.execute(mgr_stmt).all()
        for i, (mgr, user) in enumerate(mgr_rows, 1):
            standings.append({
                "league_id": league_id,
                "user_id": user.id,
                "total_points": 0.0,
                "week_points": 0.0,
                "rank": i,
                "team_name": mgr.team_name,
                "display_name": user.display_name,
                "avatar_url": user.avatar_url,
                "is_winner": False,
            })

    return jsonify({"standings": standings})



@fantasy_bp.route("/leagues/<int:league_id>/games", methods=["GET"])
@optional_auth
def get_league_games(league_id: int):
    """GET /api/fantasy/leagues/<id>/games — games for the league division."""
    pred = PredSession()
    league = pred.get(FantasyLeague, league_id)
    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)

    if not league.hb_division_id:
        return jsonify({"games": []})

    hb = HBSession()
    # All games for this division — one fast indexed query
    game_rows = hb.execute(
        text(
            "SELECT id, game_number, date, time, status, status_id, location, game_type, "
            "home_team_id, visitor_team_id, home_final_score, visitor_final_score "
            "FROM games WHERE division_id = :div_id ORDER BY date ASC, time ASC"
        ),
        {"div_id": league.hb_division_id},
    ).fetchall()

    if not game_rows:
        return jsonify({"games": []})

    # Batch team names
    team_ids = {r.home_team_id for r in game_rows} | {r.visitor_team_id for r in game_rows}
    team_ids.discard(None)
    team_names = {}
    if team_ids:
        ids_sql = ",".join(str(i) for i in team_ids)
        team_rows = hb.execute(text(f"SELECT id, name FROM teams WHERE id IN ({ids_sql})")).fetchall()
        team_names = {r.id: r.name for r in team_rows}

    # Rostered players — optionally view another manager's roster via ?user_id=X
    # Authenticated users can always view any manager's roster in the same league
    view_user_id = request.args.get("user_id", None, type=int)
    if not view_user_id and g.pred_user:
        view_user_id = g.pred_user.id

    my_roster = {}  # hb_human_id -> FantasyRoster
    human_names = {}  # hb_human_id -> display_name
    if view_user_id:
        from app.models.fantasy_roster import FantasyRoster
        roster_rows = pred.execute(
            select(FantasyRoster).where(
                FantasyRoster.league_id == league_id,
                FantasyRoster.user_id == view_user_id,
            )
        ).scalars().all()
        my_roster = {r.hb_human_id: r for r in roster_rows}
        if my_roster:
            hids_sql = ",".join(str(h) for h in my_roster)
            human_rows = hb.execute(
                text(f"SELECT id, first_name, middle_name, last_name FROM humans WHERE id IN ({hids_sql})")
            ).fetchall()
            human_names = {r.id: format_player_name(r.first_name, r.middle_name, r.last_name) for r in human_rows}

    # Batch-load scores for completed games
    scored_games = {r.id for r in game_rows if r.status_id in FINAL_STATUS_IDS}
    my_scores = {}  # game_id -> {hb_human_id -> row}
    if my_roster and scored_games:
        from app.models.fantasy_game_scores import FantasyGameScores
        score_rows = pred.execute(
            select(FantasyGameScores).where(
                FantasyGameScores.league_id == league_id,
                FantasyGameScores.user_id == view_user_id,
                FantasyGameScores.game_id.in_(scored_games),
            )
        ).scalars().all()
        for s in score_rows:
            my_scores.setdefault(s.game_id, {})[s.hb_human_id] = s

    # Batch-load live roster info (team + jersey) for OPEN games
    open_games = {r.id for r in game_rows if r.status_id == StatusId.OPEN}
    live_roster_map = {}  # game_id -> {hb_human_id -> {team_id, jersey_number}}
    if my_roster and open_games:
        gids_sql = ",".join(str(i) for i in open_games)
        hids_sql = ",".join(str(h) for h in my_roster)
        live_rows = hb.execute(text(
            f"SELECT human_id, game_id, team_id, jersey_number "
            f"FROM game_rosters "
            f"WHERE game_id IN ({gids_sql}) AND human_id IN ({hids_sql})"
        )).fetchall()
        for r in live_rows:
            live_roster_map.setdefault(r.game_id, {})[r.human_id] = {
                "team_id": r.team_id,
                "jersey_number": r.jersey_number if r.jersey_number else None,
            }

    # Batch-load provisional scores for OPEN games
    live_score_map = {}  # game_id -> {hb_human_id -> FantasyGameScores}
    if my_roster and open_games:
        from app.models.fantasy_game_scores import FantasyGameScores
        live_score_rows = pred.execute(
            select(FantasyGameScores).where(
                FantasyGameScores.league_id == league_id,
                FantasyGameScores.user_id == view_user_id,
                FantasyGameScores.game_id.in_(open_games),
                FantasyGameScores.is_provisional.is_(True),
            )
        ).scalars().all()
        for s in live_score_rows:
            live_score_map.setdefault(s.game_id, {})[s.hb_human_id] = s

    games = []
    for g_row in game_rows:
        my_players = []
        if my_roster and g_row.status_id in FINAL_STATUS_IDS:
            game_score_map = my_scores.get(g_row.id, {})
            for hb_human_id, roster_entry in my_roster.items():
                sc = game_score_map.get(hb_human_id)
                my_players.append({
                    "hb_human_id": hb_human_id,
                    "display_name": human_names.get(hb_human_id, str(hb_human_id)),
                    "is_goalie": bool(roster_entry.is_goalie),
                    "is_ref": bool(roster_entry.is_ref),
                    "points": float(sc.points) if sc else 0.0,
                    **_game_score_fields(sc),
                })
            # Sort: skaters, then goalies, then refs; points desc, then name
            my_players.sort(key=lambda p: (_role_rank(p), -p["points"], p["display_name"]))
        elif my_roster and g_row.status_id == StatusId.OPEN:
            game_live_map = live_roster_map.get(g_row.id, {})
            game_live_scores = live_score_map.get(g_row.id, {})
            for hb_human_id in my_roster:
                lr = game_live_map.get(hb_human_id)
                if not lr:
                    continue
                home_away = "H" if lr["team_id"] == g_row.home_team_id else "A"
                sc = game_live_scores.get(hb_human_id)
                roster_entry = my_roster[hb_human_id]
                my_players.append({
                    "hb_human_id": hb_human_id,
                    "display_name": human_names.get(hb_human_id, str(hb_human_id)),
                    "is_goalie": bool(roster_entry.is_goalie),
                    "is_ref": bool(roster_entry.is_ref),
                    "jersey_number": lr["jersey_number"],
                    "home_away": home_away,
                    "points": float(sc.points) if sc else 0.0,
                    **_game_score_fields(sc),
                    "is_provisional": True,
                })
            my_players.sort(key=lambda p: (p["home_away"], p["display_name"]))

        games.append({
            "id": g_row.id,
            "game_number": g_row.game_number,
            "date": g_row.date.isoformat() if g_row.date else None,
            "time": g_row.time.strftime("%H:%M") if g_row.time else None,
            "status": g_row.status,
            "location": g_row.location,
            "game_type": g_row.game_type,
            "home_team_id": g_row.home_team_id,
            "visitor_team_id": g_row.visitor_team_id,
            "home_team_name": team_names.get(g_row.home_team_id, "Home"),
            "visitor_team_name": team_names.get(g_row.visitor_team_id, "Visitor"),
            "home_final_score": g_row.home_final_score,
            "visitor_final_score": g_row.visitor_final_score,
            "game_card_url": f"https://hockey-blast.com/game_card?game_id={g_row.id}",
            "my_players": my_players,
        })

    return jsonify({"games": games})


# ── Admin actions ─────────────────────────────────────────────────────────────

@fantasy_bp.route("/leagues/<int:league_id>/open-draft", methods=["POST"])
@require_auth
def open_draft(league_id: int):
    """POST /api/fantasy/leagues/<id>/open-draft — open the draft (creator only)."""
    pred = PredSession()
    user = g.pred_user
    league = pred.get(FantasyLeague, league_id)

    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)
    resp = reject_if_migrated(league)
    if resp:
        return resp
    if league.created_by != user.id:
        return error_response("FORBIDDEN", "Only the league creator can open the draft", 403)
    if league.status != "forming":
        return error_response("CONFLICT", f"League is already in status: {league.status}", 409)

    mgr_count = pred.execute(
        select(func.count()).select_from(FantasyManager).where(FantasyManager.league_id == league_id)
    ).scalar_one()
    if mgr_count < 2:
        return error_response("CONFLICT", "Need at least 2 managers to open draft", 409)

    # Assign random draft positions
    managers = pred.execute(
        select(FantasyManager).where(FantasyManager.league_id == league_id)
    ).scalars().all()
    positions = list(range(1, len(managers) + 1))
    random.shuffle(positions)
    for mgr, pos in zip(managers, positions):
        mgr.draft_position = pos

    league.status = "draft_open"
    pred.commit()

    # Build the draft queue
    from app.services.fantasy_draft_service import build_draft_queue
    try:
        build_draft_queue(league_id)
    except Exception as e:
        return error_response("INTERNAL_ERROR", f"Could not build draft queue: {e}", 500)

    return jsonify(league.to_dict())


@fantasy_bp.route("/leagues/<int:league_id>/start", methods=["POST"])
@require_auth
def start_season(league_id: int):
    """POST /api/fantasy/leagues/<id>/start — start the season (creator only)."""
    pred = PredSession()
    user = g.pred_user
    league = pred.get(FantasyLeague, league_id)

    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)
    resp = reject_if_migrated(league)
    if resp:
        return resp
    if league.created_by != user.id:
        return error_response("FORBIDDEN", "Only the league creator can start the season", 403)
    if league.status not in ("drafting", "draft_open"):
        return error_response("CONFLICT", f"Cannot start season from status: {league.status}", 409)

    league.status = "active"
    league.season_starts_at = datetime.now(timezone.utc)
    pred.commit()

    # Resolve + cache division_id, then kick off scoring immediately
    if league.hb_season_id:
        try:
            from app.services.fantasy_scoring_service import resolve_and_cache_division, score_active_leagues
            import threading
            resolve_and_cache_division(league.id)
            threading.Thread(target=score_active_leagues, daemon=True).start()
        except Exception as se:
            import logging
            logging.getLogger(__name__).warning("Could not kick off scoring on season start: %s", se)

    return jsonify(league.to_dict())


# ── Mid-season trades ───────────────────────────────────────────────────────

@fantasy_bp.route("/leagues/<int:league_id>/trade", methods=["GET"])
@optional_auth
def get_trade_state(league_id: int):
    """GET /api/fantasy/leagues/<id>/trade — current trade-round state for this league."""
    from app.services.fantasy_trade_service import get_round_state
    viewer_id = g.pred_user.id if g.pred_user else None
    return jsonify(get_round_state(league_id, viewer_user_id=viewer_id))


@fantasy_bp.route("/leagues/<int:league_id>/trade/available", methods=["GET"])
@optional_auth
def get_trade_available(league_id: int):
    """
    GET /api/fantasy/leagues/<id>/trade/available?type=skater|goalie|ref
    Available players to acquire (current-season pool minus rostered), with names.
    """
    from app.services.fantasy_trade_service import get_available_players
    of_type = request.args.get("type")
    if of_type not in (None, "skater", "goalie", "ref"):
        return error_response("BAD_REQUEST", "type must be skater, goalie, or ref", 400)

    players = get_available_players(league_id, of_type=of_type)

    # Show the SAME points a player would actually contribute to standings: the
    # in-window per-game total (FINAL games since season_starts_at, scoring
    # formula), NOT the whole-season draft-pool aggregate. This keeps the number
    # shown at trade time consistent with what lands in the roster/standings.
    from app.services.fantasy_scoring_service import compute_in_window_fp
    role_key = of_type or "skater"
    fp_map = compute_in_window_fp(league_id, [p["hb_human_id"] for p in players])

    result = []
    for p in players:
        hid = p["hb_human_id"]
        fp = fp_map.get(hid, {}).get(role_key, 0.0)
        result.append({
            "hb_human_id": hid,
            "first_name": p.get("first_name"),
            "middle_name": p.get("middle_name"),
            "last_name": p.get("last_name"),
            "player_name": format_player_name(p.get("first_name"), p.get("middle_name"), p.get("last_name")),
            "is_skater": p.get("is_skater", False),
            "is_goalie": p.get("is_goalie", False),
            "is_ref": p.get("is_ref", False),
            "fantasy_points": round(float(fp or 0), 1),
        })
    # Sort by fantasy_points desc for a useful default order.
    result.sort(key=lambda p: -p["fantasy_points"])
    return jsonify({"players": result, "type": of_type})


@fantasy_bp.route("/leagues/<int:league_id>/trade/initiate", methods=["POST"])
@require_auth
def initiate_trade(league_id: int):
    """POST /api/fantasy/leagues/<id>/trade/initiate — creator starts a trade round."""
    from app.services.fantasy_trade_service import initiate_trade_round
    pred = PredSession()
    user = g.pred_user
    league = pred.get(FantasyLeague, league_id)
    if league is None:
        return error_response("NOT_FOUND", "League not found", 404)
    resp = reject_if_migrated(league)
    if resp:
        return resp
    if league.created_by != user.id:
        return error_response("FORBIDDEN", "Only the league creator can start a trade round", 403)

    body = request.get_json(silent=True) or {}
    pick_hours = body.get("pick_hours", 24)
    try:
        rnd = initiate_trade_round(league_id, created_by=user.id, pick_hours=pick_hours)
    except ValueError as e:
        return error_response("CONFLICT", str(e), 409)
    return jsonify(rnd)


@fantasy_bp.route("/leagues/<int:league_id>/trade/swap", methods=["POST"])
@require_auth
def trade_swap(league_id: int):
    """
    POST /api/fantasy/leagues/<id>/trade/swap
    Body: {"release_hb_human_id": int, "acquire_hb_human_id": int}
    Execute a one-for-one swap on the caller's turn.
    """
    from app.services.fantasy_trade_service import make_trade
    user = g.pred_user
    resp = reject_if_migrated(PredSession().get(FantasyLeague, league_id))
    if resp:
        return resp
    body = request.get_json(silent=True) or {}
    release_id = body.get("release_hb_human_id")
    acquire_id = body.get("acquire_hb_human_id")
    if not isinstance(release_id, int) or not isinstance(acquire_id, int):
        return error_response("BAD_REQUEST",
                              "release_hb_human_id and acquire_hb_human_id are required", 400)
    try:
        turn = make_trade(league_id, user.id, release_id, acquire_id)
    except ValueError as e:
        return error_response("CONFLICT", str(e), 409)
    return jsonify(turn)


@fantasy_bp.route("/leagues/<int:league_id>/trade/skip", methods=["POST"])
@require_auth
def trade_skip(league_id: int):
    """POST /api/fantasy/leagues/<id>/trade/skip — caller keeps their team.

    Allowed at ANY point in the round, not only on the caller's turn: skip_turn
    marks every unresolved turn they hold, and the round steps over it when it
    gets there.
    """
    from app.services.fantasy_trade_service import skip_turn
    user = g.pred_user
    resp = reject_if_migrated(PredSession().get(FantasyLeague, league_id))
    if resp:
        return resp
    try:
        turn = skip_turn(league_id, user.id)
    except ValueError as e:
        return error_response("CONFLICT", str(e), 409)
    return jsonify(turn)
