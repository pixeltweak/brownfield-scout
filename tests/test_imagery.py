"""Unit tests for Google Maps Static API URL generation and local PNG caching."""

from __future__ import annotations

from pathlib import Path

import pytest

from site_scout.imagery import PNG_SIGNATURE, build_static_map_url, fetch_satellite_tile
from site_scout.models import CandidateSite

FAKE_PNG_BYTES = PNG_SIGNATURE + b"\x00" * 128


class _FakeResponse:
    def __init__(
        self,
        content: bytes,
        content_type: str = "image/png",
        status_code: int = 200,
        text: str = "",
    ):
        self.content = content
        self.headers = {"Content-Type": content_type}
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code} for key=SECRET_KEY")


class _FakeSession:
    def __init__(self, response: _FakeResponse):
        self.response = response
        self.calls: list[str] = []

    def get(self, url: str, timeout: int = 30) -> _FakeResponse:
        self.calls.append(url)
        return self.response


def _sample_candidate() -> CandidateSite:
    return CandidateSite(
        osm_id="way/12345",
        osm_type="way",
        numeric_id=12345,
        lat=52.512345,
        lon=-1.876543,
        area_ha=1.25,
        landuse_tag="brownfield",
        boundary_coords=[(52.512, -1.877), (52.513, -1.877), (52.513, -1.876), (52.512, -1.877)],
    )


def test_build_static_map_url_matches_spec() -> None:
    candidate = _sample_candidate()
    url = build_static_map_url(candidate, api_key="TEST_KEY")
    assert url == (
        "https://maps.googleapis.com/maps/api/staticmap?"
        "center=52.512345,-1.876543&zoom=17&size=640x640&scale=2"
        "&maptype=satellite&key=TEST_KEY"
    )

    boundary_url = build_static_map_url(candidate, api_key="TEST_KEY", draw_boundary=True)
    assert "path=color:0xF5C400CC|weight:2|" in boundary_url


def test_fetch_satellite_tile_caches_locally(tmp_path: Path) -> None:
    candidate = _sample_candidate()
    session = _FakeSession(_FakeResponse(FAKE_PNG_BYTES))

    first = fetch_satellite_tile(candidate, api_key="TEST_KEY", cache_dir=tmp_path, session=session)
    assert first.from_cache is False
    assert first.path == tmp_path / "tiles" / "way_12345.png"
    assert first.path.exists()
    assert len(session.calls) == 1

    # Second call must use local cache and make zero HTTP requests
    second = fetch_satellite_tile(candidate, api_key="TEST_KEY", cache_dir=tmp_path, session=session)
    assert second.from_cache is True
    assert second.path == first.path
    assert len(session.calls) == 1


def test_rejects_non_image_response_without_caching(tmp_path: Path) -> None:
    candidate = _sample_candidate()
    session = _FakeSession(_FakeResponse(b'{"error": "bad key"}', content_type="application/json"))

    with pytest.raises(ValueError, match="non-image response"):
        fetch_satellite_tile(candidate, api_key="BAD_KEY", cache_dir=tmp_path, session=session)

    assert not (tmp_path / "tiles" / "way_12345.png").exists()


def test_http_error_redacts_api_key(tmp_path: Path) -> None:
    candidate = _sample_candidate()
    session = _FakeSession(
        _FakeResponse(b"Forbidden", content_type="text/plain", status_code=403, text="The Google Maps Platform server rejected your request.")
    )

    with pytest.raises(RuntimeError) as exc_info:
        fetch_satellite_tile(candidate, api_key="SECRET_KEY", cache_dir=tmp_path, session=session)

    message = str(exc_info.value)
    assert "HTTP 403" in message
    assert "SECRET_KEY" not in message
