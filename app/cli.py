"""Command-line entry point for the Research Paper Aggregator."""

from __future__ import annotations

import sys

from flask.cli import cli as flask_cli


def main() -> None:
    """Run the Flask CLI with this package's application factory.

    Returns:
        None.
    """
    if sys.argv[1:2] == ["run"]:
        from uvicorn.main import main as uvicorn_cli
        uvicorn_cli(args=["app.asgi:create_api", "--factory", "--no-access-log", *sys.argv[2:]], prog_name="paper-aggregator run")
        return
    flask_cli.main(
        args=["--app", "app:create_app", *sys.argv[1:]],
        prog_name="paper-aggregator",
    )
