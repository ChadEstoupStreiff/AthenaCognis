"""Exact duplicate detection for uploads: same size, then same SHA-256 content hash."""

import hashlib
import os
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import BinaryIO

from utils import walk_files

CHUNK_BYTES = 1024 * 1024
SHA256_HEX_LENGTH = 64

# path -> (size, mtime_ns, sha256): a hash is recomputed only when the file changes.
_hash_cache: dict[str, tuple[int, int, str]] = {}
_cache_lock = threading.Lock()


@dataclass(frozen=True)
class Fingerprint:
    """Size and content hash of a file about to be uploaded."""

    size: int
    sha256: str


def stream_sha256(stream: BinaryIO) -> tuple[str, int]:
    """
    Hash a binary stream chunk by chunk

    Args:
        stream (BinaryIO): open stream, read to the end
    Returns:
        tuple[str, int]: hex SHA-256, size in bytes
    """
    digest = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: stream.read(CHUNK_BYTES), b""):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def file_sha256(path: str) -> str:
    """
    Hash a library file, reusing the cached hash while size and mtime are unchanged

    Args:
        path (str): file path
    Returns:
        str: hex SHA-256
    Raises:
        OSError: when the file cannot be read
    """
    stat = os.stat(path)
    with _cache_lock:
        cached = _hash_cache.get(path)
    if cached is not None and cached[:2] == (stat.st_size, stat.st_mtime_ns):
        return cached[2]
    with open(path, "rb") as stream:
        sha256, _size = stream_sha256(stream)
    with _cache_lock:
        _hash_cache[path] = (stat.st_size, stat.st_mtime_ns, sha256)
    return sha256


def files_by_size(sizes: set[int], list_files: Callable[[], Iterable[str]] = walk_files) -> dict[int, list[str]]:
    """
    Group the library files whose size is one of the given sizes

    Args:
        sizes (set[int]): sizes to look for
        list_files (Callable[[], Iterable[str]]): library listing
    Returns:
        dict[int, list[str]]: paths per size (only sizes with files)
    """
    groups: dict[int, list[str]] = {}
    for path in list_files():
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size in sizes:
            groups.setdefault(size, []).append(path)
    return groups


def sizes_with_candidates(sizes: Iterable[int], list_files: Callable[[], Iterable[str]] = walk_files) -> list[int]:
    """
    Keep the sizes some library file already has (cheap pre-check before hashing)

    Args:
        sizes (Iterable[int]): sizes of the files about to be uploaded
        list_files (Callable[[], Iterable[str]]): library listing
    Returns:
        list[int]: sizes with at least one same-size file
    """
    return sorted(files_by_size(set(sizes), list_files))


def matching_paths(fingerprint: Fingerprint, candidates: list[str]) -> list[str]:
    """
    Keep the candidates with the same content

    Args:
        fingerprint (Fingerprint): uploaded file
        candidates (list[str]): same-size library files
    Returns:
        list[str]: identical files
    """
    matches = []
    for path in candidates:
        try:
            if file_sha256(path) == fingerprint.sha256.lower():
                matches.append(path)
        except OSError:
            continue
    return sorted(matches)


def find_duplicates(
    fingerprints: list[Fingerprint], list_files: Callable[[], Iterable[str]] = walk_files
) -> list[list[str]]:
    """
    Find library files identical to each fingerprint

    Args:
        fingerprints (list[Fingerprint]): files about to be uploaded
        list_files (Callable[[], Iterable[str]]): library listing
    Returns:
        list[list[str]]: identical library files, one list per fingerprint (same order)
    """
    groups = files_by_size({fingerprint.size for fingerprint in fingerprints}, list_files)
    return [matching_paths(fingerprint, groups.get(fingerprint.size, [])) for fingerprint in fingerprints]
