"""Tabular ingestion: one chunk per CSV/TSV file or spreadsheet sheet.

Spec: specs/ai-robotix-hackathon-ae1.4-tables.md
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.api import types as ptypes
from pydantic import BaseModel, Field

from reviewer.schemas import Chunk, Location

HEADER_SCAN_ROWS = 20
FULL_MAX_ROWS = 50
MAX_SHOWN_COLS = 40
SAMPLE_ROWS = 10
MAX_LISTED_COLS = 200
CELL_WIDTH = 60
_EXCEL = {".xlsx", ".xlsm", ".xls"}


class IngestResult(BaseModel):
    file: str
    chunks: list[Chunk] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _blank_to_nan(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in df.columns:
        s = df[col]
        if s.dtype == object:
            mask = s.map(lambda v: isinstance(v, str) and not v.strip())
            if mask.any():
                df[col] = s.mask(mask, np.nan)
    return df


def _drop_empty(df: pd.DataFrame) -> pd.DataFrame:
    df = _blank_to_nan(df)
    df = df.dropna(axis=0, how="all").dropna(axis=1, how="all")
    return df.reset_index(drop=True)


def _cell_text(v: object) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _column_names(values: list[object]) -> list[str]:
    names: list[str] = []
    counts: dict[str, int] = {}
    for i, v in enumerate(values, 1):
        name = _cell_text(v) or f"col_{i}"
        counts[name] = counts.get(name, 0) + 1
        if counts[name] > 1:
            name = f"{name}.{counts[name]}"
        names.append(name)
    return names


def _convert_types(df: pd.DataFrame) -> pd.DataFrame:
    df = df.infer_objects()
    for col in df.columns:
        s = df[col]
        if s.dtype == object:
            conv = pd.to_numeric(s, errors="coerce")
            if conv.notna().sum() == s.notna().sum() and s.notna().any():
                df[col] = conv
    return df


def detect_header(raw: pd.DataFrame) -> tuple[pd.DataFrame, str, int | None]:
    """Find the header row under any title rows. ``raw`` was read with header=None."""
    raw = _drop_empty(raw)
    if raw.empty:
        return pd.DataFrame(), "", None
    scan = raw.head(HEADER_SCAN_ROWS)
    counts = scan.notna().sum(axis=1).tolist()
    widest = max(counts)
    threshold = max(0.5 * widest, min(2, widest))
    header_row = next(i for i, c in enumerate(counts) if c >= threshold)
    preamble_lines = []
    for i in range(header_row):
        cells = [_cell_text(v) for v in raw.iloc[i].tolist()]
        cells = [c for c in cells if c]
        if cells:
            preamble_lines.append(" | ".join(cells))
    df = raw.iloc[header_row + 1:].reset_index(drop=True)
    df.columns = _column_names(raw.iloc[header_row].tolist())
    df = _convert_types(df)
    return df, "\n".join(preamble_lines), header_row


def _dtype_name(s: pd.Series) -> str:
    if ptypes.is_bool_dtype(s):
        return "bool"
    if ptypes.is_integer_dtype(s):
        return "int"
    if ptypes.is_float_dtype(s):
        return "float"
    if ptypes.is_datetime64_any_dtype(s):
        return "datetime"
    if isinstance(s.dtype, pd.CategoricalDtype):
        return "category"
    return "text"


def describe_frame(df: pd.DataFrame, heading: str, preamble: str = "") -> tuple[str, dict]:
    """Chunk text + meta describing a data frame."""
    n_rows, n_cols = df.shape
    columns = [str(c) for c in df.columns]
    dtypes = {str(c): _dtype_name(df[c]) for c in df.columns}
    lines = [heading]
    if preamble:
        lines.append(f"Title: {preamble}")
    lines.append(f"Shape: {n_rows} rows x {n_cols} columns")
    listed = [f"{c} ({dtypes[c]})" for c in columns[:MAX_LISTED_COLS]]
    more = f"; ... ({n_cols - MAX_LISTED_COLS} more)" if n_cols > MAX_LISTED_COLS else ""
    lines.append("Columns: " + "; ".join(listed) + more)
    if n_rows <= FULL_MAX_ROWS and n_cols <= MAX_SHOWN_COLS:
        shown = n_rows
        lines.append("All rows:")
    else:
        shown = min(SAMPLE_ROWS, n_rows)
        lines.append(f"Rows 1-{shown} of {n_rows}:")
    if n_cols:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow([c[:CELL_WIDTH] for c in columns[:MAX_SHOWN_COLS]])
        for row in df.iloc[:shown, :MAX_SHOWN_COLS].itertuples(index=False):
            w.writerow([_cell_text(v)[:CELL_WIDTH] for v in row])
        lines.append(buf.getvalue().rstrip("\n"))
    meta = {
        "n_rows": n_rows,
        "n_cols": n_cols,
        "columns": columns,
        "dtypes": dtypes,
        "preamble": preamble,
        "rows_shown": shown,
    }
    return "\n".join(lines), meta


def _read_csv_raw(path: Path) -> pd.DataFrame:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    if not text.strip():
        return pd.DataFrame()
    if path.suffix.lower() == ".tsv":
        delim = "\t"
    else:
        try:
            delim = csv.Sniffer().sniff(text[:65536], delimiters=",;\t|").delimiter
        except csv.Error:
            delim = ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    return pd.DataFrame(rows, dtype=object)


def _table_chunk(rel_path: str, raw: pd.DataFrame, sheet: str | None) -> Chunk:
    df, preamble, header_row = detect_header(raw)
    loc = Location(file=rel_path, sheet=sheet)
    text, meta = describe_frame(df, loc.render(), preamble)
    meta["header_row"] = header_row
    if sheet is not None:
        meta["sheet"] = sheet
    return Chunk(id=loc.to_id(), kind="table", location=loc, text=text, meta=meta)


def ingest_table(root: Path, rel_path: str) -> IngestResult:
    """Ingest a CSV/TSV/XLSX/XLS file. Never raises on bad input."""
    result = IngestResult(file=rel_path)
    path = Path(root) / rel_path
    if path.suffix.lower() in _EXCEL:
        try:
            book = pd.ExcelFile(path)
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"{rel_path}: cannot open workbook: {exc}")
            return result
        with book:
            for sheet in book.sheet_names:
                try:
                    raw = book.parse(sheet, header=None)
                    result.chunks.append(_table_chunk(rel_path, raw, str(sheet)))
                except Exception as exc:  # noqa: BLE001
                    result.errors.append(f"{rel_path} sheet {sheet}: {exc}")
        return result
    try:
        raw = _read_csv_raw(path)
        result.chunks.append(_table_chunk(rel_path, raw, None))
    except Exception as exc:  # noqa: BLE001
        result.errors.append(f"{rel_path}: {exc}")
    return result
