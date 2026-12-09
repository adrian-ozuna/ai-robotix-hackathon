import re
from pathlib import Path

import pytest

from reviewer.config import ENV_VARS, Config, load_config

ROOT = Path(__file__).resolve().parents[1]


def test_defaults_with_no_env():
    assert load_config(env={}) == Config()


def test_env_overrides_and_types():
    cfg = load_config(env={
        "FAST_MODEL": "claude-sonnet-5-5",
        "LLM_CONCURRENCY": "8",
        "LLM_TIMEOUT": "30",
        "REVIEWER_CACHE_DIR": "/tmp/x",
        "REVIEW_EFFORT": "",  # empty keeps the default
    })
    assert cfg.fast_model == "claude-sonnet-5-5"
    assert cfg.llm_concurrency == 8
    assert cfg.llm_timeout == 30.0
    assert cfg.cache_dir == Path("/tmp/x")
    assert cfg.review_effort == Config().review_effort


@pytest.mark.parametrize("var,value", [
    ("REVIEW_EFFORT", "huge"), ("LLM_CONCURRENCY", "0"), ("LLM_TIMEOUT", "abc"),
])
def test_invalid_values_name_the_variable(var, value):
    with pytest.raises(ValueError):
        load_config(env={var: value})


def test_env_example_lists_every_variable():
    text = (ROOT / ".env.example").read_text()
    listed = set(re.findall(r"^(?:# )?([A-Z_]+)=", text, flags=re.M))
    assert set(ENV_VARS.values()) | {"ANTHROPIC_API_KEY"} <= listed
    assert set(ENV_VARS) == {f for f in Config.__dataclass_fields__}


def test_no_other_env_reads_in_package():
    # Only reviewer/config.py reads the environment. The sandbox passes PATH to the child, and
    # the reproduction module only mentions os.environ["PAPER_DIR"] in code and prompts run
    # inside the sandbox.
    allowed = {"config.py", "python_runner.py", "reproduce.py"}
    for path in (ROOT / "reviewer").rglob("*.py"):
        if path.name in allowed:
            continue
        assert not re.search(r"os\.environ|getenv\(", path.read_text()), path
