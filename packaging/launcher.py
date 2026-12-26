"""Entry point for the standalone `moceg` binary built by PyInstaller."""
import sys

from moceg.cli import main

if __name__ == "__main__":
    sys.exit(main())
