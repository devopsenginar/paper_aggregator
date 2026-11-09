"""Command-line entry point for the Research Paper Aggregator."""

from __future__ import annotations

import sys

from flask.cli import cli as flask_cli


def main() -> None:
    """Run the Flask CLI with this package's application factory.

    Returns:
        None.
    """
    flask_cli.main(
        args=["--app", "app:create_app", *sys.argv[1:]],
        prog_name="paper-aggregator",
    )
