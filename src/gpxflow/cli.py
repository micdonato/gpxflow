"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys

from gpxflow import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gpxflow", description=__doc__)
    parser.add_argument("--version", action="version", version=f"gpxflow {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
