"""Offline SQLite snapshot utilities. Config entries are backed up separately."""

import argparse
from pathlib import Path

from .store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("backup", "restore", "verify"):
        command = commands.add_parser(action)
        command.add_argument("source", type=Path)
        if action != "verify":
            command.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.action == "backup":
        Store(args.source, "UTC").backup(args.destination)
    elif args.action == "restore":
        Store.restore(args.source, args.destination)
    else:
        Store.verify(args.source)


if __name__ == "__main__":
    main()
