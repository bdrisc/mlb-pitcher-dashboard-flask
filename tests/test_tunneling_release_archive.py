import json
from urllib.error import HTTPError
from urllib.request import Request
from zipfile import ZipFile

import pytest

from scripts import tunneling_release_archive as archive


@pytest.fixture
def package(tmp_path, monkeypatch):
    root = tmp_path / "package"
    root.mkdir()
    files = {"replay/index.html": b"<html>test</html>", "server-only/summary.json": b"{}"}
    entries = {}
    for name, body in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
        entries[name] = {"bytes": len(body), "sha256": archive.digest(body)}
    record = {
        "schema": "tunneling-quarantine-1",
        "status": "PASS",
        "pitchers": 100,
        "pitch_rows": 259110,
        "public_release_approved": False,
        "deployment_enabled": False,
        "files": entries,
    }
    raw = json.dumps(record).encode()
    (root / archive.MANIFEST).write_bytes(raw)
    monkeypatch.setattr(archive, "PACKAGE_SHA", archive.digest(raw))
    monkeypatch.setattr(archive, "EXPECTED_FILES", 3)
    monkeypatch.setattr(archive, "EXPECTED_BYTES", sum(map(len, files.values())) + len(raw))
    return root


def test_deterministic_roundtrip(package, tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    first = archive.pack(package, a)
    second = archive.pack(package, b)
    assert first == second and a.read_bytes() == b.read_bytes()
    dest = tmp_path / "extracted"
    result = archive.verify_zip(a, first["archive_sha256"], dest)
    assert result["extracted"]
    for p in package.rglob("*"):
        if p.is_file():
            assert (dest / p.relative_to(package)).read_bytes() == p.read_bytes()
    with pytest.raises(ValueError):
        archive.verify_zip(a, first["archive_sha256"], dest)
    with pytest.raises(ValueError):
        archive.verify_zip(a, "0" * 64)


def test_package_tamper_and_extra_file_rejected(package, tmp_path):
    (package / "extra.txt").write_text("unexpected")
    with pytest.raises(ValueError):
        archive.pack(package, tmp_path / "a.zip")
    (package / "extra.txt").unlink()
    (package / "replay/index.html").write_text("modified")
    with pytest.raises(ValueError):
        archive.pack(package, tmp_path / "b.zip")


def test_extra_archive_member_rejected(package, tmp_path):
    path = tmp_path / "a.zip"
    archive.pack(package, path)
    with ZipFile(path, "a") as z:
        z.writestr("extra.txt", "unexpected")
    with pytest.raises(ValueError):
        archive.verify_zip(path)


@pytest.mark.parametrize(
    "name", ["../private", "/absolute", "a/../b", "a//b", "a\\b", "C:drive", "a/"]
)
def test_unsafe_archive_paths(name):
    with pytest.raises(ValueError):
        archive.safe_name(name)


def test_download_redirect_strips_auth_and_rejects_untrusted_host():
    handler = archive.SafeRedirect()
    req = Request(
        "https://api.github.com/repos/example/releases/assets/1",
        headers={"Authorization": "Bearer example"},
    )
    redirect = handler.redirect_request(
        req, None, 302, "Found", {}, "https://release-assets.githubusercontent.com/example"
    )
    assert not redirect.has_header("Authorization")
    with pytest.raises(ValueError):
        handler.redirect_request(req, None, 302, "Found", {}, "https://example.invalid/archive")


@pytest.mark.parametrize(
    ("host", "stage", "status"),
    [
        ("api.github.com", "github_asset_api", 401),
        ("api.github.com", "github_asset_api", 404),
        ("release-assets.githubusercontent.com", "github_asset_storage", 403),
        ("objects.githubusercontent.com", "github_asset_storage", 503),
        ("untrusted.example", "unexpected_host", 403),
    ],
)
def test_http_failure_report_is_redacted(host, stage, status):
    error = HTTPError(
        f"https://{host}/private-path?signature=never-print",
        status,
        "secret-message",
        {"Authorization": "secret-header"},
        None,
    )
    report = archive.failure_report(error)
    assert report["http_status"] == status
    assert report["download_stage"] == stage
    assert report["status"] == "FAIL"
    output = json.dumps(report)
    for secret in ("signature", "never-print", "private-path", "secret-message", "secret-header"):
        assert secret not in output
