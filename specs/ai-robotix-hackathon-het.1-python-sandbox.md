# Spec: Python sandbox runner

- **Beads ID:** `ai-robotix-hackathon-het.1` (file name: `specs/ai-robotix-hackathon-het.1-python-sandbox.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Architecture:** `notes/architecture.md` § 3 Reproduction agent
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Run model-written Python in a separate process. The run has a timeout, its own working directory, the paper folder as read-only input, captured and truncated output, and no network. This is the execution layer under the reproduction agent (`het.3`). It is also the layer that reruns the saved scripts (`het.4`).

## 2. Scope
**In:**
- A `run_python` function with a timeout.
- Kill of the whole process group on timeout.
- A memory limit.
- Write, network and subprocess guards (an audit hook installed by a bootstrap).
- Output truncation.
- Saving each executed script into the working directory.

**Out:**
- An R runner (`het.2`).
- Agent tools and the loop (`het.3`).
- OS-level isolation such as containers or namespaces.

The guards are best-effort protection against accidents in model-written analysis code. They are not a security boundary against hostile code. The README must say so.

## 3. Interfaces
```python
# reviewer/sandbox/python_runner.py
DEFAULT_TIMEOUT = 120.0      # seconds per run
MAX_OUTPUT_CHARS = 10_000    # per stream, after truncation
MEMORY_LIMIT_BYTES = 4 * 1024**3

@dataclass
class RunResult:
    exit_code: int | None    # None when killed by timeout
    stdout: str              # truncated
    stderr: str              # truncated
    timed_out: bool
    seconds: float
    script: Path             # the saved script that was run
    @property
    def ok(self) -> bool     # exit_code == 0 and not timed_out

def run_python(code: str, workdir: Path, paper_dir: Path, *, name: str = "step",
               timeout: float = DEFAULT_TIMEOUT) -> RunResult
def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str
```

## 4. Behavior
- **Script.** `workdir` is created if missing. The code is written to `workdir/<name>.py`. If that name exists, `_2`, `_3` and so on are appended, so no script is overwritten.
- **Command.** `sys.executable -I -c BOOTSTRAP <script>`, with `cwd=workdir`.
  - The environment contains only `PATH`, `HOME=workdir`, `PAPER_DIR=<absolute paper_dir>`, `MPLBACKEND=Agg`, `PYTHONHASHSEED=0`, `PYTHONIOENCODING=utf-8`, and `OMP_NUM_THREADS=1`.
  - No API keys are passed, since the environment is not inherited.
- **Bootstrap.** It installs a `sys.addaudithook` and then runs the script with `runpy.run_path(script, run_name="__main__")`, with `sys.argv` set to `[script]`. The hook raises `PermissionError` on:
  - `open` with a write, append, create or truncate mode (or flags) on a path under `PAPER_DIR`;
  - `os.remove`, `os.rename`, `os.rmdir`, `os.mkdir`, `os.chmod` and `shutil.rmtree` on paths under `PAPER_DIR`;
  - `socket.connect`, `socket.getaddrinfo`, `socket.bind` and `urllib.Request` (no network);
  - `subprocess.Popen`, `os.system`, `os.exec`, `os.posix_spawn`, `os.spawn` and `os.fork` (no escaping the hook).
- **Limits.**
  - On POSIX the child starts in its own session, with `RLIMIT_AS` set to `MEMORY_LIMIT_BYTES` where supported (errors are ignored).
  - On timeout the whole process group is killed. The result has `timed_out=True` and `exit_code=None`, and whatever output was produced is kept.
- **Output.** stdout and stderr are decoded as UTF-8 with replacement. `truncate` keeps the first 70% and the last 30% of the limit, joined by `\n[… N characters truncated …]\n`.
- **Errors.** `run_python` never raises for script errors. They come back as a non-zero `exit_code` with the traceback in `stderr`. Failing to start the interpreter returns `exit_code=-1`, with the error in `stderr`.

## 5. Dependencies
- `4g6.1` (package scaffold). Standard library only.

## 6. Acceptance criteria
- [ ] Timeouts, errors and outputs are captured, and scripts are saved in the working directory.
- [ ] Writing into `PAPER_DIR` and opening a socket both fail inside the sandbox. Reading `PAPER_DIR` works.
- [ ] Offline unit tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_sandbox.py` | `print(1+1)` | ok, stdout `2`, script saved as `step.py` |
| | two runs with the same name | `step.py` and `step_2.py` |
| | `raise ValueError("x")` | exit code ≠ 0, `ValueError` in stderr |
| | `while True: pass`, timeout 1 s | `timed_out`, returns in < 5 s |
| | read a file under `PAPER_DIR` | contents printed |
| | write under `PAPER_DIR` | `PermissionError`, file not created |
| | `socket.create_connection(("example.com", 80))` | blocked: `PermissionError` |
| | `subprocess.run(["ls"])` | blocked |
| | huge output | truncated with the marker |
| | the environment | `ANTHROPIC_API_KEY` is absent |

## 8. Open questions
- None.
