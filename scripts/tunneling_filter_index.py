"""Build a separate compact request-time filter index from accepted pair features.

Local-only candidate. No geometry reconstruction, training, source download,
database writes, or modification of the accepted static release.
"""

import argparse
import gzip
import json
import math
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd
from tunneling_classification_candidate import FEATURE

# Import only the pure wire contract; do not initialize the Flask app.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/services"))
from tunneling_index_schema import FILTER_FIELDS, METRICS
from tunneling_index_schema import SCHEMA as VERSION

MANIFEST = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
SUMMARY = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"
KEYS = ["game", "pa", "pn"]
FIELDS = ["season", "pitcher", "batter", *KEYS, "unusual", *METRICS]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(raw):
    return sha256(raw).hexdigest()


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(
        "utf-8"
    )


def checked(path, digest):
    raw = path.read_bytes()
    require(sha(raw) == digest, "Checksum mismatch: " + str(path))
    return raw


def actual(row):
    return row["pitch_type"] not in ("", None, "UN") and row["description"] not in (
        "automatic_ball",
        "automatic_strike",
        "intent_ball",
        "pitchout",
    )


def pitch_key(row):
    return tuple(int(row[k]) for k in ("game_pk", "at_bat_number", "pitch_number"))


def load_year(cache, meta, season):
    parts = []
    for name, entry in sorted(meta["chunks"].items()):
        if not name.startswith(str(season) + "-"):
            continue
        path = cache / (name + ".csv.gz")
        checked(path, entry["sha256"])
        if entry["rows"]:
            df = pd.read_csv(
                path,
                usecols=FIELDS,
                dtype={
                    k: "int64" if k in ["season", "pitcher", "batter", *KEYS] else "float32"
                    for k in FIELDS
                },
                low_memory=False,
            )
            require(
                len(df) == entry["rows"] and df.season.eq(season).all(),
                "Feature chunk count/season mismatch",
            )
            parts.append(df)
    require(bool(parts), "Missing feature chunks")
    frame = pd.concat(parts, ignore_index=True)
    require(not frame.duplicated(KEYS).any(), "Duplicate pair key")
    return frame


def encode(shard, raw, features, reference):
    data = json.loads(gzip.decompress(raw))
    fields = data["fields"]
    require(
        data["schema"] == "tunneling-export-1"
        and len(set(fields)) == len(fields)
        and len(data["rows"]) == shard["rows"],
        "Shard schema mismatch",
    )
    rows = [dict(zip(fields, r)) for r in data["rows"]]
    keys = [pitch_key(r) for r in rows]
    require(
        keys == sorted(keys) and len(keys) == len(set(keys)), "Shard key order/identity mismatch"
    )
    require(
        all(
            int(r["game_year"]) == shard["season"] and int(r["pitcher"]) == shard["pitcher"]
            for r in rows
        ),
        "Shard pitcher mismatch",
    )
    pair_batters = {}
    for a, b in zip(rows, rows[1:]):
        if (
            all(a[k] == b[k] for k in ("game_pk", "at_bat_number", "pitcher", "batter"))
            and b["batter"]
            and int(b["pitch_number"]) == int(a["pitch_number"]) + 1
            and actual(a)
            and actual(b)
        ):
            pair_batters[pitch_key(b)] = int(b["batter"])
    if features is None:
        feature_keys = {}
    else:
        feature_keys = {
            tuple(map(int, r[:3])): (int(r[3]), r[4], r[5:])
            for r in features[[*KEYS, "batter", "unusual", *METRICS]].itertuples(
                index=False, name=None
            )
        }
        require(len(feature_keys) == len(features), "Duplicate feature keys")
    require(pair_batters.keys() == feature_keys.keys(), "Exact cached pair identity mismatch")
    require(
        all(v == feature_keys[k][0] for k, v in pair_batters.items()), "Cached pair batter mismatch"
    )
    pitches = []
    metric_rows = []
    for row, k in zip(rows, keys):
        if not actual(row):
            continue
        key = ":".join(map(str, k))
        pitches.append([key, *[row[f] for f in FILTER_FIELDS[1:]]])
        if k in feature_keys:
            _, unusual, values = feature_keys[k]
            metrics = [
                float(x) if unusual == 0 and math.isfinite(float(x)) else None for x in values
            ]
            metric_rows.append([key, *metrics])
    require(len(metric_rows) == len(pair_batters), "Pair index count drift")
    if reference is None:
        require(not metric_rows, "Unexpected unreferenced pairs")
    else:
        require(reference["pairs"] == len(metric_rows), "Full-season pair denominator drift")
        for i, name in enumerate(METRICS, 1):
            vals = [r[i] for r in metric_rows if r[i] is not None]
            expected = reference["metrics"][name]
            require(len(vals) == expected["n"], "Metric count drift: " + name)
            mean = (
                float(np.asarray(vals, dtype=np.float32).mean(dtype=np.float64)) if vals else None
            )
            require(
                (mean is None and expected["value"] is None)
                or (
                    mean is not None
                    and expected["value"] is not None
                    and math.isclose(mean, expected["value"], rel_tol=2e-6, abs_tol=2e-6)
                ),
                "Metric mean drift: " + name,
            )
    payload = {
        "schema": VERSION,
        "season": shard["season"],
        "pitcher": shard["pitcher"],
        "source_shard_sha256": shard["gzip_sha256"],
        "source_rows": shard["rows"],
        "name": rows[0]["player_name"] if rows else "",
        "filter_fields": list(FILTER_FIELDS),
        "metrics": list(METRICS),
        "pitches": pitches,
        "pairs": metric_rows,
    }
    packed = gzip.compress(compact(payload), compresslevel=6, mtime=0)
    require(json.loads(gzip.decompress(packed)) == payload, "Index round trip mismatch")
    return packed, len(pitches), len(metric_rows)


