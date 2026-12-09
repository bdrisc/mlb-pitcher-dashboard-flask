"""Independent geometry, genuine sequencing, second-pitch filters and coverage."""

import math

import pytest

from app.extensions import db
from app.models import Pitch
from app.services.pitch_tunneling import FRONT_Y, TUNNEL_Y, pair_metrics, pitch_geometry
from tests.test_pitcher_profile import _pitch
from tests.test_pitcher_profile import profile_client as profile_client_fixture

profile_client = profile_client_fixture
URL = "/api/v1/pitchers/100/profile"


def straight(**changes):
    return dict(
        season=2026,
        plate_x=0.0,
        plate_z=2.5,
        vx0=0.0,
        vy0=-100.0,
        vz0=0.0,
        ax=0.0,
        ay=0.0,
        az=0.0,
        release_pos_x=0.0,
        release_pos_y=55.0,
        release_pos_z=2.5,
        **changes,
    )


def test_known_distances_zero_and_actual_release_to_plate_flight_time():
    a = pitch_geometry(straight())
    b = pitch_geometry({**straight(), "plate_x": 0.25, "release_pos_x": 0.25})
    values = pair_metrics(a, b)
    assert values["tunnel_gap_inches"] == values["plate_gap_inches"] == 3
    assert values["release_gap_inches"] == 3
    assert values["flight_time_gap_ms"] == 0
    assert pair_metrics(a, a) == dict.fromkeys(values, 0)
    c = pitch_geometry({**straight(), "release_pos_y": 54})
    assert pair_metrics(a, c)["release_gap_inches"] == 12
    assert pair_metrics(a, c)["flight_time_gap_ms"] == pytest.approx(10)
    assert a["flight"] == pytest.approx((55 - FRONT_Y) / 100)
    assert TUNNEL_Y == pytest.approx(FRONT_Y + 23.8)


def synthetic(season):
    # Independently bisect the full position curve, including negative times
    # before the y=50-ft velocity reference. No production time solver is used.
    def point(t):
        return (-1.6 + 5 * t - 6 * t * t, 50 - 130 * t + 12.5 * t * t, 6 + 3 * t - 10 * t * t)

    def at_y(y):
        lo, hi = -0.1, 0.6
        for _ in range(75):
            t = (lo + hi) / 2
            if point(t)[1] > y:
                lo = t
            else:
                hi = t
        return t, point(t)

    anchor = at_y(17 / 24 if season >= 2026 else FRONT_Y)[1]
    release_time, release = at_y(55)
    front_time, front = at_y(FRONT_Y)
    _, tunnel = at_y(TUNNEL_Y)
    row = dict(
        season=season,
        plate_x=anchor[0],
        plate_z=anchor[2],
        vx0=5,
        vy0=-130,
        vz0=3,
        ax=-12,
        ay=25,
        az=-20,
        release_pos_x=release[0],
        release_pos_y=release[1],
        release_pos_z=release[2],
    )
    return row, {
        "plate": (front[0], front[2]),
        "tunnel": (tunnel[0], tunnel[2]),
        "flight": front_time - release_time,
    }


@pytest.mark.parametrize("season", [2025, 2026])
def test_trajectory_matches_independent_solution_and_both_plate_planes(season):
    row, expected = synthetic(season)
    got = pitch_geometry(row)
    for key, value in expected.items():
        assert got[key] == pytest.approx(value, abs=1e-12)
    other = pitch_geometry(synthetic(2026 if season == 2025 else 2025)[0])
    assert pair_metrics(got, other)["tunnel_gap_inches"] == pytest.approx(0, abs=1e-11)
    assert pair_metrics(got, other)["plate_gap_inches"] == pytest.approx(0, abs=1e-11)


@pytest.mark.parametrize(
    "changes",
    [
        {"plate_x": None},
        {"plate_z": math.nan},
        {"vx0": math.inf},
        {"az": None},
        {"vy0": 100},
        {"ay": 1000},
        {"season": None},
    ],
)
def test_incomplete_or_impossible_geometry_is_unavailable(changes):
    assert pitch_geometry({**straight(), **changes}) is None
    assert pair_metrics(None, pitch_geometry(straight())) is None


