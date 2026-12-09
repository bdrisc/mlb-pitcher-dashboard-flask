"""Build a separate classification-aligned Phase 8 candidate from saved research.

Only classification labels change. Reuse checksum-verified pair features, replay
original aggregates before regrouping, and retain all original pitcher summaries.
No downloads, model fitting, database writes, or publication.
"""

import argparse
import gzip
import json
import math
import shutil
import tempfile
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

PIN = "106f8ee0509a08effbc6fe8651e51a9619a5604a5fc617a95629321e5355a464"
INVENTORY = "6335aa285be7f3960cd15500c862f5d848fd11dbb441022012836b21aac78097"
SUMMARY = "6fd0e3739f44350aa6511d78cf56881cf6378fd769d92f7534788efba6fe8047"
FEATURE = "608529570aaf1249025d6701a8671863d0936bd88fc5ec7c09e51af198baaf1f"
METRICS = [
    "angle_150",
    "angle_distance",
    "xz_distance",
    "mean_150",
    "peak_150",
    "rate_150",
    "plate_sep",
    "gain",
    "flight_delta",
]
GROUPS = {
    "pitcher": ["season", "pitcher"],
    "arsenal": ["season", "pitcher", "type"],
    "sequence": ["season", "pitcher", "prev_type", "type"],
    "league_sequence": ["season", "prev_type", "type"],
}
IDS = ["season", "pitcher", "game", "pa", "pn"]
LABELS = ["type", "prev_type"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def checked(path, expected):
    raw = path.read_bytes()
    require(digest(raw) == expected, "Checksum mismatch: " + str(path))
    return raw


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(
        "utf-8"
    )


def clean(v):
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, list):
        return [clean(x) for x in v]
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(v) else None
    return v


def identity(row):
    return (
        int(row["season"]),
        int(row["pitcher"]),
        int(row["game_pk"]),
        int(row["at_bat_number"]),
        int(row["pitch_number"]),
    )


def load_features(cache, manifest):
    meta = json.loads((cache / "manifest.json").read_bytes())
    prov = meta["provenance"]
    require(
        meta["complete"]
        and prov["limit"] == 0
        and prov["source_mode"] == "full"
        and prov["source_audit_sha256"] == manifest["source_audit_sha256"]
        and prov["feature_code_sha256"] == FEATURE,
        "Feature cache provenance mismatch",
    )
    require(meta["counts"]["actual_pairs"] == 1056650, "Wrong feature cache count")
    cols = IDS + LABELS + ["name", "ground", "tracked", "unusual"] + METRICS
    types = {
        k: ("int64" if k in IDS + ["tracked"] else "str" if k in LABELS + ["name"] else "float32")
        for k in cols
    }
    parts = []
    for name, entry in sorted(meta["chunks"].items()):
        if not name.startswith("2026-"):
            continue
        path = cache / (name + ".csv.gz")
        checked(path, entry["sha256"])
        if entry["rows"]:
            df = pd.read_csv(path, usecols=cols, dtype=types, low_memory=False)
            require(len(df) == entry["rows"] and df.season.eq(2026).all(), "Invalid feature chunk")
            parts.append(df)
    require(bool(parts), "No 2026 cached features")
    df = pd.concat(parts, ignore_index=True)
    require(
        not df.duplicated(IDS).any() and df[LABELS].notna().all().all(),
        "Invalid pair identities/labels",
    )
    return df


def aggregate(df):
    # Same descriptive group definitions and float32 feature inputs as Phase 7.
    df = df.copy(deep=False)
    df[METRICS] = df[METRICS].where(df.unusual.eq(0), np.nan, axis=0)
    rows = []
    for level, keys in GROUPS.items():
        group = df.groupby(keys, dropna=False, sort=False)
        g = group[METRICS].agg(["mean", "count"])
        g.columns = ["_".join(c) for c in g.columns]
        g["pairs"] = group.size()
        g["name"] = group["name"].first() if "pitcher" in keys else "League"
        g["ground_pairs"] = group.ground.sum(min_count=1)
        g["tracked_pairs"] = group.tracked.sum()
        g["unusual_pairs"] = group.unusual.sum(min_count=1)
        g = g.reset_index()
        g["level"] = level
        g["qualifies"] = g.angle_150_count.ge(100 if level == "pitcher" else 30)
        g["coverage"] = g.angle_150_count / g.pairs
        rows.extend(g.to_dict("records"))
    r = pd.DataFrame(rows)
    r["angle_percentile"] = np.nan
    for level, keys in (
        ("pitcher", ["season"]),
        ("arsenal", ["season", "type"]),
        ("sequence", ["season", "prev_type", "type"]),
    ):
        q = r.level.eq(level) & r.qualifies
        r.loc[q, "angle_percentile"] = (
            r.loc[q].groupby(keys)["angle_150_mean"].rank(ascending=False, pct=True) * 100
        )
    return clean(r.to_dict("records"))


