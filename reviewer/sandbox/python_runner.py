"""Run model-written Python in a subprocess with a timeout, a workdir and guards.

Spec: specs/ai-robotix-hackathon-het.1-python-sandbox.md

The guards (audit hook) protect against accidents in analysis code: writing into the
paper folder, network access, spawning processes. They are not a security boundary.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TIMEOUT = 120.0
MAX_OUTPUT_CHARS = 10_000
MEMORY_LIMIT_BYTES = 4 * 1024**3

BOOTSTRAP = r'''
import os, sys, runpy
_roots = [os.path.realpath(os.environ[k]) for k in ("PAPER_DIR", "EXT_DIR") if os.environ.get(k)]
def _inside(p):
    try:
        if isinstance(p, int):
            return False
        p = os.path.realpath(os.fsdecode(p))
    except Exception:
        return False
    return any(p == r or p.startswith(r + os.sep) for r in _roots)
_BLOCKED = {"socket.connect", "socket.getaddrinfo", "socket.bind", "urllib.Request",
            "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn",
            "os.fork", "os.forkpty"}
_PATH_EVENTS = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "shutil.rmtree",
                "os.replace", "os.truncate", "os.link", "os.symlink"}
_WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
def _hook(event, args):
    if event in _BLOCKED:
        raise PermissionError(f"sandbox: {event} is not allowed (no network or subprocesses)")
    if event == "open" and args:
        path, mode, flags = (list(args) + [None, None, None])[:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                  (isinstance(flags, int) and flags & _WRITE)
        if writing and path is not None and _inside(path):
            raise PermissionError(f"sandbox: the paper folder is read-only: {path}")
    elif event in _PATH_EVENTS and args:
        if any(_inside(a) for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))):
            raise PermissionError(f"sandbox: the paper folder is read-only ({event})")
sys.addaudithook(_hook)
_script = sys.argv[1]
sys.argv = [_script]
runpy.run_path(_script, run_name="__main__")
'''


@dataclass
class RunResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    seconds: float
    script: Path

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head
    cut = len(text) - head - tail
    return f"{text[:head]}\n[… {cut} characters truncated …]\n{text[-tail:]}"


def _script_path(workdir: Path, name: str) -> Path:
    path = workdir / f"{name}.py"
    n = 2
    while path.exists():
        path = workdir / f"{name}_{n}.py"
        n += 1
    return path


def _limits() -> None:  # runs in the child before exec (POSIX)
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
    except Exception:  # noqa: BLE001
        pass


def run_python(code: str, workdir: Path, paper_dir: Path, *, name: str = "step",
               timeout: float = DEFAULT_TIMEOUT, ext_dir: Path | None = None) -> RunResult:
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    script = _script_path(workdir, name)
    script.write_text(code, encoding="utf-8")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(workdir),
        "PAPER_DIR": str(Path(paper_dir).resolve()),
        "MPLBACKEND": "Agg",
        "PYTHONHASHSEED": "0",
        "PYTHONIOENCODING": "utf-8",
        "OMP_NUM_THREADS": "1",
    }
    if ext_dir is not None and Path(ext_dir).is_dir():  # spec 8en.3: fetched files, read-only
        env["EXT_DIR"] = str(Path(ext_dir).resolve())
    posix = os.name == "posix"
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", BOOTSTRAP, str(script)],
            cwd=workdir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, start_new_session=posix,
            preexec_fn=_limits if posix else None,
        )
    except OSError as e:
        return RunResult(-1, "", f"could not start Python: {e}", False, 0.0, script)
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            if posix:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            pass
        out, err = proc.communicate()
    seconds = round(time.monotonic() - t0, 3)
    dec = lambda b: truncate((b or b"").decode("utf-8", errors="replace"))  # noqa: E731
    return RunResult(None if timed_out else proc.returncode, dec(out), dec(err),
                     timed_out, seconds, script)
