"""Targeted read-only pitch classification comparison for the audited 2026 release.

No source refresh, database changes, or candidate modifications.
Run with the project's virtual environment from the repository root.
"""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from tunneling_database_reconciliation import PIN, normal, require, source_rows

EXPECTED = 951


def run(site, audit):
    raw = (site / "assets/manifest.json").read_bytes()
    require(sha256(raw).hexdigest() == PIN, "Canonical manifest mismatch")
    prior = json.loads(audit.read_text(encoding="utf-8-sig"))
    require(
        prior["manifest_sha256"] == PIN and prior["database_source"]["target"] == "local-env",
        "Expected full-local reconciliation evidence",
    )
    require(
        prior["totals"]["2025"]["matched_keys"] == 709909
        and prior["totals"]["2026"]["matched_keys"] == 714114
        and prior["totals"]["2026"]["matched_keys_with_field_differences"] == EXPECTED,
        "Prior report differs from reviewed release",
    )
    targets = {r["pitcher"]: r for r in prior["discrepancies"]}
    require(
        len(targets) == len(prior["discrepancies"]) == 30
        and all(
            r["season"] == 2026
            and r["canonical_only"] == r["database_only"] == 0
            and set(r["field_differences"]) == {"pitch_type"}
            for r in targets.values()
        ),
        "Unexpected discrepancy cohort",
    )
    manifest = json.loads(raw)
    shards = {
        r["pitcher"]: r
        for r in manifest["files"]
        if r["season"] == 2026 and r["pitcher"] in targets
    }
    require(set(shards) == set(targets), "Missing target shard")

    raw_url = dotenv_values(".env").get("DATABASE_URL")
    require(bool(raw_url), "DATABASE_URL missing")
    if raw_url.startswith("postgres://"):
        raw_url = raw_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif raw_url.startswith("postgresql://"):
        raw_url = raw_url.replace("postgresql://", "postgresql+psycopg://", 1)
    url = make_url(raw_url)
    require(
        url.get_backend_name() == "postgresql"
        and url.host in ("localhost", "127.0.0.1", "::1")
        and url.database == "mlb_pitch_intelligence"
        and not url.query,
        "Expected loopback database",
    )
    engine = create_engine(url)
    transitions = Counter()
    details, players = [], []
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            require(
                conn.execute(text("SHOW transaction_read_only")).scalar() == "on", "Not read-only"
            )
            for pid in sorted(targets):
                source = source_rows(site, shards[pid])
                db = conn.execute(
                    text("""
                    SELECT p.game_pk,p.at_bat_number,p.pitch_number,g.game_date,
                           p.batter_id,p.pitch_type,p.batter_side,p.balls,p.strikes,p.description,
                           p.pitch_name
                    FROM pitches p JOIN games g USING(game_pk)
                    WHERE p.pitcher_id=:pid AND g.season=2026 AND g.game_type='R'
                    ORDER BY p.game_pk,p.at_bat_number,p.pitch_number
                """),
                    {"pid": pid},
                ).all()
                require(len(db) == len(source), "Pitch count mismatch: " + str(pid))
                seen, changes = set(), Counter()
                for row in db:
                    key = tuple(row[:3])
                    require(key in source and key not in seen, "Pitch key mismatch")
                    seen.add(key)
                    a, b = source[key], tuple(normal(v) for v in row[3:10])
                    require(a[:2] == b[:2] and a[3:] == b[3:], "Nonclassification drift")
                    if a[2] != b[2]:
                        label = a[2] + " -> " + b[2]
                        changes[label] += 1
                        transitions[label] += 1
                        details.append(
                            {
                                "season": 2026,
                                "pitcher": pid,
                                "game_pk": key[0],
                                "at_bat_number": key[1],
                                "pitch_number": key[2],
                                "game_date": a[0],
                                "canonical_pitch_type": a[2],
                                "dashboard_pitch_type": b[2],
                                "dashboard_pitch_name": row[10],
                            }
                        )
                require(
                    len(seen) == len(source)
                    and sum(changes.values())
                    == targets[pid]["matched_keys_with_field_differences"],
                    "Prior discrepancy count changed",
                )
                players.append(
                    {
                        "pitcher": pid,
                        "name": shards[pid]["name"],
                        "pitch_rows": len(source),
                        "public2026": targets[pid]["public2026"],
                        "transitions": dict(changes),
                        "changed": sum(changes.values()),
                    }
                )
    finally:
        engine.dispose()
    require(
        len(details) == EXPECTED and sum(r["changed"] for r in players if r["public2026"]) == 764,
        "Unexpected classification change total",
    )
    return {
        "status": "PASS_CLASSIFICATION_DIFF_INVENTORY",
        "read_only": True,
        "manifest_sha256": PIN,
        "prior_report_sha256": sha256(audit.read_bytes()).hexdigest(),
        "pitchers": len(players),
        "changed": len(details),
        "public_changed": 764,
        "transitions": dict(transitions),
        "players": sorted(players, key=lambda r: -r["changed"]),
        "changes": details,
        "limitations": [
            "Compares exact stored labels, not fresh official source evidence.",
            "Does not determine which label is correct or validate geometry fields.",
            "No promotion or modifications performed.",
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--audit", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    report = run(a.site, a.audit)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "changes"}, indent=2))
    print("Report:", a.output)
