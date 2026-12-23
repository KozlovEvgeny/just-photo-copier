"""Tkinter application lifecycle wrapper."""

from __future__ import annotations

from ..config import AppConfig
from ..history import HistoryDB
from ..i18n import set_locale
from ..metadata import ExifToolSession
from ..platform_utils import enable_windows_dpi_awareness, set_windows_app_user_model_id
from ..thumbnails import ThumbnailService
from .window import MainWindow


def run_app(initial_folder: str | None = None) -> int:
    enable_windows_dpi_awareness()
    set_windows_app_user_model_id()
    config = AppConfig.load()
    set_locale(config.language)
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
        thumbs.close()
        exiftool.close()
        history.close()
    return 0
