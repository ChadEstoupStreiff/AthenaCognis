import re
from pathlib import Path, PurePosixPath

BACK_DIR = Path(__file__).resolve().parents[1]
DOCKERFILE = BACK_DIR / "Dockerfile"
COMPOSE_FILE = BACK_DIR.parent / "docker-compose.yml"
PROMPTS_FILE_NAME = "prompts.yaml"
# Where the image puts src/tools/prompts.py (COPY src /app).
PROMPTS_MODULE_IN_IMAGE = PurePosixPath("/app/tools/prompts.py")
COPY_LINE = re.compile(r"^COPY\s+(?:--from=(?P<stage>\S+)\s+)?(?P<source>\S+)\s+(?P<target>\S+)\s*$")


def prompts_copy_targets() -> list[PurePosixPath]:
    """
    List the image paths prompts.yaml is copied to by the backend Dockerfile

    Args:
        None
    Returns:
        list[PurePosixPath]: copy destinations of prompts.yaml
    """
    targets = []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        match = COPY_LINE.match(line.strip())
        if match and PurePosixPath(match["source"]).name == PROMPTS_FILE_NAME:
            targets.append(PurePosixPath(match["target"]))
    return targets


def test_image_ships_prompts_where_loader_finds_them() -> None:
    """
    Regression: the image had no prompts.yaml, so Docker Hub installs without the mount crashed

    Args:
        None
    Returns:
        None
    """
    searched = {folder / PROMPTS_FILE_NAME for folder in PROMPTS_MODULE_IN_IMAGE.parents}
    assert any(target in searched for target in prompts_copy_targets())


def test_baked_prompts_stay_overridable_by_compose_mount() -> None:
    """
    Check the baked copy sits at /prompts.yaml, the path docker-compose.yml mounts over

    Args:
        None
    Returns:
        None
    """
    assert PurePosixPath(f"/{PROMPTS_FILE_NAME}") in prompts_copy_targets()
    assert f"./{PROMPTS_FILE_NAME}:/{PROMPTS_FILE_NAME}" in COMPOSE_FILE.read_text(encoding="utf-8")
