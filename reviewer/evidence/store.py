"""Evidence store: all chunks of a paper folder, saved as 00_store.json.

Spec: specs/ai-robotix-hackathon-ae1.7-evidence-store.md
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pydantic import BaseModel, Field, PrivateAttr

from reviewer.evidence.code import ingest_lines
from reviewer.evidence.discover import DiscoveredFile, FileKind, discover
from reviewer.evidence.pdf import chunk_pdf
from reviewer.evidence.rdata import ingest_rdata
from reviewer.evidence.tables import ingest_table
from reviewer.schemas import Chunk

STORE_FILENAME = "00_store.json"
STORE_VERSION = 2


class FileRecord(BaseModel):
    path: str
    kind: FileKind
    size: int
    pages: int | None = None
    needs_ocr: list[int] = Field(default_factory=list)
    n_chunks: int = 0
    errors: list[str] = Field(default_factory=list)


class EvidenceStore(BaseModel):
    store_version: int = STORE_VERSION
    paper_id: str
    main_paper: str | None = None
    files: list[FileRecord] = Field(default_factory=list)
    chunks: list[Chunk] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    _index: dict[str, Chunk] | None = PrivateAttr(default=None)

    def resolve(self, evidence_id: str) -> Chunk | None:
        """The chunk with this ID, or None if it does not exist."""
        if not isinstance(evidence_id, str):
            return None
        if self._index is None:
            self._index = {c.id: c for c in self.chunks}
        return self._index.get(evidence_id.strip())

    def chunks_for(self, file: str) -> list[Chunk]:
        return [c for c in self.chunks if c.location.file == file]

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> EvidenceStore:
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _ingest(root: Path, f: DiscoveredFile, rec: FileRecord) -> list[Chunk]:
    if f.kind in ("paper_pdf", "pdf"):
        r = chunk_pdf(root, f.path)
        rec.pages = r.pages
        rec.needs_ocr = r.needs_ocr
        if r.error:
            rec.errors.append(f"{f.path}: {r.error}")
        return r.chunks
    if f.kind == "table":
        res = ingest_table(root, f.path)
    elif f.kind == "rdata":
        res = ingest_rdata(root, f.path)
    elif f.kind == "code":
        res = ingest_lines(root, f.path, "code")
    elif f.kind in ("text", "readme"):
        res = ingest_lines(root, f.path, "text_file")
    else:
        return []
    rec.errors.extend(res.errors)
    return res.chunks


def build_store(folder: Path) -> EvidenceStore:
    """Discover and ingest every file of a paper folder. No API calls."""
    inv = discover(folder)
    root = Path(inv.root)
    files = sorted(inv.files, key=lambda f: (f.path != inv.main_paper, f.path))
    store = EvidenceStore(paper_id=inv.paper_id, main_paper=inv.main_paper)
    seen: set[str] = set()
    for f in files:
        rec = FileRecord(path=f.path, kind=f.kind, size=f.size)
        try:
            chunks = _ingest(root, f, rec)
        except Exception as exc:  # noqa: BLE001
            rec.errors.append(f"{f.path}: unexpected ingest error: {exc}")
            chunks = []
        for c in chunks:
            if c.id in seen:
                rec.errors.append(f"{f.path}: duplicate chunk ID dropped: {c.id}")
                continue
            seen.add(c.id)
            store.chunks.append(c)
            rec.n_chunks += 1
        store.files.append(rec)
        store.errors.extend(rec.errors)
    return store


def build_and_save(folder: Path, out_root: Path = Path("output")) -> Path:
    store = build_store(folder)
    path = Path(out_root) / store.paper_id / STORE_FILENAME
    store.save(path)
    return path


def _paper_folders(folder: Path) -> list[Path]:
    if any(p.suffix.lower() == ".pdf" for p in folder.iterdir() if p.is_file()):
        return [folder]
    return sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m reviewer.evidence.store",
        description="Build evidence stores (00_store.json) for a paper or collection folder.",
    )
    ap.add_argument("folder", type=Path)
    ap.add_argument("--out", type=Path, default=Path("output"))
    args = ap.parse_args(argv)
    if not args.folder.is_dir():
        ap.error(f"not a folder: {args.folder}")
    for paper in _paper_folders(args.folder):
        path = build_and_save(paper, args.out)
        s = EvidenceStore.load(path)
        ocr = {f.path: f.needs_ocr for f in s.files if f.needs_ocr}
        print(f"{s.paper_id}: {len(s.files)} files, {len(s.chunks)} chunks, "
              f"{len(s.errors)} errors, needs OCR {ocr or '-'} -> {path}")
        for e in s.errors:
            print(f"  error: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
