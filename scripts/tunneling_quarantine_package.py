"""Create a physically scoped, QUARANTINED top-100 release rehearsal package.

Stdlib only. No network, uploads, database access or deployment. The package
is NOT a live application root and does not authorize redistribution.
"""

import argparse
import gzip
import json
import math
import tempfile
from hashlib import sha256
from pathlib import Path
from statistics import median

SOURCE_SHA = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
SUMMARY_SHA = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"
INDEX_SHA = "09f5b8edc92785dcd3381bdc296ecf387bf496502392fcfbfcb53fe78c130a77"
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
FILTER_FIELDS = (
    "key",
    "game_date",
    "pitch_type",
    "stand",
    "balls",
    "strikes",
    "inning_topbot",
    "home_team",
    "away_team",
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(raw):
    return sha256(raw).hexdigest()


def read(root, relative, digest=None, size=None):
    path = (root / relative).resolve(strict=True)
    require(path.is_relative_to(root), "Source path escapes root")
    raw = path.read_bytes()
    require(digest is None or sha(raw) == digest, "Source checksum mismatch: " + str(relative))
    require(size is None or len(raw) == size, "Source size mismatch: " + str(relative))
    return raw


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def inventory(rows):
    result = {(str(r["season"]), str(r["pitcher"])): r for r in rows}
    require(len(result) == len(rows), "Duplicate source pitcher-season")
    return result


def league_medians(rows, policy):
    result = {}
    for key in ("plate_sep", "gain", "flight_delta"):
        vals = [
            r["metrics"][key]["value"]
            for r in rows.values()
            if r["metrics"]["angle_150"]["n"] >= policy["min_reference_pairs"]
            and r["metrics"][key]["n"] >= policy["min_metric_pairs"]
            and isinstance(r["metrics"][key]["value"], (float, int))
            and math.isfinite(r["metrics"][key]["value"])
        ]
        result[key] = {
            "value": median(vals) if len(vals) >= policy["min_peers"] else None,
            "peer_n": len(vals),
        }
    return result


def build(site, index, out, cohort_path):
    site, index, out = site.resolve(strict=True), index.resolve(strict=True), out.resolve()
    require(not out.exists(), "Refusing to overwrite existing package")
    require(
        not any(out.is_relative_to(p) or p.is_relative_to(out) for p in (site, index)),
        "Package must be separate from both input trees",
    )
    manifest = json.loads(read(site, "assets/manifest.json", SOURCE_SHA))
    summary = json.loads(read(site, "assets/pitcher_tunneling_summary.json", SUMMARY_SHA))
    im = json.loads(read(index, "manifest.json", INDEX_SHA))
    require(
        im["source_manifest_sha256"] == SOURCE_SHA and im["source_summary_sha256"] == SUMMARY_SHA,
        "Index source drift",
    )
    sources = inventory(manifest["files"])
    indexes = inventory(im["files"])
    require(sources.keys() == indexes.keys() and len(sources) == 1741, "Source population mismatch")
    cohort_bytes = cohort_path.read_bytes()
    cohort = json.loads(cohort_bytes)
    counts = {str(r["mlbam_id"]): r["pitch_rows"] for r in cohort["cohort"]}
    require(
        cohort["release"] == "public-2026-top100"
        and len(counts) == len(cohort["cohort"]) == 100
        and sum(counts.values()) == 259110,
        "Wrong release cohort",
    )
    selected = {k: v for k, v in sources.items() if k[0] == "2026" and k[1] in counts}
    require({k[1]: v["rows"] for k, v in selected.items()} == counts, "Cohort/replay mismatch")
    full = summary["seasons"]["2026"]
    require(set(counts) <= full.keys(), "Missing selected summary")
    refs = league_medians(full, summary["policy"])
    names = json.loads(read(site, "assets/batter_names.json"))
    require(isinstance(names, dict), "Unexpected batter name schema")
    used_names = set()
    total_pairs = 0
    entries = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".quarantine-", dir=out.parent) as tmp:
        stage = Path(tmp) / "package"
        stage.mkdir()

        def put(relative, raw):
            require(relative not in entries, "Duplicate package path")
            p = stage / relative
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
            entries[relative] = {"sha256": sha(raw), "bytes": len(raw)}

        for (year, pid), r in sorted(selected.items()):
            rel = f"{year}/{pid}.json.gz"
            raw = read(site, "assets/pitches/" + rel, r["gzip_sha256"], r["gzip_bytes"])
            decoded = json.loads(gzip.decompress(raw))
            fields = decoded["fields"]
            require(
                decoded["schema"] == "tunneling-export-1"
                and len(fields) == len(set(fields))
                and len(decoded["rows"]) == counts[pid],
                "Replay schema/count mismatch",
            )
            yi, pi, bi = map(fields.index, ("game_year", "pitcher", "batter"))
            for row in decoded["rows"]:
                require(
                    len(row) == len(fields) and str(row[yi]) == year and str(row[pi]) == pid,
                    "Unexpected replay identity",
                )
                if row[bi] is not None:
                    used_names.add(str(int(row[bi])))
            e = indexes[year, pid]
            require(
                e["source_rows"] == r["rows"] and e["source_shard_sha256"] == r["gzip_sha256"],
                "Index/replay binding mismatch",
            )
            iraw = read(index, rel, e["gzip_sha256"], e["gzip_bytes"])
            d = json.loads(gzip.decompress(iraw))
            require(
                d["schema"] == "tunneling-filter-index-1"
                and str(d["season"]) == year
                and str(d["pitcher"]) == pid
                and d["source_rows"] == counts[pid]
                and d["source_shard_sha256"] == r["gzip_sha256"]
                and tuple(d["metrics"]) == METRICS
                and tuple(d["filter_fields"]) == FILTER_FIELDS
                and len(d["pitches"]) == e["actual_pitches"]
                and len(d["pairs"]) == e["pairs"]
                and e["pairs"] == full[pid]["pairs"],
                "Index payload mismatch",
            )
            total_pairs += e["pairs"]
            put("replay/assets/pitches/" + rel, raw)
            put("server-only/filter-index/" + rel, iraw)
        require(total_pairs == 192110, "Unexpected public pair population")
        require(used_names <= names.keys(), "Missing replay batter names")
        put("replay/assets/batter_names.json", compact({k: names[k] for k in sorted(used_names)}))
        # Only the fields needed by the static transport; no full manifest,
        # private leaderboard references or other seasons.
        view = {
            "schema": "tunneling-export-1",
            "status": "PASS",
            "coverage": "public100-rehearsal",
            "index_status": {
                "mode": "public100-rehearsal",
                "seasons": [{"season": 2026, "rows": 259110}],
            },
            "files": [
                {
                    k: r[k]
                    for k in (
                        "season",
                        "pitcher",
                        "name",
                        "rows",
                        "replay_eligible",
                        "gzip_sha256",
                        "gzip_bytes",
                    )
                }
                for r in selected.values()
            ],
        }
        put("replay/assets/manifest.json", compact(view))
        for name in ("index.html", "static_api.js"):
            put("replay/" + name, read(site, name))
        put(
            "server-only/filter-index/manifest.json",
            compact(
                {
                    "schema": im["schema"],
                    "status": "PASS",
                    "coverage": "public100-rehearsal",
                    "source_manifest_sha256": SOURCE_SHA,
                    "source_summary_sha256": SUMMARY_SHA,
                    "source_index_manifest_sha256": INDEX_SHA,
                    "feature_code_sha256": im["feature_code_sha256"],
                    "files": [indexes[k] for k in selected],
                }
            ),
        )
        put(
            "server-only/summary.json",
            compact(
                {
                    "schema": "tunneling-scoped-summary-1",
                    "scope": "public100-rehearsal",
                    "policy": summary["policy"],
                    "seasons": {"2026": {p: full[p] for p in counts}},
                    "league_medians": {"2026": refs},
                    "source_summary_sha256": SUMMARY_SHA,
                }
            ),
        )
        put(
            "DO_NOT_PUBLISH.txt",
            b"LOCAL QUARANTINE ONLY. Redistribution authorization is "
            b"not established. Do not upload this tree to GitHub, "
            b"Pages, Render, or any public host. server-only must "
            b"never be a static web root.\n",
        )
        record = {
            "schema": "tunneling-quarantine-1",
            "status": "PASS",
            "public_release_approved": False,
            "deployment_enabled": False,
            "scope": "local physically scoped top100 rehearsal",
            "source_manifest_sha256": SOURCE_SHA,
            "source_summary_sha256": SUMMARY_SHA,
            "source_index_manifest_sha256": INDEX_SHA,
            "cohort_sha256": sha(cohort_bytes),
            "pitchers": 100,
            "pitch_rows": 259110,
            "consecutive_pairs": total_pairs,
            "batter_names": len(used_names),
            "summary_rows": 100,
            "league_medians": refs,
            "files": entries,
        }
        for rel, e in entries.items():
            read(stage, rel, e["sha256"], e["bytes"])
        require(
            {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
            == entries.keys(),
            "Unexpected package files",
        )
        raw = compact(record)
        (stage / "quarantine_manifest.json").write_bytes(raw)
        stage.rename(out)
    return {k: v for k, v in record.items() if k != "files"} | {
        "file_count": len(entries) + 1,
        "package_manifest_sha256": sha(raw),
        "package_bytes": sum(e["bytes"] for e in entries.values()) + len(raw),
        "replay_shard_bytes": sum(r["gzip_bytes"] for r in selected.values()),
        "filter_index_shard_bytes": sum(indexes[k]["gzip_bytes"] for k in selected),
        "limitations": [
            "Package is not compatible with existing full-root "
            "runtime until separately integrated.",
            "No actual public deployment or redistribution approval.",
            "HTML and JavaScript captured by package hashes; no "
            "fresh browser test in this builder.",
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--index", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cohort", type=Path, default=Path("data/public_release_2026_top100.json"))
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    try:
        report = build(a.site, a.index, a.out, a.cohort)
    except Exception as exc:
        report = {"status": "FAIL", "public_release_approved": False, "error": str(exc)}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["status"] == "PASS" else 1)