def group_key(row):
    return (row["level"], *(row[k] for k in GROUPS[row["level"]]))


def index(rows):
    out = {group_key(r): r for r in rows}
    require(len(out) == len(rows), "Duplicate leaderboard groups")
    return out


def compare(old, new):
    a, b = index(old), index(new)
    require(a.keys() == b.keys(), "Leaderboard group keys changed unexpectedly")
    for key in a:
        for field in (
            "pairs",
            "tracked_pairs",
            "ground_pairs",
            "unusual_pairs",
            "qualifies",
            "coverage",
            "angle_percentile",
            *[m + s for m in METRICS for s in ("_mean", "_count")],
        ):
            x, y = a[key][field], b[key][field]
            if field.endswith("_mean") or field in ("coverage", "angle_percentile"):
                ok = (x is None and y is None) or (
                    x is not None
                    and y is not None
                    and math.isclose(x, y, rel_tol=2e-7, abs_tol=2e-7)
                )
            else:
                ok = x == y
            require(ok, "Aggregate parity mismatch: " + str((key, field, x, y)))
    return len(a)


def actual(r):
    return r["pitch_type"] not in ("", "UN", None) and r["description"] not in (
        "automatic_ball",
        "automatic_strike",
        "intent_ball",
        "pitchout",
    )


def patch_shard(raw, shard, edits):
    data = json.loads(gzip.decompress(raw))
    fields = data["fields"]
    require(
        data["schema"] == "tunneling-export-1" and len(data["rows"]) == shard["rows"],
        "Shard schema/count",
    )
    old = [dict(zip(fields, row)) for row in data["rows"]]
    seen = set()
    current = []
    for row in old:
        key = (
            int(row["game_year"]),
            int(row["pitcher"]),
            int(row["game_pk"]),
            int(row["at_bat_number"]),
            int(row["pitch_number"]),
        )
        require(key[:2] == (shard["season"], shard["pitcher"]), "Wrong shard identity")
        new = dict(row)
        if key in edits:
            change = edits[key]
            require(
                key not in seen
                and row["game_date"] == change["game_date"]
                and row["pitch_type"] == change["canonical_pitch_type"],
                "Original pitch does not match inventory",
            )
            new["pitch_type"] = change["dashboard_pitch_type"]
            new["pitch_name"] = change["dashboard_pitch_name"]
            require(actual(row) == actual(new) and actual(new), "Actual-pitch eligibility changed")
            require(
                all(new[k] == row[k] for k in fields if k not in ("pitch_type", "pitch_name")),
                "Nonlabel field changed",
            )
            seen.add(key)
        current.append(new)
    require(seen == set(edits), "Not all shard edits applied")
    pairs = {}
    for a, b, na, nb in zip(old, old[1:], current, current[1:]):
        if (
            all(a[k] == b[k] for k in ("game_pk", "at_bat_number", "pitcher", "batter"))
            and b["batter"]
            and int(b["pitch_number"]) == int(a["pitch_number"]) + 1
            and actual(a)
            and actual(b)
        ):
            key = (
                int(b["game_year"]),
                int(b["pitcher"]),
                int(b["game_pk"]),
                int(b["at_bat_number"]),
                int(b["pitch_number"]),
            )
            require(key not in pairs, "Duplicate pair key")
            pairs[key] = (b["pitch_type"], a["pitch_type"], nb["pitch_type"], na["pitch_type"])
    data["rows"] = [[r[k] for k in fields] for r in current]
    packed = gzip.compress(compact(data), compresslevel=6, mtime=0)
    require(json.loads(gzip.decompress(packed)) == data, "Shard round trip failed")
    return packed, pairs


