from app.services.filters import PitchFilters
from app.services.performance_percentiles import (
    HIGH,
    LOW,
    METRICS,
    build_percentiles,
    percentile,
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
