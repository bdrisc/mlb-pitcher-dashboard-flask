from app.services.filters import PitchFilters
from app.services.performance_percentiles import (
    HIGH,
    LOW,
    METRICS,
    build_percentiles,
    percentile,
    scope_key,
    split_threshold,
    threshold,
)


def test_custom_qualification_and_metric_directions():
    assert threshold(162) == 171
    assert threshold(161) == 170
    assert len(METRICS) == 30
    assert not HIGH & LOW
    assert {"zone_pct", "gb_pct", "pu_pct"} <= HIGH
    assert {"fb_pct", "ld_pct", "walk_pct"} <= LOW
    assert not {"stuff_plus", "location_plus", "pitching_plus"} & METRICS


def test_midrank_and_inverse_direction():
    peers = list(range(100))
    assert percentile(99, peers, True) == 99.5
    assert percentile(99, peers, False) == 0.5
    assert percentile(50, [50] * 20, True) == 50
    assert percentile(1, [1] * 19, True) is None


def test_missing_reference_and_filtered_samples_do_not_rank(monkeypatch, tmp_path):
    from app.services import performance_percentiles as module

    monkeypatch.setattr(module, "reference_path", lambda season: tmp_path / "missing.json")
    assert build_percentiles(1, PitchFilters(season=2026), {}, {}) == {}
    assert build_percentiles(1, PitchFilters(season=2026, team="ARI"), {}, {}) == {}
    assert build_percentiles(1, PitchFilters(), {}, {}) == {}


def test_split_scope_uses_same_pitcher_hand_and_one_axis_only():
    for hand in ("L", "R"):
        for side in ("L", "R"):
            f = PitchFilters(season=2026, batter_sides=(side,))
            assert scope_key(f, hand) == f"batter_side:{hand}:{side}"
    assert scope_key(PitchFilters(season=2026, home_away="home")) == "home_away:home"
    assert scope_key(PitchFilters(season=2026, count_group="ahead")) == "count_group:ahead"
    assert scope_key(PitchFilters(season=2026, balls=0, strikes=2)) is None
    assert scope_key(PitchFilters(season=2026, batter_sides=("L", "R")), "L") is None
    assert scope_key(PitchFilters(season=2026, batter_sides=("R",)), None) is None
    assert scope_key(PitchFilters(season=2026, home_away="home", count_group="even")) is None


def test_split_threshold_uses_observed_share_and_floor():
    assert split_threshold(162, 50, 100) == 86
    assert split_threshold(162, 56, 100) == 96
    assert split_threshold(162, 44, 100) == 76
    assert split_threshold(162, 1, 100) == 30
    assert split_threshold(161, 50, 100) == 85
