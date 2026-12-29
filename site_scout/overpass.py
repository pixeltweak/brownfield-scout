"""Step 1: Automated candidate discovery via the OpenStreetMap Overpass API."""

from __future__ import annotations

import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

DEFAULT_BBOX = "52.45,-2.05,52.60,-1.65"
DEFAULT_OVERPASS_URL = "https://overpass-api.de/api/interpreter"
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


def parse_bbox(bbox: str) -> tuple[float, float, float, float]:
    """Validate and parse a 'min_lat,min_lon,max_lat,max_lon' bounding box."""
    parts = [part.strip() for part in bbox.split(",")]
    if len(parts) != 4:
        raise ValueError(
            "Bounding box must contain 4 comma-separated numbers: "
            "'min_lat,min_lon,max_lat,max_lon'."
        )
    try:
        min_lat, min_lon, max_lat, max_lon = (float(p) for p in parts)
    except ValueError as exc:
        raise ValueError(f"Bounding box contains non-numeric coordinates: {bbox}") from exc

    if not (-90.0 <= min_lat < max_lat <= 90.0):
        raise ValueError(
            f"Invalid latitude bounds ({min_lat}, {max_lat}); "
            "expected -90 <= min_lat < max_lat <= 90."
        )
    if not (-180.0 <= min_lon < max_lon <= 180.0):
        raise ValueError(
            f"Invalid longitude bounds ({min_lon}, {max_lon}); "
            "expected -180 <= min_lon < max_lon <= 180."
        )
    return min_lat, min_lon, max_lat, max_lon


def build_overpass_query(
    bbox: str,
    *,
    timeout: int = 60,
    road_buffer_m: int = 500,
) -> str:
    """Build the Overpass QL query for candidate commercial parcels near major UK roads."""
    min_lat, min_lon, max_lat, max_lon = parse_bbox(bbox)
    normalised_bbox = f"{min_lat},{min_lon},{max_lat},{max_lon}"
    return (
        f"[out:json][timeout:{timeout}][bbox:{normalised_bbox}];\n\n"
        "// Major UK road corridors (M6 and A-roads)\n"
        'way["highway"~"motorway|trunk|primary"]->.roads;\n\n'
        f"// Candidate landuse polygons within {road_buffer_m}m of major roads\n"
        "(\n"
        f'  way["landuse"~"construction|brownfield|depot|industrial"](around.roads:{road_buffer_m});\n'
        f'  relation["landuse"~"construction|brownfield|depot|industrial"](around.roads:{road_buffer_m});\n'
        f'  way["surface"~"gravel|asphalt|compacted"]["area"="yes"](around.roads:{road_buffer_m});\n'
        ");\n\n"
        "out body geom;\n"
    )


def fetch_overpass_candidates(
    bbox: str,
    *,
    overpass_url: str = DEFAULT_OVERPASS_URL,
    timeout: int = 60,
    road_buffer_m: int = 500,
    max_retries: int = 3,
    backoff_seconds: float = 2.0,
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """Query the Overpass API and return raw OSM elements with embedded geometry."""
    query = build_overpass_query(bbox, timeout=timeout, road_buffer_m=road_buffer_m)
    http = session or requests.Session()
    headers = {
        "User-Agent": "brownfield-scout/0.1 (+https://github.com/pixeltweak/brownfield-scout)",
        "Accept": "application/json",
    }

    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = http.post(
                overpass_url,
                data={"data": query},
                headers=headers,
                timeout=timeout + 15,
            )
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise requests.HTTPError(
                    f"Overpass returned transient HTTP {response.status_code}",
                    response=response,
                )
            response.raise_for_status()
            payload = response.json()
            elements = payload.get("elements")
            if not isinstance(elements, list):
                raise ValueError("Unexpected Overpass response: missing 'elements' list.")
            return elements
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt >= max_retries:
                break
            sleep_for = backoff_seconds * (2 ** (attempt - 1))
            logger.warning(
                "Overpass request failed (attempt %d/%d): %s. Retrying in %.1fs.",
                attempt,
                max_retries,
                exc,
                sleep_for,
            )
            time.sleep(sleep_for)

    raise RuntimeError(f"Overpass query failed after {max_retries} attempts: {last_error}") from last_error
