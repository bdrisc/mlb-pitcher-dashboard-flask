"""Build public pitcher ERA evidence from validated official MLB season caches.

Offline release preparation only. Does not import Flask, open a database, or read
private overview evidence. Run in a clean public release worktree.
"""

import argparse
import hashlib
import json
import math
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

EXPECTED = {2025: 873, 2026: 868}
MIN_COMPARISON_OUTS = 150


def validate_era_records(payload, year, expected_count):
    if (
        payload.get("schema_version") != 1
        or payload.get("source") != "MLB Stats API"
        or payload.get("season") != year
        or payload.get("sport_id") != 1
        or payload.get("game_type") != "R"
        or not isinstance(payload.get("records"), dict)
        or len(payload["records"]) != expected_count
    ):
        raise ValueError(f"{year}: invalid source scope or incomplete official ERA cache")
    result = {}
    for pid, row in payload["records"].items():
        if not pid.isdigit() or int(pid) <= 0 or str(int(pid)) != pid:
            raise ValueError(f"{year}: invalid MLBAM identifier")
        if not isinstance(row, dict) or set(row) != {"era", "outs", "earned_runs"}:
            raise ValueError(f"{year}:{pid}: unexpected source fields")
        era, outs, er = row["era"], row["outs"], row["earned_runs"]
        if (
            type(outs) is not int
            or outs <= 0
            or type(er) is not int
            or er < 0
            or type(era) not in (int, float)
            or not math.isfinite(era)
            or era < 0
        ):
            raise ValueError(f"{year}:{pid}: invalid official ERA counts")
        calculated = (Decimal(27) * er / outs).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if abs(Decimal(str(era)) - calculated) > Decimal("0.01"):
            raise ValueError(f"{year}:{pid}: ERA does not reconcile with earned runs and outs")
        result[pid] = {"era": era, "era_qualified": outs >= MIN_COMPARISON_OUTS}
    return result


def merge_public(base, seasons):
    if (
        base.get("schema_version") != 1
        or base.get("role") != "pitcher"
        or base.get("edition") != "public"
        or not isinstance(base.get("records"), dict)
    ):
        raise ValueError("Expected sealed public pitcher overview evidence")
    merged = deepcopy(base)
    rows = merged["records"]
    for key, original in rows.items():
        year, pid = key.split(":")
        official = seasons.get(int(year), {}).get(pid)
        if official is None:
            raise ValueError(f"Previously approved public record missing from source: {key}")
        if original.get("era") is not None and original["era"] != official["era"]:
            raise ValueError(f"Existing public ERA differs from official source: {key}")
        old_pair = original.get("comparisons", {}).get("era")
        if old_pair:
            prior = seasons.get(int(year) - 1, {}).get(pid)
            if (
                prior is None
                or old_pair.get("source") != "MLB Stats API"
                or old_pair.get("current") != official["era"]
                or old_pair.get("previous") != prior["era"]
            ):
                raise ValueError(f"Existing public ERA comparison differs: {key}")
    for year, pitchers in seasons.items():
        for pid, official in pitchers.items():
            row = rows.setdefault(f"{year}:{pid}", {})
            row.update(official)
            if "comparisons" in row:
                row["comparisons"].pop("era", None)
            previous = seasons.get(year - 1, {}).get(pid)
            if year == 2026 and official["era_qualified"] and previous:
                if previous["era_qualified"]:
                    row.setdefault("comparisons", {})["era"] = {
                        "current": official["era"],
                        "previous": previous["era"],
                        "source": "MLB Stats API",
                    }
    # No non-ERA data may be introduced or changed by this generator.
    def without_era(row):
        out = deepcopy(row)
        out.pop("era", None)
        out.pop("era_qualified", None)
        if "comparisons" in out:
            out["comparisons"].pop("era", None)
            if not out["comparisons"]:
                del out["comparisons"]
        return out

    for key, row in rows.items():
        if without_era(row) != without_era(base["records"].get(key, {})):
            raise ValueError(f"Non-ERA evidence changed: {key}")
    return merged


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    target = root / "app/tier1_public_overview.json"
    checksum = target.with_suffix(".sha256")
    raw = target.read_bytes()
    if hashlib.sha256(raw).hexdigest() != checksum.read_text(encoding="ascii").strip():
        raise ValueError("Original public overview checksum does not match")
    base = json.loads(raw)
    seasons = {}
    for year, count in EXPECTED.items():
        source = args.cache_dir / f"official_era_{year}.json"
        seasons[year] = validate_era_records(
            json.loads(source.read_text(encoding="utf-8")), year, count
        )
    merged = merge_public(base, seasons)
    data = (json.dumps(merged, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n")
    encoded = data.encode("utf-8")
    target.write_bytes(encoded)
    checksum.write_bytes((hashlib.sha256(encoded).hexdigest() + "\n").encode("ascii"))
    pairs = sum(
        "era" in row.get("comparisons", {}) for row in merged["records"].values()
    )
    print(f"PUBLIC ERA: {len(seasons[2025])} / {len(seasons[2026])} pitcher seasons")
    print(f"ERA comparisons qualified in both seasons: {pairs}")
    print(f"Preserved existing public evidence records: {len(base['records'])}")
    print(f"Sealed public record count: {len(merged['records'])}")
    print(f"Pfaadt 2025/2026: {seasons[2025]['694297']}, {seasons[2026]['694297']}")
    print("PUBLIC ERA EVIDENCE BUILD: PASS")


if __name__ == "__main__":
    main()
