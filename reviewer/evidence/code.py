"""Line-range chunks for code, text and README files.

Spec: specs/ai-robotix-hackathon-ae1.6-code-ingestion.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from reviewer.evidence.tables import IngestResult
from reviewer.schemas import Chunk, Location

MAX_LINES_PER_CHUNK = 60
MAX_FILE_BYTES = 2_000_000
_BLANK_LOOKBACK = 20


def split_lines(lines: list[str], max_lines: int = MAX_LINES_PER_CHUNK) -> list[tuple[int, int]]:
    """1-based inclusive ranges covering every line once, preferring blank-line breaks."""
    n = len(lines)
    ranges: list[tuple[int, int]] = []
    s = 1
    while s <= n:
        end = min(s + max_lines - 1, n)
        if end < n:
            for i in range(end, max(s, end - _BLANK_LOOKBACK + 1) - 1, -1):
                if not lines[i - 1].strip():
                    end = i
                    break
        ranges.append((s, end))
        s = end + 1
    return ranges


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _load_lines(path: Path) -> list[str]:
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"too large ({len(data)} bytes)")
    if b"\x00" in data:
        raise ValueError("binary file")
    return _decode(data).splitlines()


def read_lines(root: Path, rel_path: str, start: int, end: int) -> str:
    """Exact text of lines start..end (1-based, inclusive)."""
    lines = _load_lines(Path(root) / rel_path)
    return "\n".join(lines[start - 1:end])


def ingest_lines(root: Path, rel_path: str, kind: Literal["code", "text_file"]) -> IngestResult:
    """Chunk a code/text file into line ranges. Never raises on bad input."""
    result = IngestResult(file=rel_path)
    try:
        lines = _load_lines(Path(root) / rel_path)
    except Exception as exc:  # noqa: BLE001
        result.errors.append(f"{rel_path}: {exc}")
        return result
    for a, b in split_lines(lines):
        loc = Location(file=rel_path, line_start=a, line_end=b)
        result.chunks.append(
            Chunk(
                id=loc.to_id(),
                kind=kind,
                location=loc,
                text="\n".join(lines[a - 1:b]),
                meta={"n_lines": len(lines)},
            )
        )
    return result
