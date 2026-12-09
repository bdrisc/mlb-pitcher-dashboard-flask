"""Synthetic regression cases for the dashboard-only scoped canonical engine."""

from datetime import date

import pytest

from app.blueprints.tunneling import scoped_transport
from app.services.filters import PitchFilters
from app.services.tunneling_engine.phase7_features import pack_pairs
from app.services.tunneling_scope import _aggregate, matches, select_scope


def pitch(number, code="FF", **overrides):
    row = dict(
        game_pk=100,
        at_bat_number=1,
        pitch_number=number,
        game_year=2026,
        game_date="2026-05-02",
        pitcher=123,
        batter=456,
        player_name="Synthetic, Pitcher",
        stand="R",
        p_throws="R",
        pitch_type=code,
        description="ball",
        events="",
        home_team="BOS",
        away_team="NYY",
        inning_topbot="Top",
        balls=number - 1,
        strikes=0,
        plate_x=0.1 * number,
        plate_z=2.1 + 0.15 * number,
        vx0=2.0,
        vy0=-135.0 + number,
        vz0=-3.0,
        ax=-8.0,
        ay=25.0,
        az=-20.0,
        release_pos_x=1.0,
        release_pos_y=54.0,
        release_pos_z=6.0,
        release_speed=91,
        release_extension=6,
        release_spin_rate=2200,
        pfx_x=0.5,
        pfx_z=1.0,
        sz_top=3.5,
        sz_bot=1.5,
    )
    row.update(overrides)
    return row


def reference(rows):
    frame, _ = pack_pairs(rows)
    return _aggregate(frame, "Synthetic, Pitcher")


def test_filters_keep_actual_predecessor_not_adjacent_filtered_rows():
    rows = [pitch(1), pitch(2, "SL"), pitch(3), pitch(4, "SL")]
    full = reference(rows)
    assert full["pairs"] == 3
    row, scope = select_scope(rows, PitchFilters(pitch_types=("FF",)), full)
    assert row["pairs"] == 1
    assert scope["current"] == ["100:1:1", "100:1:3"]
    assert scope["previous"] == {"100:1:3": "100:1:2"}
    frame, _ = pack_pairs(rows)
    expected = _aggregate(frame.loc[frame["pn"].eq(3)], "")
    assert row["metrics"] == expected["metrics"]
    assert all("percentile" not in metric for metric in row["metrics"].values())


def test_automatic_and_missing_pitch_slots_never_create_pairs():
    rows = [pitch(1), pitch(2, description="automatic_ball"), pitch(3), pitch(5)]
    full = reference(rows)
    assert full["pairs"] == 0
    result, scope = select_scope(rows, PitchFilters(pitch_types=("FF",)), None)
    assert result["pairs"] == 0 and not scope["previous"]
    assert result["metrics"]["angle_150"] == {"value": None, "n": 0}
    assert result["coverage_150"] is None


def test_all_dashboard_filter_fields_and_inclusive_dates():
    row = pitch(2, "SL", balls=1, strikes=2)
    filters = PitchFilters(
        team="BOS",
        home_away="home",
        pitch_types=("SL",),
        batter_sides=("R",),
        count_group="two_strikes",
        date_from=date(2026, 5, 2),
        date_to=date(2026, 5, 2),
    )
    assert matches(row, filters)
    for change in (
        {"team": "NYY"},
        {"home_away": "away"},
        {"pitch_types": ("FF",)},
        {"batter_sides": ("L",)},
        {"count_group": "even"},
        {"date_from": date(2026, 5, 3)},
        {"date_to": date(2026, 5, 1)},
    ):
        from dataclasses import replace

        assert not matches(row, replace(filters, **change))
    assert matches(row, PitchFilters(balls=1, strikes=2))
    assert not matches(row, PitchFilters(balls=0, strikes=2))
    assert matches(pitch(1, inning_topbot="Bottom"), PitchFilters(team="NYY", home_away="away"))


def test_full_season_reference_mismatch_fails_closed():
    rows = [pitch(1), pitch(2)]
    full = reference(rows)
    full["pairs"] += 1
    with pytest.raises(ValueError, match="pair count mismatch"):
        select_scope(rows, PitchFilters(balls=1), full)


def test_static_transport_injection_is_pinned_and_fails_closed():
    source = (
        "const StaticPitchAPI=(()=>{\n async function api(path,q={}){"
        "let rows=[]; rows=rows.flat().sort(keycmp);let lookup=await names();"
        "return rows;}\n})();"
    )
    patched = scoped_transport(source)
    assert "rows=await scopeRows(rows,path,q);" in patched
    assert "dashboard_context:!current.has(scopeKey(r))" in patched
    assert "scope.previous[k]" in patched
    with pytest.raises(ValueError):
        scoped_transport("changed adapter")
