"""Build same-season split distributions using complete regular-season local data."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict

from sqlalchemy import case, func, select, text


def export(season):
    from app.extensions import db
    from app.models import Game, Pitch, Player, PublishedPitchingMetric
    from app.services.database_queries import pitch_filter_conditions, pitcher_team_expression
    from app.services.filters import COUNT_GROUPS, PitchFilters
    from app.services.performance_percentiles import (
        METRICS,
        MIN_PEERS,
        PUBLISHED,
        SPLIT_KEYS,
        SPLIT_VERSION,
        _load,
        reference_path,
        split_reference_path,
        split_threshold,
        split_values,
    )
    from app.services.pitcher_profiles import _metric_columns, _performance_metrics

    if db.engine.dialect.name != "postgresql" or db.engine.url.host not in (
        "localhost",
        "127.0.0.1",
        "::1",
    ):
        raise ValueError("A full local PostgreSQL database is required")
    path = reference_path(season)
    full = _load(path, path.stat().st_mtime_ns)
    if full["season"] != season:
        raise ValueError("Wrong full-season reference")
    db.session.execute(text("SET TRANSACTION READ ONLY"))
    base = (Game.season == season, Game.game_type == "R")
    games = db.session.execute(select(Game.home_team, Game.away_team).where(*base)).all()
    team_games = Counter(team for game in games for team in game)
    if (
        len(games) != full["games"]
        or len(team_games) != 30
        or any(not 161 <= n <= 162 for n in team_games.values())
    ):
        raise ValueError("Schedule differs from verified full-season reference")
    teams = defaultdict(set)
    for pid, team in db.session.execute(
        select(Pitch.pitcher_id, pitcher_team_expression())
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*base)
        .distinct()
    ):
        if team not in team_games:
            raise ValueError("Unknown pitching team")
        teams[pid].add(team)
    schedule = {pid: max(team_games[t] for t in clubs) for pid, clubs in teams.items()}
    hands = dict(
        db.session.execute(
            select(Player.mlb_id, Player.throws).where(Player.mlb_id.in_(teams))
        ).all()
    )
    metrics = _metric_columns()
    pa_col = next(col for col in metrics if col.key == "plate_appearances")
    pitch_col = next(col for col in metrics if col.key == "physical_pitch_count")
    full_rows = db.session.execute(
        select(Pitch.pitcher_id, pa_col, pitch_col)
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*base)
        .group_by(Pitch.pitcher_id)
    ).all()
    if (
        len(full_rows) != full["pitchers"]
        or sum(row.physical_pitch_count for row in full_rows) != full["physical_pitches"]
    ):
        raise ValueError("Full-league coverage differs from verified reference")
    if any(hands.get(row.pitcher_id) not in ("L", "R") for row in full_rows):
        raise ValueError("Unknown pitching handedness in full-season sample")
    total_pa = sum(row.plate_appearances for row in full_rows)
    hand_pa = Counter()
    for row in full_rows:
        hand_pa[hands.get(row.pitcher_id)] += row.plate_appearances
    published = {
        (row.mlb_id, row.batter_side): row
        for row in db.session.scalars(
            select(PublishedPitchingMetric).where(
                PublishedPitchingMetric.season == season,
                PublishedPitchingMetric.batter_side.in_(("L", "R")),
            )
        )
    }

    def grouped(dimension, conditions=()):
        dimensions = (Pitch.pitcher_id, dimension) if dimension is not None else (Pitch.pitcher_id,)
        return (
            db.session.execute(
                select(*dimensions, *metrics)
                .join(Game, Game.game_pk == Pitch.game_pk)
                .where(*base, *conditions)
                .group_by(*dimensions)
            )
            .mappings()
            .all()
        )

    scopes = {}

    def save_scope(scope, rows, denominator):
        numerator = sum(int(row["plate_appearances"]) for row in rows)
        expected = METRICS - ({"xera"} if scope.startswith("batter_side:") else PUBLISHED)
        distributions = {key: [] for key in sorted(expected)}
        qualified = {}
        for row in rows:
            pid = row["pitcher_id"]
            count = int(row["plate_appearances"])
            if count < split_threshold(schedule[pid], numerator, denominator):
                continue
            values = _performance_metrics(row)
            if scope.startswith("batter_side:"):
                source = published.get((pid, scope[-1]))
                for key in PUBLISHED:
                    values[key] = getattr(source, key, None)
            for key, value in split_values(row, values, scope).items():
                distributions[key].append(value)
            qualified[str(pid)] = {
                "bf": count,
                "team_games": schedule[pid],
                "pitch_rows": int(row["pitch_count"]),
            }
        if len(qualified) < MIN_PEERS:
            raise ValueError(f"Too few qualified pitchers for {scope}")
        scopes[scope] = {
            "split_pa": numerator,
            "base_pa": denominator,
            "qualified": qualified,
            "distributions": {key: sorted(values) for key, values in distributions.items()},
        }

    sides = grouped(Pitch.batter_side)
    if sum(row["plate_appearances"] for row in sides) != total_pa:
        raise ValueError("Batter side aggregation does not reconcile")
    for hand in ("L", "R"):
        for side in ("L", "R"):
            rows = [
                row
                for row in sides
                if row["batter_side"] == side and hands.get(row["pitcher_id"]) == hand
            ]
            save_scope(f"batter_side:{hand}:{side}", rows, hand_pa[hand])
    venue = case(
        (func.lower(Pitch.inning_half) == "top", "home"),
        (func.lower(Pitch.inning_half).in_(("bot", "bottom")), "away"),
        else_=None,
    ).label("venue")
    venue_rows = grouped(venue)
    if sum(row["plate_appearances"] for row in venue_rows) != total_pa:
        raise ValueError("Venue aggregation does not reconcile")
    for name in ("home", "away"):
        save_scope(
            f"home_away:{name}",
            [row for row in venue_rows if row["venue"] == name],
            total_pa,
        )
    for group in COUNT_GROUPS:
        filters = PitchFilters(count_group=group)
        save_scope(
            f"count_group:{group}",
            grouped(None, pitch_filter_conditions(filters)),
            total_pa,
        )
    if set(scopes) != set(SPLIT_KEYS):
        raise ValueError("Incomplete split inventory")
    payload = {
        "version": SPLIT_VERSION,
        "season": season,
        "qualification": "scaled 1.05 BF/team game; minimum 30 completed PA",
        "full_reference_sha256": hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
        "games": full["games"],
        "pitchers": full["pitchers"],
        "physical_pitches": full["physical_pitches"],
        "scopes": scopes,
    }
    destination = split_reference_path(season)
    tmp = destination.with_suffix(".tmp")
    try:
        tmp.write_text(
            json.dumps(payload, separators=(",", ":"), allow_nan=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp.replace(destination)
    finally:
        tmp.unlink(missing_ok=True)
        db.session.rollback()
    return {
        "season": season,
        "path": str(destination),
        "scopes": {
            scope: {
                "split_pa": data["split_pa"],
                "base_pa": data["base_pa"],
                "minimum_162": split_threshold(162, data["split_pa"], data["base_pa"]),
                "qualified": len(data["qualified"]),
                "metric_peers": {k: len(v) for k, v in data["distributions"].items()},
            }
            for scope, data in scopes.items()
        },
    }


def main():
    from dotenv import load_dotenv

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", type=int, choices=(2025, 2026), required=True)
    args = parser.parse_args()
    load_dotenv()
    from wsgi import app

    with app.app_context():
        print(json.dumps(export(args.season), indent=2))


if __name__ == "__main__":
    main()
