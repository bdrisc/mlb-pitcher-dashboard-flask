"""Video feature safety, canonical identity, and filter checks."""

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import video_review

PLAY = "12345678-1234-1234-1234-123456789abc"


def test_official_page_and_clip_validation():
    assert video_review.official_play_id(video_review.SAVANT + PLAY) == PLAY
    with pytest.raises(ValueError):
        video_review.official_play_id(video_review.SAVANT + PLAY + "&extra=1")
    html = (
        f'<video id="sporty" classid="{PLAY}">'
        '<source src="https://sporty-clips.mlb.com/example.mp4"></video>'
    )
    assert video_review.extract_clip(html, PLAY) == "https://sporty-clips.mlb.com/example.mp4"
    assert video_review.extract_clip(html, "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa") is None
    assert video_review.extract_clip(
        html.replace("sporty-clips.mlb.com", "evil.test"), PLAY
    ) is None


def test_public_resolver_is_disabled(client, app, monkeypatch):
    app.config.update(APP_ENV="production", VIDEO_INLINE_ENABLED=True)
    monkeypatch.setattr(
        video_review, "resolve_clip", lambda _: pytest.fail("Public resolver called")
    )
    response = client.get("/api/v1/pitchers/1/videos/1_1_1/clip",
                          headers={"X-Video-Review": "1"})
    assert response.status_code == 404


def test_missing_index_and_validation(client, app, tmp_path, monkeypatch):
    monkeypatch.setattr(video_review, "index_path", lambda: tmp_path / "missing.sqlite3")
    response = client.get("/api/v1/pitchers/1/videos")
    assert response.status_code == 200
    assert response.json["index_ready"] is False
    assert response.json["pitches"] == []
    assert client.get("/api/v1/pitchers/1/videos?page=0").status_code == 400
    assert client.get("/api/v1/pitchers/1/videos?outcome=unknown").status_code == 400
    assert client.get("/api/v1/pitchers/1/videos?season=bad").status_code == 400


def test_index_scope_and_identity(app, tmp_path, monkeypatch):
    path = Path(tmp_path / "links.sqlite3")
    with sqlite3.connect(path) as conn:
        conn.executescript(video_review.SCHEMA)
        conn.executemany("INSERT INTO metadata VALUES (?, ?)",
                         [("scope", "local"), ("version", "1")])
        conn.execute("INSERT INTO links VALUES (?, ?, ?, ?, ?)", ("1_1_1", 1, 2, 3, PLAY))
    monkeypatch.setattr(video_review, "index_path", lambda: path)
    with app.app_context():
        assert video_review.read_links(2) is None
        app.config["APP_ENV"] = "development"
        assert video_review.read_links(2) == {"1_1_1": (1, 2, 3, PLAY)}
    row = SimpleNamespace(pitch_id="1_1_1", game_pk=1, pitcher_id=2, batter_id=4)
    assert video_review.matching_link(row, {"1_1_1": (1, 2, 3, PLAY)}) is None
