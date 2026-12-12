"""Full-season performance percentiles against a shared MLB reference."""

import hashlib
import json
from bisect import bisect_left, bisect_right
from functools import lru_cache
from math import isfinite
from pathlib import Path
from statistics import fmean

from app.services.filters import COUNT_GROUPS

VERSION = 1
MIN_PEERS = 20
HIGH = frozenset(
    "strikeout_pct k_minus_bb_pct run_value_per_100 expected_run_value_per_100 "
    "whiff_pct zone_whiff_pct out_of_zone_whiff_pct swstr_pct putaway_pct "
    "strike_pct csw_pct zone_pct chase_pct gb_pct pu_pct".split()
)
LOW = frozenset(
    "walk_pct woba_against xwoba_against xba xslg fip xfip siera xera "
    "avg_exit_velocity hard_hit_pct barrel_pct xwoba_on_contact fb_pct ld_pct".split()
)
METRICS = HIGH | LOW
SPLIT_VERSION = 1
SPLIT_MIN_BF = 30
SPLIT_KEYS = (
    tuple(f"batter_side:{hand}:{side}" for hand in ("L", "R") for side in ("L", "R"))
    + tuple(f"count_group:{group}" for group in COUNT_GROUPS)
    + ("home_away:home", "home_away:away")
)
PUBLISHED = frozenset(("fip", "xfip", "siera", "xera"))


