"""Avvio della finestra desktop."""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .api import Api
from .settings import Settings

UI_DIR = Path(__file__).resolve().parent / "ui"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="codemap", description="Esploratore di codice locale")
    parser.add_argument("--debug", action="store_true", help="apre gli strumenti di sviluppo")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING)

    import webview  # importato qui: i test non hanno bisogno della parte grafica

    settings = Settings()
    holder: dict = {}

    def pick_folder(start: str) -> str | None:
        window = holder["window"]
        folder_type = getattr(getattr(webview, "FileDialog", None), "FOLDER", 20)
        result = window.create_file_dialog(folder_type, directory=start or "")
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else result

    api = Api(settings, dialog=pick_folder)
    dark = settings.data.get("theme") == "dark"
    window = webview.create_window(
        "CodeMap",
        url=str(UI_DIR / "index.html"),
        js_api=api,
        width=1320,
        height=840,
        min_size=(900, 560),
        background_color="#181e28" if dark else "#f3f5f8",
        text_select=True,
    )
    holder["window"] = window
    # http_server: Monaco ha bisogno di essere servito via http locale (non file://).
    webview.start(http_server=True, debug=args.debug, private_mode=True)


if __name__ == "__main__":
    main()
