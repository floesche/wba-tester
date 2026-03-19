from __future__ import annotations

import argparse
import logging

from wba_tester.services.plotting_service import (
    add_plot_args,
    config_from_args,
    plot_recording,
)

LOGGER = logging.getLogger(__name__)


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = subparsers.add_parser("plot", help="Plot a recording")
    add_plot_args(parser)
    parser.set_defaults(handler=handle)


def handle(args: argparse.Namespace) -> int:
    path, cfg = config_from_args(args)
    plot_recording(path, cfg)
    LOGGER.info("Plot complete: %s", path)
    return 0