def split_threshold(team_games, numerator, denominator):
    """Scale the rounded full-season BF minimum by the observed PA share."""
    if not 0 < numerator <= denominator:
        raise ValueError("Invalid split share")
    return max(SPLIT_MIN_BF, (threshold(team_games) * numerator + denominator - 1) // denominator)


def scope_key(filters, hand=None):
    query = filters.to_dict()
    if filters.season not in (2025, 2026):
        return None
    query.pop("season", None)
    if not query:
        return "overall"
    if len(query) != 1:
        return None
    if len(filters.batter_sides) == 1 and hand in ("L", "R"):
        return f"batter_side:{hand}:{filters.batter_sides[0]}"
    if filters.count_group in COUNT_GROUPS:
        return f"count_group:{filters.count_group}"
    if filters.home_away in ("home", "away"):
        return f"home_away:{filters.home_away}"
    return None


def split_reference_path(season):
    return reference_path(season).with_name(f"league_performance_splits_{season}.json")


def split_values(row, metrics, scope):
    """Only compare metrics actually measured in the same split."""
    values = raw_values(row, metrics)
    if not scope.startswith("batter_side:"):
        for key in PUBLISHED:
            values.pop(key, None)
    else:
        values.pop("xera", None)
    # Small conditional denominators can persist even in a qualified split.
    denominators = {
        "whiff_pct": row["swings"],
        "zone_whiff_pct": row["zone_swings"],
        "out_of_zone_whiff_pct": row["out_of_zone_swings"],
        "putaway_pct": row["putaway_pitches"],
        "chase_pct": row["out_of_zone"],
        "zone_pct": row["location_tracked"],
        "avg_exit_velocity": row["batted_balls"],
        "hard_hit_pct": row["batted_balls"],
        "barrel_pct": row["barrel_bbe_count"],
        "xwoba_on_contact": row["xwoba_scored_contact_pa"],
        "xba": row["xba_scored_at_bats"],
        "xslg": row["xslg_scored_at_bats"],
        "xwoba_against": row["xwoba_scored_pa"],
        "woba_against": row["woba_denominator"],
    }
    for key in ("gb_pct", "fb_pct", "ld_pct", "pu_pct"):
        denominators[key] = sum(row[k + "_count"] or 0 for k in ("gb", "fb", "ld", "pu"))
    for key, count in denominators.items():
        if (count or 0) < MIN_PEERS:
            values.pop(key, None)
    return values


def threshold(team_games):
    return (105 * team_games + 99) // 100


def reference_path(season):
    return (
        Path(__file__).resolve().parents[2]
        / "data"
        / (f"league_performance_percentiles_{season}.json")
    )


def raw_values(row, metrics):
    """Use the dashboard's SQL inputs and existing metric availability gates."""

    def ratio(num, den, scale=100):
        return scale * float(num or 0) / float(den) if den else None

    def rate(num, den):
        return ratio(row[num], row[den])

    values = {
        "strikeout_pct": rate("strikeouts", "plate_appearances"),
        "walk_pct": rate("walks", "plate_appearances"),
        "k_minus_bb_pct": ratio(
            (row["strikeouts"] or 0) - (row["walks"] or 0), row["plate_appearances"]
        ),
        "woba_against": ratio(row["woba_numerator"], row["woba_denominator"], 1),
        "xwoba_against": (
            metrics["xwoba_against"]
            if metrics.get("xwoba_source") == "savant"
            else ratio(row["xwoba_sum"], row["xwoba_scored_pa"], 1)
        ),
        "xba": ratio(row["xba_expected_hits"], row["xba_scored_at_bats"], 1),
        "xslg": ratio(row["xslg_expected_bases"], row["xslg_scored_at_bats"], 1),
        "run_value_per_100": ratio(
            -float(row["run_value_against"] or 0), row["run_value_denominator"]
        ),
        "expected_run_value_per_100": ratio(row["xrv_paired_expected"], row["xrv_scored_pitches"]),
        "whiff_pct": rate("whiffs", "swings"),
        "zone_whiff_pct": rate("zone_whiffs", "zone_swings"),
        "out_of_zone_whiff_pct": rate("out_of_zone_whiffs", "out_of_zone_swings"),
        "swstr_pct": rate("swinging_strikes", "swstr_pitches"),
        "putaway_pct": rate("putaway_strikeouts", "putaway_pitches"),
        "strike_pct": rate("strikes", "physical_pitch_count"),
        "csw_pct": rate("csw", "physical_pitch_count"),
        "zone_pct": rate("in_zone", "location_tracked"),
        "chase_pct": rate("chases", "out_of_zone"),
        "hard_hit_pct": rate("hard_hits", "batted_balls"),
        "barrel_pct": rate("barrel_count", "barrel_bbe_count"),
        "avg_exit_velocity": row["avg_exit_velocity"],
        "xwoba_on_contact": row["xwoba_on_contact"],
    }
    counts = {k: row[k + "_count"] or 0 for k in ("gb", "fb", "ld", "pu")}
    for k, count in counts.items():
        values[k + "_pct"] = ratio(count, sum(counts.values()))
    for key in ("fip", "xfip", "siera", "xera"):
        values[key] = metrics.get(key)
    if metrics.get("expected_run_value_quality") != "descriptive":
        values["expected_run_value_per_100"] = None
    return {
        key: round(float(value), 9)
        for key, value in values.items()
        if metrics.get(key) is not None and value is not None and isfinite(float(value))
    }


def percentile(value, peers, higher):
    if len(peers) < MIN_PEERS:
        return None
    rank = 100 * (bisect_left(peers, value) + bisect_right(peers, value)) / (2 * len(peers))
    return round(rank if higher else 100 - rank, 1)


@lru_cache(maxsize=8)
def _load(path, mtime_ns):
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        payload["version"] != VERSION
        or payload["qualification"] != "1.05 BF/team game"
        or payload["games"] < 2400
        or payload["pitchers"] < 750
        or payload["physical_pitches"] < 650000
        or len(payload["qualified"]) < 200
        or set(payload["distributions"]) != METRICS
    ):
        raise ValueError("Incomplete or incompatible performance reference")
    for peers in payload["distributions"].values():
        if (
            not isinstance(peers, list)
            or len(peers) < MIN_PEERS
            or len(peers) > len(payload["qualified"])
            or peers != sorted(peers)
            or not all(isinstance(v, (int, float)) and isfinite(v) for v in peers)
        ):
            raise ValueError("Invalid performance distribution")
    for entry in payload["qualified"].values():
        if (
            not 161 <= entry["team_games"] <= 162
            or entry["bf"] < threshold(entry["team_games"])
            or entry["pitch_rows"] <= 0
        ):
            raise ValueError("Invalid qualification record")
    return payload


