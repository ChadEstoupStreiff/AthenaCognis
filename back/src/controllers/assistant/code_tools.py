"""
run_python tool: execute short Python snippets in a locked-down child process, for exact computation.

The child runs as "nobody" when the app runs as root (Docker), with an empty environment and a
temporary work folder; sandbox_guard.py then caps its resources and blocks network, processes and
file access outside that folder.

Library files picked by the model are copied (read-only) into `files/`; what the code writes into
`outputs/` (charts, tables) is saved into the library and returned as Markdown links.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

from controllers.assistant.read_tools import SHARED_ROOT, shared_file
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam

GUARD_SCRIPT = Path(__file__).with_name("sandbox_guard.py")
SOURCE_NAME = "main.py"
PYTHON_FLAGS = ("-I", "-B", "-X", "utf8")
WALL_TIMEOUT_SECONDS = 30.0
MAX_CODE_CHARS = 20000
MAX_STREAM_CHARS = 3500
ROOT_UID = 0
NOBODY_ID = 65534
SANDBOX_PATH = "/usr/local/bin:/usr/bin:/bin"
SINGLE_THREAD_VARIABLES = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")
TRUNCATION_MARK = "\n…[output truncated]"
INPUT_FOLDER = "files"
OUTPUT_FOLDER = "outputs"
LIBRARY_OUTPUT_FOLDER = "assistant"
MAX_INPUT_FILES = 5
MAX_INPUT_BYTES = 50 * 1024**2
MAX_OUTPUT_FILES = 5
MAX_OUTPUT_BYTES = 10 * 1024**2
OUTPUT_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".svg", ".csv", ".json", ".txt", ".md", ".xlsx"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".svg"})
OUTPUT_STAMP = "%H%M%S"
VIEWER_PREFIX = "/f/"


@dataclass(frozen=True)
class OutputFile:
    """File written by the code into outputs/."""

    name: str
    content: bytes


@dataclass(frozen=True)
class RunResult:
    """Outcome of one snippet."""

    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    outputs: tuple[OutputFile, ...] = field(default=())
    skipped_outputs: tuple[str, ...] = field(default=())


def sandbox_environment(workdir: Path) -> dict[str, str]:
    """
    Build the minimal environment of the child (no app secrets)

    Args:
        workdir (Path): child work folder, also its home
    Returns:
        dict[str, str]: environment variables
    """
    environment = {"PATH": SANDBOX_PATH, "HOME": str(workdir), "LANG": "C.UTF-8", "MPLBACKEND": "Agg"}
    environment.update({name: "1" for name in SINGLE_THREAD_VARIABLES})
    return environment


def clip(text: str) -> str:
    """
    Keep the start of a long output

    Args:
        text (str): stdout or stderr
    Returns:
        str: clipped text
    """
    return text if len(text) <= MAX_STREAM_CHARS else text[:MAX_STREAM_CHARS] + TRUNCATION_MARK


def prepare_workdir(workdir: Path, code: str, inputs: Sequence[Path]) -> Path:
    """
    Write the code, copy the input files and create the outputs folder

    Args:
        workdir (Path): empty work folder
        code (str): Python source
        inputs (Sequence[Path]): library files to copy into files/
    Returns:
        Path: source file
    """
    source = workdir / SOURCE_NAME
    source.write_text(code, encoding="utf-8")
    (workdir / INPUT_FOLDER).mkdir()
    outputs = workdir / OUTPUT_FOLDER
    outputs.mkdir()
    for path in inputs:
        shutil.copyfile(path, workdir / INPUT_FOLDER / path.name)
    if os.getuid() == ROOT_UID:
        for owned in (workdir, source, outputs):
            os.chown(owned, NOBODY_ID, NOBODY_ID)
    return source


def collect_outputs(folder: Path) -> tuple[tuple[OutputFile, ...], tuple[str, ...]]:
    """
    Read the files the code left in outputs/

    Args:
        folder (Path): outputs folder
    Returns:
        tuple[tuple[OutputFile, ...], tuple[str, ...]]: kept files, and names skipped (type, size, count)
    """
    kept: list[OutputFile] = []
    skipped: list[str] = []
    for path in sorted(folder.iterdir()):
        allowed = path.is_file() and not path.is_symlink() and path.suffix.lower() in OUTPUT_SUFFIXES
        if not allowed or path.stat().st_size > MAX_OUTPUT_BYTES or len(kept) >= MAX_OUTPUT_FILES:
            skipped.append(path.name)
            continue
        kept.append(OutputFile(path.name, path.read_bytes()))
    return tuple(kept), tuple(skipped)


def run_snippet(code: str, inputs: Sequence[Path] = (), timeout: float = WALL_TIMEOUT_SECONDS) -> RunResult:
    """
    Run Python code in a fresh, limited child process with its own work folder

    Args:
        code (str): Python source
        inputs (Sequence[Path]): library files copied into files/
        timeout (float): wall-clock seconds before the child is killed
    Returns:
        RunResult: exit code, outputs, files written to outputs/, and whether it timed out
    """
    with tempfile.TemporaryDirectory(prefix="run_python_") as folder:
        workdir = Path(folder)
        source = prepare_workdir(workdir, code, inputs)
        drop_root = os.getuid() == ROOT_UID
        command = [sys.executable, *PYTHON_FLAGS, str(GUARD_SCRIPT), str(source)]
        try:
            completed = subprocess.run(
                command,
                check=False,
                cwd=workdir,
                env=sandbox_environment(workdir),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout,
                user=NOBODY_ID if drop_root else None,
                group=NOBODY_ID if drop_root else None,
                extra_groups=[] if drop_root else None,
            )
        except subprocess.TimeoutExpired as expired:
            return RunResult(None, decode(expired.stdout), decode(expired.stderr), True)
        outputs, skipped = collect_outputs(workdir / OUTPUT_FOLDER)
        return RunResult(completed.returncode, completed.stdout, completed.stderr, False, outputs, skipped)


def decode(output: bytes | str | None) -> str:
    """
    Turn partial output of a killed child into text

    Args:
        output (Optional[Union[bytes, str]]): captured output
    Returns:
        str: text
    """
    if output is None:
        return ""
    return output.decode("utf-8", errors="replace") if isinstance(output, bytes) else output


def save_outputs(outputs: Sequence[OutputFile]) -> list[str]:
    """
    Store output files in today's library folder

    Args:
        outputs (Sequence[OutputFile]): files written by the code
    Returns:
        list[str]: one Markdown line per file (images embedded, others linked)
    """
    today = date.today().isoformat()
    folder = SHARED_ROOT / today / LIBRARY_OUTPUT_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime(OUTPUT_STAMP)
    lines = []
    for output in outputs:
        name = f"{stamp}_{output.name}"
        (folder / name).write_bytes(output.content)
        url = f"{VIEWER_PREFIX}{today}/{LIBRARY_OUTPUT_FOLDER}/{quote(name)}"
        embed = "!" if Path(name).suffix.lower() in IMAGE_SUFFIXES else ""
        lines.append(f"{embed}[{output.name}]({url})")
    return lines


def format_run(result: RunResult, saved: Sequence[str] = ()) -> str:
    """
    Write the outcome of a snippet for the model

    Args:
        result (RunResult): outcome
        saved (Sequence[str]): Markdown lines of the saved output files
    Returns:
        str: status line, stdout, stderr and saved files
    """
    if result.timed_out:
        status = f"Timed out after {WALL_TIMEOUT_SECONDS:g} s (killed)."
    else:
        status = f"Exit code {result.exit_code}."
    parts = [status]
    if result.stdout:
        parts.append(f"stdout:\n{clip(result.stdout.rstrip())}")
    if result.stderr:
        parts.append(f"stderr:\n{clip(result.stderr.rstrip())}")
    if saved:
        parts.append("Saved to the library; copy these Markdown lines into your answer to show them:\n" + "\n".join(saved))
    if result.skipped_outputs:
        parts.append(f"Not saved (type, size or count limit): {', '.join(result.skipped_outputs)}")
    if not result.stdout and not result.stderr and not saved:
        parts.append("(no output: print the values you need)")
    return "\n\n".join(parts)


def input_files(paths: Sequence[str]) -> list[Path]:
    """
    Resolve and check the library files to copy into the sandbox

    Args:
        paths (Sequence[str]): library paths
    Returns:
        list[Path]: files
    Raises:
        ToolError: when too many, too big, unknown or with clashing names
    """
    if len(paths) > MAX_INPUT_FILES:
        raise ToolError(f"At most {MAX_INPUT_FILES} files per call.")
    files = [shared_file(path) for path in paths]
    names = [file.name for file in files]
    if len(set(names)) != len(names):
        raise ToolError("Two files share a name; pass them in separate calls.")
    too_big = [file.name for file in files if file.stat().st_size > MAX_INPUT_BYTES]
    if too_big:
        raise ToolError(f"Files over {MAX_INPUT_BYTES // 1024**2} MB: {', '.join(too_big)}.")
    return files


def run_python(args: ToolArgs) -> str:
    """
    Run a Python snippet (with optional library files) and return its output and saved files

    Args:
        args (ToolArgs): code, files
    Returns:
        str: exit status, stdout, stderr and saved output files
    Raises:
        ToolError: when the code is too long or a file is refused
    """
    code = args.required_text("code")
    if len(code) > MAX_CODE_CHARS:
        raise ToolError(f"Code too long ({len(code)} characters, maximum {MAX_CODE_CHARS}).")
    result = run_snippet(code, input_files(args.strings("files")))
    return format_run(result, save_outputs(result.outputs) if result.outputs else [])


CODE_TOOLS = (
    Tool(
        "run_python",
        "Run Python 3 code for exact computation (arithmetic, dates, statistics, unit conversion, data analysis) "
        "and charts. Use it instead of computing in your head. Each call starts fresh with the standard library "
        "and installed packages (numpy, pandas, sympy, matplotlib); no network. "
        f"Library files given in 'files' are readable as {INPUT_FOLDER}/<name>. "
        f"Files written to {OUTPUT_FOLDER}/ (e.g. plt.savefig('{OUTPUT_FOLDER}/chart.png'), CSV tables) are saved to "
        "the library and returned as Markdown to put in your answer. "
        f"print() what you need; the value of a final expression is printed too. Time limit {WALL_TIMEOUT_SECONDS:g} s.",
        run_python,
        (
            ToolParam("code", "string", "complete Python source", required=True),
            ToolParam("files", "string[]", f"library file paths to analyze (at most {MAX_INPUT_FILES}), from search_files"),
        ),
        group="code",
    ),
)
