"""Backward-compatible module wrapper for `wba_tester plot` command."""

from wba_tester.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
