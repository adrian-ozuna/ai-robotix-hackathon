"""Inventory a paper folder and classify its files.

Spec: specs/ai-robotix-hackathon-ae1.2-discovery.md
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel

FileKind = Literal["paper_pdf", "pdf", "table", "rdata", "code", "readme", "text", "other"]

_TABLE = {".csv", ".tsv", ".xlsx", ".xlsm", ".xls"}
_RDATA = {".rda", ".rdata", ".rds"}
_CODE = {
    ".py", ".r", ".rmd", ".qmd", ".ipynb", ".jl", ".m", ".sh", ".sql", ".js", ".ts", ".c",
    ".cc", ".cpp", ".h", ".hpp", ".java", ".scala", ".go", ".rs", ".pl", ".do", ".sas",
    ".stan", ".f90", ".nf", ".smk",
}
_CODE_NAMES = {"snakefile", "makefile", "dockerfile"}
_TEXT = {
    ".txt", ".md", ".rst", ".rd", ".tex", ".bib", ".json", ".yaml", ".yml", ".toml", ".xml",
    ".html", ".htm", ".cfg", ".ini",
}
_NOT_MAIN = ("supplement", "suppl", "correction", "erratum", "reporting", "review",
             "response", "appendix", "si_")


class DiscoveredFile(BaseModel):
    path: str
    kind: FileKind
    size: int


class Inventory(BaseModel):
    paper_id: str
    root: str
    main_paper: str | None = None
    files: list[DiscoveredFile] = []

    def of_kind(self, *kinds: FileKind) -> list[DiscoveredFile]:
        return [f for f in self.files if f.kind in kinds]


def classify(rel_path: str) -> FileKind:
    """Classify a file by its name only."""
    p = PurePosixPath(rel_path)
    name = p.name.lower()
    suffix = p.suffix.lower()
    stem = p.stem.lower()
    if stem == "readme":
        return "readme"
    if suffix == ".pdf":
        return "pdf"
    if suffix in _TABLE:
        return "table"
    if suffix in _RDATA:
        return "rdata"
    if suffix in _CODE or name in _CODE_NAMES:
        return "code"
    if suffix in _TEXT or suffix == "":
        return "text"
    return "other"


def _walk(root: Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "__pycache__"]
        for fn in filenames:
            if fn.startswith("."):
                continue
            full = Path(dirpath) / fn
            try:
                size = full.stat().st_size
            except OSError:
                size = 0
            out.append((full.relative_to(root).as_posix(), size))
    return sorted(out)


def _largest(cands: list[DiscoveredFile]) -> str | None:
    if not cands:
        return None
    # largest first; ties keep path order (cands are already path-sorted)
    return max(cands, key=lambda f: f.size).path


def _pick_main(pdfs: list[DiscoveredFile]) -> str | None:
    top = [f for f in pdfs if "/" not in f.path]
    for f in top:
        if f.path.lower() == "paper.pdf":
            return f.path
    clean = [f for f in top if not any(k in f.path.lower() for k in _NOT_MAIN)]
    not_supp_dir = [
        f for f in pdfs
        if not any("supplement" in part.lower() for part in PurePosixPath(f.path).parts[:-1])
    ]
    for cands in (clean, top, not_supp_dir, pdfs):
        choice = _largest(cands)
        if choice:
            return choice
    return None


def discover(folder: Path) -> Inventory:
    """Inventory a paper folder. Raises ValueError if it is not a directory."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"not a folder: {folder}")
    root = folder.resolve()
    files = [DiscoveredFile(path=p, kind=classify(p), size=s) for p, s in _walk(root)]
    main = _pick_main([f for f in files if f.kind == "pdf"])
    for f in files:
        if f.path == main:
            f.kind = "paper_pdf"
    return Inventory(paper_id=root.name, root=str(root), main_paper=main, files=files)
