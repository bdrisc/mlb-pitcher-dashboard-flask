"""Immutable filtered metric evidence from validated regular seasons."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zlib
from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

SOURCE = "MLB Stats API pitcher gameLog"
FIP_CONSTANT = {2025: 3.135, 2026: 3.100}
FIELDS = (
    "outs",
    "strikeouts",
    "walks",
    "intentional_walks",
    "hit_batters",
    "home_runs",
    "batters_faced",
)
CONSTANT = {2025: Decimal("3.135"), 2026: Decimal("3.100")}
GRADES = ("stuff_plus", "location_plus", "pitching_plus")
RUN = ("fip", "xfip", "siera", "xera")
MISSING = "No verified value for this exact filtered sample."
ATTRIBUTION = (
    "Calculated from Retrosheet play-by-play and FanGraphs season cFIP; "
    "not a published FanGraphs split. "
    "Switch hitters assigned the opposite batting side when source reports B. "
    "The information used here was obtained free of charge from and is copyrighted by Retrosheet. "
    "Interested parties may contact Retrosheet at 20 Sunset Rd., Newark, DE 19711. "
    "Player IDs: Chadwick Register (ODC-BY)."
)


def calculate_game(rows, filters):
    if (
        filters.pitch_types
        or filters.batter_sides
        or filters.balls is not None
        or filters.strikes is not None
        or filters.count_group
        or filters.season is None
    ):
        return None
    if not (filters.date_from or filters.date_to or filters.team or filters.home_away):
        return None
    lo = filters.date_from.isoformat() if filters.date_from else ""
    hi = filters.date_to.isoformat() if filters.date_to else "9999-12-31"
    selected = [
        r
        for r in rows
        if lo <= r["date"] <= hi
        and (not filters.team or r["team_code"] == filters.team.upper())
        and (not filters.home_away or r["is_home"] == (filters.home_away == "home"))
    ]
    if not selected:
        return None
    totals = {
        f: sum(r[f] for r in selected)
        for f in (
            "outs",
            "earned_runs",
            "strikeouts",
            "walks",
            "intentional_walks",
            "hit_batters",
            "home_runs",
            "batters_faced",
            "pitches_thrown",
        )
    }
    outs = totals["outs"]
    return {
        **totals,
        "era": float(
            (Decimal(27) * totals["earned_runs"] / outs).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )
        if outs
        else None,
        "fip": float(
            (
                Decimal(3)
                * (
                    13 * totals["home_runs"]
                    + 3 * (totals["walks"] + totals["hit_batters"])
                    - 2 * totals["strikeouts"]
                )
                / outs
                + Decimal(str(FIP_CONSTANT[filters.season]))
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )
        if outs
        else None,
        "fip_constant": FIP_CONSTANT[filters.season],
        "fip_source": "Calculated from official MLB game logs and FanGraphs Guts! cFIP",
        "source": SOURCE,
        "scope": "official_complete_appearances",
        "games": len(selected),
        "official_only_games": sum(not r["statcast_pair_present"] for r in selected),
        "official_only_pitches": sum(
            r["pitches_thrown"] for r in selected if not r["statcast_pair_present"]
        ),
        "qualified": outs >= 150,
    }


def estimate(rows, features, model):
    if not rows or sum(r["outs"] for r in rows) < 90 or sum(r["batters_faced"] for r in rows) < 100:
        return None
    local = []
    for r in rows:
        p = features.get((r["season"], r["pitcher_id"], r["game_pk"]))
        if p is None:
            if any(r[k] for k in ("outs", "pitches_thrown", "batters_faced")):
                return None
        else:
            local.append((r, p))
    if not local:
        return None
    outs = sum(r["outs"] for r in rows)
    bf = sum(r["batters_faced"] for r in rows)
    k = sum(r["strikeouts"] for r in rows) / bf
    b = sum(r["walks"] for r in rows) / bf
    c = {
        key: sum(p[key] for _, p in local)
        for key in ("eligible", "scored", "xsum", "gb", "fb", "pu", "other_hr")
    }
    starter = sum(r["outs"] for r, p in local if p["starter_proxy"]) / outs
    g = (c["gb"] - c["fb"] - c["pu"] - c["other_hr"]) / bf
    siera = None
    if all(lo <= x <= hi for x, (lo, hi) in zip((k, b, g, starter), model["siera_domain"])):
        siera = (
            5.534
            - 15.518 * k
            + 9.146 * k * k
            + 8.648 * b
            + 27.252 * b * b
            - 2.298 * g
            - 4.920 * g * abs(g)
            - 4.036 * k * b
            + 5.155 * k * g
            + 4.546 * b * g
            + 0.367 * starter
            + model["siera_offset"]
        )
    coverage = c["scored"] / c["eligible"] if c["eligible"] else 0
    x = c["xsum"] / c["scored"] if c["scored"] else None
    xera = None
    if (
        x is not None
        and coverage >= 0.98
        and model["xera_domain"][0] <= x <= model["xera_domain"][1]
    ):
        a, b2, c2 = model["xera_coefficients"]
        xera = a * x * x + b2 * x + c2
    return {
        "scope": "estimated_complete_appearances",
        "siera": round(siera, 2) if siera is not None else None,
        "xera": round(xera, 2) if xera is not None else None,
        "siera_method": (
            "2011 SIERA formula with local Statcast classifications "
            "and fitted season adjustment; starter innings proxy"
        ),
        "xera_method": (
            "Season-calibrated quadratic conversion of selected Statcast xwOBA; "
            "not official Savant xERA"
        ),
        "games": len(rows),
        "outs": outs,
        "batters_faced": bf,
        "xwoba_coverage": coverage,
        "xwoba": x,
        "model_id": "FIL-03C-v1",
    }


def fip(t, year):
    if not t["outs"]:
        return None
    return float(
        Decimal(
            3 * (13 * t["home_runs"] + 3 * (t["walks"] + t["hit_batters"]) - 2 * t["strikeouts"])
        )
        / t["outs"]
        + CONSTANT[year]
    )


def rounded(v):
    return (
        float(Decimal(str(v)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
        if v is not None
        else None
    )


def calculate_hand(days, logs, filters, side, verified):
    if side not in ("L", "R") or not verified or filters.season not in CONSTANT:
        return None
    if (
        filters.pitch_types
        or filters.count_group
        or filters.balls is not None
        or filters.strikes is not None
    ):
        return None
    lo = filters.date_from.isoformat() if filters.date_from else ""
    hi = filters.date_to.isoformat() if filters.date_to else "9999-12-31"
    by = defaultdict(list)
    for r in logs:
        by[r["date"]].append(r)
    selected = []
    for r in days:
        date = r["date"]
        if not lo <= date <= hi:
            continue
        all_logs = by.get(date, [])
        matched = [
            g
            for g in all_logs
            if (not filters.team or g["team_code"] == filters.team.upper())
            and (not filters.home_away or g["is_home"] == (filters.home_away == "home"))
        ]
        if not matched:
            continue
        # Evidence is pitcher-day, never claim partial doubleheader resolution.
        if len(matched) != len(all_logs):
            return None
        selected.append(r[side])
    if not selected:
        return None
    t = {k: sum(r[k] for r in selected) for k in FIELDS}
    v = fip(t, filters.season)
    if v is None:
        return None
    return {
        "value": rounded(v),
        "outs": t["outs"],
        "batters_faced": t["batters_faced"],
        "days": len(selected),
        "side": side,
        "scope": "verified_handedness_complete_days",
        "source": ATTRIBUTION
        + f" {len(selected)} pitcher-days; {t['outs']} outs; {t['batters_faced']} BF."
        + (" Small sample." if t["outs"] < 90 else ""),
    }


def scope_profile(profile, pid, filters, hand_lookup):
    """Scope displayed provider metrics without changing original season payload or layout."""
    whole = bool(filters.date_from or filters.date_to or filters.team or filters.home_away)
    pitch = bool(filters.pitch_types)
    count = bool(filters.count_group or filters.balls is not None or filters.strikes is not None)
    hand = bool(filters.batter_sides)
    if not (whole or pitch or count or hand):
        return profile
    overall = profile["overall"]
    sources = {}
    ranks = overall.get("percentiles")

    def set_metric(key, value, source):
        overall[key] = value
        sources[key] = source if value is not None else MISSING
        if isinstance(ranks, dict):
            ranks.pop(key, None)

    # Published references only match pure single-side filters, never a narrower sample.
    side = filters.batter_sides[0] if len(filters.batter_sides) == 1 else None
    simple_hand = bool(side and not (whole or pitch or count))
    game = profile.get("filtered_run_prevention") or {}
    est = game.get("estimates") or {}
    for key in RUN:
        value = None
        src = MISSING
        if (
            simple_hand
            and overall.get("reference_batter_side") == side
            and overall.get(key) is not None
        ):
            value = overall[key]
            src = (
                f"Published {'Baseball Savant' if key == 'xera' else 'FanGraphs'} "
                f"{filters.season} vs {side}HH."
            )
        elif not (pitch or count or hand) and whole:
            if key == "fip" and game.get("scope") == "official_complete_appearances":
                value = game.get("fip")
                src = (
                    "Calculated from official MLB complete appearances; "
                    f"FanGraphs cFIP {game.get('fip_constant')}. "
                    f"{game.get('outs')} outs."
                )
            elif key in ("siera", "xera") and est.get("scope") == "estimated_complete_appearances":
                value = est.get(key)
                src = est.get(key + "_method", "Calculated estimate") + ". Not provider-published."
        elif key == "fip" and side and not (pitch or count):
            calc = hand_lookup(pid, filters, side)
            if calc:
                value = calc["value"]
                src = calc["source"]
        set_metric(key, value, src)
    # Season pitch-type references are valid only if the chosen pitches are otherwise full season.
    exact_pitch_only = pitch and not (whole or count or hand)
    for ar in profile.get("arsenal", []):
        if not exact_pitch_only:
            for k in GRADES:
                ar[k] = None
        # Shared family values are not independent single-pitch grades.
        ar.pop("fangraphs_family_grades", None)
    single = next(
        (
            a
            for a in profile.get("arsenal", [])
            if exact_pitch_only
            and len(filters.pitch_types) == 1
            and a["pitch_type"] == filters.pitch_types[0]
        ),
        None,
    )
    for k in GRADES:
        set_metric(
            k,
            single.get(k) if single else None,
            "Published FanGraphs full-season grade for this pitch type.",
        )
    overall["filter_metric_sources"] = sources
    # Keep raw reference metadata separate; display only scoped split values.
    for split in profile.get("platoon_splits", []):
        s = split["batter_side"]
        exact = not (whole or pitch or count)
        if not exact:
            for k in RUN:
                split[k] = None
            calc = hand_lookup(pid, filters, s) if not (pitch or count) else None
            if calc:
                split["fip"] = calc["value"]
                split["filtered_fip_source"] = calc["source"]
    return profile


EVIDENCE = Path(__file__).resolve().parents[1] / "public_filter_evidence.sqlite3"


@lru_cache(maxsize=1)
def verify_file(path, stamp, size):
    p = Path(path)
    if (
        hashlib.sha256(p.read_bytes()).hexdigest()
        != p.with_suffix(".sha256").read_text(encoding="ascii").strip()
    ):
        raise ValueError("Public aggregate checksum mismatch")
    return True


@lru_cache(maxsize=24)
def load_bundle(path, stamp, size, season, pid):
    verify_file(path, stamp, size)
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Invalid evidence version")
        row = conn.execute(
            "SELECT payload FROM pitcher_seasons WHERE season=? AND pitcher_id=?", (season, pid)
        ).fetchone()
    return json.loads(zlib.decompress(row[0])) if row else None


def whole_scope(filters):
    return bool(filters.date_from or filters.date_to or filters.team or filters.home_away)


def narrow_scope(filters):
    return bool(
        filters.pitch_types
        or filters.count_group
        or filters.balls is not None
        or filters.strikes is not None
    )


def selected_rows(rows, filters):
    lo = filters.date_from.isoformat() if filters.date_from else ""
    hi = filters.date_to.isoformat() if filters.date_to else "9999-12-31"
    return [
        r
        for r in rows
        if lo <= r["date"] <= hi
        and (not filters.team or r["team_code"] == filters.team.upper())
        and (not filters.home_away or r["is_home"] == (filters.home_away == "home"))
    ]


def coverage_matches(rows, observed):
    expected = {r["game_pk"]: r["pitch_rows"] for r in rows if r["statcast_pair_present"]}
    return bool(expected) and expected == observed


def tracking_counts(pid, filters):
    from sqlalchemy import func, select

    from app.extensions import db
    from app.models import Game, Pitch
    from app.services.database_queries import pitch_filter_conditions

    whole = replace(filters, batter_sides=())
    conditions = pitch_filter_conditions(whole, pitcher_id=pid)
    stmt = (
        select(Pitch.game_pk, func.count())
        .select_from(Pitch)
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*conditions)
        .group_by(Pitch.game_pk)
    )
    return {int(g): int(n) for g, n in db.session.execute(stmt)}


def apply_public_filters(profile, pid, filters):
    """Only use sealed complete appearances if the hosted tracking sample agrees game by game."""
    from flask import current_app

    profile["filtered_run_prevention"] = None
    bundle = None
    complete = False
    if filters.season in FIP_CONSTANT and whole_scope(filters) and not narrow_scope(filters):
        try:
            st = EVIDENCE.stat()
            bundle = load_bundle(str(EVIDENCE), st.st_mtime_ns, st.st_size, filters.season, pid)
            if bundle:
                selected = selected_rows(bundle["logs"], filters)
                complete = coverage_matches(selected, tracking_counts(pid, filters))
                if complete and not filters.batter_sides:
                    result = calculate_game(bundle["logs"], filters)
                    if result is not None:
                        features = {
                            (p["season"], p["pitcher_id"], p["game_pk"]): p
                            for p in bundle["features"]
                        }
                        result["estimates"] = estimate(selected, features, bundle["model"])
                        profile["filtered_run_prevention"] = result
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, zlib.error):
            current_app.logger.warning("Public filtered aggregate evidence unavailable")
            bundle = None
            complete = False

    def hand_lookup(pid_, filters_, side):
        if not complete or bundle is None:
            return None
        return calculate_hand(
            bundle["days"], bundle["logs"], filters_, side, side in bundle["verified_sides"]
        )

    return scope_profile(profile, pid, filters, hand_lookup)
