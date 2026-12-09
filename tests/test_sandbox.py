import time

from reviewer.sandbox.python_runner import run_python, truncate


def _run(tmp_path, code, **kw):
    paper = tmp_path / "paper"
    paper.mkdir(exist_ok=True)
    (paper / "data.csv").write_text("a,b\n1,2\n")
    return run_python(code, tmp_path / "work", paper, **kw)


def test_ok_and_saved(tmp_path):
    r = _run(tmp_path, "print(1+1)")
    assert r.ok and r.stdout.strip() == "2"
    assert r.script.name == "step.py" and r.script.read_text() == "print(1+1)"
    r2 = _run(tmp_path, "print(3)")
    assert r2.script.name == "step_2.py"


def test_error(tmp_path):
    r = _run(tmp_path, "raise ValueError('x')")
    assert not r.ok and r.exit_code != 0 and "ValueError" in r.stderr


def test_timeout(tmp_path):
    t0 = time.monotonic()
    r = _run(tmp_path, "print('start', flush=True)\nwhile True: pass", timeout=1)
    assert r.timed_out and r.exit_code is None and not r.ok
    assert time.monotonic() - t0 < 5
    assert "start" in r.stdout


def test_reads_paper_dir(tmp_path):
    r = _run(tmp_path, "import os\nprint(open(os.environ['PAPER_DIR'] + '/data.csv').read())")
    assert r.ok and "a,b" in r.stdout


def test_paper_dir_read_only(tmp_path):
    r = _run(tmp_path, "import os\nopen(os.environ['PAPER_DIR'] + '/new.txt', 'w').write('x')")
    assert not r.ok and "PermissionError" in r.stderr
    assert not (tmp_path / "paper/new.txt").exists()
    r = _run(tmp_path, "import os\nos.remove(os.environ['PAPER_DIR'] + '/data.csv')")
    assert not r.ok and (tmp_path / "paper/data.csv").exists()
    r = _run(tmp_path, "open('local.txt', 'w').write('ok')\nprint(open('local.txt').read())")
    assert r.ok and r.stdout.strip() == "ok"


def test_no_network(tmp_path):
    r = _run(tmp_path, "import socket\nsocket.create_connection(('example.com', 80), timeout=2)")
    assert not r.ok and "PermissionError" in r.stderr


def test_no_subprocess(tmp_path):
    r = _run(tmp_path, "import subprocess\nsubprocess.run(['ls'])")
    assert not r.ok and "PermissionError" in r.stderr


def test_env_clean(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    r = _run(tmp_path, "import os\nprint('ANTHROPIC_API_KEY' in os.environ)")
    assert r.ok and r.stdout.strip() == "False"


def test_truncation(tmp_path):
    r = _run(tmp_path, "print('x' * 50000)")
    assert "characters truncated" in r.stdout and len(r.stdout) < 10_200
    assert truncate("abc", 10) == "abc"
