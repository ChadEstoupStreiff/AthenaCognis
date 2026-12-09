"""
Entry point of the run_python sandbox process: `python -I sandbox_guard.py <workdir>/main.py`.

Caps resources, then installs an audit hook (it cannot be removed) that blocks network access, new processes, native code
loading, writes outside the work folder and reads outside the work folder and the Python install,
then runs the user code. The value of a final expression is printed, like in a REPL.
Standalone on purpose: imports nothing from the app.
"""

import ast
import os
import resource
import sys
from collections.abc import Sequence

BLOCKED_PREFIXES = ("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn", "ctypes.", "winreg.")
BLOCKED_EVENTS = frozenset({"os.system", "os.fork", "os.forkpty", "os.kill", "os.killpg", "pty.spawn", "os.startfile"})
# subprocess stays importable (matplotlib, pandas import it); its process start is disabled instead.
BLOCKED_MODULES = frozenset({"ctypes", "_ctypes", "cffi", "_cffi_backend"})
PATH_EVENTS = frozenset(
    {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.chmod", "os.chown", "os.symlink", "os.link", "os.truncate", "os.utime"}
)
LISTING_EVENTS = frozenset({"os.listdir", "os.scandir", "glob.glob"})
SYSTEM_READ_ROOTS = ("/usr", "/lib", "/lib64", "/bin", "/etc", "/dev", "/proc", "/sys")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
WRITE_MODE_CHARS = frozenset("wax+")
SOURCE_NAME = "main.py"
CPU_LIMIT_SECONDS = 20
MEMORY_LIMIT_BYTES = 2 * 1024**3
FILE_SIZE_LIMIT_BYTES = 20 * 1024**2
OPEN_FILES_LIMIT = 256
ROOT_UID = 0


class SandboxViolation(PermissionError):
    """Raised by the audit hook for an operation the sandbox forbids."""


def real_path(path: object) -> str | None:
    """
    Resolve a path argument of an audit event

    Args:
        path (object): str, bytes, path-like, file descriptor or None (current folder)
    Returns:
        Optional[str]: absolute real path, None for file descriptors
    """
    if path is None:
        return os.path.realpath(os.getcwd())
    if isinstance(path, (str, bytes, os.PathLike)):
        return os.path.realpath(os.fsdecode(path))
    return None


def inside(path: str, roots: Sequence[str]) -> bool:
    """
    Tell whether a path is one of the roots or below one

    Args:
        path (str): absolute real path
        roots (Sequence[str]): absolute real folders
    Returns:
        bool: True when inside
    """
    return any(path == root or path.startswith(root.rstrip(os.sep) + os.sep) for root in roots)


def is_write(mode: object, flags: object) -> bool:
    """
    Tell whether an open event writes

    Args:
        mode (object): open mode text (or None)
        flags (object): os.open flags (or None)
    Returns:
        bool: True when the file is opened for writing
    """
    writes_by_mode = isinstance(mode, str) and bool(WRITE_MODE_CHARS & set(mode))
    return writes_by_mode or (isinstance(flags, int) and bool(flags & WRITE_FLAGS))


class Guard:
    """Audit hook enforcing the sandbox rules."""

    def __init__(self, workdir: str) -> None:
        """
        Prepare the allowed folders

        Args:
            workdir (str): folder the code may read and write
        Returns:
            None
        """
        self.write_roots = (os.path.realpath(workdir),)
        python_roots = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
        self.read_roots = self.write_roots + tuple(os.path.realpath(root) for root in (*python_roots, *SYSTEM_READ_ROOTS))

    def check_path(self, event: str, path: object, writes: bool) -> None:
        """
        Refuse a path outside the allowed folders

        Args:
            event (str): audit event name
            path (object): path argument
            writes (bool): whether the operation changes the file system
        Returns:
            None
        Raises:
            SandboxViolation: when the path is not allowed
        """
        resolved = real_path(path)
        if resolved is None:
            return
        if not inside(resolved, self.write_roots if writes else self.read_roots):
            raise SandboxViolation(f"Sandbox: {event} on '{resolved}' is not allowed.")

    def __call__(self, event: str, args: tuple[object, ...]) -> None:
        """
        Inspect one audit event

        Args:
            event (str): audit event name
            args (tuple[object, ...]): event arguments
        Returns:
            None
        Raises:
            SandboxViolation: when the event is forbidden
            ImportError: when a forbidden module is imported
        """
        if event == "import" and args and str(args[0]).split(".")[0] in BLOCKED_MODULES:
            raise ImportError(f"Sandbox: module '{args[0]}' is not available.")
        if event in BLOCKED_EVENTS or event.startswith(BLOCKED_PREFIXES):
            raise SandboxViolation(f"Sandbox: {event} is not allowed (no network, processes or native code).")
        if event == "open" and args:
            self.check_path(event, args[0], is_write(args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None))
        elif event in PATH_EVENTS:
            for path in args[:2] if event in ("os.rename", "os.symlink", "os.link") else args[:1]:
                self.check_path(event, path, writes=True)
        elif event in LISTING_EVENTS:
            self.check_path(event, args[0] if args else None, writes=False)


def limit_resources() -> None:
    """
    Cap CPU time, memory, file size, open files and (unprivileged, Linux) new processes

    Returns:
        None
    """
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT_SECONDS, CPU_LIMIT_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_SIZE_LIMIT_BYTES, FILE_SIZE_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (OPEN_FILES_LIMIT, OPEN_FILES_LIMIT))
    if not sys.platform.startswith("linux"):
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    if os.getuid() != ROOT_UID:
        resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))