def test_partial_release_tracking_does_not_discard_valid_path_metrics():
    a = pitch_geometry(straight())
    b = pitch_geometry({**straight(), "release_pos_x": None})
    values = pair_metrics(a, b)
    assert values["release_gap_inches"] is None
    assert values["tunnel_gap_inches"] == 0
    assert values["flight_time_gap_ms"] == 0
    c = pitch_geometry({**straight(), "release_pos_y": None})
    assert pair_metrics(a, c)["flight_time_gap_ms"] is None
    assert pair_metrics(a, c)["release_gap_inches"] is None


@pytest.fixture
def tunnel_client(app, profile_client):
    with app.app_context():
        db.session.query(Pitch).delete()
        for number, (code, x) in enumerate(
            zip(["FF", "SL", "FF", "SL", "SL"], [0, 0.25, 0.75, 1, 2], strict=True), 1
        ):
            geo = {k: v for k, v in straight().items() if k != "season"}
            geo.update(plate_x=x, release_pos_x=x)
            db.session.add(
                _pitch(
                    pitch_id=f"tunnel_{number}",
                    game_pk=1001,
                    batter_id=200,
                    at_bat_number=1,
                    pitch_number=number,
                    pitch_type=code,
                    pitch_name=code,
                    description="called_strike",
                    batter_side="R",
                    inning_half="Top",
                    balls=0,
                    strikes=1 if number == 2 else 0,
                    **geo,
                )
            )
        db.session.commit()
    return profile_client


def test_ordered_sequences_same_type_pairs_and_weighted_overall(tunnel_client):
    data = tunnel_client.get(URL).json["pitch_tunneling"]
    assert data["method"] == "geometric_fixed_plane_v1"
    assert data["overall"]["observed_pair_count"] == data["overall"]["pair_count"] == 4
    assert data["overall"]["tunnel_gap_inches"] == 6
    pairs = {(p["pitch_a"], p["pitch_b"]): p for p in data["pairs"]}
    assert pairs[("FF", "SL")]["pair_count"] == 2
    assert pairs[("FF", "SL")]["tunnel_gap_inches"] == 3
    assert pairs[("SL", "FF")]["tunnel_gap_inches"] == 6
    assert pairs[("SL", "SL")]["tunnel_gap_inches"] == 12
    types = {p["pitch_type"]: p for p in data["by_pitch_type"]}
    assert types["SL"]["pair_count"] == 3
    assert types["SL"]["tunnel_gap_inches"] == 6
    assert (
        data["overall"]["tunnel_gap_inches"]
        != sum(p["tunnel_gap_inches"] for p in pairs.values()) / 3
    )


def test_pitch_type_and_count_filters_keep_the_real_previous_pitch(tunnel_client):
    data = tunnel_client.get(URL + "?pitch_type=SL").json["pitch_tunneling"]
    assert data["overall"]["pair_count"] == 3
    assert any(p["pitch_a"] == "FF" and p["pitch_b"] == "SL" for p in data["pairs"])
    assert all(p["pitch_b"] == "SL" for p in data["pairs"])
    data = tunnel_client.get(URL + "?pitch_type=SL&strikes=1").json["pitch_tunneling"]
    assert data["overall"]["pair_count"] == 1
    assert data["pairs"][0]["pitch_a"] == "FF"
    assert data["pairs"][0]["tunnel_gap_inches"] == 3
    assert (
        tunnel_client.get(URL + "?pitch_type=FF").json["pitch_tunneling"]["pairs"][0]["pitch_a"]
        == "SL"
    )


