"""Independent acceptance gate for the corrected local tunneling candidate.

Run from the pitcher repository with its existing virtual environment.
No database or candidate writes, research refitting, or publication.
"""

import argparse
import gzip
import json
import math
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

import tunneling_database_reconciliation as reconciliation

OLD = "106f8ee0509a08effbc6fe8651e51a9619a5604a5fc617a95629321e5355a464"
NEW = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
OLD_SUMMARY = "6fd0e3739f44350aa6511d78cf56881cf6378fd769d92f7534788efba6fe8047"
NEW_SUMMARY = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"
NEW_LEADERS = "526251ba070bfe9b1d525f908b62c95938d6113048ba94ab609991025f049441"
INVENTORY = "6335aa285be7f3960cd15500c862f5d848fd11dbb441022012836b21aac78097"
METRICS = (
    "angle_150",
    "angle_distance",
    "xz_distance",
    "mean_150",
    "peak_150",
    "rate_150",
    "plate_sep",
    "gain",
    "flight_delta",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked(path, expected):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, "Hash mismatch: " + str(path))
    return raw


def key(row):
    level = row["level"]
    fields = {
        "pitcher": ("pitcher",),
        "arsenal": ("pitcher", "type"),
        "sequence": ("pitcher", "prev_type", "type"),
        "league_sequence": ("prev_type", "type"),
    }[level]
    return (row["season"], level, *(row[k] for k in fields))


def index(rows):
    result = {key(r): r for r in rows}
    require(len(result) == len(rows), "Duplicate leaderboard groups")
    return result


def actual(row):
    return row["pitch_type"] not in ("", None, "UN") and row["description"] not in (
        "automatic_ball",
        "automatic_strike",
        "intent_ball",
        "pitchout",
    )


def pairs(rows):
    for a, b in zip(rows, rows[1:]):
        if (a["game_pk"], a["at_bat_number"], a["pitcher"], a["batter"]) != (
            b["game_pk"],
            b["at_bat_number"],
            b["pitcher"],
            b["batter"],
        ):
            continue
        if (
            not b["batter"]
            or int(b["pitch_number"]) != int(a["pitch_number"]) + 1
            or not (actual(a) and actual(b))
        ):
            continue
        y, p = int(b["game_year"]), int(b["pitcher"])
        t, prev = b["pitch_type"], a["pitch_type"]
        yield (
            (y, "pitcher", p),
            (y, "arsenal", p, t),
            (y, "sequence", p, prev, t),
            (y, "league_sequence", prev, t),
        )


def decoded(raw):
    data = json.loads(gzip.decompress(raw))
    require(data["schema"] == "tunneling-export-1", "Unexpected shard schema")
    fields = data["fields"]
    require(
        len(fields) == len(set(fields)) and all(len(r) == len(fields) for r in data["rows"]),
        "Bad row shape",
    )
    return fields, [dict(zip(fields, r)) for r in data["rows"]]


def verify_ranks(rows):
    peer_groups = defaultdict(list)
    for row in rows:
        threshold = 100 if row["level"] == "pitcher" else 30
        require(
            row["pairs"] > 0 and row["qualifies"] == (row["angle_150_count"] >= threshold),
            "Qualification drift",
        )
        require(
            math.isclose(
                row["coverage"], row["angle_150_count"] / row["pairs"], rel_tol=1e-12, abs_tol=1e-12
            ),
            "Coverage drift",
        )
        for m in METRICS:
            n, v = row[m + "_count"], row[m + "_mean"]
            require(
                0 <= n <= row["pairs"]
                and (v is None) == (n == 0)
                and (v is None or math.isfinite(v)),
                "Invalid metric count/value",
            )
        if row["level"] == "league_sequence" or not row["qualifies"]:
            require(row["angle_percentile"] is None, "Unexpected percentile")
            continue
        group = (row["season"], row["level"])
        if row["level"] == "arsenal":
            group += (row["type"],)
        elif row["level"] == "sequence":
            group += (row["prev_type"], row["type"])
        peer_groups[group].append(row)
    n = 0
    for group in peer_groups.values():
        ordered = sorted(group, key=lambda r: -r["angle_150_mean"])
        i = 0
        while i < len(ordered):
            j = i + 1
            while j < len(ordered) and ordered[j]["angle_150_mean"] == ordered[i]["angle_150_mean"]:
                j += 1
            expected = 100 * ((i + 1 + j) / 2) / len(ordered)
            for row in ordered[i:j]:
                require(
                    math.isclose(row["angle_percentile"], expected, rel_tol=1e-10, abs_tol=1e-10),
                    "Rank mismatch",
                )
                n += 1
            i = j
    return n


