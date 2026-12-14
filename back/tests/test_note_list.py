from pathlib import Path

import pytest

from controllers.note_list import list_notes


def make_file(root: Path, day: str, name: str, folder: str = "notes") -> str:
    """
    Create a small file in a day's folder

    Args:
        root (Path): fake shared root
        day (str): day folder
        name (str): file name
        folder (str): subfolder of the day
    Returns:
        str: file path
    """
    path = root / day / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# note", encoding="utf-8")
    return str(path)


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    """
    Shared root with notes over three days plus files the list must skip

    Args:
        tmp_path (Path): pytest temporary folder
    Returns:
        Path: fake shared root
    """
    make_file(tmp_path, "2026-10-01", "meeting.md")
    make_file(tmp_path, "2026-11-03", "Project Ideas.md")
    make_file(tmp_path, "2026-11-25", "2026-11-25_09-00-00.md")
    make_file(tmp_path, "2026-11-25", "2026-11-25_14-30-00.md")
    make_file(tmp_path, "2026-11-25", "drawing.png")
    (tmp_path / "2026-11-25" / "notes" / "meeting" / "assets").mkdir(parents=True)
    make_file(tmp_path, "2026-11-25", "meeting/assets/inner.md")
    make_file(tmp_path, "not-a-day", "stray.md")
    make_file(tmp_path, "2026-11-25", "hidden.md", folder=".previews")
    make_file(tmp_path, "2026-11-25", ".draft.md")
    return tmp_path


def names(paths: list[str]) -> list[str]:
    """
    File names of paths

    Args:
        paths (list[str]): paths
    Returns:
        list[str]: names
    """
    return [Path(path).name for path in paths]


def test_lists_markdown_notes_newest_first(shared: Path) -> None:
    page = list_notes(shared_root=shared)
    assert names(page.paths) == [
        "2026-11-25_14-30-00.md",
        "2026-11-25_09-00-00.md",
        "Project Ideas.md",
        "meeting.md",
    ]
    assert not page.has_more


def test_lists_markdown_uploads(shared: Path) -> None:
    make_file(shared, "2026-11-03", "Uploaded Plan.md", folder="uploads")
    make_file(shared, "2026-11-03", "report.MD", folder="uploads")
    assert names(list_notes("2026-11-03", shared_root=shared).paths) == [
        "report.MD",
        "Uploaded Plan.md",
        "Project Ideas.md",
    ]


def test_pages_with_offset_and_limit(shared: Path) -> None:
    first = list_notes(limit=3, shared_root=shared)
    second = list_notes(offset=3, limit=3, shared_root=shared)
    assert len(first.paths) == 3 and first.has_more
    assert names(second.paths) == ["meeting.md"] and not second.has_more


def test_exact_page_has_no_more(shared: Path) -> None:
    assert not list_notes(limit=4, shared_root=shared).has_more


def test_skips_excluded_pinned_notes(shared: Path) -> None:
    pinned = frozenset({str(shared / "2026-11-03" / "notes" / "Project Ideas.md")})
    page = list_notes(excluded=pinned, shared_root=shared)
    assert "Project Ideas.md" not in names(page.paths)


def test_query_matches_every_word_of_name_or_day(shared: Path) -> None:
    assert names(list_notes("project IDEAS", shared_root=shared).paths) == ["Project Ideas.md"]
    assert names(list_notes("2026-10", shared_root=shared).paths) == ["meeting.md"]
    assert list_notes("meeting ideas", shared_root=shared).paths == []


def test_missing_root_is_empty(tmp_path: Path) -> None:
    assert list_notes(shared_root=tmp_path / "absent").paths == []


@pytest.mark.parametrize(("offset", "limit"), [(-1, 10), (0, 0), (0, 501)])
def test_rejects_invalid_paging(shared: Path, offset: int, limit: int) -> None:
    with pytest.raises(ValueError):
        list_notes(offset=offset, limit=limit, shared_root=shared)
