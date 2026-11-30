"""Read-only pitch video index and optional localhost-only clip resolution."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from flask import current_app, request
from sqlalchemy import select

from app.config import PROJECT_ROOT
from app.extensions import db
from app.models import Game, Pitch
from app.services.database_queries import pitch_filter_conditions

PLAY_ID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
SAVANT = "https://baseballsavant.mlb.com/sporty-videos?playId="
PAGE_SIZE = 100
SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE links (
    pitch_id TEXT PRIMARY KEY, game_pk INTEGER NOT NULL,
    pitcher_id INTEGER NOT NULL, batter_id INTEGER NOT NULL,
    play_id TEXT NOT NULL UNIQUE
);
CREATE INDEX links_pitcher ON links(pitcher_id);
"""


def official_play_id(url: str) -> str:
    """Accept only canonical, official pitch-page URLs."""
    if not url.startswith(SAVANT):
        raise ValueError("Noncanonical official video link")
    value = url[len(SAVANT) :]
    if not PLAY_ID.fullmatch(value):
        raise ValueError("Invalid play ID")
    return value.lower()


def index_scope() -> str:
    return "local" if current_app.config["APP_ENV"] == "development" else "public"


def index_path() -> Path:
    if index_scope() == "local":
        return Path(
            current_app.config.get("VIDEO_INDEX_PATH")
            or PROJECT_ROOT / "outputs" / "video_links.sqlite3"
        ).expanduser()
    # Never use a development index or private API in production.
    return PROJECT_ROOT / "data" / "public_video_links.sqlite3"


def read_links(pitcher_id: int) -> dict | None:
    """None denotes absent/invalid index; an empty mapping denotes no links."""
    try:
        uri = index_path().resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            meta = dict(conn.execute("SELECT key, value FROM metadata"))
            if meta.get("scope") != index_scope() or meta.get("version") != "1":
                return None
            return {
                pitch_id: (game_pk, pitcher, batter, play_id)
                for pitch_id, game_pk, pitcher, batter, play_id in conn.execute(
                    "SELECT pitch_id, game_pk, pitcher_id, batter_id, play_id "
                    "FROM links WHERE pitcher_id = ?",
                    (pitcher_id,),
                )
                if PLAY_ID.fullmatch(play_id)
            }
    except (OSError, sqlite3.Error):
        return None


def inline_enabled() -> bool:
    """No public or proxied resolver, even if a flag is misconfigured."""
    return (
        current_app.config["APP_ENV"] == "development"
        and not current_app.config.get("BEHIND_PROXY")
        and bool(current_app.config.get("VIDEO_INLINE_ENABLED"))
        and request.remote_addr in {"127.0.0.1", "::1"}
        and urlsplit(request.host_url).hostname in {"localhost", "127.0.0.1", "::1"}
    )


def matching_link(row, links: dict) -> str | None:
    match = links.get(row.pitch_id)
    if match and match[:3] == (row.game_pk, row.pitcher_id, row.batter_id):
        return match[3]
    return None


def video_page(pitcher_id, filters, page: int, outcome: str = "") -> dict:
    links = read_links(pitcher_id)
    conditions = pitch_filter_conditions(filters, pitcher_id=pitcher_id)
    if outcome == "whiff":
        conditions.append(Pitch.is_whiff.is_(True))
    elif outcome == "hard_contact":
        conditions.append(Pitch.is_hard_hit.is_(True))
    elif outcome == "home_run":
        conditions.append(Pitch.events == "home_run")
    elif outcome == "called_strike":
        conditions.append(Pitch.description == "called_strike")

    rows = db.session.execute(
        select(
            Pitch.pitch_id,
            Pitch.game_pk,
            Pitch.pitcher_id,
            Pitch.batter_id,
            Game.game_date,
            Pitch.inning,
            Pitch.at_bat_number,
            Pitch.pitch_number,
            Pitch.pitch_type,
            Pitch.pitch_name,
            Pitch.velocity,
            Pitch.balls,
            Pitch.strikes,
            Pitch.batter_side,
            Pitch.description,
            Pitch.events,
            Pitch.plate_x,
            Pitch.plate_z,
        )
        .join(Game, Game.game_pk == Pitch.game_pk)
        .where(*conditions)
        .order_by(Game.game_date, Pitch.game_pk, Pitch.at_bat_number, Pitch.pitch_number)
    ).all()
    matched = []
    for row in rows:
        play_id = matching_link(row, links or {})
        if play_id:
            matched.append(
                {
                    "pitch_id": row.pitch_id,
                    "game_date": row.game_date.isoformat(),
                    "inning": row.inning,
                    "pitch_type": row.pitch_name or row.pitch_type,
                    "velocity": row.velocity,
                    "count": f"{row.balls}-{row.strikes}",
                    "batter_side": row.batter_side,
                    "description": row.description,
                    "events": row.events,
                    "plate_x": row.plate_x,
                    "plate_z": row.plate_z,
                    "video_url": SAVANT + play_id,
                }
            )
    start = (page - 1) * PAGE_SIZE
    return {
        "index_ready": links is not None,
        "inline_enabled": inline_enabled(),
        "matching_pitches": len(rows),
        "linked_pitches": len(matched),
        "page": page,
        "page_size": PAGE_SIZE,
        "pitches": matched[start : start + PAGE_SIZE],
    }


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _ClipParser(HTMLParser):
    def __init__(self, play_id):
        super().__init__()
        self.play_id = play_id
        self.inside = False
        self.url = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "video":
            self.inside = (
                attrs.get("id") == "sporty"
                and (attrs.get("classid") or "").lower() == self.play_id.lower()
            )
        elif tag == "source" and self.inside:
            value = attrs.get("src") or ""
            try:
                parsed = urlsplit(value)
                if (
                    parsed.scheme == "https"
                    and parsed.netloc == "sporty-clips.mlb.com"
                    and parsed.path.lower().endswith(".mp4")
                ):
                    self.url = value
            except ValueError:
                pass

    def handle_endtag(self, tag):
        if tag == "video":
            self.inside = False


def extract_clip(html: str, play_id: str) -> str | None:
    if not PLAY_ID.fullmatch(play_id):
        return None
    parser = _ClipParser(play_id)
    parser.feed(html)
    return parser.url


def resolve_clip(play_id: str) -> str | None:
    """Resolve one official page, never download or proxy video bytes."""
    if not PLAY_ID.fullmatch(play_id):
        return None
    try:
        opener = build_opener(_NoRedirect())
        req = Request(SAVANT + play_id, headers={"Accept": "text/html"})
        with opener.open(req, timeout=5) as response:
            if response.headers.get_content_type() != "text/html":
                return None
            content = response.read(256_001)
        if len(content) > 256_000:
            return None
        return extract_clip(content.decode("utf-8", errors="replace"), play_id)
    except (OSError, URLError, ValueError):
        return None
