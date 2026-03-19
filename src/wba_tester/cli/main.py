from __future__ import annotations

import argparse
import os
from collections.abc import Callable

from wba_tester.cli.commands import plot, ramp
from wba_tester.cli.context import configure_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wba-tester", description="WBA tester CLI")
    parser.add_argument(
        "--log-level",
        default=os.getenv("SIGLENT_LOG_LEVEL", "INFO"),
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        help="Global log level",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    ramp.register(subparsers)
    plot.register(subparsers)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    configure_logging(args.log_level)
    handler: Callable[[argparse.Namespace], int] = args.handler
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
