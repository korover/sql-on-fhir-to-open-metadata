#!/usr/bin/env python3
"""
Compatibility entrypoint for the refactored CLI.
"""

from pathlib import Path
import sys

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fhir2om.cli import cli


if __name__ == "__main__":
    cli()
