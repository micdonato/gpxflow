from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gpxflow import app


class FakeWindow:
    def __init__(self, answer):
        self.answer, self.asked = answer, None

    def create_file_dialog(self, kind, **kwargs):
        self.asked = (kind, kwargs)
        return self.answer


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(SAVE_DIALOG=30))
    return app.Bridge()


@pytest.mark.parametrize("answer", ["hike", ("hike.gpx",), ["hike.GPX"]])
def test_save_gpx_writes_where_chosen(bridge, tmp_path, answer):
    chosen = [tmp_path / a for a in answer] if not isinstance(answer, str) else tmp_path / answer
    bridge.window = FakeWindow(chosen)
    saved = bridge.save_gpx("dir/Mission Peak.gpx", "<gpx/>")
    assert saved.lower().endswith(".gpx")
    assert Path(saved).read_text() == "<gpx/>"
    kind, kwargs = bridge.window.asked
    assert kind == 30 and kwargs["save_filename"] == "Mission Peak.gpx"


@pytest.mark.parametrize("answer", [None, "", ()])
def test_save_gpx_cancelled(bridge, answer):
    bridge.window = FakeWindow(answer)
    assert bridge.save_gpx("x.gpx", "<gpx/>") is None


def test_open_url_only_web_links(bridge, monkeypatch):
    opened = []
    monkeypatch.setattr(app.webbrowser, "open", lambda url: opened.append(url) or True)
    assert bridge.open_url("https://github.com/micdonato/gpxflow/issues/new?title=x")
    assert not bridge.open_url("file:///etc/passwd")
    assert not bridge.open_url("javascript:alert(1)")
    assert opened == ["https://github.com/micdonato/gpxflow/issues/new?title=x"]
