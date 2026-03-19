"""Backward-compatible wrapper for the package entry point."""

from wba_tester.experiments.ramp_experiment import main


def _run() -> int:
    return main()


if __name__ == "__main__":
    raise SystemExit(_run())
