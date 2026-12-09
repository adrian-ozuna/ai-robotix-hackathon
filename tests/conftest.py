import shutil
from pathlib import Path

import pymupdf
import pytest

FIXTURES = Path(__file__).parent / "fixtures"

STARTER = Path(__file__).resolve().parents[1] / "papers/ai-robotix-hackathon/AI_Robotix_Hackathon_Papers"
STARTER_PAPERS = sorted(p for p in STARTER.glob("0*") if p.is_dir()) if STARTER.is_dir() else []

needs_starter = pytest.mark.skipif(not STARTER_PAPERS, reason="starter papers not present")


@pytest.fixture
def starter_papers() -> list[Path]:
    if not STARTER_PAPERS:
        pytest.skip("starter papers not present")
    return STARTER_PAPERS


@pytest.fixture
def fake_paper(tmp_path):
    root = tmp_path / "fake_paper"
    (root / "data").mkdir(parents=True)
    (root / "code").mkdir()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "We observed a strong effect (n = 40).")
    page.insert_text((72, 300), "Table 1. Summary of results")
    doc.save(root / "paper.pdf")
    (root / "README.md").write_text("# Fake paper\nData in data/.\n")
    (root / "data/results.csv").write_text("group,n\nA,20\nB,20\n")
    shutil.copy(FIXTURES / "analysis.R", root / "code/analysis.R")
    (root / "figure.png").write_bytes(b"\x89PNG\r\n")
    return root


@pytest.fixture(autouse=True)
def fake_llm(tmp_path_factory):
    """No test reaches the API: the shared gateway uses an offline fake client."""
    from fake_llm import FakeAnthropic

    from reviewer.config import Config
    from reviewer.llm.gateway import Gateway, set_gateway

    client = FakeAnthropic()
    set_gateway(Gateway(Config(cache_dir=tmp_path_factory.mktemp("cache"), fetch=False), client=client))
    yield client
    set_gateway(None)
