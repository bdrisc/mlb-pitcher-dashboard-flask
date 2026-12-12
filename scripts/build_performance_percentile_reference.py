"""Build 2025/26 references from the complete local MLB database."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from urllib.parse import urlencode
from urllib.request import urlopen


def official_bf(season):
    params = urlencode(
        {
            "stats": "season",
            "group": "pitching",
            "sportIds": 1,
            "season": season,
            "gameType": "R",
            "playerPool": "ALL",
            "limit": 10000,
        }
    )
    url = "https://statsapi.mlb.com/api/v1/stats?" + params
    with urlopen(url, timeout=60) as response:
        raw = response.read()
    groups = json.loads(raw)["stats"]
    if len(groups) != 1:
        raise ValueError("Unexpected MLB pitching leaderboard response")
    group = groups[0]
    splits = group["splits"]
    if len(splits) < 750 or int(group.get("totalSplits", len(splits))) != len(splits):
        raise ValueError("Incomplete official MLB pitcher totals")
    result = {}
    for row in splits:
        pid = int(row["player"]["id"])
        if pid in result:
            raise ValueError("Duplicate pitcher; combined totals required")
        result[pid] = int(row["stat"]["battersFaced"])
    return result, url, hashlib.sha256(raw).hexdigest()


def export(season):
    from sqlalchemy import func, select, text

    from app.extensions import db
    from app.models import Game, Pitch, PublishedPitchingMetric
    from app.services.database_queries import pitcher_team_expression
    from app.services.filters import PitchFilters
    from app.services.performance_percentiles import (
        METRICS,
        MIN_PEERS,
        VERSION,
        raw_values,
        reference_path,
        threshold,
    )
    from app.services.pitcher_profiles import _metric_columns, _performance_metrics
    from app.services.published_xwoba import published_full_xwoba

    if season not in (2025, 2026):
        raise ValueError("Only completed audited 2025/26 seasons are supported")
    if db.engine.dialect.name != "postgresql" or db.engine.url.host not in (
        "localhost",
        "127.0.0.1",
        "::1",
    ):
        raise ValueError("A full local PostgreSQL database is required")
    bf, source, digest = official_bf(season)
    db.session.execute(text("SET TRANSACTION READ ONLY"))
    base = (Game.season == season, Game.game_type == "R")
    games = db.session.execute(select(Game.home_team, Game.away_team).where(*base)).all()
    team_games = Counter(team for game in games for team in game)
    if len(team_games) != 30 or any(not 161 <= n <= 162 for n in team_games.values()):
        raise ValueError("Incomplete regular-season team schedule")
    if len(games) < 2400:
        raise ValueError("Incomplete MLB season")
    duplicate = db.session.execute(
        select(Pitch.game_pk, Pitch.at_bat_number, Pitch.pitch_number)
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*base)
        .group_by(Pitch.game_pk, Pitch.at_bat_number, Pitch.pitch_number)
        .having(func.count() > 1)
        .limit(1)
    ).first()
    if duplicate:
        raise ValueError("Duplicate natural pitch key")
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
    # Traded players use the largest actual schedule of their teams.
    minimum_possible = threshold(min(team_games.values()))
    if any(pid not in teams for pid, n in bf.items() if n >= minimum_possible):
        raise ValueError("Qualified MLB pitcher missing from local data")
    if any(pid not in bf for pid in teams):
        raise ValueError("Local pitcher missing official BF evidence")
    eligible = {
        pid: (bf[pid], max(team_games[t] for t in club))
        for pid, club in teams.items()
        if bf[pid] >= threshold(max(team_games[t] for t in club))
    }
    rows = (
        db.session.execute(
            select(Pitch.pitcher_id, *_metric_columns())
            .join(Game, Game.game_pk == Pitch.game_pk)
            .where(*base)
            .group_by(Pitch.pitcher_id)
        )
        .mappings()
        .all()
    )
    physical = sum(int(row["physical_pitch_count"]) for row in rows)
    if len(rows) < 750 or physical < 650000 or len(eligible) < 200:
        raise ValueError("Full MLB coverage required, not public top 100")
    published = {
        row.mlb_id: row
        for row in db.session.scalars(
            select(PublishedPitchingMetric).where(
                PublishedPitchingMetric.season == season,
                PublishedPitchingMetric.batter_side == "ALL",
            )
        )
    }
    qualified = {}
    distributions = {key: [] for key in sorted(METRICS)}
    for row in rows:
        pid = row["pitcher_id"]
        if pid not in eligible:
            continue
        metrics = _performance_metrics(row)
        overview = dict(row)
        overview["regular_pitch_rows"] = row["pitch_count"]
        official = published_full_xwoba(pid, PitchFilters(season=season), overview, metrics)
        if official is not None:
            metrics.update(xwoba_against=official, xwoba_source="savant")
        for key in ("fip", "xfip", "siera", "xera"):
            metrics[key] = getattr(published.get(pid), key, None)
        for key, value in raw_values(row, metrics).items():
            distributions[key].append(value)
        count, schedule = eligible[pid]
        qualified[str(pid)] = {
            "bf": count,
            "team_games": schedule,
            "pitch_rows": int(row["pitch_count"]),
        }
    if set(map(int, qualified)) != set(eligible):
        raise ValueError("Qualified pitcher inventory mismatch")
    if any(len(values) < MIN_PEERS for values in distributions.values()):
        raise ValueError("Missing metric coverage; no reference written")
    payload = {
        "version": VERSION,
        "season": season,
        "qualification": "1.05 BF/team game",
        "bf_source": source,
        "bf_source_sha256": digest,
        "games": len(games),
        "pitchers": len(rows),
        "physical_pitches": physical,
        "qualified": qualified,
        "distributions": {key: sorted(values) for key, values in distributions.items()},
    }
    path = reference_path(season)
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(
            json.dumps(payload, separators=(",", ":"), allow_nan=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
        db.session.rollback()
    return {
        "season": season,
        "path": str(path),
        "games": len(games),
        "pitchers": len(rows),
        "physical_pitches": physical,
        "qualified": len(qualified),
        "metric_peers": {key: len(values) for key, values in distributions.items()},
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