def run(site, cache, out):
    require(
        not out.exists() and not out.resolve().is_relative_to(site.resolve()),
        "Use new separate output directory",
    )
    manifest = json.loads(checked(site / "assets/manifest.json", MANIFEST))
    summary = json.loads(checked(site / "assets/pitcher_tunneling_summary.json", SUMMARY))
    meta = json.loads((cache / "manifest.json").read_bytes())
    prov = meta["provenance"]
    require(
        meta["complete"]
        and prov["limit"] == 0
        and prov["source_mode"] == "full"
        and prov["feature_code_sha256"] == FEATURE
        and prov["source_audit_sha256"] == manifest["source_audit_sha256"],
        "Unvalidated feature cache",
    )
    require(meta["counts"]["actual_pairs"] == 1056650, "Unexpected source pair count")
    require(len(manifest["files"]) == 1741, "Unexpected shard count")
    out.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    with tempfile.TemporaryDirectory(prefix=".filter-index-", dir=out.parent) as temp:
        stage = Path(temp) / "index"
        stage.mkdir()
        for season in (2025, 2026):
            frame = load_year(cache, meta, season)
            groups = frame.groupby("pitcher", sort=False)
            shards = [r for r in manifest["files"] if r["season"] == season]
            require(
                set(groups.groups) <= set(r["pitcher"] for r in shards), "Unmatched cached pitcher"
            )
            year_dir = stage / str(season)
            year_dir.mkdir()
            for shard in shards:
                pid = shard["pitcher"]
                path = site / "assets/pitches" / str(season) / (str(pid) + ".json.gz")
                raw = checked(path, shard["gzip_sha256"])
                require(len(raw) == shard["gzip_bytes"], "Source shard size mismatch")
                reference = summary["seasons"][str(season)].get(str(pid))
                packed, pitches, pairs = encode(
                    shard, raw, groups.get_group(pid) if pid in groups.groups else None, reference
                )
                (year_dir / (str(pid) + ".json.gz")).write_bytes(packed)
                entries.append(
                    {
                        "season": season,
                        "pitcher": pid,
                        "source_shard_sha256": shard["gzip_sha256"],
                        "source_rows": shard["rows"],
                        "actual_pitches": pitches,
                        "pairs": pairs,
                        "gzip_sha256": sha(packed),
                        "gzip_bytes": len(packed),
                    }
                )
            require(
                sum(e["pairs"] for e in entries if e["season"] == season) == len(frame),
                "Feature population mismatch",
            )
            print(
                f"{season}: {len(shards)} pitcher-season indexes verified; {len(frame):,} pairs",
                flush=True,
            )
            del groups, frame
        require(
            len(entries) == 1741
            and len({(e["season"], e["pitcher"]) for e in entries}) == 1741
            and sum(e["pairs"] for e in entries) == 1056650
            and sum(e["source_rows"] for e in entries) == 1424023,
            "Index population mismatch",
        )
        index = {
            "schema": VERSION,
            "status": "PASS",
            "source_manifest_sha256": MANIFEST,
            "source_summary_sha256": SUMMARY,
            "feature_code_sha256": FEATURE,
            "files": entries,
        }
        raw = compact(index)
        (stage / "manifest.json").write_bytes(raw)
        cohort = json.loads(Path("data/public_release_2026_top100.json").read_bytes())
        public = {r["mlbam_id"] for r in cohort["cohort"]}
        public_entries = [r for r in entries if r["season"] == 2026 and r["pitcher"] in public]
        require(
            len(public_entries) == 100 and sum(r["source_rows"] for r in public_entries) == 259110,
            "Wrong public index scope",
        )
        report = {
            "status": "PASS",
            "public_release_approved": False,
            "scope": "local compact filter index",
            "index_manifest_sha256": sha(raw),
            "source_manifest_sha256": MANIFEST,
            "source_summary_sha256": SUMMARY,
            "pitcher_seasons": len(entries),
            "source_pitch_rows": 1424023,
            "consecutive_pairs": 1056650,
            "all_index_bytes": sum(r["gzip_bytes"] for r in entries),
            "public100_index_bytes": sum(r["gzip_bytes"] for r in public_entries),
            "public100_pairs": sum(r["pairs"] for r in public_entries),
            "limitations": [
                "Full-season means and counts checked against accepted "
                "summary; runtime filtered parity and performance still "
                "pending.",
                "No modification of canonical candidate or database.",
            ],
        }
        (stage / "filter_index_audit.json").write_bytes(compact(report))
        stage.rename(out)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    report = run(a.site, a.cache, a.out)
    print(json.dumps(report, indent=2))
    print("Report:", a.out / "filter_index_audit.json")
