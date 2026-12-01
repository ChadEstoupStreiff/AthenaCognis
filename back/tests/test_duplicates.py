"""Upload duplicate detection."""

import hashlib
import io
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import views.duplicates
from controllers import duplicates
from controllers.duplicates import Fingerprint, find_duplicates, sizes_with_candidates

CONTENT = b"same bytes"


def sha(data: bytes) -> str:
    """
    Hash bytes

    Args:
        data (bytes): content
    Returns:
        str: hex SHA-256
    """
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def library(tmp_path: Path) -> Callable[[], list[str]]:
    """
    A library with one file of CONTENT and one of another content with the same size

    Args:
        tmp_path (Path): temporary folder
    Returns:
        Callable[[], list[str]]: library listing
    """
    duplicates._hash_cache.clear()
    (tmp_path / "a.txt").write_bytes(CONTENT)
    (tmp_path / "b.txt").write_bytes(b"other byte")
    return lambda: [str(path) for path in sorted(tmp_path.iterdir())]


def test_size_precheck_keeps_only_sizes_present(library: Callable[[], list[str]]) -> None:
    """
    Report sizes that have a same-size library file
    """
    assert sizes_with_candidates([len(CONTENT), 999], library) == [len(CONTENT)]


def test_same_content_is_found_and_same_size_other_content_is_not(library: Callable[[], list[str]]) -> None:
    """
    Match on content, not only on size
    """
    matches = find_duplicates(
        [Fingerprint(len(CONTENT), sha(CONTENT)), Fingerprint(len(CONTENT), sha(b"xxxxxxxxxx"))], library
    )
    assert [Path(path).name for path in matches[0]] == ["a.txt"]
    assert matches[1] == []


def test_hash_cache_follows_file_changes(library: Callable[[], list[str]], tmp_path: Path) -> None:
    """
    Recompute the hash of a file changed since it was cached
    """
    path = tmp_path / "a.txt"
    assert duplicates.file_sha256(str(path)) == sha(CONTENT)
    path.write_bytes(b"new bytes!")
    os.utime(path, ns=(1, 1))
    assert duplicates.file_sha256(str(path)) == sha(b"new bytes!")


def test_api_hashes_and_validates(monkeypatch: pytest.MonkeyPatch, library: Callable[[], list[str]]) -> None:
    """
    Hash an upload server-side and reject malformed hashes
    """
    monkeypatch.setattr(duplicates, "walk_files", library)
    monkeypatch.setattr(views.duplicates, "find_duplicates", lambda prints: find_duplicates(prints, library))
    app = FastAPI()
    app.include_router(views.duplicates.router)
    client = TestClient(app)
    hashed = client.post("/files/duplicates/hash", files={"file": ("x.txt", io.BytesIO(CONTENT))}).json()
    assert hashed == {"sha256": sha(CONTENT), "size": len(CONTENT)}
    found = client.post("/files/duplicates", json={"files": [hashed]}).json()
    assert [Path(path).name for path in found["matches"][0]] == ["a.txt"]
    bad = client.post("/files/duplicates", json={"files": [{"size": 1, "sha256": "zz"}]})
    assert bad.status_code == 422
