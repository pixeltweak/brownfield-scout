"""Step 3: Google Maps Static API satellite tile retrieval with local PNG caching."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import requests

from site_scout.models import CandidateSite

STATIC_MAPS_ENDPOINT = "https://maps.googleapis.com/maps/api/staticmap"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"


@dataclass(frozen=True)
class TileFetchResult:
    """Outcome of retrieving a satellite tile for a candidate site."""

    path: Path
    from_cache: bool


def tile_cache_path(
    candidate: CandidateSite,
    cache_dir: Path,
    *,
    draw_boundary: bool = False,
) -> Path:
    """Return the deterministic cache path under ./cache/tiles/{osm_id}.png."""
    safe_id = candidate.osm_id.replace("/", "_")
    suffix = "_boundary" if draw_boundary else ""
    return cache_dir / "tiles" / f"{safe_id}{suffix}.png"


def build_static_map_url(
    candidate: CandidateSite,
    api_key: str,
    *,
    zoom: int = 17,
    size: str = "640x640",
    scale: int = 2,
    draw_boundary: bool = False,
) -> str:
    """Build the Google Maps Static API satellite URL for a candidate centroid."""
    params: list[tuple[str, str]] = [
        ("center", f"{candidate.lat:.6f},{candidate.lon:.6f}"),
        ("zoom", str(zoom)),
        ("size", size),
        ("scale", str(scale)),
        ("maptype", "satellite"),
        ("key", api_key),
    ]
    if draw_boundary and candidate.boundary_coords:
        coords_str = "|".join(f"{lat:.6f},{lon:.6f}" for lat, lon in candidate.boundary_coords)
        params.insert(-1, ("path", f"color:0xF5C400CC|weight:2|{coords_str}"))

    return f"{STATIC_MAPS_ENDPOINT}?{urlencode(params, safe=',|:')}"


def _is_valid_image_bytes(data: bytes) -> bool:
    """Check whether cached or downloaded bytes start with a PNG or JPEG header."""
    return len(data) > 64 and (
        data.startswith(PNG_SIGNATURE) or data.startswith(JPEG_SIGNATURE)
    )


def fetch_satellite_tile(
    candidate: CandidateSite,
    api_key: str,
    *,
    cache_dir: Path = Path("cache"),
    zoom: int = 17,
    size: str = "640x640",
    scale: int = 2,
    draw_boundary: bool = False,
    force_refresh: bool = False,
    timeout: int = 30,
    session: requests.Session | None = None,
) -> TileFetchResult:
    """Fetch a top-down satellite tile, serving from local cache when available."""
    dest = tile_cache_path(candidate, cache_dir, draw_boundary=draw_boundary)
    if not force_refresh and dest.exists():
        existing = dest.read_bytes()
        if _is_valid_image_bytes(existing):
            return TileFetchResult(path=dest, from_cache=True)

    if not api_key:
        raise ValueError("GOOGLE_MAPS_API_KEY is required to download uncached satellite tiles.")

    url = build_static_map_url(
        candidate,
        api_key=api_key,
        zoom=zoom,
        size=size,
        scale=scale,
        draw_boundary=draw_boundary,
    )
    http = session or requests.Session()
    response = http.get(url, timeout=timeout)
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        body_preview = (response.text or "").strip().splitlines()[0][:200] if getattr(response, "text", None) else ""
        detail = f" ({body_preview})" if body_preview else ""
        raise RuntimeError(
            f"Google Maps Static API HTTP {response.status_code} for {candidate.osm_id}{detail}"
        ) from None

    content_type = response.headers.get("Content-Type", "").lower()
    if not content_type.startswith("image/") or not _is_valid_image_bytes(response.content):
        raise ValueError(
            f"Google Maps Static API returned non-image response "
            f"(Content-Type: {content_type!r}) for {candidate.osm_id}."
        )

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(".png.tmp")
    tmp_path.write_bytes(response.content)
    tmp_path.replace(dest)

    return TileFetchResult(path=dest, from_cache=False)
