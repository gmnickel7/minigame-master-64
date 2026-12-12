"""PyInstaller entry point for the patcher app (see packaging/patcher.spec)."""

import sys

from patcher.cli import main

if __name__ == "__main__":
    sys.exit(main())
