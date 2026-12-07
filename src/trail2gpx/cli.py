"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys

from trail2gpx import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trail2gpx", description=__doc__)
    parser.add_argument("--version", action="version", version=f"trail2gpx {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
