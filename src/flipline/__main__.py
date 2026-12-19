"""Run the command line, as `flipline` or `python -m flipline`."""

import sys


def main() -> int:
    """Import and run the command line; Ctrl-C ends both without a traceback."""
    try:
        from flipline.cli import main as run

        return run()
    except KeyboardInterrupt:
        return 130  # errors.EXIT_INTERRUPTED, which may not be imported yet


if __name__ == "__main__":
    sys.exit(main())
