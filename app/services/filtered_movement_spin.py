"""Movement-inferred spin estimate (Nathan 2020 prescription A).
Season-level validation only; nominal atmosphere; not measured Active Spin.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FIELDS = [
    "vx0",
    "vy0",
    "vz0",
    "ax",
    "ay",
    "az",
    "release_pos_y",
    "release_extension",
    "spin_rate",
    "velocity",
]
K = 0.00515295
G = 32.174
RPM_FACTOR = 78.92
A, B = 0.336, 6.041
CODES = {"FF", "SI", "FC", "CH", "FS", "CU", "SL", "ST", "SV"}
MIN_PITCHES = 1  # Display descriptive small samples; season benchmark validation used 50+ pitches.
MIN_COVERAGE = 0.95
METHOD = "nathan2020_a_nominal_density"


def travel_time(vy, ay, dy):
    # Stable root through y=50 ft. Negative times before y=50.
    with np.errstate(invalid="ignore", divide="ignore"):
        disc = vy**2 + 2 * ay * dy
        return np.where((disc >= 0) & (vy < 0), 2 * dy / (vy - np.sqrt(disc)), np.nan)


def estimate(d):
    vx, vy, vz, ax, ay, az, y, ext, rpm, velo = (
        d[FIELDS].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float).T
    )
    y = np.where(np.isfinite(y), y, 60.5 - ext)
    tr = travel_time(vy, ay, y - 50)
    tp = travel_time(vy, ay, 17 / 12 - 50)
    tm = (tr + tp) / 2
    v = np.stack((vx + ax * tm, vy + ay * tm, vz + az * tm), axis=1)
    speed = np.linalg.norm(v, axis=1)
    aero = np.stack((ax, ay, az + G), axis=1)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        unit = v / speed[:, None]
        along = np.sum(aero * unit, axis=1)
        lift = np.linalg.norm(aero - along[:, None] * unit, axis=1)
        cl = lift / (K * speed**2)
        s = rpm / (RPM_FACTOR * speed)
        f = cl / (-A * np.expm1(-B * s))
    ok = (
        np.isfinite(velo)
        & (velo >= 40)
        & (velo <= 110)
        & (rpm >= 100)
        & (rpm <= 4500)
        & (y >= 45)
        & (y <= 60)
        & (tp > tr)
        & (tp - tr >= 0.25)
        & (tp - tr <= 0.9)
        & (speed > 0)
        & (along <= 0)
        & (cl >= 0)
        & np.isfinite(f)
        & (f >= 0)
    )
    return pd.Series(np.where(ok, 100 * f, np.nan), index=d.index)


def summarize(d):
    if d.empty:
        return {}
    desc = d.description.fillna("").str.lower()
    d = d.loc[
        ~desc.str.startswith("automatic_") & ~desc.isin(["pitchout", "no_pitch", "intent_ball"])
    ].copy()
    d["raw"] = estimate(d)
    result = {}
    for typ, g in d.groupby("pitch_type"):
        n = len(g)
        scored = int(g.raw.notna().sum())
        coverage = scored / n
        raw = float(g.raw.mean()) if scored else None
        status = "ok"
        if typ not in CODES:
            status = "unsupported_pitch_type"
        elif not g.game_type.eq("R").all():
            status = "nonregular_sample"
        elif n < MIN_PITCHES:
            status = "small_sample"
        elif coverage < MIN_COVERAGE:
            status = "insufficient_coverage"
        elif raw is None or not np.isfinite(raw):
            status = "invalid_estimate"
        # Keep validated raw arithmetic mean; do not claim values >100 are physical fractions.
        result[typ] = dict(
            value=raw if status == "ok" else None,
            pitches=n,
            scored=scored,
            coverage=coverage,
            over100=int(g.raw.gt(100).sum()),
            over125=int(g.raw.gt(125).sum()),
            status=status,
            method=METHOD,
            scope="selected_pitches",
            validation="season_aggregate_only",
        )
    return result


def filtered_movement_spin(conditions, season):
    if season not in (2025, 2026):
        return {}
    from sqlalchemy import select

    from app.extensions import db
    from app.models import Game, Pitch

    stmt = (
        select(
            Pitch.pitch_type,
            Pitch.description,
            Game.game_type,
            *[getattr(Pitch, k) for k in FIELDS],
        )
        .select_from(Pitch)
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*conditions)
    )
    cols = ["pitch_type", "description", "game_type", *FIELDS]
    return summarize(pd.DataFrame(db.session.execute(stmt).all(), columns=cols))