def test_missing_rows_or_tracking_never_bridge_sequence_gaps(app, tunnel_client):
    with app.app_context():
        db.session.delete(db.session.get(Pitch, "tunnel_2"))
        db.session.get(Pitch, "tunnel_4").ax = None
        db.session.commit()
    d = tunnel_client.get(URL).json["pitch_tunneling"]
    assert d["overall"]["observed_pair_count"] == 2
    assert d["overall"]["pair_count"] == 0
    assert d["overall"]["missing_geometry_pairs"] == 2
    assert d["overall"]["tunnel_gap_inches"] is None


@pytest.mark.parametrize(
    "change", [{"batter_id": 201}, {"pitcher_id": 200}, {"at_bat_number": 2}, {"game_pk": 1002}]
)
def test_never_pair_across_batter_pitcher_pa_or_game(app, tunnel_client, change):
    with app.app_context():
        row = db.session.get(Pitch, "tunnel_2")
        for k, v in change.items():
            setattr(row, k, v)
        db.session.commit()
    d = tunnel_client.get(URL).json["pitch_tunneling"]
    assert d["overall"]["pair_count"] == 2


@pytest.mark.parametrize("change", [{"description": "automatic_strike"}, {"pitch_type": "UN"}])
def test_automatic_and_unknown_pitches_do_not_create_pairs(app, tunnel_client, change):
    with app.app_context():
        row = db.session.get(Pitch, "tunnel_2")
        for k, v in change.items():
            setattr(row, k, v)
        db.session.commit()
    d = tunnel_client.get(URL).json["pitch_tunneling"]
    assert d["overall"]["observed_pair_count"] == 2


def test_independent_metric_coverage_and_read_only_api(app, tunnel_client):
    before = tunnel_client.get(URL).json
    with app.app_context():
        db.session.get(Pitch, "tunnel_2").release_pos_x = None
        db.session.get(Pitch, "tunnel_5").release_pos_y = None
        db.session.commit()
        rows = db.session.query(Pitch).count()
    after = tunnel_client.get(URL).json
    o = after["pitch_tunneling"]["overall"]
    assert o["pair_count"] == 4
    assert o["metric_pair_counts"]["release_gap_inches"] == 1
    assert o["metric_pair_counts"]["flight_time_gap_ms"] == 3
    assert o["metric_pair_counts"]["tunnel_gap_inches"] == 4
    # Missing release-side tracking affects the release mean and paired SD,
    # but no unrelated profile or tunneling values.
    side_metrics = {
        "avg_release_side",
        "release_side_pitch_count",
        "release_point_sd_inches",
        "release_height_sd_inches",
        "release_side_sd_inches",
        "release_point_sd_pitch_count",
    }
    assert {key: value for key, value in before["overall"].items() if key not in side_metrics} == {
        key: value for key, value in after["overall"].items() if key not in side_metrics
    }
    assert after["overall"]["release_side_pitch_count"] == (
        before["overall"]["release_side_pitch_count"] - 1
    )
    assert before["overall"]["avg_release_side"] != after["overall"]["avg_release_side"]
    assert after["overall"]["release_point_sd_pitch_count"] == (
        before["overall"]["release_point_sd_pitch_count"] - 1
    )
    with app.app_context():
        assert db.session.query(Pitch).count() == rows


def test_existing_global_filters_and_empty_sample(tunnel_client):
    for query in ("team=BOS", "home_away=home", "batter_side=R", "date_to=2026-04-01"):
        assert (
            tunnel_client.get(URL + "?" + query).json["pitch_tunneling"]["overall"]["pair_count"]
            == 4
        )
    html = tunnel_client.get("/savant-card").get_data(as_text=True)
    # The legacy API remains supported, but its old table is replaced by the
    # independently validated interactive tunneling section.
    assert 'id="tunneling-body"' not in html
    assert 'id="separation-heading"' not in html
    assert "Release Gap (in)" not in html
    assert "Late Separation (in)" not in html
    assert html.count('id="tunneling-heading"') == 1
    assert 'id="tunneling-summaries"' in html
    assert 'id="tunneling-status"' in html
    assert 'id="tunneling-launch"' in html
    assert 'id="tunneling-viewer"' in html
    assert 'allow="fullscreen" allowfullscreen hidden' in html
    assert 'data-tunneling-url="/api/v1/pitchers/0/tunneling"' in html
    assert "/static/pitch-tunneling.js" in html
    assert html.index('id="tunneling-heading"') < html.index('id="charts-heading"')


