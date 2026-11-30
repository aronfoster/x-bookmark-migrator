"""Read-only gateway zipapp built from the same source tree as the host writer."""

import argparse
import json
import sys

from . import catalog
from .core import PilotError


def main():
    parser = argparse.ArgumentParser(prog="bookmark-reader")
    catalog.add_commands(
        parser.add_subparsers(dest="command", required=True),
        ("catalog-lookup", "catalog-search"),
    )
    args = parser.parse_args()
    try:
        print(json.dumps(catalog.run(args), ensure_ascii=False))
    except (PilotError, OSError, ValueError) as exc:
        sys.exit(str(exc))
