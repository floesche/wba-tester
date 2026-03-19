"""Backward-compatible wrapper for the package entry point."""

from wba_tester.cli.main import main


def _run() -> int:
    import sys

    sys.argv = [sys.argv[0], "ramp", *sys.argv[1:]]
    return main()


if __name__ == "__main__":
    raise SystemExit(_run())
