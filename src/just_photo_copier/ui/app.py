"""Tkinter application lifecycle wrapper."""

from __future__ import annotations

from ..config import AppConfig
from ..history import HistoryDB
from ..metadata import ExifToolSession
from ..thumbnails import ThumbnailService
from .window import MainWindow


def run_app(initial_folder: str | None = None) -> int:
    config = AppConfig.load()
    history = HistoryDB()
    exiftool = ExifToolSession()
    thumbs = ThumbnailService(exiftool)

    try:
        window = MainWindow(
            config=config,
            history=history,
            exiftool=exiftool,
            thumbs=thumbs,
            initial_folder=initial_folder,
        )
        window.mainloop()
    finally:
        exiftool.close()
        history.close()
    return 0