def refuse_process_start(*args: object, **kwargs: object) -> None:
    """
    Stand-in for _posixsubprocess.fork_exec (which raises no audit event)

    Args:
        args (object): ignored
        kwargs (object): ignored
    Returns:
        None
    Raises:
        SandboxViolation: always
    """
    raise SandboxViolation("Sandbox: starting processes is not allowed.")


def disable_process_start() -> None:
    """
    Replace the low-level process start before any code can import subprocess

    Returns:
        None
    """
    try:
        import _posixsubprocess
    except ImportError:
        return
    _posixsubprocess.fork_exec = refuse_process_start  # type: ignore[assignment]


def split_final_expression(source: str) -> tuple[ast.Module, ast.Expression | None]:
    """
    Separate a trailing expression so its value can be printed

    Args:
        source (str): user code
    Returns:
        tuple[ast.Module, Optional[ast.Expression]]: statements before, and the final expression if any
    """
    tree = ast.parse(source, SOURCE_NAME)
    if not tree.body or not isinstance(tree.body[-1], ast.Expr):
        return tree, None
    last = tree.body.pop()
    return tree, ast.Expression(last.value)  # type: ignore[attr-defined]


def run(source: str) -> None:
    """
    Run user code as __main__, printing the value of a final expression

    Args:
        source (str): user code
    Returns:
        None
    """
    body, final = split_final_expression(source)
    namespace: dict[str, object] = {"__name__": "__main__"}
    exec(compile(body, SOURCE_NAME, "exec"), namespace)  # noqa: S102 - running user code is the point
    if final is None:
        return
    value = eval(compile(final, SOURCE_NAME, "eval"), namespace)
    if value is not None:
        print(repr(value))


def main() -> None:
    """
    Read the code, lock the process down, then run the code

    Returns:
        None
    """
    source_path = sys.argv[1]
    with open(source_path, encoding="utf-8") as source_file:
        source = source_file.read()
    sys.argv = [SOURCE_NAME]
    limit_resources()
    disable_process_start()
    sys.addaudithook(Guard(os.path.dirname(os.path.abspath(source_path))))
    run(source)


if __name__ == "__main__":
    main()