@lru_cache(maxsize=8)
def _load_splits(path, mtime_ns):
    payload = json.loads(path.read_text(encoding="utf-8"))
    if (
        payload["version"] != SPLIT_VERSION
        or payload["qualification"] != "scaled 1.05 BF/team game; minimum 30 completed PA"
        or set(payload["scopes"]) != set(SPLIT_KEYS)
        or payload["games"] < 2400
        or payload["pitchers"] < 750
        or payload["physical_pitches"] < 650000
    ):
        raise ValueError("Invalid split reference")
    for scope, data in payload["scopes"].items():
        numerator, denominator = data["split_pa"], data["base_pa"]
        qualified = data["qualified"]
        distributions = data["distributions"]
        expected = METRICS - ({"xera"} if scope.startswith("batter_side:") else PUBLISHED)
        if set(distributions) != expected or len(qualified) < MIN_PEERS:
            raise ValueError("Incomplete split reference")
        for entry in qualified.values():
            if (
                not 161 <= entry["team_games"] <= 162
                or entry["bf"] < split_threshold(entry["team_games"], numerator, denominator)
                or entry["pitch_rows"] <= 0
            ):
                raise ValueError("Invalid split qualification")
        for peers in distributions.values():
            if (
                not isinstance(peers, list)
                or len(peers) > len(qualified)
                or peers != sorted(peers)
                or not all(isinstance(v, (int, float)) and isfinite(v) for v in peers)
            ):
                raise ValueError("Invalid split distribution")
    return payload


@lru_cache(maxsize=8)
def _reference_digest(path, mtime_ns):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _split_percentiles(pitcher_id, filters, row, metrics, scope):
    path = split_reference_path(filters.season)
    try:
        payload = _load_splits(path, path.stat().st_mtime_ns)
        full_path = reference_path(filters.season)
        if payload["season"] != filters.season or payload[
            "full_reference_sha256"
        ] != _reference_digest(full_path, full_path.stat().st_mtime_ns):
            return {}
        data = payload["scopes"][scope]
        entry = data["qualified"].get(str(pitcher_id))
        if (
            not entry
            or row["pitch_count"] != entry["pitch_rows"]
            or row["regular_pitch_rows"] != entry["pitch_rows"]
            or row["plate_appearances"] != entry["bf"]
        ):
            return {}
        cutoff = split_threshold(entry["team_games"], data["split_pa"], data["base_pa"])
        return {
            key: {
                "percentile": percentile(value, data["distributions"][key], key in HIGH),
                "peer_count": len(data["distributions"][key]),
                "bf": entry["bf"],
                "minimum_bf": cutoff,
                "scope": scope,
                "peer_mean": round(fmean(data["distributions"][key]), 6),
            }
            for key, value in split_values(row, metrics, scope).items()
            if len(data["distributions"][key]) >= MIN_PEERS
            and data["distributions"][key][0] != data["distributions"][key][-1]
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def build_percentiles(pitcher_id, filters, row, metrics, hand=None):
    scope = scope_key(filters, hand)
    if scope is None:
        return {}
    if scope != "overall":
        return _split_percentiles(pitcher_id, filters, row, metrics, scope)
    path = reference_path(filters.season)
    try:
        payload = _load(path, path.stat().st_mtime_ns)
        if payload["season"] != filters.season:
            return {}
        entry = payload["qualified"].get(str(pitcher_id))
        if not entry or row["pitch_count"] != entry["pitch_rows"]:
            return {}
        if row["regular_pitch_rows"] != entry["pitch_rows"]:
            return {}
        return {
            key: {
                "percentile": percentile(value, payload["distributions"][key], key in HIGH),
                "peer_count": len(payload["distributions"][key]),
                "bf": entry["bf"],
                "minimum_bf": threshold(entry["team_games"]),
            }
            for key, value in raw_values(row, metrics).items()
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {}
