"""Regression checks for public Hub framing and fail-closed behavior."""

from flask import Flask, request

from app.hub_framing import HUB_ORIGIN, allow_hub_frame

REPORT = "/savant-card"


def make_app(origin=HUB_ORIGIN, env="production", proxy=True, snapshot=True, tunneling=False):
    app = Flask(__name__)
    app.config.update(
        APP_ENV=env,
        BEHIND_PROXY=proxy,
        HUB_PUBLIC_FRAME_ORIGIN=origin,
        TUNNELING_PUBLIC_ENABLED=tunneling,
    )
    if snapshot:
        app.extensions["public_hitter_snapshot"] = {"verified": True}

    @app.route("/<path:route>", methods=["GET", "POST"])
    def page(route):
        status = 404 if route == "missing" else 200
        response = app.response_class(
            "test", status=status, mimetype="application/json" if route == "api" else "text/html"
        )
        if route in ("contact-explorer/", "projection-lab/", "pitch-tunneling/index.html"):
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        else:
            response.headers["X-Frame-Options"] = "DENY"
        if request.args.get("strict"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        allow_hub_frame(app, request, response)
        return response

    return app


def test_exact_opt_in_report():
    client = make_app().test_client()
    r = client.get(REPORT + "?hub_embed=1")
    assert r.headers["Content-Security-Policy"] == "frame-ancestors " + HUB_ORIGIN
    assert "X-Frame-Options" not in r.headers
    assert r.headers["Cache-Control"] == "no-store"
    assert client.head(REPORT + "?hub_embed=1").headers["Content-Security-Policy"] == (
        "frame-ancestors " + HUB_ORIGIN
    )


def test_default_denial_and_wrong_origin():
    for app in (
        make_app(origin=""),
        make_app(origin="*"),
        make_app(origin=HUB_ORIGIN + ".evil.test"),
        make_app(env="development"),
        make_app(proxy=False),
    ):
        assert app.test_client().get(REPORT + "?hub_embed=1").headers["X-Frame-Options"] == "DENY"


def test_route_and_method_restrictions():
    client = make_app().test_client()
    for path in (
        REPORT,
        REPORT + "?hub_embed=0",
        REPORT + "?hub_embed=1&hub_embed=0",
        "/api?hub_embed=1",
        "/missing?hub_embed=1",
        "/other?hub_embed=1",
        REPORT + "?hub_embed=1&strict=1",
    ):
        assert client.get(path).headers["X-Frame-Options"] == "DENY"
    assert client.post(REPORT + "?hub_embed=1").headers["X-Frame-Options"] == "DENY"


def test_factory_default_report_policy(client):
    assert client.get(REPORT + "?hub_embed=1").headers["X-Frame-Options"] == "DENY"


def test_nested_tunneling_exact_opt_in():
    client = make_app(tunneling=True).test_client()
    path = "/pitch-tunneling/index.html"
    for method in (client.get, client.head):
        response = method(path + "?embed=1")
        assert response.headers["Content-Security-Policy"] == "frame-ancestors 'self' " + HUB_ORIGIN
        assert "X-Frame-Options" not in response.headers
        assert response.headers["Cache-Control"] == "no-store"
    for suffix in ("", "?embed=0", "?embed=1&embed=1", "?embed=1&strict=1"):
        assert client.get(path + suffix).headers["X-Frame-Options"] == "SAMEORIGIN"
    assert client.post(path + "?embed=1").headers["X-Frame-Options"] == "SAMEORIGIN"
    for app in (
        make_app(),
        make_app(origin="*", tunneling=True),
        make_app(env="development", tunneling=True),
        make_app(proxy=False, tunneling=True),
    ):
        assert app.test_client().get(path + "?embed=1").headers["X-Frame-Options"] == "SAMEORIGIN"
