"""Upload duplicate check: size pre-check, content match, server-side hashing fallback."""


from fastapi import APIRouter, UploadFile
from pydantic import BaseModel, Field

from controllers.duplicates import (
    SHA256_HEX_LENGTH,
    Fingerprint,
    find_duplicates,
    sizes_with_candidates,
    stream_sha256,
)

router = APIRouter(prefix="/files/duplicates", tags=["Files"])


class SizesRequest(BaseModel):
    """Sizes of the files about to be uploaded."""

    sizes: list[int] = Field(default_factory=list)


class FingerprintModel(BaseModel):
    """Size and SHA-256 of one file about to be uploaded."""

    size: int = Field(ge=0)
    sha256: str = Field(min_length=SHA256_HEX_LENGTH, max_length=SHA256_HEX_LENGTH, regex="^[0-9a-fA-F]+$")


class MatchRequest(BaseModel):
    """Files about to be uploaded."""

    files: list[FingerprintModel] = Field(default_factory=list)


@router.post("/sizes")
def candidate_sizes(request: SizesRequest) -> dict[str, list[int]]:
    """
    Keep the sizes some library file already has (no hash needed for the others)

    Args:
        request (SizesRequest): sizes
    Returns:
        dict[str, list[int]]: {"sizes": sizes with same-size files}
    """
    return {"sizes": sizes_with_candidates(request.sizes)}


@router.post("")
def match_duplicates(request: MatchRequest) -> dict[str, list[list[str]]]:
    """
    Find library files identical to each uploaded file

    Args:
        request (MatchRequest): fingerprints
    Returns:
        dict[str, list[list[str]]]: {"matches": identical paths per file, same order}
    """
    fingerprints = [Fingerprint(item.size, item.sha256) for item in request.files]
    return {"matches": find_duplicates(fingerprints)}


@router.post("/hash")
def hash_upload(file: UploadFile) -> dict[str, object]:
    """
    Hash a file on the server (for browsers without Web Crypto, e.g. plain HTTP on a LAN address)

    Args:
        file (UploadFile): file to hash (not stored)
    Returns:
        dict[str, object]: {"sha256": hex digest, "size": bytes}
    """
    sha256, size = stream_sha256(file.file)
    return {"sha256": sha256, "size": size}