def run(site, cache, inventory, out):
    require(not out.exists(), "Output must be a new directory")
    require(not out.resolve().is_relative_to(site.resolve()), "Output inside input candidate")
    manifest = json.loads(checked(site / "assets/manifest.json", PIN))
    summary = json.loads(checked(site / "assets/pitcher_tunneling_summary.json", SUMMARY))
    inv = json.loads(checked(inventory, INVENTORY))
    require(
        inv["status"] == "PASS_CLASSIFICATION_DIFF_INVENTORY" and inv["manifest_sha256"] == PIN,
        "Wrong inventory",
    )
    edits = {identity(r): r for r in inv["changes"]}
    require(len(edits) == len(inv["changes"]) == 951, "Invalid correction identities")
    by_pitcher = defaultdict(dict)
    for key, r in edits.items():
        require(
            key[0] == 2026
            and r["canonical_pitch_type"] != r["dashboard_pitch_type"]
            and r["dashboard_pitch_type"] not in ("", "UN", None)
            and r["dashboard_pitch_name"],
            "Invalid label correction",
        )
        by_pitcher[key[:2]][key] = r
    require(len(by_pitcher) == 30, "Wrong pitcher cohort")
    original = json.loads(
        gzip.decompress(
            checked(site / "assets/leaderboards.json.gz", manifest["leaderboards"]["gzip_sha256"])
        )
    )
    old26 = [r for r in original if r["season"] == 2026]
    df = load_features(cache, manifest)
    require(
        len(df) == sum(r["pairs"] for r in old26 if r["level"] == "pitcher"),
        "2026 pair population mismatch",
    )
    baseline = aggregate(df)
    baseline_groups = compare(old26, baseline)
    print("Original 2026 leaderboard replay passed:", baseline_groups, "groups", flush=True)
    del baseline
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".classification-review-", dir=out.parent) as temp:
        stage = Path(temp) / "candidate"
        shutil.copytree(site, stage)
        updated = 0
        changed_pairs = {}
        verified = 0
        for shard in manifest["files"]:
            key = (shard["season"], shard["pitcher"])
            relative = Path("assets/pitches") / str(key[0]) / (str(key[1]) + ".json.gz")
            raw = checked(site / relative, shard["gzip_sha256"])
            require(len(raw) == shard["gzip_bytes"], "Shard bytes mismatch")
            verified += 1
            if key not in by_pitcher:
                require(
                    digest((stage / relative).read_bytes()) == shard["gzip_sha256"],
                    "Unchanged copy mismatch",
                )
                continue
            packed, pairs = patch_shard(raw, shard, by_pitcher[key])
            mask = df.pitcher.eq(key[1])
            expected = {
                tuple(int(x) for x in r[:5]): tuple(r[5:])
                for r in df.loc[mask, IDS + LABELS].itertuples(index=False, name=None)
            }
            require(
                len(expected) == len(pairs) and expected.keys() == pairs.keys(),
                "Cached/shard pair identity mismatch",
            )
            for pair, labels in pairs.items():
                require(expected[pair] == labels[:2], "Cached/shard old label mismatch")
                if labels[:2] != labels[2:]:
                    changed_pairs[pair] = labels[2:]
            (stage / relative).write_bytes(packed)
            shard.update(gzip_sha256=digest(packed), gzip_bytes=len(packed))
            updated += 1
        require(verified == 1741 and updated == 30, "Wrong shard coverage")
        # Update both current and previous pitch labels by exact pair identities.
        changed = 0
        current_changes = 0
        prior_changes = 0
        df.set_index(IDS, inplace=True, drop=False)
        for key, (cur, prev) in changed_pairs.items():
            require(key in df.index, "Missing pair feature")
            current_changes += int(df.at[key, "type"] != cur)
            prior_changes += int(df.at[key, "prev_type"] != prev)
            df.at[key, "type"] = cur
            df.at[key, "prev_type"] = prev
            changed += 1
        df.reset_index(drop=True, inplace=True)
        revised = aggregate(df)
        original_pitchers = [r for r in old26 if r["level"] == "pitcher"]
        pitcher_groups = compare(original_pitchers, [r for r in revised if r["level"] == "pitcher"])
        # Keep exact original bytes/values for invariant pitcher-level results.
        final = [r for r in original if r["season"] == 2025 or r["level"] == "pitcher"] + [
            r for r in revised if r["level"] != "pitcher"
        ]
        index(final)
        for y in (2025, 2026):
            totals = {
                level: sum(r["pairs"] for r in final if r["season"] == y and r["level"] == level)
                for level in GROUPS
            }
            require(len(set(totals.values())) == 1, "Pair denominator reconciliation failed")
            for m in METRICS:
                counts = [
                    sum(r[m + "_count"] for r in final if r["season"] == y and r["level"] == level)
                    for level in GROUPS
                ]
                require(len(set(counts)) == 1, "Metric denominator reconciliation failed")
                require(
                    counts[0]
                    == sum(
                        r[m + "_count"]
                        for r in original
                        if r["season"] == y and r["level"] == "pitcher"
                    ),
                    "Metric count drift",
                )
        z = gzip.compress(compact(final), mtime=0)
        (stage / "assets/leaderboards.json.gz").write_bytes(z)
        correction = {
            "status": "PASS_LOCAL_CLASSIFICATION_REVIEW",
            "parent_manifest_sha256": PIN,
            "inventory_sha256": INVENTORY,
            "pitch_labels_changed": 951,
            "pitcher_seasons_changed": 30,
            "pair_labels_changed": changed,
            "current_labels_changed": current_changes,
            "previous_labels_changed": prior_changes,
            "source": "reviewed local dashboard snapshot",
            "geometry_source": "original Phase 7 feature cache",
            "original_leaderboards_gzip_sha256": manifest["leaderboards"]["gzip_sha256"],
            "corrected_leaderboards_gzip_sha256": digest(z),
            "public_release_approved": False,
        }
        summary["classification_revision"] = correction
        b = compact(summary)
        (stage / "assets/pitcher_tunneling_summary.json").write_bytes(b)
        manifest["classification_revision"] = correction
        manifest["leaderboards"].update(gzip_sha256=digest(z), summary_sha256=digest(b))
        (stage / "assets/manifest.json").write_bytes(compact(manifest))
        # Research report is a historical archive: displayed geometry benchmarks
        # stay unchanged, with explicit revision provenance rather than refitted outcomes.
        p = stage / "assets/leaderboard_report.json"
        research = json.loads(p.read_bytes())
        research["classification_revision"] = correction
        p.write_bytes(compact(research))
        require(sum(r["rows"] for r in manifest["files"]) == 1424023, "Pitch population drift")
        report = {
            "status": "PASS",
            "scope": "local corrected candidate only",
            "public_release_approved": False,
            "manifest_sha256": digest((stage / "assets/manifest.json").read_bytes()),
            "summary_sha256": digest(b),
            "leaderboards_gzip_sha256": digest(z),
            "verified_shards": verified,
            "unchanged_shards": verified - updated,
            "corrected_shards": updated,
            "baseline_2026_groups_verified": baseline_groups,
            "invariant_2026_pitcher_groups": pitcher_groups,
            "original_leaderboard_rows": len(original),
            "corrected_leaderboard_rows": len(final),
            "all_pitcher_summary_values_preserved": True,
            **{k: v for k, v in correction.items() if k != "status"},
            "limitations": [
                "Archived outcome-model results not refit; no predictive claims.",
                "Original research source hashes retained as archival provenance.",
                "Existing dashboard and Hub release pins still reject "
                "this candidate until independently reviewed.",
                "No live publication or database writes.",
            ],
        }
        (stage / "classification_release_audit.json").write_bytes(compact(report))
        checked(site / "assets/manifest.json", PIN)
        checked(site / "assets/pitcher_tunneling_summary.json", SUMMARY)
        stage.rename(out)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--inventory", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    report = run(a.site, a.cache, a.inventory, a.out)
    print(json.dumps(report, indent=2))
    print("Report:", a.out / "classification_release_audit.json")