def test_only_first_pitches_can_match_filters_without_tunneling_pairs(app, tunnel_client):
    with app.app_context():
        db.session.get(Pitch, "tunnel_1").balls = 3
        db.session.commit()
    payload = tunnel_client.get(URL + "?balls=3").json
    assert payload["sample"]["pitches"] == 1
    data = payload["pitch_tunneling"]
    assert data["pairs"] == [] and data["by_pitch_type"] == []
    assert data["overall"]["observed_pair_count"] == 0
    assert data["overall"]["tunnel_gap_inches"] is None


def test_two_paths_can_cross_at_tunnel_but_separate_at_plate():
    # Straight paths intersect at the chosen tunnel plane. Different lateral
    # velocities then create plate separation; this is not a movement centroid.
    t_tunnel = (50 - TUNNEL_Y) / 100
    t_anchor = (50 - 17 / 24) / 100
    a = pitch_geometry(straight())
    b = pitch_geometry({**straight(), "vx0": 10, "plate_x": 10 * (t_anchor - t_tunnel)})
    gaps = pair_metrics(a, b)
    assert gaps["tunnel_gap_inches"] == pytest.approx(0, abs=1e-12)
    assert gaps["plate_gap_inches"] == pytest.approx(12 * 10 * 23.8 / 100)


def test_late_separation_keeps_convergence_sign():
    a = {"tunnel": (0, 0), "plate": (0, 0), "release": None, "flight": None}
    b = {**a, "tunnel": (2, 0), "plate": (1, 0)}
    assert pair_metrics(a, b)["late_separation_inches"] == -12
    assert pair_metrics(b, a)["late_separation_inches"] == -12
    assert pair_metrics(a, {**b, "plate": (3, 0)})["late_separation_inches"] == 12
    assert pair_metrics(a, a)["late_separation_inches"] == 0


def test_separation_pools_sequence_directions(tunnel_client):
    pair = tunnel_client.get(URL).json["pitch_separation"]["pairs"][0]
    assert {pair["pitch_a"], pair["pitch_b"]} == {"FF", "SL"}
    assert pair["release_gap_inches"] == pytest.approx(4)
    assert pair["release_pair_count"] == 3
    assert pair["late_separation_inches"] == pytest.approx(0)
    assert pair["late_separation_pair_count"] == 3
    assert pair["observed_sequence_pair_count"] == 3


def test_pooling_uses_metric_specific_counts_and_missing_pairs():
    from app.services.pitch_tunneling import add_tunneling_to_separation

    def sequence(a, b, release, release_count, late, late_count):
        return {
            "pitch_a": a,
            "pitch_b": b,
            "observed_pair_count": 3,
            "release_gap_inches": release,
            "late_separation_inches": late,
            "metric_pair_counts": {
                "release_gap_inches": release_count,
                "late_separation_inches": late_count,
            },
        }

    data = {"pairs": [{"pitch_a": "FF", "pitch_b": "SL"}, {"pitch_a": "FF", "pitch_b": "CH"}]}
    result = add_tunneling_to_separation(
        data,
        {
            "pairs": [
                sequence("FF", "SL", 4, 1, -1, 2),
                sequence("SL", "FF", 10, 2, 5, 2),
                sequence("FF", "FF", 100, 3, 100, 3),
            ]
        },
    )
    pair, missing = result["pairs"]
    assert pair["release_gap_inches"] == 8
    assert pair["late_separation_inches"] == 2
    assert pair["release_pair_count"] == 3
    assert pair["late_separation_pair_count"] == 4
    assert missing["release_gap_inches"] is None
    assert missing["late_separation_inches"] is None
    assert missing["release_pair_count"] == missing["late_separation_pair_count"] == 0


