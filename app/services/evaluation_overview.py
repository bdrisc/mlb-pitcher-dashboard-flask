"""Lightweight season-only aggregation, reusing the existing pitcher metric engine."""

from sqlalchemy import func, select

from app.extensions import db
from app.models import Game, Pitch, Player
from app.services.database_queries import pitch_filter_conditions
from app.services.fangraphs_stuff import profile_grades
from app.services.filters import PitchFilters
from app.services.overview_contract import card, compare_cards
from app.services.overview_evidence import apply_history, performance_history, record
from app.services.performance_percentiles import build_percentiles
from app.services.pitcher_profiles import _metric_columns, _performance_metrics
from app.services.published_pitching import published_references


def season_cards(pid, season):
    player = db.session.get(Player, pid)
    if player is None:
        return None
    filters = PitchFilters(season=season)
    conditions = pitch_filter_conditions(filters, pitcher_id=pid)
    statement = (
        select(
            *_metric_columns(),
            func.count().filter(Game.game_type == "R").label("regular_pitch_rows"),
            func.count(func.distinct(Pitch.game_pk)).label("games"),
            func.min(Game.game_date).label("first_game_date"),
            func.max(Game.game_date).label("last_game_date"),
        )
        .select_from(Pitch)
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*conditions)
    )
    row = db.session.execute(statement).mappings().one()
    if not row["pitch_count"]:
        return None
    metrics = _performance_metrics(row)
    published = published_references(pid, season)["ALL"]
    metrics.update(published)
    grades = profile_grades(pid, season)
    ranks = build_percentiles(pid, filters, row, metrics, player.throws)
    evidence = record("pitcher", pid, season)
    regular = row["regular_pitch_rows"] == row["pitch_count"]
    return [
        card(
            "era",
            "ERA",
            evidence.get("era") if regular else None,
            2,
            "Official MLB Stats API season ERA",
            qualified=regular and evidence.get("era_qualified") is True,
        ),
        card(
            "xera",
            "xERA",
            published.get("xera"),
            2,
            "Baseball Savant published xERA",
            qualified="xera" in ranks,
        ),
        card(
            "k_minus_bb_pct",
            "K-BB%",
            metrics.get("k_minus_bb_pct"),
            1,
            "Existing pitcher K-BB% calculation",
            qualified="k_minus_bb_pct" in ranks and row["plate_appearances"] >= 20,
            suffix="%",
        ),
        card("stuff_plus", "Stuff+", grades.get("overall"), 0, "FanGraphs season Stuff+"),
        card(
            "location_plus",
            "Location+",
            grades.get("location_plus"),
            0,
            "FanGraphs season Location+",
        ),
        card(
            "pitching_plus",
            "Pitching+",
            grades.get("pitching_plus"),
            0,
            "FanGraphs season Pitching+",
        ),
    ]


def build_overview(pid, season):
    current = season_cards(pid, season)
    if current is None:
        return None
    previous = season_cards(pid, season - 1) if season == 2026 else None
    cards = compare_cards(current, previous or [], season - 1)
    evidence = record("pitcher", pid, season)
    cards = apply_history(cards, evidence, "pitcher", season)
    return {
        "player_id": pid,
        "season": season,
        "scope": "full_season",
        "metrics": cards,
        "performance_history": performance_history(evidence, "pitcher", season),
    }
