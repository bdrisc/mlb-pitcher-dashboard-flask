"""Create and verify an immutable ZIP of the accepted scoped package.

Only local filesystem operations in pack/verify. Fetch is explicit, uses a
read-only token file, and never uploads. No full candidate or DB is required.
"""

import argparse
import json
import re
import stat
import tempfile
from hashlib import sha256
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZIP_STORED, ZipFile, ZipInfo

PACKAGE_SHA = "191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36"
MANIFEST = "quarantine_manifest.json"
EXPECTED_BYTES = 52361210
EXPECTED_FILES = 208
LIMIT = 60 * 1024 * 1024
ASSET_URL = re.compile(
    r"https://api\.github\.com/repos/bdrisc/mlb-tunneling-release-artifacts/releases/assets/[1-9][0-9]*"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def safe_name(name):
    p = PurePosixPath(name)
    require(
        not p.is_absolute()
        and not any(part in ("..", ".") for part in p.parts)
        and p.as_posix() == name
        and "\\" not in name
        and ":" not in name
        and not name.endswith("/"),
        "Unsafe archive path",
    )
    return name


def manifest(raw):
    require(digest(raw) == PACKAGE_SHA, "Unaccepted package manifest")
    m = json.loads(raw)
    require(
        m["schema"] == "tunneling-quarantine-1"
        and m["status"] == "PASS"
        and m["pitchers"] == 100
        and m["pitch_rows"] == 259110
        and m["public_release_approved"] is False
        and m["deployment_enabled"] is False,
        "Package provenance mismatch",
    )
    entries = m["files"]
    require(
        len(entries) + 1 == EXPECTED_FILES
        and MANIFEST not in entries
        and sum(e["bytes"] for e in entries.values()) + len(raw) == EXPECTED_BYTES,
        "Package inventory mismatch",
    )
    for name in entries:
        safe_name(name)
    return entries


def check(raw, entry, name):
    require(len(raw) == entry["bytes"] and digest(raw) == entry["sha256"], "File mismatch: " + name)


def verify_zip(archive, expected=None, out=None):
    require(archive.is_file() and archive.stat().st_size <= LIMIT, "Archive size invalid")
    archive_sha = digest(archive.read_bytes())
    require(expected is None or archive_sha == expected, "Archive SHA-256 mismatch")
    with ZipFile(archive) as z:
        infos = z.infolist()
        require(
            len(infos) == EXPECTED_FILES and len({i.filename for i in infos}) == len(infos),
            "Unexpected ZIP inventory",
        )
        require(sum(i.file_size for i in infos) == EXPECTED_BYTES, "Uncompressed size mismatch")
        for i in infos:
            safe_name(i.filename)
            require(
                stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)
                and i.compress_type == ZIP_STORED
                and not i.flag_bits & 1,
                "Unsupported ZIP member",
            )
        raw = z.read(MANIFEST)
        entries = manifest(raw)
        require(
            set(z.namelist()) == set(entries) | {MANIFEST}, "Archive contains extra/missing files"
        )
        if out is not None:
            out = out.resolve()
            require(not out.exists(), "Refusing to overwrite package directory")
            out.parent.mkdir(parents=True, exist_ok=True)
        for name, e in entries.items():
            require(z.getinfo(name).file_size == e["bytes"], "Member size mismatch")
            check(z.read(name), e, name)
        if out is not None:
            with tempfile.TemporaryDirectory(prefix=".tunneling-", dir=out.parent) as tmp:
                root = Path(tmp) / "package"
                root.mkdir()
                for name in sorted(z.namelist()):
                    target = root / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(name))
                root.rename(out)
    return {
        "status": "PASS",
        "package_manifest_sha256": PACKAGE_SHA,
        "archive_sha256": archive_sha,
        "archive_bytes": archive.stat().st_size,
        "package_files": EXPECTED_FILES,
        "package_bytes": EXPECTED_BYTES,
        "extracted": out is not None,
    }


def pack(root, out):
    root, out = root.resolve(strict=True), out.resolve()
    require(
        not out.exists() and not out.is_relative_to(root), "Archive must be new and outside package"
    )
    raw = (root / MANIFEST).read_bytes()
    entries = manifest(raw)
    for p in root.rglob("*"):
        require(not p.is_symlink(), "Symlink in package")
    require(
        {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        == set(entries) | {MANIFEST},
        "Package disk inventory mismatch",
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tunneling-zip-", dir=out.parent) as tmp:
        candidate = Path(tmp) / "package.zip"
        with ZipFile(candidate, "w", compression=ZIP_STORED) as z:
            for name in sorted(set(entries) | {MANIFEST}):
                body = (root / name).read_bytes()
                if name != MANIFEST:
                    check(body, entries[name], name)
                else:
                    require(body == raw, "Manifest changed")
                i = ZipInfo(name, date_time=(2026, 12, 8, 0, 0, 0))
                i.create_system = 3
                i.external_attr = (stat.S_IFREG | 0o644) << 16
                z.writestr(i, body)
        result = verify_zip(candidate)
        candidate.rename(out)
    return result


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlsplit(newurl)
        require(
            u.scheme == "https"
            and u.hostname
            in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"},
            "Unexpected download redirect",
        )
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        redirected.remove_header("Authorization")
        return redirected


def fetch(url, token_file, expected, out):
    require(
        ASSET_URL.fullmatch(url) is not None, "Expected exact private GitHub release asset API URL"
    )
    require(re.fullmatch(r"[0-9a-f]{64}", expected) is not None, "Archive SHA-256 required")
    token = token_file.read_text(encoding="utf-8").strip()
    require(token and not any(c.isspace() for c in token), "Invalid read token file")
    req = Request(
        url,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/octet-stream",
            "User-Agent": "mlb-tunneling-release",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "package.zip"
        with (
            build_opener(SafeRedirect()).open(req, timeout=60) as response,
            archive.open("wb") as f,
        ):
            total = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                require(total <= LIMIT, "Download exceeds size limit")
                f.write(chunk)
        return verify_zip(archive, expected, out)


def failure_report(exc):
    # Never serialize the exception URL, response body, headers or credentials.
    result = {
        "status": "FAIL",
        "error_type": type(exc).__name__,
        "error": str(exc)
        if isinstance(exc, ValueError)
        else "Archive or download operation failed",
    }
    if isinstance(exc, HTTPError):
        host = urlsplit(exc.geturl()).hostname
        result["http_status"] = exc.code
        result["download_stage"] = (
            "github_asset_api"
            if host == "api.github.com"
            else "github_asset_storage"
            if host in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
            else "unexpected_host"
        )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    a = sub.add_parser("pack")
    a.add_argument("--package", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a = sub.add_parser("verify")
    a.add_argument("--archive", type=Path, required=True)
    a.add_argument("--sha256")
    a.add_argument("--extract", type=Path)
    a = sub.add_parser("fetch")
    a.add_argument("--url", required=True)
    a.add_argument("--token-file", type=Path, required=True)
    a.add_argument("--sha256", required=True)
    a.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    try:
        if a.mode == "pack":
            result = pack(a.package, a.out)
        elif a.mode == "verify":
            result = verify_zip(a.archive, a.sha256, a.extract)
        else:
            result = fetch(a.url, a.token_file, a.sha256, a.out)
    except Exception as exc:
        result = failure_report(exc)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "PASS" else 1)
