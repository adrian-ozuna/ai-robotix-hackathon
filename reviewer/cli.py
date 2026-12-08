"""Command-line entry point: ``python -m reviewer <folder>``."""

from __future__ import annotations

import argparse
from pathlib import Path

from reviewer import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reviewer",
        description="Review a paper folder, or a collection of paper folders, "
        "and write a dossier for each paper.",
    )
    parser.add_argument(
        "folder",
        type=Path,
        help="a paper folder or a folder containing paper folders",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    print(f"reviewer: pipeline not implemented yet (folder: {args.folder})")
    return 1
