"""Temporary Markdown files: create_temp_file, save_temp_file_to_library, cleanup."""

import os
import time
from pathlib import Path

import pytest

from controllers.assistant import scratch_tools
from controllers.assistant.registry import ToolArgs, ToolError

OLD_SECONDS = (scratch_tools.TEMP_FILE_DAYS + 1) * scratch_tools.SECONDS_PER_DAY


def test_create_temp_file_writes_hidden_markdown(assistant_env: Path) -> None:
    """
    Write the content in a hidden folder, with a safe ".md" name, readable as a library file

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    result = scratch_tools.create_temp_file(ToolArgs({"name": "Notes: Alice.md", "content": "# Hi\n\nText"}))
    path = Path(str(result["path"]))
    assert path.name == "Notes- Alice.md"
    assert path.read_text(encoding="utf-8") == "# Hi\n\nText\n"
    assert (assistant_env / scratch_tools.ASSISTANT_FILES_FOLDER) in path.parents
    assert scratch_tools.temp_file(str(path)) == path.resolve()


def test_same_name_twice_gives_two_files(assistant_env: Path) -> None:
    """
    Keep both files when two are created with the same name

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    first = scratch_tools.create_temp_file(ToolArgs({"name": "Minutes", "content": "one"}))
    second = scratch_tools.create_temp_file(ToolArgs({"name": "Minutes", "content": "two"}))
    assert first["path"] != second["path"]


def test_create_temp_file_refuses_bad_input(assistant_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Refuse an unusable name and a too long content

    Args:
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    with pytest.raises(ToolError):
        scratch_tools.create_temp_file(ToolArgs({"name": "///", "content": "x"}))
    monkeypatch.setattr(scratch_tools, "MAX_TEMP_FILE_CHARS", 3)
    with pytest.raises(ToolError, match="split"):
        scratch_tools.create_temp_file(ToolArgs({"name": "big", "content": "four"}))


def test_old_temp_files_are_purged(assistant_env: Path) -> None:
    """
    Remove temporary files older than the retention period, keep recent ones

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    old = Path(str(scratch_tools.create_temp_file(ToolArgs({"name": "old", "content": "x"}))["path"]))
    recent = Path(str(scratch_tools.create_temp_file(ToolArgs({"name": "new", "content": "y"}))["path"]))
    past = time.time() - OLD_SECONDS
    os.utime(old.parent, (past, past))
    assert scratch_tools.purge_old_temp_files() == 1
    assert not old.exists() and recent.exists()


def test_save_temp_file_to_library(assistant_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Copy a temporary file into today's library folder, refuse duplicates and non-temporary sources

    Args:
        assistant_env (Path): library root
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch
    Returns:
        None
    """
    registered: list[Path] = []
    monkeypatch.setattr(scratch_tools, "register_new_file", registered.append)
    temp = str(scratch_tools.create_temp_file(ToolArgs({"name": "Report", "content": "body"}))["path"])
    saved = scratch_tools.save_temp_file_to_library(ToolArgs({"path": temp, "folder": "meetings"}))
    target = Path(str(saved["path"]))
    assert (target.name, target.parent.name) == ("Report.md", "meetings")
    assert target.read_text(encoding="utf-8") == "body\n" and registered == [target]
    with pytest.raises(ToolError, match="already exists"):
        scratch_tools.save_temp_file_to_library(ToolArgs({"path": temp, "folder": "meetings"}))
    with pytest.raises(ToolError, match="not a temporary file"):
        scratch_tools.save_temp_file_to_library(ToolArgs({"path": str(target)}))
