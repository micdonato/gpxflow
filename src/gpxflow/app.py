"""The desktop app: `serve` in a window of its own (pywebview), for people who don't use a terminal.

The page runs unchanged. Two things a browser does and a bare webview doesn't go through `Bridge`:
saving a GPX (a native Save dialog) and opening outside links (the user's browser).
"""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Any

from gpxflow import __version__, server
from gpxflow.config import load_config


class Bridge:
    """Called from the page as `window.pywebview.api.<name>(…)`."""

    def __init__(self) -> None:
        self.window: Any = None  # set once the window exists

    def save_gpx(self, filename: str, text: str) -> str | None:
        """Ask where to save; write the GPX there. Returns the path, or None if cancelled."""
        import webview

        kind = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        chosen = self.window.create_file_dialog(
            kind, save_filename=Path(filename).name, file_types=("GPX files (*.gpx)",)
        )
        if isinstance(chosen, (list, tuple)):
            chosen = chosen[0] if chosen else None
        if not chosen:
            return None
        path = Path(chosen)
        if path.suffix.lower() != ".gpx":
            path = path.with_suffix(".gpx")
        path.write_text(text, encoding="utf-8")
        return str(path)

    def open_url(self, url: str) -> bool:
        """Open a web link (Report a miss, map credits) in the user's browser."""
        if not url.startswith(("https://", "http://")):
            return False
        return webbrowser.open(url)


def storage_dir() -> Path:
    """Where the window keeps the page's saved form (it forgets it in private mode)."""
    return Path.home() / "Library" / "Application Support" / "gpxflow"


def main() -> None:
    import webview

    app = server.start(load_config())
    bridge = Bridge()
    bridge.window = webview.create_window(
        f"gpxflow {__version__}",
        app.url,
        js_api=bridge,
        width=1400,
        height=900,
        min_size=(900, 600),
        text_select=True,
    )
    storage = storage_dir()
    storage.mkdir(parents=True, exist_ok=True)
    try:
        webview.start(private_mode=False, storage_path=str(storage))
    finally:
        app.shutdown()
        app.server_close()
