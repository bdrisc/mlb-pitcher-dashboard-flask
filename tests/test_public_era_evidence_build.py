import pytest

from scripts.build_public_era_evidence import merge_public, validate_era_records


def payload(year, era=3.6, outs=300, er=40):
    return {
        "schema_version": 1,
        "source": "MLB Stats API",
        "season": year,
        "sport_id": 1,
        "game_type": "R",
        "records": {"100": {"era": era, "outs": outs, "earned_runs": er}},
    }


def base():
    return {
        "schema_version": 1,
        "role": "pitcher",
        "edition": "public",
        "records": {
            "2026:100": {
                "era": 3.6,
                "era_qualified": True,
                "pitch_rows": 1000,
                "comparisons": {
                    "xera": {"current": 3.5, "previous": 4.2, "source": "savant"},
                },
            },
        },
    }


def test_scope_count_and_formula_validation():
    assert validate_era_records(payload(2026), 2026, 1)["100"]["era"] == 3.6
    for invalid in (
        payload(2025),
        payload(2026, era=5.0),
        {**payload(2026), "game_type": "S"},
        {**payload(2026), "source": "private"},
    ):
        with pytest.raises(ValueError):
            validate_era_records(invalid, 2026, 1)
    with pytest.raises(ValueError):
        validate_era_records(payload(2026), 2026, 2)


def test_preserve_public_history_and_add_era_pair():
    original = base()
    prior = validate_era_records(payload(2025, era=4.5, er=50), 2025, 1)
    current = validate_era_records(payload(2026), 2026, 1)
    out = merge_public(original, {2025: prior, 2026: current})
    row = out["records"]["2026:100"]
    assert out["edition"] == "public"
    assert row["pitch_rows"] == 1000
    assert row["comparisons"]["xera"] == original["records"]["2026:100"]["comparisons"]["xera"]
    assert row["comparisons"]["era"] == {
        "current": 3.6,
        "previous": 4.5,
        "source": "MLB Stats API",
    }
    assert out["records"]["2025:100"]["era"] == 4.5
    assert "era" not in original["records"]["2026:100"]["comparisons"]


def test_unqualified_prior_does_not_gain_pair():
    prior = validate_era_records(payload(2025, era=3.6, outs=30, er=4), 2025, 1)
    current = validate_era_records(payload(2026), 2026, 1)
    out = merge_public(base(), {2025: prior, 2026: current})
    assert "era" not in out["records"]["2026:100"]["comparisons"]
    assert out["records"]["2025:100"]["era_qualified"] is False


def test_private_or_conflicting_base_rejected():
    current = validate_era_records(payload(2026), 2026, 1)
    with pytest.raises(ValueError):
        merge_public({**base(), "edition": "private"}, {2026: current})
    conflicting = base()
    conflicting["records"]["2026:100"]["era"] = 5.0
    with pytest.raises(ValueError):
        merge_public(conflicting, {2026: current})


def test_sealed_public_era_runtime_and_private_isolation(app, monkeypatch):
    from app.services.overview_contract import card
    from app.services.overview_evidence import apply_history, record

    monkeypatch.delenv("T1_OVERVIEW_EVIDENCE_PATH", raising=False)
    monkeypatch.delenv("T1_OVERVIEW_EVIDENCE_SHA256", raising=False)
    with app.app_context():
        app.config["APP_ENV"] = "production"
        evidence = record("pitcher", 694297, 2026)
        assert evidence["era"] == 3.77
        assert record("pitcher", 694297, 2025)["era"] == 5.25
        current = card(
            "era", "ERA", 3.77, 2, "Official MLB Stats API season ERA", qualified=True
        )
        assert apply_history([current], evidence, "pitcher", 2026)[0]["previous"] == {
            "season": 2025,
            "value": 5.25,
            "change": -1.48,
        }
        app.config["APP_ENV"] = "development"
        app.config["HUB_PUBLIC_FRAME_ORIGIN"] = ""
        app.config["PUBLIC_HITTER_SNAPSHOT_DIR"] = ""
        assert record("pitcher", 694297, 2026) == {}
        app.config["HUB_PUBLIC_FRAME_ORIGIN"] = "https://example.com"
        assert record("pitcher", 694297, 2026)["era"] == 3.77
