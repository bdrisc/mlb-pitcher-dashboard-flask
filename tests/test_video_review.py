"""Video feature safety, canonical identity, and filter checks."""

import csv
import sqlite3
import subprocess
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models import Game, Pitch, Player
from app.services import video_review
from scripts.build_video_index import build_index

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
    assert (
        video_review.extract_clip(html.replace("sporty-clips.mlb.com", "evil.test"), PLAY) is None
    )


def test_public_resolver_is_disabled(client, app, monkeypatch):
    app.config.update(APP_ENV="production", VIDEO_INLINE_ENABLED=True)
    monkeypatch.setattr(
        video_review, "resolve_clip", lambda _: pytest.fail("Public resolver called")
    )
    response = client.get("/api/v1/pitchers/1/videos/1_1_1/clip", headers={"X-Video-Review": "1"})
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
        conn.executemany(
            "INSERT INTO metadata VALUES (?, ?)", [("scope", "local"), ("version", "1")]
        )
        conn.execute("INSERT INTO links VALUES (?, ?, ?, ?, ?)", ("1_1_1", 1, 2, 3, PLAY))
    monkeypatch.setattr(video_review, "index_path", lambda: path)
    with app.app_context():
        assert video_review.read_links(2) is None
        app.config["APP_ENV"] = "development"
        assert video_review.read_links(2) == {"1_1_1": (1, 2, 3, PLAY)}
    row = SimpleNamespace(pitch_id="1_1_1", game_pk=1, pitcher_id=2, batter_id=4)
    assert video_review.matching_link(row, {"1_1_1": (1, 2, 3, PLAY)}) is None


def test_index_import_and_filtered_review(client, app, tmp_path, monkeypatch):
    with app.app_context():
        db.session.add_all(
            [
                Player(mlb_id=2, player_name="Pitcher"),
                Player(mlb_id=3, player_name="Batter"),
                Game(
                    game_pk=1,
                    game_date=date(2026, 4, 1),
                    season=2026,
                    home_team="BOS",
                    away_team="NYY",
                    game_type="R",
                ),
            ]
        )
        db.session.flush()
        db.session.add_all(
            [
                Pitch(
                    pitch_id="1_1_1",
                    game_pk=1,
                    pitcher_id=2,
                    batter_id=3,
                    at_bat_number=1,
                    pitch_number=1,
                    pitch_type="FF",
                    balls=0,
                    strikes=0,
                    inning_half="Top",
                    batter_side="R",
                    description="called_strike",
                ),
                Pitch(
                    pitch_id="1_1_2",
                    game_pk=1,
                    pitcher_id=2,
                    batter_id=3,
                    at_bat_number=1,
                    pitch_number=2,
                    pitch_type="SL",
                    balls=0,
                    strikes=1,
                    inning_half="Top",
                    batter_side="R",
                    description="swinging_strike",
                    is_whiff=True,
                ),
            ]
        )
        db.session.commit()
        source = tmp_path / "links.csv"
        other = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        with source.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["pitch_id", "game_pk", "pitcher", "batter", "video_url"])
            writer.writerow(["1_1_1", 1, 2, 3, video_review.SAVANT + PLAY])
            writer.writerow(["1_1_2", 1, 2, 3, video_review.SAVANT + other])
            writer.writerow(["9_1_1", 9, 2, 3, video_review.SAVANT + PLAY])
        index = tmp_path / "index.sqlite3"
        audit = build_index(db.engine, [source], index, "local")
        assert audit["linked"] == 2
        assert audit["outside_scope"] == 1
        before = index.read_bytes()
        with pytest.raises(ValueError, match="Public scope"):
            build_index(db.engine, [source], index, "public")
        assert index.read_bytes() == before
        app.config.update(APP_ENV="development", VIDEO_INLINE_ENABLED=True)
        monkeypatch.setattr(video_review, "index_path", lambda: index)

    response = client.get("/api/v1/pitchers/2/videos?season=2026&pitch_type=SL&outcome=whiff")
    assert response.status_code == 200
    assert response.json["matching_pitches"] == response.json["linked_pitches"] == 1
    assert response.json["pitches"][0]["pitch_id"] == "1_1_2"
    assert response.json["pitches"][0]["pitch_type_code"] == "SL"
    assert response.json["inline_enabled"] is True
    assert client.get("/api/v1/pitchers/2/videos?season=2025").json["linked_pitches"] == 0
    assert client.get("/api/v1/pitchers/2/videos?batter_side=L").json["linked_pitches"] == 0
    monkeypatch.setattr(video_review, "resolve_clip", lambda _: "https://example.invalid")
    assert client.get("/api/v1/pitchers/2/videos/1_1_2/clip").status_code == 404
    assert (
        client.get(
            "/api/v1/pitchers/2/videos/1_1_2/clip", headers={"X-Video-Review": "1"}
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/pitchers/2/videos/1_1_2/clip",
            headers={"X-Video-Review": "1"},
            environ_base={"REMOTE_ADDR": "203.0.113.1"},
        ).status_code
        == 404
    )


def test_local_node_resolver(client, app, monkeypatch):
    app.config.update(APP_ENV="development", VIDEO_INLINE_ENABLED=True)
    html = (
        f'<video id="sporty" classid="{PLAY}">'
        '<source src="https://sporty-clips.mlb.com/example.mp4"></video>'
    )

    def fake_run(args, **kwargs):
        assert args[0] == "node"
        assert Path(args[1]).name == "fetch_video_page.mjs"
        assert args[2] == PLAY
        assert kwargs["timeout"] == 12
        return subprocess.CompletedProcess(args, 0, stdout=html.encode(), stderr=b"")

    monkeypatch.setattr(video_review.subprocess, "run", fake_run)
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        assert video_review.resolve_clip(PLAY) == "https://sporty-clips.mlb.com/example.mp4"
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "203.0.113.1"}):
        assert video_review.resolve_clip(PLAY) is None
    app.config["APP_ENV"] = "production"
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        assert video_review.resolve_clip(PLAY) is None


def test_denied_node_request_falls_back(app, monkeypatch):
    app.config.update(APP_ENV="development", VIDEO_INLINE_ENABLED=True)
    monkeypatch.setattr(
        video_review.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 1, stdout=b"", stderr=b""),
    )
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        assert video_review.resolve_clip(PLAY) is None
