from app.services.filters import PitchFilters
from app.services.published_xwoba import published_full_xwoba


def test_reference_requires_exact_full_season_and_sample(monkeypatch):
    ref = {
        "123-2026": {
            "pitch_rows": 100,
            "local_pa": 30,
            "eligible_pa": 28,
            "scored_pa": 27,
            "xwoba": 0.254,
        }
    }
    monkeypatch.setattr("app.services.published_xwoba.load_reference", lambda: ref)
    overview = {"pitch_count": 100, "regular_pitch_rows": 100, "plate_appearances": 30}
    metrics = {"xwoba_eligible_pa": 28, "xwoba_scored_pa": 27}
    season = PitchFilters(season=2026)
    assert published_full_xwoba(123, season, overview, metrics) == 0.254
    assert (
        published_full_xwoba(123, PitchFilters(season=2026, batter_sides=("R",)), overview, metrics)
        is None
    )
    assert (
        published_full_xwoba(123, PitchFilters(season=2026, pitch_types=("FF",)), overview, metrics)
        is None
    )
    assert published_full_xwoba(123, season, {**overview, "pitch_count": 99}, metrics) is None
    assert (
        published_full_xwoba(123, season, {**overview, "regular_pitch_rows": 99}, metrics) is None
    )
    assert published_full_xwoba(123, season, overview, {**metrics, "xwoba_scored_pa": 28}) is None
    assert published_full_xwoba(123, PitchFilters(season=2025), overview, metrics) is None
