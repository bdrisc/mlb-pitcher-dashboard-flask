"""Application-factory, API, filtering, and plot route tests."""

import re


def test_factory_serves_the_jinja_homepage(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b"MLB Pitcher Dashboard" in response.data
    assert b"3" in response.data


def test_homepage_links_to_the_savant_card(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b'href="/savant-card"' in response.data


def test_savant_card_serves_the_database_backed_dashboard_shell(client):
    response = client.get("/savant-card")

    assert response.status_code == 200
    assert b"<h1>MLB Pitcher Dashboard</h1>" in response.data
    assert (
        b"A filterable dashboard built from pitch-level Statcast data in PostgreSQL."
        not in response.data
    )
    assert b"Performance Metrics" in response.data
    assert b"K-BB%" in response.data
    assert b'data-metric="woba_against"' in response.data
    assert b"xwOBA" in response.data
    assert b'data-metric="xslg"' in response.data
    assert b'class="overview-groups"' in response.data
    assert b"Whiff and Finishing" in response.data
    assert b"Contact Quality Allowed" in response.data
    assert b"Plate-appearance results" not in response.data
    assert b"Movement is reported in inches." not in response.data
    assert b"Results against right- and left-handed batters." not in response.data
    assert b'class="eyebrow"' not in response.data
    assert b'data-pitchers-url="/api/v1/pitchers"' in response.data
    assert b'id="profile-filters"' in response.data
    assert b'id="pitcher-select"' in response.data
    assert b'id="pitcher-search"' in response.data
    assert b'list="pitcher-suggestions"' in response.data
    assert b'id="pitcher-suggestions"' in response.data
    assert b'placeholder="Search by name' in response.data
    assert b'aria-label="Choose pitcher"' in response.data
    assert b'id="team-filter"' in response.data
    assert b"<small>Plate Appearances</small>" not in response.data
    assert b"Published \xc2\xb7 Season Reference" not in response.data
    assert b"Hover, zoom, pan, isolate pitch types" not in response.data
    assert b'id="database-freshness"' in response.data
    assert b'id="arsenal-body"' in response.data
    assert b'id="platoon-splits"' in response.data
    assert b"Times Through the Order Splits" in response.data
    assert b'id="tto-performance-body"' in response.data
    assert b'title="Average pitch velocity in mph">Velo</th>' not in response.data
    assert b'id="tto-mix-head"' in response.data
    assert b'id="tto-mix-body"' in response.data
    assert b'id="tto-data-note"' not in response.data
    assert b'class="tto-mix-table"' in response.data
    assert b'id="tto-mix-rows"' not in response.data
    assert b'id="tto-mix-legend"' not in response.data
    assert b'data-tto-view="performance"' in response.data
    assert b'data-tto-view="mix"' in response.data
    assert response.data.index(b'id="platoon-splits"') < response.data.index(
        b'id="tto-performance-body"'
    )
    assert b"3rd vs. 1st" not in response.data
    assert b'class="overview-values overview-rate-values"' in response.data
    assert b'class="overview-values overview-outcome-values"' in response.data
    assert b'class="overview-values overview-rv-values"' in response.data
    assert b'class="metric-card' not in response.data
    assert (
        response.data.index(b'data-metric="strikeout_pct"')
        < response.data.index(b'data-metric="walk_pct"')
        < response.data.index(b'data-metric="k_minus_bb_pct"')
    )
    assert response.data.count(b'data-metric="run_value_per_100"') == 1
    assert response.data.count(b'data-metric="expected_run_value_per_100"') == 1
    assert b"Run Value vs. Expected" not in response.data
    assert b'id="xrv-quality-note"' not in response.data
    assert b"methodology and validation" not in response.data
    assert b'data-metric="run_value_minus_expected"' not in response.data
    assert b'data-metric="run_value_minus_expected_per_100"' not in response.data
    assert b'data-metric="paired_actual_run_value_per_100"' not in response.data
    assert b">Paired RV/100</th>" not in response.data
    assert b">\xce\x94RV/100</th>" not in response.data
    assert b">xRV/100</th>" in response.data
    assert response.data.count(b'data-metric="') == 33
    for metric in (b"gb_pct", b"fb_pct", b"ld_pct", b"pu_pct"):
        assert b'data-metric="' + metric + b'"' in response.data
    assert b"Batted-Ball Profile" in response.data
    assert b">Spin Axis</th>" in response.data
    assert b'class="spin-efficiency-heading"' in response.data
    assert (
        b'<span class="spin-efficiency-line">Spin</span> '
        b'<span class="spin-efficiency-line">Efficiency</span>'
    ) in response.data
    assert b'data-mobile-label="Spin Efficiency"' in response.data
    assert (
        response.data.index(b">Spin Axis</th>")
        < response.data.index(b'class="spin-efficiency-heading"')
        < response.data.index(b">Arm Angle</th>")
    )
    assert b'class="perceived-velocity-heading"' in response.data
    assert b'data-mobile-label="Perceived Velocity"' in response.data
    assert b'<span class="perceived-velocity-line">Perceived</span>' in response.data
    assert b'<span class="perceived-velocity-line">Velocity</span>' in response.data
    assert b">Arm Angle</th>" in response.data
    assert b">Release Height</th>" in response.data
    assert b">Release Side</th>" in response.data
    assert b">Extension</th>" in response.data
    assert b">Release SD</th>" in response.data
    assert (
        response.data.index(b">Extension</th>")
        < response.data.index(b">Release Height</th>")
        < response.data.index(b">Release Side</th>")
    )
    assert response.data.count(b'class="plotly-chart') == 4
    assert b"Location by Pitch Type and Batter Handedness" in response.data
    assert b'id="pitch-pair-heading"' in response.data
    assert b">Pitch Pair Effectiveness</h2>" in response.data
    assert b'id="pitch-pair-previous"' in response.data
    assert b'id="pitch-pair-body"' in response.data
    assert b'id="pitch-pair-actions"' in response.data
    assert b'id="pitch-pair-toggle"' in response.data
    assert b'aria-controls="pitch-pair-table" aria-expanded="false"' in response.data
    assert b"Show All Pairs" in response.data
    assert b'data-pair-sort="whiff_pct"' in response.data
    assert b'data-pair-sort="csw_pct"' in response.data
    assert b'data-pair-sort="xwoba_on_contact"' in response.data
    assert b">xwOBAcon</button>" in response.data
    assert b'data-pair-sort="run_value_per_100"' in response.data
    assert response.data.index(b'id="transition-heading"') < response.data.index(
        b'id="pitch-pair-heading"'
    )
    assert response.data.index(b'id="pitch-pair-heading"') < response.data.index(
        b'id="inning-changes-heading"'
    )
    assert b'id="location-heatmap-grid"' in response.data
    assert b"Pitch Location Performance" in response.data
    assert b'id="location-performance-grid"' in response.data
    assert b'class="location-performance-view-label"' in response.data
    assert b"Pitcher's View</div>" in response.data
    assert b"Top of Zone" not in response.data
    assert b"Bottom of Zone" not in response.data
    assert b"location-performance-axis-label" not in response.data
    assert b"Catcher's View" not in response.data
    assert b'id="location-performance-reference"' not in response.data
    assert b'class="location-performance-footnote"' not in response.data
    assert b"Blue = better than the loaded league average" not in response.data
    assert b'id="location-performance-metric"' in response.data
    assert b'id="location-performance-pitch"' in response.data
    assert b'id="location-performance-hand"' in response.data
    assert response.data.index(b'id="location-heatmap-grid"') < response.data.index(
        b'id="location-performance-grid"'
    )
    assert b'<option value="xwoba" selected>xwOBAcon</option>' in response.data
    assert b'<option value="hard_hit">Hard-Hit%</option>' in response.data
    assert b'<option value="avg_ev">Avg Exit Velocity</option>' in response.data
    assert b"location-heatmap-column-headings" not in response.data
    assert b"<h3>Pitch Location</h3>" not in response.data
    assert b'id="location-chart"' not in response.data
    assert b"Velocity and Movement Changes by Inning" in response.data
    assert b'id="inning-metric"' in response.data
    assert b'<option value="velocity">Velocity</option>' in response.data
    assert b'<option value="hb">Horizontal Break (HB)</option>' in response.data
    assert b'<option value="ivb">Induced Vertical Break (IVB)</option>' in response.data
    assert b'id="inning-display-mode"' in response.data
    assert b'id="inning-chart-grid"' in response.data
    assert b'id="inning-pitch-type"' not in response.data
    assert b'id="inning-velocity-chart"' not in response.data
    assert b"Inning 1 is the pitcher" not in response.data
    assert b"Avg Exit Velo" in response.data
    assert b"Pitch-type performance" not in response.data
    assert b"Metric definitions and sample notes" not in response.data
    assert b'data-charts-url-template="/api/v1/pitchers/0/charts"' in response.data
    assert b"plotly-4.0.0.min.js" in response.data


def test_arsenal_shape_views_show_all_metrics_without_crowding(client):
    response = client.get("/savant-card")
    page = response.get_data(as_text=True)

    assert '<option value="shape-overview" selected>Pitch Shape Overview</option>' in page
    assert '<option value="shape-release">Release &amp; Spin</option>' in page
    assert '<option value="shape-movement">Movement &amp; Angles</option>' in page
    assert '<option value="grades">FanGraphs Grades</option>' in page
    assert '<option value="results">Results</option>' in page
    assert page.index('<option value="grades">') < page.index('<option value="results">')

    # Scope the assertions to the arsenal table, not other dashboard tables.
    arsenal = re.search(
        r'<table\b[^>]*class="arsenal-table responsive-table"[^>]*>(.*?)</table>',
        page,
        flags=re.S,
    )
    assert arsenal is not None
    arsenal_html = arsenal.group(1)
    headings = re.findall(r"<th\b([^>]*)>(.*?)</th>", arsenal_html, flags=re.S)
    membership = {}
    for attributes, content in headings:
        view = re.search(r'data-view="([^"]+)"', attributes)
        if view is None or "shape-" not in view.group(1):
            continue
        label = " ".join(re.sub(r"<[^>]+>", " ", content).split())
        membership[label] = set(view.group(1).split())

    expected = {
        "shape-overview": {
            "Velo",
            "Spin",
            "Release Height",
            "Release Side",
            "Extension",
            "HB",
            "IVB",
        },
        "shape-release": {
            "Velo",
            "Perceived Velocity",
            "Max",
            "Spin",
            "Spin Axis",
            "Spin Efficiency",
            "Arm Angle",
            "Release Height",
            "Release Side",
            "Extension",
            "Release SD",
        },
        "shape-movement": {
            "HB",
            "IVB",
            "HB vs. AVG",
            "IVB vs. AVG",
            "VAA",
            "VAAAdj",
            "HAA",
            "HAAAA",
        },
    }
    shared_order = [re.sub(r"<[^>]+>", "", content).strip() for _, content in headings[:3]]
    assert shared_order == ["Pitch", "#", "Usage"]
    assert len(membership) == 19
    for view, expected_labels in expected.items():
        assert {label for label, views in membership.items() if view in views} == expected_labels
    assert [label for label, views in membership.items() if "shape-overview" in views] == [
        "Velo",
        "Spin",
        "HB",
        "IVB",
        "Extension",
        "Release Height",
        "Release Side",
    ]

    # All 19 shape columns exist exactly once; the selector reorders Extension
    # by view. Shared Pitch / # / Usage, Results, and Grades stay intact.
    assert 'data-view="shape"' not in arsenal_html
    assert len(re.findall(r'<th\b[^>]*data-view="results"', arsenal_html)) == 11
    assert len(re.findall(r'<th\b[^>]*data-view="grades"', arsenal_html)) == 3


def test_performance_metrics_use_uniform_cards_without_accent_strips(client):
    response = client.get("/static/styles.css")

    assert response.status_code == 200
    assert b".overview-rate-values" in response.data
    assert (
        b"grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr));" in response.data
    )
    assert b".location-pitch-panels {" in response.data
    assert b".plotly-chart.location-heatmap-plot {" in response.data
    assert b".arsenal-table.responsive-table th.spin-efficiency-heading" in response.data
    assert b".spin-efficiency-heading .spin-efficiency-line" in response.data
    assert b".perceived-velocity-heading .perceived-velocity-line" in response.data
    assert b"white-space: nowrap;" in response.data
    assert b".location-heatmap-panel {" in response.data
    assert b".pitch-pair-table {" in response.data
    assert b".pitch-pair-small-sample" in response.data
    assert b".pitch-pair-selector {" in response.data
    assert b".pitcher-picker {" in response.data
    assert b".pitch-pair-actions {" in response.data
    assert b".pitch-pair-toggle {" in response.data
    assert b".location-performance-cell {" in response.data
    assert b"aspect-ratio: 0.78;" in response.data
    assert b"width: min(100%, 380px);" in response.data
    assert b".location-performance-section > .section-heading {" in response.data
    assert b".location-performance-controls {" in response.data
    assert b"justify-content: center;" in response.data
    assert b".location-performance-view-label {" in response.data
    assert b"font-size: 0.96rem;" in response.data
    assert b"border-right: 1px solid rgba(31, 46, 59, 0.3);" in response.data
    assert b"border-bottom: 1px solid rgba(31, 46, 59, 0.3);" in response.data
    assert b".location-performance-cell:nth-child(3n) {" in response.data
    assert b".location-performance-cell:nth-last-child(-n + 3) {" in response.data
    assert b".location-performance-reference {" not in response.data
    assert b".location-performance-footnote {" not in response.data
    assert b"max-width: 100%;" in response.data
    assert b"overflow: hidden;" in response.data
    assert b"height: 210px;" in response.data
    assert b"min-height: 210px;" in response.data
    assert b".location-heatmap-column-headings" not in response.data
    assert b".plotly-chart.inning-chart {" in response.data
    assert b"height: 280px;" in response.data
    assert b"min-height: 280px;" in response.data
    assert b".inning-chart-grid > .chart-card:last-child:nth-child(odd)" in response.data
    assert b".overview-outcome-values" in response.data
    assert b".overview-rv-values" in response.data
    assert b".compact-metric strong" in response.data
    assert b".metric-card::before" not in response.data
    assert b"min-height: 108px;" not in response.data
    assert b"grid-template-rows: 2.25rem" not in response.data
    assert b"flex-direction: column;" in response.data


def test_savant_card_javascript_is_served_as_a_static_asset(client):
    response = client.get("/static/savant-card.js")

    assert response.status_code == 200
    assert response.mimetype in {"application/javascript", "text/javascript"}
    assert b"/profile" in response.data
    assert b"URLSearchParams" in response.data
    assert b"heading.dataset.view.split(/\\s+/).includes(view)" in response.data
    assert b'formatMetric("release_point_sd_inches"' in response.data
    assert b'formatMetric("release_extension"' in response.data
    assert (
        response.data.index(b'formatMetric("release_extension"')
        < response.data.index(b'formatMetric("avg_release_height"')
        < response.data.index(b'formatMetric("avg_release_side"')
    )
    assert b'moveArsenalColumnBefore("Extension", "Arm Angle")' in response.data
    assert b'moveArsenalColumnBefore("Extension", "Release Height")' in response.data
    assert b'formatMetric("avg_spin_axis"' in response.data
    assert b'formatMetric("avg_effective_velocity"' in response.data
    assert b"function renderTtoSplits(tto)" in response.data
    assert b"ttoDataNote" not in response.data
    assert b"selected pitches have a recorded lineup trip" not in response.data
    assert b'"xwoba_against", "run_value_per_100",\n      ]' in response.data.replace(
        b"\r\n", b"\n"
    )
    assert b"ttoMixHead: document.querySelector" in response.data
    assert b"ttoMixBody: document.querySelector" in response.data
    assert b'percentage.textContent = formatNumber(usage, 1) + "%";' in response.data
    assert b"count.textContent = formatCount(pitchCount)" in response.data
    assert b"elements.ttoMixRows" not in response.data
    assert b"function selectTtoView(view)" in response.data
    assert b"renderTtoSplits(profile.times_through_order_splits)" in response.data
    assert (
        b"renderPitchPairEffectiveness(profile.pitch_pair_effectiveness, pitcher.mlb_id)"
        in response.data
    )
    assert b"function renderPitchPairRows()" in response.data
    assert b"pitcherSearch: document.querySelector" in response.data
    assert b"pitcherSuggestions: document.querySelector" in response.data
    assert b'elements.pitcherSearch.addEventListener("change"' in response.data
    assert b"function matchingPitchers()" in response.data
    assert b"function populateTeams()" in response.data
    assert b"function populatePitchers(" in response.data
    assert b"pitcher.teams.includes(team)" in response.data
    assert b"pitcher.team_seasons?.[team]" in response.data
    assert b'elements.team.addEventListener("change"' in response.data
    assert b'elements.pitcherSearch.addEventListener("input"' in response.data
    assert b"const MAX_PITCH_PAIR_ROWS = 5;" in response.data
    assert b"pairExpanded: false" in response.data
    assert b"state.pairExpanded = false;" in response.data
    assert b"visiblePairs.forEach((pair) => {" in response.data
    assert b"state.pairExpanded ? sorted : sorted.slice(0, MAX_PITCH_PAIR_ROWS)" in response.data
    assert b"setVisible(elements.pairActions, pairs.length > MAX_PITCH_PAIR_ROWS)" in response.data
    assert b'elements.pairToggle.setAttribute("aria-expanded"' in response.data
    assert b"Show Top 5" in response.data
    assert b"Show All ${pairs.length} Pairs" in response.data
    assert b'elements.pairToggle.addEventListener("click"' in response.data
    assert b"state.pairExpanded = !state.pairExpanded;" in response.data
    assert b"pairs.filter((pair) => !selected || pair.pitch_a === selected)" in response.data
    assert b"Batted balls occurred, but none have a usable Statcast" in response.data
    assert b"No eligible classified batted balls were recorded" in response.data
    assert b"pair.xwoba_scored_batted_balls" in response.data
    assert b"pair.xwoba_batted_balls" in response.data
    assert b"overall.xwoba_scored_pa" in response.data
    assert b"pair.rv_scored_pitches" in response.data
    assert b'key === "xwoba_on_contact"' in response.data
    assert b"ArrowRight" in response.data
    assert response.data.index(b'formatMetric("avg_velocity"') < response.data.index(
        b'formatMetric("avg_effective_velocity"'
    )
    assert b'formatMetric("spin_efficiency_pct"' in response.data
    assert response.data.index(
        b"tableCell(row, formatCount(pitch.pitch_count))"
    ) < response.data.index(b'tableCell(row, formatMetric("usage_pct"')
    assert response.data.index(
        b'tableCell(row, formatMetric("horizontal_break"'
    ) < response.data.index(b'tableCell(row, formatMetric("avg_release_height"')
    assert b"Movement-inferred spin efficiency" in response.data
    assert b"not measured spin" in response.data
    assert b"Full-season pitch-type reference" in response.data
    assert b"estimateAvailable" in response.data

    charts_response = client.get("/static/savant-card-charts.js")
    assert charts_response.status_code == 200
    assert charts_response.mimetype in {"application/javascript", "text/javascript"}
    assert b"window.Plotly.react" in charts_response.data
    assert b"renderLocationHeatmaps" in charts_response.data
    assert b"renderLocationPerformance(charts.location_performance)" in charts_response.data
    assert b"locationPerformanceGrid.replaceChildren()" in charts_response.data
    assert b"for (const x of [2, 1, 0])" in charts_response.data
    assert b"const pitcherViewColumn = 2 - x;" in charts_response.data
    assert b"locationLabels[y][pitcherViewColumn]" in charts_response.data
    assert b"pitcher's view" in charts_response.data
    assert b"locationPerformanceReference" not in charts_response.data
    assert b"Each cell: " not in charts_response.data
    assert b"function locationColor(delta, range)" in charts_response.data
    assert b"locationAggregate(data.league_bins" not in charts_response.data
    assert b"autosize: false" in charts_response.data
    assert b"width: panelWidth" in charts_response.data
    assert b"new ResizeObserver(" in charts_response.data
    assert b"window.Plotly.relayout(plot, { width })" in charts_response.data
    assert b"height: 210" in charts_response.data
    assert b"caption.append(batterSide, sample)" in charts_response.data
    assert b"location_heatmaps" in charts_response.data
    assert b"locationTraces(" not in charts_response.data
    assert b"inning_progression" in charts_response.data
    assert b"renderInningCharts" in charts_response.data
    assert b"orderedPitches.map" in charts_response.data
    assert b"b.pitch_count - a.pitch_count" in charts_response.data
    assert b"height: 280" in charts_response.data
    assert b"t: 14, b: 38" in charts_response.data
    assert b"const maxInning = inningData.rows.reduce(" in charts_response.data
    assert b"range: [0.5, maxInning + 0.5]" in charts_response.data
    assert b"inningMetricSelect.addEventListener" in charts_response.data
    assert b"inningPitchSelect" not in charts_response.data


def test_health_reports_the_loaded_dataset(client):
    response = client.get("/api/v1/ready")

    assert response.status_code == 200
    assert response.json["status"] == "ok"
    assert response.json["database_status"] == "ok"
    assert response.json["database_pitch_count"] == 0
    assert response.json["environment"] == "test"
    assert response.json["version"] == "test"
    assert response.json["pitch_count"] == 3
    assert response.json["source_pitch_count"] == 3


def test_pitcher_directory_is_database_backed(client):
    response = client.get("/api/v1/pitchers")

    assert response.status_code == 200
    assert response.json == {
        "pitchers": [],
        "query": {},
        "data_freshness": {
            "latest_game_date": None,
            "last_ingested_at": None,
        },
    }


def test_pitch_summary_applies_combined_filters(client):
    response = client.get(
        "/api/v1/pitches",
        query_string={"pitcher": "sample", "pitch_type": "Four-Seam Fastball"},
    )

    assert response.status_code == 200
    assert response.json["matching_pitches"] == 2
    assert response.json["results"][0]["avg_velocity"] == 96.0
    assert response.json["results"][0]["horizontal_break"] == -10.2


def test_pitch_summary_uses_normalized_multivalue_filters(client):
    response = client.get(
        "/api/v1/pitches",
        query_string={
            "team": "bos",
            "pitch_type": "FF, slider",
            "batter_side": "left",
            "season": "2026",
            "balls": "0",
            "strikes": "2",
            "home_away": "H",
        },
    )

    assert response.status_code == 200
    assert response.json["matching_pitches"] == 1
    assert response.json["query"] == {
        "team": "BOS",
        "pitch_type": ["FF", "SL"],
        "batter_side": ["L"],
        "season": 2026,
        "balls": 0,
        "strikes": 2,
        "home_away": "home",
    }


def test_pitch_summary_rejects_unknown_filters(client):
    response = client.get("/api/v1/pitches?pitc_type=FF")

    assert response.status_code == 400
    assert response.json == {
        "error": "validation_error",
        "message": "Invalid query parameters.",
        "details": {"pitc_type": ["is not a supported filter"]},
    }


def test_pitch_summary_rejects_an_invalid_date_range(client):
    response = client.get("/api/v1/pitches?date_from=2026-08-01&date_to=2026-04-01")

    assert response.status_code == 400
    assert response.json["details"] == {"date_range": ["date_from must be on or before date_to"]}


def test_pitch_summary_applies_inclusive_date_filters(client):
    response = client.get("/api/v1/pitches?date_from=2026-04-15&date_to=2026-05-01")

    assert response.status_code == 200
    assert response.json["matching_pitches"] == 1
    assert response.json["query"] == {
        "date_from": "2026-04-15",
        "date_to": "2026-05-01",
    }


def test_movement_plot_requires_a_pitcher(client):
    response = client.get("/api/v1/plots/movement")

    assert response.status_code == 400
    assert response.json["error"] == "validation_error"
    assert response.json["details"] == {"pitcher": ["is required"]}


def test_movement_plot_returns_png_bytes(client):
    response = client.get(
        "/api/v1/plots/movement",
        query_string={"pitcher": "Sample, Pitcher"},
    )

    assert response.status_code == 200
    assert response.content_type == "image/png"
    assert response.data.startswith(b"\x89PNG")


def test_liveness_does_not_query_an_unavailable_database(client, monkeypatch):
    from app.extensions import db

    def fail_query(*args, **kwargs):
        raise AssertionError("Liveness must not query the database")

    monkeypatch.setattr(db.session, "execute", fail_query)
    monkeypatch.setattr(db.session, "scalar", fail_query)

    for path in ("/api/v1/live", "/api/v1/health"):
        response = client.get(path)

        assert response.status_code == 200
        assert response.json == {"status": "ok", "version": "test"}


def test_published_pitching_explanatory_paragraphs_are_not_displayed(client):
    html = client.get("/savant-card").get_data(as_text=True)
    js = client.get("/static/savant-card.js").get_data(as_text=True)

    assert "run-prevention-note" not in html
    assert "Official published pitcher-season values from FanGraphs" not in html
    assert "FanGraphs handedness metrics are full-season references" not in js
    assert "sourceNote" not in js
    assert 'data-metric="fip"' in html
    assert 'data-metric="xera"' in html


def test_dashboard_stat_alignment_css_applies_to_desktop_and_mobile(client):
    response = client.get("/static/styles.css")
    assert response.status_code == 200
    css = response.get_data(as_text=True)
    assert ".dashboard-shell .arsenal-table th," in css
    assert ".dashboard-shell .arsenal-table td," in css
    assert ".dashboard-shell .responsive-table tbody td {" in css
    assert ".dashboard-shell .pitch-label {" in css
    assert ".dashboard-shell .compact-metric," in css
    assert ".dashboard-shell .metric-card," not in css
    assert ".dashboard-shell .split-card dl > div {" in css
    assert ".dashboard-shell .dashboard-section > .section-heading {" in css
    assert "grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);" in css
    assert "@media (max-width: 800px) {" in css
