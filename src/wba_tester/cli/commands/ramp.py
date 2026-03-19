from __future__ import annotations

import argparse
import logging

from wba_tester.services.experiment_service import (
    add_experiment_args,
    config_from_args,
    run_experiment,
)

LOGGER = logging.getLogger(__name__)


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = subparsers.add_parser("ramp", help="Run the ramp experiment")
    add_experiment_args(parser)
    parser.set_defaults(handler=handle)


def handle(args: argparse.Namespace) -> int:
    cfg = config_from_args(args)
    path = run_experiment(cfg)
    LOGGER.info("Experiment complete: %s", path)
    return 0
