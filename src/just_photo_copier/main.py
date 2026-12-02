"""Entry point for Just Photo Copier (Tkinter)."""

from __future__ import annotations

import argparse
import sys

from .ui.app import run_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="just-photo-copier",
        description="Лёгкий импортёр фото, RAW и видео на Tkinter (аналог Rapid Photo Downloader)",
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="Необязательная папка источника для автоматического сканирования при запуске",
    )
    args = parser.parse_args(argv)
    return run_app(initial_folder=args.folder)


if __name__ == "__main__":
    sys.exit(main())
