"""R data ingestion (.rda/.RData/.rds) via pyreadr, without R installed.

Spec: specs/ai-robotix-hackathon-ae1.5-rdata.md
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

import pandas as pd
import pyreadr

from reviewer.evidence.tables import IngestResult, describe_frame
from reviewer.schemas import Chunk, Location


def _has_real_rownames(df: pd.DataFrame) -> bool:
    if isinstance(df.index, pd.RangeIndex):
        return False
    default = [str(i) for i in range(1, len(df) + 1)]
    return [str(v) for v in df.index] != default


def ingest_rdata(root: Path, rel_path: str) -> IngestResult:
    """One chunk per data-frame object. Never raises on bad input."""
    result = IngestResult(file=rel_path)
    try:
        objects = pyreadr.read_r(str(Path(root) / rel_path))
    except Exception as exc:  # noqa: BLE001
        result.errors.append(f"{rel_path}: {exc}")
        return result
    for name, df in objects.items():
        try:
            obj = name if name is not None else PurePosixPath(rel_path).stem
            if _has_real_rownames(df):
                df = df.reset_index(names="rownames")
            else:
                df = df.reset_index(drop=True)
            loc = Location(file=rel_path, obj=str(obj))
            text, meta = describe_frame(df, loc.render())
            meta["object"] = str(obj)
            result.chunks.append(
                Chunk(id=loc.to_id(), kind="rdata", location=loc, text=text, meta=meta)
            )
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"{rel_path} object {name}: {exc}")
    if not objects:
        result.errors.append(f"{rel_path}: no data frames found")
    return result
