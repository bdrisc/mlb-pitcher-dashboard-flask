"""Opt-in framing for the exact public MLB Hub origin, not access control."""

from __future__ import annotations

HUB_ORIGIN = "https://my-mlb-hub.onrender.com"


def allow_hub_frame(app, request, response):
    """Preserve existing headers unless this is an explicitly allowed HTML route."""
    if (
        app.config.get("APP_ENV") != "production"
        or not app.config.get("BEHIND_PROXY")
        or app.config.get("HUB_PUBLIC_FRAME_ORIGIN") != HUB_ORIGIN
        or request.method not in ("GET", "HEAD")
        or response.status_code != 200
        or response.mimetype != "text/html"
    ):
        return
    report = request.path == "/savant-card" and request.args.getlist("hub_embed") == ["1"]
    nested = (
        request.path == "/pitch-tunneling/index.html"
        and request.args.getlist("embed") == ["1"]
        and app.config.get("TUNNELING_PUBLIC_ENABLED") is True
    )
    if not (report or nested):
        return

    # Do not overwrite other or stronger existing security policies.
    csp = response.headers.getlist("Content-Security-Policy")
    xfo = response.headers.getlist("X-Frame-Options")
    if nested:
        if csp != ["frame-ancestors 'self'"] or xfo != ["SAMEORIGIN"]:
            return
        ancestors = "'self' " + HUB_ORIGIN
    else:
        if csp or xfo != ["DENY"]:
            return
        ancestors = HUB_ORIGIN
    response.headers.pop("X-Frame-Options", None)
    response.headers["Content-Security-Policy"] = "frame-ancestors " + ancestors
    response.headers["Cache-Control"] = "no-store"
