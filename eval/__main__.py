"""Run with: python3 eval --help"""

import sys

if sys.version_info < (3, 11):  # noqa: UP036
    sys.exit(f"This needs Python 3.11 or newer. You ran it with {sys.version.split()[0]}.")

from roverops_eval.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