def test_transition_matrix_counts_and_same_type_repeats(tunnel_client):
    payload = tunnel_client.get(URL).json
    matrix = payload["pitch_transition_matrix"]
    assert matrix["method"] == "consecutive_same_pa_pitch_type_v1"
    assert matrix["filter_pitch"] == "second"
    assert matrix["total_transitions"] == 4
    assert matrix["includes_same_type_pairs"] is True
    assert [pitch["pitch_type"] for pitch in matrix["pitch_types"]] == ["SL", "FF"]
    rows = {row["pitch_type"]: row for row in matrix["rows"]}
    assert rows["FF"]["total"] == 2
    assert rows["SL"]["total"] == 2
    ff = {cell["pitch_type"]: cell for cell in rows["FF"]["cells"]}
    sl = {cell["pitch_type"]: cell for cell in rows["SL"]["cells"]}
    assert ff["SL"] == {"pitch_type": "SL", "count": 2, "pct": 100.0}
    assert ff["FF"] == {"pitch_type": "FF", "count": 0, "pct": 0.0}
    assert sl["FF"] == {"pitch_type": "FF", "count": 1, "pct": 50.0}
    assert sl["SL"] == {"pitch_type": "SL", "count": 1, "pct": 50.0}
    assert sum(row["total"] for row in matrix["rows"]) == matrix["total_transitions"]


def test_transition_matrix_filters_second_pitch_not_predecessor(tunnel_client):
    matrix = tunnel_client.get(URL + "?pitch_type=SL").json["pitch_transition_matrix"]
    assert matrix["total_transitions"] == 3
    rows = {row["pitch_type"]: row for row in matrix["rows"]}
    assert rows["FF"]["total"] == 2
    assert rows["SL"]["total"] == 1
    assert rows["FF"]["cells"][0]["count"] == 2
    assert rows["FF"]["cells"][0]["pct"] == 100.0
    filtered = tunnel_client.get(URL + "?pitch_type=SL&strikes=1").json["pitch_transition_matrix"]
    assert filtered["total_transitions"] == 1
    assert len(filtered["rows"]) == 1
    assert filtered["rows"][0]["pitch_type"] == "FF"
    filtered_cells = {cell["pitch_type"]: cell for cell in filtered["rows"][0]["cells"]}
    assert filtered_cells["SL"]["pct"] == 100.0


def test_transition_matrix_respects_true_adjacency_and_no_geometry_requirement(app, tunnel_client):
    with app.app_context():
        db.session.delete(db.session.get(Pitch, "tunnel_2"))
        db.session.get(Pitch, "tunnel_4").ax = None
        db.session.commit()
    profile = tunnel_client.get(URL).json
    matrix = profile["pitch_transition_matrix"]
    assert matrix["total_transitions"] == 2
    assert profile["pitch_tunneling"]["overall"]["pair_count"] == 0
    rows = {row["pitch_type"]: row for row in matrix["rows"]}
    assert rows["FF"]["total"] == rows["SL"]["total"] == 1


def test_transition_matrix_empty_and_dashboard_section(app, tunnel_client):
    with app.app_context():
        db.session.get(Pitch, "tunnel_1").balls = 3
        db.session.commit()
    matrix = tunnel_client.get(URL + "?balls=3").json["pitch_transition_matrix"]
    assert matrix["total_transitions"] == 0
    assert matrix["rows"] == []
    assert matrix["pitch_types"] == []
    html = tunnel_client.get("/savant-card").get_data(as_text=True)
    assert 'id="transition-heading"' in html
    assert 'id="transition-head"' in html
    assert 'id="transition-body"' in html
    assert "transition-description" not in html
    assert "transition-coverage" not in html
    assert "transition-footnote" not in html
    assert html.index('id="tunneling-heading"') < html.index('id="transition-heading"')
    assert html.index('id="transition-heading"') < html.index('id="charts-heading"')
