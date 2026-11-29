#!/usr/bin/env python3
"""Prints the feature parity table read from the front ends' markers (tests/parity_scan.py), as Markdown.
Exits with 1 and lists the problems on stderr when the parity does not hold. No toolkit is needed."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import parity_scan  # noqa: E402


def main() -> int:
    scan = parity_scan.scan_tree()
    print(parity_scan.report(scan), end="")
    found = parity_scan.problems(scan)
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
