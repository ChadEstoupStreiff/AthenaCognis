"""run_python sandbox: results, limits and blocked operations."""

from pathlib import Path

import pytest

from controllers.assistant import code_tools
from controllers.assistant.registry import ToolArgs, ToolError, execute

SHORT_TIMEOUT_SECONDS = 2.0


def run(code: str, files: list[str] | None = None) -> str:
    """
    Run a snippet through the tool

    Args:
        code (str): Python source
        files (Optional[list[str]]): library files to copy in
    Returns:
        str: tool result
    """
    return code_tools.run_python(ToolArgs({"code": code, "files": files or []}))


def test_exact_arithmetic() -> None:
    """
    Print results and the value of a final expression

    Returns:
        None
    """
    result = run("from fractions import Fraction\nprint(2**100)\nFraction(1, 3) + Fraction(1, 6)")
    assert "Exit code 0." in result
    assert "1267650600228229401496703205376" in result
    assert "Fraction(1, 2)" in result


def test_error_shows_traceback() -> None:
    """
    Report a failing snippet with its traceback

    Returns:
        None
    """
    result = run("1 / 0")
    assert "Exit code 1." in result and "ZeroDivisionError" in result


def test_timeout_kills_the_child() -> None:
    """
    Kill a snippet that runs too long

    Returns:
        None
    """
    result = code_tools.run_snippet("while True:\n    pass", timeout=SHORT_TIMEOUT_SECONDS)
    assert result.timed_out


@pytest.mark.parametrize(
    "code",
    [
        "import socket\nsocket.create_connection(('example.org', 80))",
        "import urllib.request\nurllib.request.urlopen('http://example.org')",
        "import subprocess\nsubprocess.run(['ls'])",
        "import os\nos.system('ls')",
        "import ctypes",
    ],
)
def test_network_processes_and_native_code_are_blocked(code: str) -> None:
    """
    Block network access, new processes and native code loading

    Args:
        code (str): forbidden snippet
    Returns:
        None
    """
    result = run(code)
    assert "Exit code 1." in result
    assert "Sandbox" in result


def test_files_outside_the_work_folder_are_blocked(tmp_path: Path) -> None:
    """
    Block reading and listing outside the work folder, allow files inside it

    Args:
        tmp_path (Path): temporary folder outside the sandbox
    Returns:
        None
    """
    secret = tmp_path / "secret.txt"
    secret.write_text("password")
    assert "Sandbox" in run(f"open({str(secret)!r}).read()")
    assert "Sandbox" in run(f"import os\nos.listdir({str(tmp_path)!r})")
    assert "Sandbox" in run(f"open({str(tmp_path / 'new.txt')!r}, 'w')")
    inside = run("open('data.txt', 'w').write('ok')\nopen('data.txt').read()")
    assert "'ok'" in inside


def test_installed_packages_import() -> None:
    """
    Allow importing installed packages from the Python install

    Returns:
        None
    """
    numpy = pytest.importorskip("numpy")
    assert numpy is not None
    assert "6.0" in run("import numpy as np\nprint(np.array([1.5, 2.5, 2.0]).sum())")


def test_too_long_code_is_an_error() -> None:
    """
    Refuse oversized code as a failed call

    Returns:
        None
    """
    outcome = execute({"run_python": code_tools.CODE_TOOLS[0]}, "run_python", {"code": "x" * (code_tools.MAX_CODE_CHARS + 1)})
    assert not outcome.ok and "too long" in outcome.result


def test_library_files_in_and_charts_out(assistant_env: Path) -> None:
    """
    Read a library file from files/, save outputs/ into the library as Markdown links

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    data = assistant_env / "2026-01-01" / "data.csv"
    data.parent.mkdir(parents=True)
    data.write_text("x,y\n1,2\n2,4\n")
    code = (
        "import csv\n"
        "rows = list(csv.DictReader(open('files/data.csv')))\n"
        "open('outputs/total.csv', 'w').write(str(sum(int(r['y']) for r in rows)))\n"
        "open('outputs/run.exe', 'w').write('no')\n"
        "len(rows)"
    )
    result = run(code, files=[str(data)])
    assert "Exit code 0." in result and "\n2" in result
    saved = list((assistant_env).glob("*/assistant/*_total.csv"))
    assert len(saved) == 1 and saved[0].read_text() == "6"
    assert f"[total.csv](/f/{saved[0].parent.parent.name}/assistant/{saved[0].name})" in result
    assert "Not saved (type, size or count limit): run.exe" in result


def test_chart_is_embedded(assistant_env: Path) -> None:
    """
    Save a matplotlib chart and return it as an embedded image

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    pytest.importorskip("matplotlib")
    result = run("import matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\nplt.savefig('outputs/chart.png')")
    assert "Exit code 0." in result, result
    assert "![chart.png](/f/" in result


def test_input_files_are_checked(assistant_env: Path) -> None:
    """
    Refuse files outside the library and same-name files

    Args:
        assistant_env (Path): library root
    Returns:
        None
    """
    first = assistant_env / "a" / "data.csv"
    second = assistant_env / "b" / "data.csv"
    for path in (first, second):
        path.parent.mkdir(parents=True)
        path.write_text("x")
    with pytest.raises(ToolError, match="share a name"):
        run("1", files=[str(first), str(second)])
    with pytest.raises(ToolError):
        run("1", files=["/etc/passwd"])
