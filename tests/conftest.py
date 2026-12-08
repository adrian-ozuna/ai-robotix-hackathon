from pathlib import Path

import pytest

STARTER = Path(__file__).resolve().parents[1] / "papers/ai-robotix-hackathon/AI_Robotix_Hackathon_Papers"
STARTER_PAPERS = sorted(p for p in STARTER.glob("0*") if p.is_dir()) if STARTER.is_dir() else []

needs_starter = pytest.mark.skipif(not STARTER_PAPERS, reason="starter papers not present")


@pytest.fixture
def starter_papers() -> list[Path]:
    if not STARTER_PAPERS:
        pytest.skip("starter papers not present")
    return STARTER_PAPERS
