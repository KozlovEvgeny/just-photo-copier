"""Entry point for Just Photo Copier (Tkinter)."""

from __future__ import annotations

import argparse
import sys

from .config import AppConfig
from .i18n import set_locale, tr
from .ui.app import run_app


def main(argv: list[str] | None = None) -> int:
    set_locale(AppConfig.load().language)
    parser = argparse.ArgumentParser(
        prog="just-photo-copier",
        description=tr("cli.description"),
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help=tr("cli.folder_help"),
    )
    args = parser.parse_args(argv)
    return run_app(initial_folder=args.folder)


if __name__ == "__main__":
    sys.exit(main())
