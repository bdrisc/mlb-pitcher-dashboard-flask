"""Build an identity-checked video sidecar without modifying PostgreSQL."""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url

from app.models import Game, Pitch
from app.services.video_review import SCHEMA, official_play_id


def build_index(engine, paths, destination: Path, scope: str) -> dict:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=destination.parent, suffix=".tmp")
    os.close(fd)
    temp = Path(temp_name)
    counts = {"source_rows": 0, "linked": 0, "outside_scope": 0, "duplicates": 0}
    try:
        with engine.connect() as source, closing(sqlite3.connect(temp)) as target:
            if source.dialect.name == "postgresql":
                source.execute(text("SET TRANSACTION READ ONLY"))
            if scope == "public":
                seasons = source.execute(
                    select(Game.season, func.count(func.distinct(Pitch.pitcher_id)))
                    .join(Pitch, Pitch.game_pk == Game.game_pk)
                    .group_by(Game.season)
                ).all()
                if len(seasons) != 1 or seasons[0][0] != 2026 or seasons[0][1] != 50:
                    raise ValueError("Public scope must be the reviewed 50-pitcher 2026 database")
            target.executescript(SCHEMA)
            target.executemany(
                "INSERT INTO metadata VALUES (?, ?)", [("scope", scope), ("version", "1")]
            )

            def process(batch):
                stored = {
                    row.pitch_id: (row.game_pk, row.pitcher_id, row.batter_id)
                    for row in source.execute(
                        select(
                            Pitch.pitch_id, Pitch.game_pk, Pitch.pitcher_id, Pitch.batter_id
                        )
                        .join(Game, Game.game_pk == Pitch.game_pk)
                        .where(Pitch.pitch_id.in_(list(batch)), Game.season == 2026)
                    )
                }
                for pitch_id, identity in batch.items():
                    if pitch_id not in stored:
                        counts["outside_scope"] += 1
                        continue
                    if stored[pitch_id] != identity[:3]:
                        raise ValueError(f"Dashboard identity mismatch: {pitch_id}")
                    old = target.execute(
                        "SELECT game_pk, pitcher_id, batter_id, play_id FROM links "
                        "WHERE pitch_id = ?",
                        (pitch_id,),
                    ).fetchone()
                    if old:
                        if old != identity:
                            raise ValueError(f"Conflicting video links: {pitch_id}")
                        counts["duplicates"] += 1
                        continue
                    target.execute(
                        "INSERT INTO links VALUES (?, ?, ?, ?, ?)", (pitch_id, *identity)
                    )
                    counts["linked"] += 1

            for path in paths:
                with open(path, newline="", encoding="utf-8-sig") as stream:
                    reader = csv.DictReader(stream)
                    required = {"pitch_id", "game_pk", "pitcher", "batter", "video_url"}
                    if not required.issubset(reader.fieldnames or []):
                        raise ValueError(f"Missing required video-link fields: {path}")
                    batch = {}
                    for row in reader:
                        counts["source_rows"] += 1
                        pitch_id = row["pitch_id"]
                        identity = (
                            int(row["game_pk"]),
                            int(row["pitcher"]),
                            int(row["batter"]),
                            official_play_id(row["video_url"]),
                        )
                        if pitch_id in batch:
                            if batch[pitch_id] != identity:
                                raise ValueError(f"Conflicting video links: {pitch_id}")
                            counts["duplicates"] += 1
                        batch[pitch_id] = identity
                        if len(batch) >= 1000:
                            process(batch)
                            batch.clear()
                    if batch:
                        process(batch)
            if not counts["linked"]:
                raise ValueError("No matching links; refusing to replace the index")
            target.commit()
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)
    return {"scope": scope, **counts, "output": str(destination)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=["local", "public"], required=True)
    parser.add_argument("--links", nargs="+", required=True, help="Matched CSV paths or globs")
    args = parser.parse_args()
    load_dotenv()
    paths = sorted({p for pattern in args.links for p in glob.glob(pattern, recursive=True)})
    if not paths:
        parser.error("No matching CSVs found")
    if args.scope == "public":
        raw = os.environ.get("VIDEO_SCOPE_DATABASE_URL")
        destination = Path("data/public_video_links.sqlite3")
    else:
        raw = os.environ.get("DATABASE_URL")
        destination = Path("outputs/video_links.sqlite3")
    if not raw:
        parser.error("Set the appropriate database URL in your shell or local environment")
    if raw.startswith("postgres://"):
        raw = raw.replace("postgres://", "postgresql+psycopg://", 1)
    elif raw.startswith("postgresql://"):
        raw = raw.replace("postgresql://", "postgresql+psycopg://", 1)
    url = make_url(raw)
    if args.scope == "local" and url.host not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Local scope requires a loopback PostgreSQL database")
    engine = create_engine(url)
    try:
        print(json.dumps(build_index(engine, paths, destination, args.scope), indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
