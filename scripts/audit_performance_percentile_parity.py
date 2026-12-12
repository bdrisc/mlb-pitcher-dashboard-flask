"""Read-only pre-release audit of percentile inputs and ranks for the public cohort.

Uses grouped SQL, not hundreds of full profile/chart requests. No network
deployment, database writes, credential logging, or source-data exports.
"""

import argparse
import json
from getpass import getpass
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url


def snapshot(app, expected):
    from app.extensions import db
    from app.models import Game, Pitch, Player, PublishedPitchingMetric
    from app.services.database_queries import pitch_filter_conditions
    from app.services.filters import COUNT_GROUPS, PitchFilters
    from app.services.performance_percentiles import (
        build_percentiles,
        raw_values,
        scope_key,
        split_values,
    )
    from app.services.pitcher_profiles import _metric_columns, _performance_metrics
    from app.services.published_xwoba import published_full_xwoba

    filters = [
        PitchFilters(season=2026),
        *(PitchFilters(season=2026, batter_sides=(side,)) for side in ("L", "R")),
        *(PitchFilters(season=2026, count_group=group) for group in COUNT_GROUPS),
        *(PitchFilters(season=2026, home_away=venue) for venue in ("home", "away")),
    ]
    result = {}
    with app.app_context():
        db.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        hands = dict(
            db.session.execute(
                select(Player.mlb_id, Player.throws).where(Player.mlb_id.in_(expected))
            ).all()
        )
        if set(hands) != set(expected) or any(hand not in ("L", "R") for hand in hands.values()):
            raise ValueError("Public cohort player identities or throwing hands missing")
        published = {
            (row.mlb_id, row.batter_side): row
            for row in db.session.scalars(
                select(PublishedPitchingMetric).where(
                    PublishedPitchingMetric.season == 2026,
                    PublishedPitchingMetric.mlb_id.in_(expected),
                )
            )
        }
        for selection in filters:
            rows = (
                db.session.execute(
                    select(
                        Pitch.pitcher_id,
                        *_metric_columns(),
                        func.count(Pitch.pitch_id)
                        .filter(Game.game_type == "R")
                        .label("regular_pitch_rows"),
                    )
                    .join(Game, Game.game_pk == Pitch.game_pk)
                    .where(
                        Pitch.pitcher_id.in_(expected),
                        *pitch_filter_conditions(selection),
                    )
                    .group_by(Pitch.pitcher_id)
                )
                .mappings()
                .all()
            )
            if {row["pitcher_id"] for row in rows} != set(expected):
                raise ValueError("Missing public cohort split rows")
            for row in rows:
                pid = row["pitcher_id"]
                hand = hands[pid]
                scope = scope_key(selection, hand)
                metrics = _performance_metrics(row)
                if scope == "overall":
                    if row["pitch_count"] != expected[pid]:
                        raise ValueError(f"Full-season pitch count mismatch for {pid}")
                    official = published_full_xwoba(pid, selection, row, metrics)
                    if official is not None:
                        metrics.update(xwoba_against=official, xwoba_source="savant")
                side = selection.batter_sides[0] if selection.batter_sides else "ALL"
                source = published.get((pid, side))
                for key in ("fip", "xfip", "siera", "xera"):
                    metrics[key] = getattr(source, key, None)
                values = (
                    raw_values(row, metrics)
                    if scope == "overall"
                    else split_values(row, metrics, scope)
                )
                ranks = build_percentiles(pid, selection, row, metrics, hand)
                if "strike_pct" not in ranks:
                    raise ValueError(f"Missing required percentile for {pid}: {scope}")
                result[(pid, scope)] = {
                    "pitches": row["pitch_count"],
                    "pa": row["plate_appearances"],
                    "raw_values": values,
                    "ranks": ranks,
                }
        db.session.rollback()
    return result


def main():
    from dotenv import load_dotenv

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    load_dotenv()
    from app import create_app
    from app.extensions import db

    root = Path(__file__).resolve().parents[1]
    cohort = json.loads((root / "data/public_release_2026_top100.json").read_text(encoding="utf-8"))
    expected = {item["mlbam_id"]: item["pitch_rows"] for item in cohort["cohort"]}
    if len(expected) != 100 or sum(expected.values()) != 259110:
        raise ValueError("Unexpected public cohort")
    local = create_app()
    with local.app_context():
        if db.engine.url.host not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Expected local database")
    url = getpass("Existing public Neon database URL (hidden, read-only transaction): ").strip()
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    parsed = make_url(url)
    if not parsed.host or not parsed.host.endswith(".neon.tech"):
        raise ValueError("Expected public Neon database")
    public = create_app({"SQLALCHEMY_DATABASE_URI": parsed})
    print("Auditing local cohort...", flush=True)
    left = snapshot(local, expected)
    print("Auditing public cohort...", flush=True)
    right = snapshot(public, expected)
    differences = []
    for identity in sorted(left.keys() | right.keys()):
        a, b = left.get(identity), right.get(identity)
        if a is None or b is None:
            differences.append({"pitcher": identity[0], "scope": identity[1], "field": "sample"})
            continue
        for key in ("pitches", "pa", "ranks"):
            if a[key] != b[key]:
                differences.append({"pitcher": identity[0], "scope": identity[1], "field": key})
        av, bv = a["raw_values"], b["raw_values"]
        for key in av.keys() | bv.keys():
            if key not in av or key not in bv or abs(av[key] - bv[key]) > 1e-7:
                differences.append({"pitcher": identity[0], "scope": identity[1], "field": key})
    report = {
        "status": "FAIL" if differences else "PASS",
        "pitchers": len(expected),
        "pitcher_scope_comparisons": len(left),
        "rank_comparisons": sum(len(row["ranks"]) for row in left.values()),
        "differences": differences,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({**report, "differences": len(differences)}, indent=2))
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