def run(old, new, inventory):
    a = json.loads(checked(old / "assets/manifest.json", OLD))
    b = json.loads(checked(new / "assets/manifest.json", NEW))
    s = json.loads(checked(old / "assets/pitcher_tunneling_summary.json", OLD_SUMMARY))
    t = json.loads(checked(new / "assets/pitcher_tunneling_summary.json", NEW_SUMMARY))
    require(
        s == {k: v for k, v in t.items() if k != "classification_revision"},
        "Pitcher summary changed",
    )
    require(
        b["leaderboards"]["summary_sha256"] == NEW_SUMMARY
        and b["leaderboards"]["gzip_sha256"] == NEW_LEADERS,
        "Manifest references drift",
    )
    for name in (
        "schema",
        "status",
        "coverage",
        "source_audit_sha256",
        "index_status",
        "batter_names",
    ):
        require(a[name] == b[name], "Manifest field drift: " + name)
    inv = json.loads(checked(inventory, INVENTORY))
    edits = {
        (r["season"], r["pitcher"], r["game_pk"], r["at_bat_number"], r["pitch_number"]): r
        for r in inv["changes"]
    }
    require(len(edits) == len(inv["changes"]) == 951, "Wrong inventory")
    old_files = {(r["season"], r["pitcher"]): r for r in a["files"]}
    new_files = {(r["season"], r["pitcher"]): r for r in b["files"]}
    require(
        old_files.keys() == new_files.keys()
        and len(old_files) == len(a["files"]) == len(b["files"]) == 1741,
        "Shard inventory drift",
    )
    deltas = Counter()
    affected = set()
    seen = set()
    changed_shards = 0
    pair_changes = 0
    current_changes = 0
    previous_changes = 0
    for k, x in old_files.items():
        y = new_files[k]
        require(
            {f: v for f, v in x.items() if f not in ("gzip_sha256", "gzip_bytes")}
            == {f: v for f, v in y.items() if f not in ("gzip_sha256", "gzip_bytes")},
            "Shard metadata drift",
        )
        path = Path("assets/pitches") / str(k[0]) / (str(k[1]) + ".json.gz")
        raw = checked(old / path, x["gzip_sha256"])
        revised = checked(new / path, y["gzip_sha256"])
        require(len(raw) == x["gzip_bytes"] and len(revised) == y["gzip_bytes"], "Shard size drift")
        if raw == revised:
            continue
        changed_shards += 1
        fields, rows = decoded(raw)
        new_fields, new_rows = decoded(revised)
        require(
            fields == new_fields and len(rows) == len(new_rows) == x["rows"],
            "Shard structure drift",
        )
        for r, q in zip(rows, new_rows):
            diff = {f for f in fields if r[f] != q[f]}
            if not diff:
                continue
            pitch = (
                int(r["game_year"]),
                int(r["pitcher"]),
                int(r["game_pk"]),
                int(r["at_bat_number"]),
                int(r["pitch_number"]),
            )
            require(
                pitch in edits
                and pitch not in seen
                and diff <= {"pitch_type", "pitch_name"}
                and "pitch_type" in diff,
                "Unexpected pitch edit",
            )
            e = edits[pitch]
            require(
                r["pitch_type"] == e["canonical_pitch_type"]
                and q["pitch_type"] == e["dashboard_pitch_type"]
                and q["pitch_name"] == e["dashboard_pitch_name"]
                and r["game_date"] == e["game_date"],
                "Inventory label mismatch",
            )
            require(actual(r) == actual(q), "Eligibility drift")
            seen.add(pitch)
        old_pairs = list(pairs(rows))
        new_pairs = list(pairs(new_rows))
        require(len(old_pairs) == len(new_pairs), "Pair count drift")
        for u, v in zip(old_pairs, new_pairs):
            if u == v:
                continue
            require(u[0] == v[0], "Pitcher pair drift")
            pair_changes += 1
            current_changes += int(u[1] != v[1])
            previous_changes += int(u[2][-2] != v[2][-2])
            for before, after in zip(u, v):
                if before != after:
                    deltas[before] -= 1
                    deltas[after] += 1
                    affected.update((before, after))
    require(seen == set(edits) and changed_shards == 30, "Incomplete correction")
    require(
        (pair_changes, current_changes, previous_changes) == (1244, 711, 722),
        "Pair label counts drift",
    )
    print("All 1741 shard hashes and 951 exact label edits verified", flush=True)
    original = json.loads(
        gzip.decompress(
            checked(old / "assets/leaderboards.json.gz", a["leaderboards"]["gzip_sha256"])
        )
    )
    final = json.loads(gzip.decompress(checked(new / "assets/leaderboards.json.gz", NEW_LEADERS)))
    require(len(original) == 43572 and len(final) == 43570, "Leaderboard row count drift")
    before, after = index(original), index(final)
    for k in before.keys() | after.keys():
        n = before.get(k, {}).get("pairs", 0) + deltas[k]
        require(
            n == after.get(k, {}).get("pairs", 0),
            "Independent pair group count mismatch: " + str(k),
        )
        if k[0] == 2025 or k[1] == "pitcher":
            require(before.get(k) == after.get(k), "Invariant group drift")
        elif k not in affected:
            x, y = before[k], after[k]
            for m in METRICS:
                require(x[m + "_count"] == y[m + "_count"], "Unchanged group metric count drift")
                v, w = x[m + "_mean"], y[m + "_mean"]
                require(
                    (v is None and w is None)
                    or (
                        v is not None
                        and w is not None
                        and math.isclose(v, w, rel_tol=2e-7, abs_tol=2e-7)
                    ),
                    "Unchanged group mean drift",
                )
    ranks = verify_ranks(final)
    for season in (2025, 2026):
        groups = {
            level: [r for r in final if r["season"] == season and r["level"] == level]
            for level in ("pitcher", "arsenal", "sequence", "league_sequence")
        }
        for m in METRICS:
            counts = [sum(r[m + "_count"] for r in rows) for rows in groups.values()]
            require(len(set(counts)) == 1, "Metric population mismatch")
            if counts[0]:
                means = [
                    math.fsum((r[m + "_mean"] or 0) * r[m + "_count"] for r in rows) / counts[0]
                    for rows in groups.values()
                ]
                require(max(means) - min(means) < 1e-4, "Weighted metric mean mismatch")
    print("Independent leaderboard counts, ranks and aggregate checks passed", flush=True)
    # Repeat the seven-field natural-key audit against the explicitly selected full database.
    original_pin = reconciliation.PIN
    try:
        reconciliation.PIN = NEW
        db = reconciliation.run(new, "local-env")
    finally:
        reconciliation.PIN = original_pin
    require(
        db["status"] == "EXACT_IDENTITY_AND_SELECTED_FIELD_MATCH",
        "Corrected database reconciliation failed: " + str(db["totals"]),
    )
    require(
        db["totals"]["2025"]["matched_keys"] + db["totals"]["2026"]["matched_keys"] == 1424023,
        "Incorrect DB population",
    )
    return {
        "status": "PASS",
        "scope": "local corrected candidate acceptance only",
        "public_release_approved": False,
        "manifest_sha256": NEW,
        "summary_sha256": NEW_SUMMARY,
        "leaderboards_gzip_sha256": NEW_LEADERS,
        "shards_verified": 1741,
        "changed_shards": changed_shards,
        "label_edits_verified": len(seen),
        "pair_labels_verified": pair_changes,
        "current_labels_changed": current_changes,
        "previous_labels_changed": previous_changes,
        "leaderboard_groups_verified": len(final),
        "raw_percentiles_verified": ranks,
        "pitcher_summary_identical": True,
        "database_reconciliation": db,
        "limitations": [
            "Checks corrected identity and seven database fields, "
            "not independent reconstruction of tracking "
            "coefficients.",
            "Raw ranks include small peer groups; existing UI "
            "qualification and 20-peer safeguards remain required.",
            "No deployment, performance acceptance, or third-party redistribution clearance.",
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original", type=Path, required=True)
    p.add_argument("--corrected", type=Path, required=True)
    p.add_argument("--inventory", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    try:
        result = run(args.original, args.corrected, args.inventory)
    except Exception as exc:
        result = {"status": "FAIL", "error": str(exc), "public_release_approved": False}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print("Report:", args.output)
    raise SystemExit(0 if result["status"] == "PASS" else 1)
