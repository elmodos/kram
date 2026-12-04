#!/usr/bin/env python3
"""Prints the feature parity report read from the front ends' sources (tests/parity_scan.py), as Markdown.
Exits with 1 and lists the problems on stderr when the parity does not hold (with --release, also while a feature is
in development). No toolkit is needed.

Usage: scripts/parity_report.py [--release X.Y.Z]   (--release: the report scripts/release.sh commits)"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import parity_scan  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--release", metavar="X.Y.Z", default="", help="the report of that release, without line numbers")
    args = parser.parse_args()
    scan = parity_scan.scan_tree()
    print(parity_scan.report(scan, version=args.release), end="")
    found = parity_scan.problems(scan, release=bool(args.release))
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
