import pytest
import requests

from pipeline.errors import PipelineError
from pipeline.reference import _warp


class _Resp:
    def __init__(self, code):
        self.status_code = code


@pytest.mark.parametrize("code,expected", [(200, True), (404, False)])
def test_tile_exists_only_on_200_or_404(monkeypatch, code, expected):
    monkeypatch.setattr(_warp.requests, "head", lambda *a, **k: _Resp(code))
    assert _warp.remote_tile_exists("https://example.invalid/t.tif") is expected


@pytest.mark.parametrize("code", [403, 500, 503])
def test_other_http_answers_are_errors_not_missing_tiles(monkeypatch, code):
    monkeypatch.setattr(_warp.requests, "head", lambda *a, **k: _Resp(code))
    with pytest.raises(PipelineError, match=str(code)):
        _warp.remote_tile_exists("https://example.invalid/t.tif")


def test_network_failure_is_an_error(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(_warp.requests, "head", boom)
    with pytest.raises(PipelineError, match="Cannot reach"):
        _warp.remote_tile_exists("https://example.invalid/t.tif")
